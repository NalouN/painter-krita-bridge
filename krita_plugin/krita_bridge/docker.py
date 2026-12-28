"""Panneau Krita : renvoie le paint over (tous les calques hors références) vers Substance 3D Painter."""
import html
import itertools
import json
import os
import socket
import threading
import time
import zipfile

from krita import DockWidget, Extension, Krita
from PyQt5.QtCore import QEvent, QObject, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QImage, QPainter
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QMdiSubWindow,
                             QMessageBox, QPushButton, QVBoxLayout, QWidget)

from . import fast_png, live_area
from .normal_picker import NormalPicker
from .references import is_reference
from .texts import tr

SETTINGS_GROUP = "krita_bridge"
TIMEOUT_S = 600  # une projection 3D par mode de fusion : quelques dizaines de secondes chacune

OPEN_MARKER = "krita_open.txt"  # mêmes noms dans uv_paintover.py, côté Painter
UNSAVED_MARKER = "unsaved_send.txt"  # sa date : dernier envoi d'une peinture pas enregistrée dans le document
CLOSING_TIMEOUT_S = 60  # Painter en plein calcul : ne pas empêcher Krita de se fermer
CLOSING_WAIT_S = 120  # à la fermeture, attente maximale d'un envoi en cours, écriture des images comprise
PNG_QUALITY = 80  # pour Qt, « qualité » d'un PNG = vitesse : 7 fois plus rapide, image identique
LIVE_TIMEOUT_S = 15  # Ctrl+S attend l'aperçu en cours : ne pas figer Krita trop longtemps
LIVE_VIEW_TIMEOUT_S = 60  # vue 3D : le premier aperçu prépare la projection
LIVE_DELAY_MS = 150  # pause après le trait : regroupe les traits rapprochés
# Traits enchaînés sans pause : au bout de LIVE_MAX_WAIT_S, l'envoi profite du moindre lever de stylet,
# sauf si lire l'image est trop long (grand document), ce qui retarderait le trait suivant.
LIVE_MAX_WAIT_S = 0.3
LIVE_QUICK_DELAY_MS = 30
LIVE_SHORT_DELAY_MS = 60  # pause après le trait quand la lecture du document est rapide
LIVE_QUICK_CAPTURE_MS = 60
LIVE_TILE = 512  # côté des carrés lus pour trouver la peinture du calque actif
LIVE_KEPT_PREVIEWS = 20  # aperçus gardés sur le disque ; les plus anciens sont supprimés
# Couleur prolongée autour des traits (somme des pas, en pixels), à partir des pixels au moins aussi opaques.
SPREAD_STEPS = (1, 2, 4)
SPREAD_MIN_ALPHA = 16
MAX_IDS = 20  # calques Normal réunis : assez d'identifiants pour les reconnaître, sans alourdir le message
LIVE_SIZES = [("1K", 1024), ("2K", 2048)]  # l'envoi normal (Ctrl+S) garde la pleine résolution
DEFAULT_LIVE_SIZE = 2048

# Vérifié sur Krita 5.3.1 : en .ora, masques et calques de filtre disparaissent ; les calques de remplissage, vectoriels
# et clones deviennent de simples calques de peinture.
NOT_KEPT_IN_ORA = ("transparencymask", "filtermask", "transformmask", "colorizemask", "filterlayer", "filllayer",
                   "vectorlayer", "clonelayer", "filelayer")

_dockers = []
_last_status = {}  # session_id -> dernier état affiché, retrouvé en revenant sur le document

# Lisibles sur les thèmes sombres de Krita (thème par défaut).
COLOR_OK, COLOR_WARNING, COLOR_IDLE = "#5fd3c7", "#ffa033", "#a5a5a5"

# Pour les sessions créées avant que Painter n'écrive "reference_layers" dans session.json.
DEFAULT_REFERENCES = {
    "uv": ("UV Guide", "Base Color (Painter)"),
    "view": ("Maillage (arêtes visibles)", "Contrôle alignement", "Vue 3D (Painter)"),
}
# Cases du panneau qui affichent ou masquent une référence : textes, dans l'ordre de "reference_layers".
GUIDES = {
    "uv": (tr("Show the UV guide"),),
    "view": (tr("Show the mesh"), tr("Show the alignment check")),
}


class BridgeError(Exception):
    pass


def _auto_send_enabled():
    return Krita.instance().readSetting(SETTINGS_GROUP, "auto_send", "true") == "true"


def _set_auto_send(enabled):
    Krita.instance().writeSetting(SETTINGS_GROUP, "auto_send", "true" if enabled else "false")


def _save_on_close_enabled():
    return Krita.instance().readSetting(SETTINGS_GROUP, "save_on_close", "true") == "true"


def _set_save_on_close(enabled):
    Krita.instance().writeSetting(SETTINGS_GROUP, "save_on_close", "true" if enabled else "false")


def _live_size():
    try:
        size = int(Krita.instance().readSetting(SETTINGS_GROUP, "live_size", str(DEFAULT_LIVE_SIZE)))
    except ValueError:
        size = 0
    return size if size in [value for _, value in LIVE_SIZES] else DEFAULT_LIVE_SIZE


def session_for(doc):
    if doc is None or not doc.fileName():
        return None, None
    session_dir = os.path.dirname(os.path.abspath(doc.fileName()))
    path = os.path.join(session_dir, "session.json")
    if not os.path.isfile(path):
        return None, None
    try:
        with open(path, "r", encoding="utf-8") as f:
            session = json.load(f)
    except (OSError, ValueError):
        return None, None
    return (session, session_dir) if isinstance(session, dict) else (None, None)


def send_message(port, message, timeout=TIMEOUT_S):
    try:
        connection = socket.create_connection(("127.0.0.1", int(port)), timeout=timeout)
    except socket.timeout as exc:
        # Même occupé, Painter accepte la connexion aussitôt : personne n'écoute sur ce port.
        raise ConnectionRefusedError(str(exc)) from exc
    with connection as sock:
        sock.sendall((json.dumps(message) + "\n").encode("utf-8"))
        data = b""
        while b"\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    if not data:
        raise BridgeError(tr("Painter did not answer."))
    reply = json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
    if not reply.get("ok"):
        raise BridgeError(reply.get("message", tr("Unknown error in Painter.")))
    return reply.get("message", "OK")


def _walk(nodes, parent_visible=True):
    """Parcourt toute la pile de calques : (calque, visible en tenant compte des groupes parents)."""
    for node in nodes:
        visible = parent_visible and node.visible()
        yield node, visible
        yield from _walk(node.childNodes(), visible)


def _is_reference(node, references):
    """Voir ``references.is_reference`` : un calque rangé dans PaintOver n'est jamais une référence."""
    parents = []
    parent = node.parentNode()
    while parent is not None:
        parents.append(parent.name())
        parent = parent.parentNode()
    return is_reference(node.name(), parents, references)


def _references(session):
    return tuple(session.get("reference_layers") or DEFAULT_REFERENCES.get(session.get("mode"), ()))


def _guide_layers(doc, session, index):
    """Calques affichés ou masqués par la case ``index`` de ``GUIDES``. Liste vide s'ils ont été supprimés."""
    references = _references(session)
    if doc is None or index >= min(len(references), len(GUIDES.get(session.get("mode"), ()))):
        return []
    return [n for n, _ in _walk(doc.topLevelNodes()) if _is_reference(n, references[index:index + 1])]


def _bgra_image(raw, width, height):
    """QImage indépendante à partir des pixels BGRA 8 bits de Krita (= QImage.Format_ARGB32)."""
    data = bytes(raw)
    if len(data) != width * height * 4:
        raise BridgeError(tr("Unexpected pixel data ({} bytes).").format(len(data)))
    return QImage(data, width, height, width * 4, QImage.Format_ARGB32).copy()


def _alpha_mask(image, threshold=None):
    """Alpha de l'image en niveaux de gris. Avec ``threshold`` : blanc à partir de cette valeur, noir en dessous."""
    alpha = image.convertToFormat(QImage.Format_Alpha8)
    ptr = alpha.constBits()
    ptr.setsize(alpha.byteCount())
    bits = bytes(ptr)
    size = alpha.width(), alpha.height(), alpha.bytesPerLine()
    if threshold is None:
        return QImage(bits, *size, QImage.Format_Grayscale8).copy()
    # Table de couleurs = seuillage fait en C++, rapide même en 8K.
    index = QImage(bits, *size, QImage.Format_Indexed8)
    index.setColorTable([0xFF000000] * threshold + [0xFFFFFFFF] * (256 - threshold))
    return index.convertToFormat(QImage.Format_Grayscale8)


def _coverage_mask(layers, x, y, width, height):
    """Masque (niveaux de gris) blanc là où au moins un des calques a un pixel, noir ailleurs.
    None si tous ces calques sont vides dans la zone.

    Se base sur les pixels propres de chaque calque : un calque en mode Color ou Multiply compte
    là où il est peint, même si son effet dépend de ce qu'il y a dessous."""
    acc = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    acc.fill(Qt.transparent)
    painter = QPainter(acc)
    for node in layers:
        raw = bytes(node.projectionPixelData(x, y, width, height))
        if len(raw) != width * height * 4:
            continue
        painter.drawImage(0, 0, QImage(raw, width, height, width * 4, QImage.Format_ARGB32))
        del raw
    painter.end()
    return None if _is_empty(acc) else _alpha_mask(acc, 1)


def _is_zero(image):
    """Vrai si tous les pixels d'une image à un octet par pixel valent 0."""
    ptr = image.constBits()
    ptr.setsize(image.byteCount())
    bits, width, line = bytes(ptr), image.width(), image.bytesPerLine()
    if line != width:  # Qt laisse des octets quelconques à la fin de chaque ligne
        bits = b"".join(bits[y * line:y * line + width] for y in range(image.height()))
    return not any(bits)


def _is_empty(image):
    return _is_zero(image.convertToFormat(QImage.Format_Alpha8))


def _units(nodes, is_reference, opacity=1.0):
    """Éléments à fusionner, de bas en haut : ``(calque, mode de fusion, opacité)``.

    Un groupe pass-through est traversé (ses calques agissent sur ce qui est dessous) ; un groupe
    isolé compte comme un seul calque, avec son propre mode."""
    for node in nodes:
        if not node.visible() or is_reference(node):
            continue
        own = opacity * node.opacity() / 255.0
        if node.type() == "grouplayer" and node.passThroughMode():
            yield from _units(node.childNodes(), is_reference, own)
        else:
            yield node, node.blendingMode(), own


def _identity(nodes):
    """Permet à Painter de reconnaître un calque d'un envoi à l'autre, même déplacé."""
    return {"ids": [n.uniqueId().toString() for n in nodes[:MAX_IDS]], "name": nodes[0].name()[:100] if nodes else ""}


def _separable_units(doc, references):
    """Calques à envoyer sans l'image de départ, ou None si Painter ne peut pas reproduire leur rendu : calque de
    filtre, alpha hérité, style de calque, ou calque sous l'image de départ."""
    def is_base(node):
        return _is_reference(node, references[1:2])

    painted = False
    for node, visible in _walk(doc.topLevelNodes()):
        if visible and is_base(node) and painted:
            return None
        painted = painted or (visible and node.type() != "grouplayer" and not _is_reference(node, references))
    units = list(_units(doc.topLevelNodes(), lambda n: _is_reference(n, references)))
    for node, _, _ in units:
        if node.type() == "filterlayer" or node.inheritAlpha() or node.layerStyleToAsl():
            return None
    return units


def _flat_paint(units, x, y, width, height):
    """Peinture seule, sur fond transparent. None si un calque n'est pas en RGBA 8 bits."""
    paint = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    paint.fill(Qt.transparent)
    painter = QPainter(paint)
    try:
        for node, _, opacity in units:
            raw = bytes(node.projectionPixelData(x, y, width, height))
            if len(raw) != width * height * 4:
                return None
            painter.setOpacity(opacity)
            painter.drawImage(0, 0, QImage(raw, width, height, width * 4, QImage.Format_ARGB32))
    finally:
        painter.end()
    return paint


def _mean_color(paint):
    """Couleur moyenne de la peinture (image prémultipliée non vide)."""
    small = paint.scaled(64, 64, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    ptr = small.constBits()
    ptr.setsize(small.byteCount())
    data = bytes(ptr)
    blue, green, red, alpha = (sum(data[i::4]) for i in range(4))
    if not alpha:
        return QColor(128, 128, 128)  # quelques pixels perdus dans un grand document
    return QColor(*(min(255, value * 255 // alpha) for value in (red, green, blue)))


def _spread_color(paint):
    """Couleur opaque de la peinture, prolongée de quelques pixels autour des traits, puis sa couleur moyenne.

    Painter lisse la couleur et le masque séparément : sans ce débord, le fond reviendrait en liseré."""
    straight = paint.convertToFormat(QImage.Format_ARGB32)
    opaque = straight.convertToFormat(QImage.Format_RGB32)
    # Presque transparent, un pixel n'a plus de couleur fiable : il prend celle de ses voisins s'il en a.
    solid = opaque.convertToFormat(QImage.Format_ARGB32)
    solid.setAlphaChannel(_alpha_mask(paint, SPREAD_MIN_ALPHA))
    result = solid.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    del solid
    for step in SPREAD_STEPS:
        for dx, dy in ((step, 0), (0, step)):
            source = result.copy()
            painter = QPainter(result)
            painter.setCompositionMode(QPainter.CompositionMode_DestinationOver)
            painter.drawImage(dx, dy, source)
            painter.drawImage(-dx, -dy, source)
            painter.end()
    opaque = opaque.convertToFormat(QImage.Format_ARGB32)
    opaque.setAlphaChannel(_alpha_mask(paint, 1))
    painter = QPainter(result)
    painter.setCompositionMode(QPainter.CompositionMode_DestinationOver)
    painter.drawImage(0, 0, opaque)
    painter.fillRect(result.rect(), _mean_color(paint))
    painter.end()
    return result.convertToFormat(QImage.Format_RGB32)


def _uv_images(*args):
    """Images UV d'un seul coup : voir ``_read_uv`` et ``_render_uv``."""
    read = _read_uv(*args[:-1])
    return None if read is None else _render_uv(read, args[-1])


def _read_uv(doc, view, user, references, area):
    """Lit dans Krita ce qu'il faut à ``_render_uv`` pour la zone ``area``. None si rien n'est peint.

    ``view`` None : vue 3D. Les calques seuls, sans repli sur l'image vue à l'écran, car elle contient l'éclairage de la
    capture ; les calques de filtre sont donc ignorés.

    Seule cette partie utilise l'API de Krita, donc le thread principal."""
    if view is None:
        units = [unit for unit in _units(doc.topLevelNodes(), lambda n: _is_reference(n, references))
                 if unit[0].type() != "filterlayer"]
    else:
        units = _separable_units(doc, references)
    parts = []
    # Les calques Normal qui se suivent sont réunis.
    for normal, group in itertools.groupby(units or (), lambda unit: unit[1] == "normal"):
        group = list(group)
        for part in ([group] if normal else [[unit] for unit in group]):
            paint = _flat_paint(part, *area)
            if paint is None and view is None:
                raise BridgeError(tr("The document must stay in 8-bit RGBA (currently: {} {}).").format(
                    part[0][0].colorModel(), part[0][0].colorDepth()))
            if paint is None:
                units = None  # calque illisible : envoyer ce qu'on voit
            elif not _is_empty(paint):
                parts.append((part[0][1], paint, _identity([unit[0] for unit in part])))
    if units is not None and not parts:
        return None
    if units is not None and len(parts) == 1 and parts[0][0] == "normal":
        return None, None, parts
    mask = _coverage_mask(user, *area)
    if view is None:  # Painter n'utilise que les calques
        view = QImage(area[2], area[3], QImage.Format_RGB32)
        view.fill(Qt.black)
    return None if mask is None else (view, mask, parts if units is not None else [])


def _render_uv(read, size):
    """(couleur opaque, masque, calques) à la taille ``size``, sans l'API de Krita : peut tourner dans un thread.
    ``read`` : résultat de ``_read_uv``, avec ``view`` : l'image vue dans Krita (image de départ comprise) dans cette zone.
    - Calques Normal : la peinture seule et son alpha. Painter fait le mélange, donc les bords adoucis suivent
      la texture si elle change ensuite.
    - Sinon : ``view``, avec un masque plein là où un calque est peint, pour garder l'effet vu dans Krita.
    ``calques`` : ``[(mode Krita, couleur, masque, identité)]`` de bas en haut s'il y a des modes de fusion, que
    Painter applique lui-même ; vide sinon. ``identité`` lui permet de reconnaître un calque déplacé."""
    def scaled(image):
        if (image.width(), image.height()) == tuple(size):
            return image
        return image.scaled(size[0], size[1], Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    view, mask, parts = read
    layers = []
    for blend, paint, identity in parts:
        paint = scaled(paint)
        layers.append((blend, _spread_color(paint), _alpha_mask(paint), identity))
    if view is None:
        return layers[0][1], layers[0][2], []
    return scaled(view), scaled(mask), layers


def _blend_passes(units, width, height):
    """Images ``[(mode Krita, QImage, calques réunis)]`` de bas en haut : une par calque ayant un mode de fusion,
    les calques Normal qui se suivent étant réunis. Les calques vides sont ignorés."""
    passes = []
    for node, mode, opacity in units:
        # projectionPixelData : masques et contenu du groupe compris, sans l'opacité du calque.
        image = _bgra_image(node.projectionPixelData(0, 0, width, height), width, height)
        if opacity <= 0 or _is_empty(image):
            continue
        merge, nodes = mode == "normal" and passes and passes[-1][0] == "normal", [node]
        if merge or opacity < 1.0:
            if merge:
                _, below, nodes = passes.pop()
                target = below.convertToFormat(QImage.Format_ARGB32_Premultiplied)
                nodes.append(node)
            else:
                target = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
                target.fill(Qt.transparent)
            painter = QPainter(target)
            painter.setOpacity(opacity)
            painter.drawImage(0, 0, image)
            painter.end()
            image = target.convertToFormat(QImage.Format_ARGB32)
        passes.append((mode, image, nodes))
    return passes


def _split_at_filters(units):
    """(début, reste, calques de filtre ignorés). ``début`` : jusqu'au dernier calque de filtre qui n'a que des calques
    Normal dessous ; Krita peut les composer sans la capture. Vide s'il n'y en a pas. Plus haut, un filtre agirait sur un
    mode de fusion, que Krita calcule avec la capture : il est ignoré."""
    start = 0
    for index, (node, mode, _) in enumerate(units):
        if mode != "normal":
            break
        if node.type() == "filterlayer":
            start = index + 1
    rest = [unit for unit in units[start:] if unit[0].type() != "filterlayer"]
    return units[:start], rest, len(units) - start - len(rest)


def _export_images(doc, session, width, height, allow_empty=False):
    """Lit le document. Renvoie (fonction, remarque) ; la fonction, à appeler dans un thread, termine les calculs et
    renvoie (images, masque, calques UV) à envoyer à Painter. ``images`` : ``[(mode de fusion, QImage, identité)]`` ;
    masque = None en vue 3D (l'alpha de chaque image sert de masque). Calques UV : voir ``_uv_images``.

    - Mode UV : tes calques seuls ; s'il y a des modes de fusion, un par un (Painter les applique) et, en
      secours, ce que tu vois dans Krita (image de départ comprise). Voir ``_uv_images``.
    - Mode vue 3D : tes calques seuls sur fond transparent (la capture contient l'éclairage du
      viewport, elle ne doit pas partir dans la texture). Les calques ayant un mode de fusion
      partent séparément : Painter l'applique lui-même sur sa Base Color.

    Les calques de référence sont masqués le temps de la lecture puis réaffichés, même dupliqués ou
    rangés dans un groupe autre que PaintOver (dont tout le contenu visible est envoyé).
    ``allow_empty`` : tout a été effacé, envoyer une image vide.
    """
    mode = session.get("mode")
    references = _references(session)
    # Mode UV : la seconde référence est l'image de départ (Base Color ou Roughness), gardée visible à l'envoi.
    keep = references[1:2] if mode == "uv" else ()
    nodes = list(_walk(doc.topLevelNodes()))
    refs = [n for n, _ in nodes if _is_reference(n, references)]
    ref_ids = {id(n) for n in refs}
    hidden = [n for n in refs if n.visible() and not _is_reference(n, keep)]
    user = [n for n, vis in nodes if vis and id(n) not in ref_ids and n.type() != "grouplayer"]
    if not user and not allow_empty:
        raise BridgeError(tr("No visible layer to send: paint on a layer other than the reference "
                             "layers ({}).").format(", ".join(references)))
    note = ""
    stack, units, composed = [], [], []
    if mode != "uv":
        stack = composed = list(_units(doc.topLevelNodes(), lambda n: _is_reference(n, references)))
        if any(blend != "normal" for _, blend, _ in composed):  # sinon, l'image composée par Krita suffit
            composed, units, skipped = _split_at_filters(composed)
            if skipped:
                note = tr(" Filter layers above a layer with a blending mode were skipped (not possible in the 3D view).")
    was_modified = doc.modified()
    for node in hidden:
        node.setVisible(False)
    try:
        doc.refreshProjection()
        doc.waitForDone()
        if units:
            passes = _blend_passes(units, width, height)
            if composed:
                # Filtres ignorés compris : visibles, ils agiraient sur le bas de la pile.
                above = [n for n, _, _ in stack[len(composed):] if n.visible()]
                hidden += above
                for node in above:
                    node.setVisible(False)
                doc.refreshProjection()
                doc.waitForDone()
                below = _bgra_image(doc.pixelData(0, 0, width, height), width, height)
                if not _is_empty(below):
                    passes.insert(0, ("normal", below, [n for n, _, _ in composed]))
            if passes:
                sent = [(blend, picture, _identity(nodes)) for blend, picture, nodes in passes]
                return lambda: (sent, None, []), note
        image = _bgra_image(doc.pixelData(0, 0, width, height), width, height)
    finally:
        for node in hidden:
            node.setVisible(True)
        doc.refreshProjection()
        # Masquer / réafficher ne doit pas marquer le document comme modifié (après un Ctrl+S).
        doc.setModified(was_modified)

    if mode == "uv":
        # Couleur pleine (pas de noir hors des traits, sinon il déborde quand Painter
        # redimensionne : liseré sombre) + masque séparé.
        image = image.convertToFormat(QImage.Format_RGB32)
        read = _read_uv(doc, image, user, references, (0, 0, width, height))
        if read is None:
            if not allow_empty:
                raise BridgeError(tr("Nothing to send: every layer except the reference layers is empty."))
            mask = QImage(width, height, QImage.Format_Grayscale8)
            mask.fill(0)
            return lambda: ([("normal", image, {})], mask, []), note

        def render():
            color, alpha, layers = _render_uv(read, (width, height))
            return [("normal", color, {})], alpha, layers
        return render, note
    if _is_empty(image) and not allow_empty:
        raise BridgeError(tr("Nothing to send: every layer except the reference layers is empty."))
    identity = _identity([n for n, _, _ in composed])
    return lambda: ([("normal", image, identity)], None, []), note


def _check_format(doc):
    if doc.colorModel() != "RGBA" or doc.colorDepth() != "U8":
        raise BridgeError(tr("The document must stay in 8-bit RGBA (currently: {} {}).").format(
            doc.colorModel(), doc.colorDepth()))


def prepare_send(doc, timeout=TIMEOUT_S):
    """Lit le paint over (voir ``_export_images``). Renvoie la fonction qui l'écrit et l'envoie à Painter, puis renvoie
    sa réponse : elle n'utilise pas l'API de Krita, pour tourner dans un thread."""
    session, session_dir = session_for(doc)
    if session is None:
        raise BridgeError(tr("This document was not opened from Substance Painter (session.json not found)."))

    _check_format(doc)
    render, note = _export_images(doc, session, doc.width(), doc.height(), allow_empty=_live().has_preview(session))
    return lambda: _write_and_send(session, session_dir, render, timeout) + note


def _write_and_send(session, session_dir, render, timeout):
    images, mask, uv_layers = render()
    stamp = int(time.time() * 1000)
    layers = []
    while images:  # chaque image est libérée dès qu'elle est écrite (256 Mo en 8K)
        blend, image, identity = images.pop(0)
        suffix = "_{}".format(len(layers)) if layers else ""
        out_path = os.path.join(session_dir, "krita_return_{}{}.png".format(stamp, suffix))
        _save_png(image, out_path)
        del image
        layers.append(dict(identity, image=out_path, blend=blend))
    message = {
        "action": "apply_uv_paintover" if session.get("mode") == "uv" else "apply_view_paintover",
        "session_id": session["session_id"],
        "token": session["token"],
        "image": layers[0]["image"],
    }
    if session.get("mode") != "uv":
        message["layers"] = layers
        _write_list(layers, os.path.join(session_dir, "krita_return_{}.json".format(stamp)))
    if mask is not None:
        message["mask"] = os.path.join(session_dir, "krita_return_{}_mask.png".format(stamp))
        _save_png(mask, message["mask"])
    if uv_layers:
        message["layers"] = _write_layers(uv_layers, os.path.join(session_dir, "krita_return_{}".format(stamp)),
                                          _save_png)

    try:
        return send_message(session["port"], message, timeout)
    except ConnectionRefusedError:
        raise BridgeError(tr("Could not reach Painter on port {}. Is Painter open with the plugin "
                             "enabled?").format(session["port"]))
    except OSError as exc:
        raise BridgeError(tr("Could not reach Painter on port {} ({}). Is Painter open with the plugin "
                             "enabled?").format(session["port"], exc))


def _save_png(image, path):
    if not image.save(path, "PNG", PNG_QUALITY):
        raise BridgeError(tr("Could not write {}").format(path))


def _write_layers(layers, prefix, save):
    """Écrit les calques UV ayant un mode de fusion. Renvoie la liste ``layers`` du message.

    Noms choisis pour que Painter ne les confonde pas avec l'image complète (``storage.last_sent``)."""
    entries = []
    for index, (blend, color, mask, identity) in enumerate(layers, 1):
        paths = "{}_{}.png".format(prefix, index), "{}_mask_{}.png".format(prefix, index)
        save(color, paths[0])
        save(mask, paths[1])
        entries.append(dict(identity, image=paths[0], mask=paths[1], blend=blend))
    return entries


def _write_list(layers, path):
    """Liste des images d'un envoi vue 3D, pour que Painter puisse reconstruire un document perdu."""
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump([dict(layer, image=os.path.basename(layer["image"]), mask=os.path.basename(layer.get("mask") or ""))
                       for layer in layers], f)
    except OSError as exc:
        raise BridgeError(tr("Could not write {}").format(path)) from exc


def _painted_tiles(node, width, height):
    """Rectangles non vides du calque. ``bounds()`` donne mieux, mais Krita le recalcule après chaque trait :
    jusqu'à 180 ms en 4K, contre 25 ms ici."""
    found, empty = [], {}
    for tile in live_area.tiles(width, height, LIVE_TILE):
        size = tile[2] * tile[3] * 4
        if node.projectionPixelData(*tile) != empty.setdefault(size, bytes(size)):
            found.append(tile)
    return found


def _live_images(doc, session, limit):
    """(couleur, masque, calques) réduits à ``limit`` pixels, sans lire les parties du document jamais peintes.

    Même contenu que l'envoi normal, sauf les calques de filtre en vue 3D (voir ``_read_uv``). Le document doit être
    verrouillé et, en UV, ses guides masqués."""
    width, height = doc.width(), doc.height()
    factor = live_area.reduction(width, height, limit)
    size = live_area.reduced_size(width, height, factor)
    color = QImage(size[0], size[1], QImage.Format_RGB32)
    color.fill(Qt.black)
    mask = QImage(color)
    layers = []

    references = _references(session)
    user = [n for n, visible in _walk(doc.topLevelNodes())
            if visible and n.type() != "grouplayer" and not _is_reference(n, references)]
    # Un masque enfant (transformation, filtre...) peut déborder du calque : tout lire dans ce cas.
    active = doc.activeNode()
    active_id = active.uniqueId() if active is not None else None
    bounds = []
    for node in user:
        if node.type() != "paintlayer" or node.childNodes():
            bounds.append((0, 0, width, height))
        elif node.uniqueId() == active_id:
            bounds += _painted_tiles(node, width, height)
        else:
            bounds.append(node.bounds().getRect())  # immédiat tant que le calque ne change pas
    area = live_area.painted_area(bounds, width, height, factor)
    if area is not None:
        view = None
        if session.get("mode") == "uv":
            view = _bgra_image(doc.pixelData(*area), area[2], area[3]).convertToFormat(QImage.Format_RGB32)
        sent = _uv_images(doc, view, user, references, area, live_area.reduced_size(area[2], area[3], factor))
        if sent is not None:
            def placed(source):
                target = QImage(size[0], size[1], QImage.Format_RGB32)
                target.fill(Qt.black)
                painter = QPainter(target)
                painter.drawImage(area[0] // factor, area[1] // factor, source)
                painter.end()
                return target

            color, mask = placed(sent[0]), placed(sent[1])
            layers = [(blend, placed(part), placed(alpha), identity) for blend, part, alpha, identity in sent[2]]
    gray = QImage.Format_Grayscale8  # canal de données : gris, comme l'envoi normal
    kind = gray if session.get("channel") == "Roughness" else QImage.Format_RGB32
    return (color.convertToFormat(kind), mask.convertToFormat(gray),
            [(blend, part.convertToFormat(kind), alpha.convertToFormat(gray), identity)
             for blend, part, alpha, identity in layers])


def _save_preview(image, path):
    """PNG d'un aperçu, 5 à 10 fois plus vite que ``QImage.save``."""
    gray = image.format() == QImage.Format_Grayscale8
    if not gray:
        image = image.convertToFormat(QImage.Format_RGB888)
    pointer = image.constBits()
    pointer.setsize(image.byteCount())
    data = fast_png.encode(bytes(pointer), image.width(), image.height(), image.bytesPerLine(), 1 if gray else 3)
    try:
        with open(path, "wb") as f:
            f.write(data)
    except OSError as exc:
        raise BridgeError(tr("Could not write {}").format(path)) from exc


def _remove_old_previews(session_dir):
    names = [n for n in os.listdir(session_dir) if n.startswith("krita_live_") and n.endswith((".png", ".json"))]
    stamps = {n: os.path.splitext(n)[0].split("_")[2] for n in names}  # plusieurs fichiers par aperçu
    kept = sorted(set(stamps.values()))[-LIVE_KEPT_PREVIEWS:]
    for name in (n for n in names if stamps[n] not in kept):
        try:
            os.remove(os.path.join(session_dir, name))
        except OSError:
            pass  # encore ouvert : il partira au prochain envoi


def _post_live(session, session_dir, images, capture_ms):
    """Écrit les images et les envoie à Painter. Appelé dans un thread : ne touche pas à l'API Krita."""
    start = time.perf_counter()
    color, mask, layers = images
    stamp = int(time.time() * 1000)
    paths = [os.path.join(session_dir, "krita_live_{}{}.png".format(stamp, suffix)) for suffix in ("", "_mask")]
    for image, path in zip((color, mask), paths):
        _save_preview(image, path)
    view = session.get("mode") != "uv"
    message = {"action": "live_view_paintover" if view else "live_uv_paintover", "session_id": session["session_id"], "token": session["token"],
               "image": paths[0], "mask": paths[1]}
    if layers:
        message["layers"] = _write_layers(layers, os.path.join(session_dir, "krita_live_{}".format(stamp)),
                                          _save_preview)
    if view:
        _write_list(message.get("layers") or [{"image": paths[0], "mask": paths[1], "blend": "normal"}],
                    os.path.join(session_dir, "krita_live_{}.json".format(stamp)))
    written = time.perf_counter()
    try:
        send_message(session["port"], message, LIVE_VIEW_TIMEOUT_S if view else LIVE_TIMEOUT_S)
    except OSError as exc:
        raise BridgeError(tr("Could not reach Painter on port {} ({}). Is Painter open with the plugin "
                             "enabled?").format(session["port"], exc))
    done = time.perf_counter()
    _remove_old_previews(session_dir)
    times = (capture_ms, (written - start) * 1000, (done - written) * 1000)
    with open(os.path.join(session_dir, "live_timings.csv"), "a", encoding="utf-8") as f:
        f.write("{},{},{:.0f},{:.0f},{:.0f}\n".format(stamp, color.width(), *times))
    return sum(times)


class LiveSender(QObject):
    """Envoie un aperçu à Painter après chaque trait.

    Le moindre relâchement de stylet, de souris ou de touche déclenche une vérification, et l'image
    n'est envoyée que si elle a changé : annuler, masquer un calque ou l'effacer compte donc aussi."""

    _finished = pyqtSignal(int, str, float, str)  # numéro d'envoi, session, durée en ms, erreur

    _PRESS = (QEvent.TabletPress, QEvent.MouseButtonPress)
    # Drop : un glisser-déposer (calque déplacé) peut se terminer sans relâchement.
    _RELEASE = (QEvent.TabletRelease, QEvent.MouseButtonRelease, QEvent.Drop)

    def __init__(self):
        super().__init__()
        self.enabled = False
        self._pen_down = False
        self._thread = None
        self._thread_session = None  # session de l'aperçu en cours d'envoi
        self._job = 0  # numéro du dernier envoi : le résultat d'un envoi remplacé est ignoré
        self._again = False  # vérification demandée pendant un envoi
        self._waiting_since = None  # premier changement possible pas encore vérifié
        self._capture_ms = 0  # durée de la dernière lecture de l'image
        self._last = {}  # session_id -> dernières images envoyées
        self._previews = set()  # sessions dont Painter affiche un aperçu, pas la pleine résolution
        self._guides = set()  # sessions dont le Live a masqué le guide UV
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)
        self._finished.connect(self._on_finished, Qt.QueuedConnection)

    def start(self):
        if self.enabled:
            return
        self.enabled = True
        self._pen_down = False
        self._last.clear()
        self._waiting_since = None
        QApplication.instance().installEventFilter(self)
        self._schedule()
        refresh_dockers()

    def _schedule(self):
        now = time.perf_counter()
        if self._waiting_since is None:
            self._waiting_since = now
        hurry = now - self._waiting_since >= LIVE_MAX_WAIT_S and self._capture_ms <= LIVE_QUICK_CAPTURE_MS
        if hurry:
            delay = LIVE_QUICK_DELAY_MS
        else:
            delay = LIVE_SHORT_DELAY_MS if 0 < self._capture_ms <= LIVE_QUICK_CAPTURE_MS else LIVE_DELAY_MS
        self._timer.start(delay)

    def stop(self, send_final=True):
        """Arrête le Live. ``send_final`` : remplace les aperçus par un envoi en pleine résolution."""
        if not self.enabled:
            return
        self._timer.stop()
        finals = set()
        if send_final:
            for doc in Krita.instance().documents():
                session, _ = session_for(doc)
                # Un trait posé pendant un envoi normal n'a pas encore d'aperçu : needs_final le retrouve.
                if session is not None and (self.has_preview(session) or (
                        session["session_id"] in self._last and self.needs_final(doc, session))):
                    finals.add(session["session_id"])
        self.enabled = False
        QApplication.instance().removeEventFilter(self)
        if self._thread_session not in finals:  # sinon, l'envoi final attendra l'aperçu sans bloquer Krita
            self.wait()
        for doc in Krita.instance().documents():
            session, _ = session_for(doc)
            if session is None:
                continue
            if session["session_id"] in self._guides:
                self._show_guides(doc, session, True)
            if session["session_id"] in finals:
                _send(doc)
        self._guides.clear()
        refresh_dockers()

    def wait(self):
        """Attend l'aperçu en cours d'envoi, pour qu'il n'arrive pas après un envoi normal."""
        if self._thread is not None:
            self._thread.join()
            self._thread = None
            self._job += 1

    def detach(self, session_id):
        """Thread de l'aperçu en cours pour cette session, ou None. L'envoi normal qui suit l'attend lui-même, sans bloquer Krita."""
        if self._thread is None or self._thread_session != session_id:
            return None
        thread, self._thread = self._thread, None
        self._job += 1
        return thread

    def resume(self):
        """Un envoi normal est terminé : reprendre les vérifications demandées pendant ce temps."""
        if self.enabled and self._again and self._thread is None:
            self._again = False
            self._schedule()

    def has_preview(self, session):
        return session["session_id"] in self._previews

    def needs_final(self, doc, session):
        """Vrai si Painter n'a qu'un aperçu, ou si un trait n'est pas encore parti."""
        session_id = session["session_id"]
        if self.has_preview(session) or not self.enabled or not doc.modified():
            return self.has_preview(session)
        self.wait()
        if session.get("mode") != "uv" and any(visible and node.type() == "filterlayer"
                                               for node, visible in _walk(doc.topLevelNodes())):
            self._previews.add(session_id)  # les aperçus ignorent ces calques : impossible de savoir s'ils ont changé
            return True
        if not doc.tryBarrierLock():
            return False
        try:
            images = _live_images(doc, session, _live_size())
        finally:
            doc.unlock()
        previous = self._last.get(session_id)
        if images == previous or (previous is None and _is_zero(images[1])):
            return False
        self._last[session_id] = images
        self._previews.add(session_id)
        return True

    def forget_preview(self, session_id):
        self._previews.discard(session_id)

    def forget_reference(self, session_id):
        """L'envoi normal a échoué : le prochain aperçu doit partir, même identique."""
        self._last.pop(session_id, None)

    def on_full_capture(self, doc, session):
        """Le document vient d'être lu en pleine résolution : ne pas la remplacer ensuite par un aperçu identique.

        À faire dès la lecture : un trait posé pendant l'envoi doit, lui, déclencher un aperçu."""
        if not self.enabled:
            return
        if self._show_guides(doc, session, False):
            self._guides.add(session["session_id"])
        doc.waitForDone()  # l'export vient de relancer le calcul de l'image
        if doc.tryBarrierLock():
            try:
                self._last[session["session_id"]] = _live_images(doc, session, _live_size())
            finally:
                doc.unlock()

    def eventFilter(self, _obj, event):  # pylint: disable=invalid-name
        kind = event.type()
        if kind in self._PRESS:
            self._pen_down = True
            self._timer.stop()
        elif kind in self._RELEASE:
            self._pen_down = False
            self._schedule()
        elif kind == QEvent.KeyRelease and not self._pen_down:
            self._schedule()
        return False

    @staticmethod
    def _show_guides(doc, session, visible):
        """Affiche ou masque le guide UV : il est au-dessus de la peinture et partirait dans la texture. En vue 3D, les
        calques sont lus un par un, donc rien à masquer. Renvoie True si quelque chose a changé."""
        if session.get("mode") != "uv":
            return False
        layers = [n for n in _guide_layers(doc, session, 0) if n.visible() != visible]
        if layers:
            was_modified = doc.modified()
            for node in layers:
                node.setVisible(visible)
            doc.refreshProjection()
            doc.setModified(was_modified)
        return bool(layers)

    def _tick(self):
        if not self.enabled or self._pen_down:
            return
        if self._thread is not None:
            self._again = True
            return
        session = None
        try:
            doc = Krita.instance().activeDocument()
            session, session_dir = session_for(doc)
            if session is not None and _sender().busy(session["session_id"]):
                self._again = True  # l'aperçu, plus récent, arriverait avant l'envoi normal
            elif session is not None:
                self._send_if_changed(doc, session, session_dir)
        except Exception as exc:  # pylint: disable=broad-except
            self._fail(session["session_id"] if session else None, str(exc))

    def _send_if_changed(self, doc, session, session_dir):
        _check_format(doc)
        session_id = session["session_id"]
        if self._show_guides(doc, session, False):
            self._guides.add(session_id)
            refresh_dockers()
        # Pas waitForDone() : il validerait une transformation en cours. Ici on réessaie plus tard.
        if not doc.tryBarrierLock():
            self._waiting_since = None  # sans se presser : une transformation peut rester ouverte longtemps
            self._schedule()
            return
        start = time.perf_counter()
        try:
            images = _live_images(doc, session, _live_size())
        finally:
            doc.unlock()
        self._waiting_since = None
        capture_ms = self._capture_ms = (time.perf_counter() - start) * 1000
        previous = self._last.get(session_id)
        if images == previous or (previous is None and _is_zero(images[1])):
            return
        self._last[session_id] = images
        self._previews.add(session_id)
        self._job += 1
        job = self._job

        def work():
            elapsed, error = 0.0, ""
            try:
                elapsed = _post_live(session, session_dir, images, capture_ms)
            except Exception as exc:  # pylint: disable=broad-except
                error = str(exc) or type(exc).__name__
            self._finished.emit(job, session_id, elapsed, error)

        self._thread_session = session_id
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def _on_finished(self, job, session_id, elapsed, error):
        if job != self._job:
            return
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        if not self.enabled:
            return
        if error:
            self._fail(session_id, error)
            return
        _set_status(session_id, tr("Live: sent in {} ms").format(int(round(elapsed))))
        if self._again:
            self._again = False
            self._schedule()

    def _fail(self, session_id, error):
        self.stop(send_final=False)
        _set_status(session_id, tr("Live stopped"), COLOR_WARNING, error, error=True)


class _Job:
    def __init__(self, session_id, work):
        self.session_id, self.work = session_id, work
        self.reply, self.error = "", ""
        self.done = threading.Event()
        self.given_up = False  # Krita se fermait et a cessé de l'attendre
        self.outdated = False  # un envoi plus récent a échoué dès la lecture : garder son message

    def run(self):
        try:
            self.reply = self.work()
        except Exception as exc:  # pylint: disable=broad-except
            self.error = str(exc) or type(exc).__name__
        self.work = None  # libère les images
        self.done.set()


class FullSender(QObject):
    """Envois normaux, un par un, dans un thread : Krita n'est bloqué que pendant la lecture du document.

    Chaque envoi contient tout le paint over : un nouvel envoi remplace celui de la même session encore en attente."""

    _finished = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self._current = None
        self._queue = []
        self._finished.connect(self._on_finished, Qt.QueuedConnection)

    def busy(self, session_id):
        return any(job.session_id == session_id for job in [self._current] + self._queue if job is not None)

    def stuck(self):
        """Vrai si l'envoi en cours a déjà fait attendre Krita trop longtemps."""
        return self._current is not None and self._current.given_up and not self._current.done.is_set()

    def keep_error(self, session_id):
        """La lecture d'un nouvel envoi a échoué : le succès de l'envoi en cours ne doit pas cacher cette erreur."""
        for job in [self._current] + self._queue:
            if job is not None and job.session_id == session_id:
                job.outdated = True

    def submit(self, session_id, work):
        self._queue = [job for job in self._queue if job.session_id != session_id] + [_Job(session_id, work)]
        self._next()

    def _next(self):
        if self._current is not None or not self._queue:
            return
        job = self._current = self._queue.pop(0)

        def run():
            job.run()
            try:
                self._finished.emit(job)
            except RuntimeError:
                pass  # Krita se ferme

        threading.Thread(target=run, daemon=True).start()

    def _on_finished(self, job):
        if job is not self._current:
            return  # déjà traité par ``wait``
        self._current = None
        if not self.busy(job.session_id):  # sinon, l'envoi suivant donnera l'état
            _full_send_done(job)
        self._next()

    def wait(self, session_id, timeout=CLOSING_WAIT_S):
        """Bloque Krita jusqu'à la fin des envois de cette session. Faux si ``timeout`` (secondes) est dépassé."""
        end = time.monotonic() + timeout
        while self.busy(session_id):
            job = self._current
            if self.stuck() or not job.done.wait(max(0, end - time.monotonic())):
                job.given_up = True  # ne pas attendre de nouveau pour chaque fenêtre qui se ferme
                return False
            self._on_finished(job)
        return True


_senders = []
_live_senders = []
_finishing = []  # non vide pendant l'enregistrement et l'envoi final faits à la fermeture
_ora_accepted = set()  # identifiants des calques que l'utilisateur accepte de perdre en .ora
_save_failed = set()  # sessions dont l'enregistrement à la fermeture a échoué
_open_markers = {}  # dossier de session -> fichier gardé ouvert


def _live():
    """L'unique LiveSender, créé à la première utilisation."""
    if not _live_senders:
        _live_senders.append(LiveSender())
    return _live_senders[0]


def _sender():
    """L'unique FullSender, créé à la première utilisation."""
    if not _senders:
        _senders.append(FullSender())
    return _senders[0]


def _set_status(session_id, text, color=COLOR_OK, message="", error=False):
    """``text`` : état court en bas du panneau. ``message`` : texte complet sous le bouton."""
    if session_id is not None:
        _last_status[session_id] = (text, color, message, error)
    refresh_dockers()


def refresh_dockers():
    for docker in list(_dockers):
        try:
            docker.refresh()
        except RuntimeError:
            _dockers.remove(docker)


def _send_failed(session_id, message):
    _set_status(session_id, tr("Failed at {}").format(time.strftime("%H:%M")), COLOR_WARNING, message, error=True)
    if session_id is None or not _dockers:
        QMessageBox.warning(None, "Krita Bridge", message)


def _full_send_done(job):
    if job.error:
        _live().forget_reference(job.session_id)
        if not job.outdated:
            _send_failed(job.session_id, job.error)
    else:
        _live().forget_preview(job.session_id)
        if not job.outdated:
            _set_status(job.session_id, tr("Sent at {}").format(time.strftime("%H:%M")), message=job.reply)
    _live().resume()


def _send(doc, saved=False, closing=False):
    """Lit ``doc``, puis l'envoie en arrière-plan ; le résultat s'affiche dans le panneau.
    ``saved`` : le document vient d'être enregistré. ``closing`` : attendre la fin de l'envoi, car Krita se ferme."""
    session, session_dir = session_for(doc)
    session_id = session["session_id"] if session is not None else None
    if session is not None:
        _set_status(session_id, tr("Sending to Painter..."), COLOR_WARNING)
    try:
        if session is not None and not saved and doc.modified():
            with open(os.path.join(session_dir, UNSAVED_MARKER), "w", encoding="ascii"):
                pass  # Painter saura que le document est en retard sur son calque
        # Projeter une vue 3D prend plus de temps que d'importer une texture.
        closing_timeout = CLOSING_WAIT_S if session is not None and session.get("mode") != "uv" else CLOSING_TIMEOUT_S
        send = prepare_send(doc, closing_timeout if closing else TIMEOUT_S)
    except Exception as exc:  # pylint: disable=broad-except
        _sender().keep_error(session_id)
        _send_failed(session_id, str(exc))
        return
    try:
        _live().on_full_capture(doc, session)
    except Exception as exc:  # pylint: disable=broad-except
        print("[Krita Bridge] Live reference not updated: {}".format(exc))
    preview = _live().detach(session_id)

    def work():
        if preview is not None:
            preview.join()  # sinon, cet aperçu plus ancien pourrait arriver après
        return send()

    _sender().submit(session_id, work)
    if closing and not _sender().wait(session_id):
        _send_failed(session_id, tr("Painter did not answer."))


def _lost_in_ora(doc):
    """Calques et masques que l'enregistrement en .ora ne garderait pas, sauf ceux que l'utilisateur accepte de
    perdre. Vide pour un .kra."""
    if not doc.fileName().lower().endswith(".ora"):
        return []
    return [node for node, _ in _walk(doc.topLevelNodes())
            if node.type() in NOT_KEPT_IN_ORA and node.uniqueId().toString() not in _ora_accepted]


def _save_as_kra(doc):
    """Enregistre en .kra à côté du .ora, qui reste intact ; Krita continue ensuite avec le .kra."""
    ora_path = doc.fileName()
    base, number = os.path.splitext(ora_path)[0], 1
    path = base + ".kra"
    while os.path.exists(path):  # une version plus ancienne, peut-être avec d'autres calques
        number += 1
        path = "{}_{}.kra".format(base, number)
    batchmode = doc.batchmode()
    doc.setBatchmode(True)
    _finishing.append(True)  # pas d'envoi automatique : l'appelant s'en charge si besoin
    saved = False
    try:
        for _ in range(2):  # le premier essai peut échouer si un calque vient d'être recalculé
            doc.waitForDone()
            saved = doc.saveAs(path) and zipfile.is_zipfile(path)  # disque plein : fichier incomplet
            if saved:
                break
    finally:
        _finishing.pop()
        doc.setBatchmode(batchmode)
        if not saved:
            try:
                os.remove(path)  # sinon latest_document() rouvrirait ce fichier incomplet
            except OSError:
                pass
            doc.setFileName(ora_path)
    return saved


def _offer_kra(doc):
    """Propose le .kra si le .ora perdrait des calques. Vrai si le document est maintenant enregistré en .kra.

    Après un refus, ne redemande que pour de nouveaux calques."""
    lost = _lost_in_ora(doc) if session_for(doc)[0] is not None else []
    if not lost:
        return False
    names = ", ".join(node.name() for node in lost[:5]) + ("..." if len(lost) > 5 else "")
    answer = QMessageBox.question(None, "Krita Bridge", tr(
        "The .ora format cannot keep these layers or masks: {}. They would be missing or merged when you reopen "
        "the document.\n\nSave it as .kra to keep everything? Ctrl+S will still send your paint to Painter.").format(
            names), QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
    if answer != QMessageBox.Yes:
        _ora_accepted.update(node.uniqueId().toString() for node in lost)
        return False
    if _save_as_kra(doc):
        return True
    QMessageBox.warning(None, "Krita Bridge", tr(
        "Krita could not save the document. Save it under another name to keep your layers."))
    return False


def _offer_kra_for(target):
    """Comme ``_offer_kra``, pour le document enregistré sous ``target`` s'il est encore ouvert."""
    for doc in Krita.instance().documents():
        if doc.fileName() and os.path.normcase(os.path.abspath(doc.fileName())) == target:
            _offer_kra(doc)
            return


def _save_on_close(doc, session_id):
    """Enregistre ``doc`` sans question ni nouvel envoi. Faux en cas d'échec : Krita posera alors sa question."""
    if session_id in _save_failed:
        return False  # ne pas réessayer pour chaque fenêtre qui se ferme
    batchmode = doc.batchmode()
    doc.setBatchmode(True)
    try:
        if _lost_in_ora(doc):
            saved = _save_as_kra(doc) and not doc.modified()
        else:
            saved = doc.save() and not doc.modified()
    finally:
        doc.setBatchmode(batchmode)
    if not saved:
        _save_failed.add(session_id)
        QMessageBox.warning(None, "Krita Bridge", tr(
            "Krita could not save the document. Save it under another name to keep your layers."))
    return saved


def _send_closing(doc, session):
    """Envoi automatique d'un document que le plugin vient d'enregistrer à la fermeture, comme après un Ctrl+S."""
    if not _auto_send_enabled():
        return
    _send(doc, saved=True, closing=True)
    message, error = _last_status[session["session_id"]][2:]
    if error:
        QMessageBox.warning(None, "Krita Bridge", message)


def _finish_sending(session):
    """Attend l'envoi en cours de ce document : fermer Krita l'interromprait."""
    session_id = session["session_id"]
    if not _sender().busy(session_id) or _sender().stuck():
        return
    message = tr("Painter did not answer.")
    if _sender().wait(session_id):
        message, error = _last_status[session_id][2:]
        if not error or _live().has_preview(session):  # l'aperçu sera remplacé par un nouvel envoi
            return
    QMessageBox.warning(None, "Krita Bridge", message)


def _finish_previews(documents):
    """Ces documents se ferment. Avec Live, les enregistre si l'option est cochée. Si Painter n'en a qu'un aperçu,
    envoie la pleine résolution."""
    live = _live()
    for doc in documents:
        session, _ = session_for(doc)
        if session is None:
            continue
        _finish_sending(session)
        session_id = session["session_id"]
        needs_final = live.needs_final(doc, session)  # avant d'enregistrer : dépend de doc.modified()
        saved = not doc.modified()
        if live.enabled and _save_on_close_enabled() and not saved:
            saved = _save_on_close(doc, session_id)
        elif not saved:
            saved = _offer_kra(doc)  # sinon Krita enregistrerait en .ora
            if saved and not needs_final:
                _send_closing(doc, session)
        if not needs_final:
            continue
        _send(doc, saved=saved, closing=True)
        live.forget_preview(session_id)  # en cas d'échec, ne pas recommencer pour chaque fenêtre qui se ferme
        message, error = _last_status[session_id][2:]
        if error:
            QMessageBox.warning(None, "Krita Bridge", message + "\n\n" + (
                tr("Painter only has a preview of your painting, but the Krita document is saved. To send it later, "
                   "click the same Paint Over button in Painter, reopen the document and press Ctrl+S.") if saved else
                tr("Painter only has a preview of your painting. Save the document when Krita asks: you can send it "
                   "later by clicking the same Paint Over button in Painter and reopening it.")))


class _CloseWatcher(QObject):
    """Prévenu avant que Krita ferme une fenêtre ou l'onglet d'un document."""

    def eventFilter(self, closed, event):  # pylint: disable=invalid-name
        if event.type() == QEvent.Close and not _finishing:
            _finishing.append(True)
            try:
                app = Krita.instance()
                if isinstance(closed, QMdiSubWindow):
                    # L'API ne relie pas un onglet à son document : on le met devant pour le connaître.
                    if closed.mdiArea() is not None:
                        closed.mdiArea().setActiveSubWindow(closed)
                    active = app.activeDocument()
                    _finish_previews([active] if active is not None else [])
                else:
                    _finish_previews(app.documents())
            except Exception as exc:  # pylint: disable=broad-except
                print("[Krita Bridge] Final send failed: {}".format(exc))
            finally:
                _finishing.pop()
        return False


_close_watcher = _CloseWatcher()


def _track_documents():
    """Surveille la fermeture des fenêtres, et signale à Painter les documents ouverts.

    Le fichier ``OPEN_MARKER`` reste ouvert tant que le document l'est : Windows refuse alors de le supprimer, et
    le libère tout seul si Krita plante. Il contient l'identifiant de la fenêtre de Krita."""
    app = Krita.instance()
    for window in app.windows():
        main = window.qwindow()
        if main is None:
            continue
        for widget in [main] + main.findChildren(QMdiSubWindow):
            widget.installEventFilter(_close_watcher)  # sans effet s'il est déjà installé
    folders = {folder for session, folder in map(session_for, app.documents()) if session is not None}
    for folder in set(_open_markers) - folders:
        _open_markers.pop(folder).close()
        try:
            os.remove(os.path.join(folder, OPEN_MARKER))
        except OSError:
            pass
    for folder in folders - set(_open_markers):
        window = app.activeWindow()
        main = window.qwindow() if window is not None else None
        try:
            marker = open(os.path.join(folder, OPEN_MARKER), "w", encoding="ascii")  # pylint: disable=consider-using-with
            marker.write(str(int(main.winId())) if main is not None else "0")
            marker.flush()
        except OSError:
            continue
        _open_markers[folder] = marker


def _send_active_document():
    _send(Krita.instance().activeDocument())


class KritaBridgeExtension(Extension):
    def setup(self):
        notifier = Krita.instance().notifier()
        notifier.setActive(True)
        notifier.imageSaved.connect(self._on_image_saved)
        # Le document est encore dans la liste au moment du signal.
        notifier.imageClosed.connect(lambda _name: QTimer.singleShot(500, _track_documents))

    def createActions(self, window):
        action = window.createAction("krita_bridge_send", tr("Send to Substance Painter"), "tools/scripts")
        action.triggered.connect(_send_active_document)

    def _on_image_saved(self, filename):
        target = os.path.normcase(os.path.abspath(filename))
        for doc in Krita.instance().documents():
            if doc.fileName() and os.path.normcase(os.path.abspath(doc.fileName())) == target:
                session, _ = session_for(doc)
                if session is not None:
                    _save_failed.discard(session["session_id"])  # l'enregistrement à la fermeture peut être réessayé
                    if _finishing:
                        return
                    if _auto_send_enabled():
                        _send(doc, saved=True)
                    QTimer.singleShot(0, lambda: _offer_kra_for(target))  # une fois l'enregistrement terminé
                return


class KritaBridgeDocker(DockWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Krita Bridge")
        widget = QWidget(self)

        # Document lié à Painter (« UV · Corps »), ou explication s'il n'y en a pas.
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        self.title.setWordWrap(True)

        self.normal_picker = NormalPicker()
        self.send_button = QPushButton(tr("Send to Painter"))
        self.send_button.setToolTip(tr("Paint on any layer: everything is sent except the reference layers."))
        self.send_button.clicked.connect(_send_active_document)
        self.message = QLabel()
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)

        self.auto_check = QCheckBox(tr("Send automatically with Ctrl+S"))
        self.auto_check.setChecked(_auto_send_enabled())
        self.auto_check.toggled.connect(_set_auto_send)
        self.live_check = QCheckBox(tr("Live"))
        self.live_check.setToolTip(tr("Updates Painter after each stroke, at a reduced size.\n"
                                      "In UV, the guide is hidden meanwhile. Untick to send at full resolution."))
        self.live_check.clicked.connect(lambda checked: _live().start() if checked else _live().stop())
        self.save_check = QCheckBox(tr("Save automatically when closing"))
        self.save_check.setToolTip(tr("With Live, closing Krita or the document saves it without asking.\n"
                                      "Unticked, Krita asks. Painter receives the full resolution either way."))
        self.save_check.setChecked(_save_on_close_enabled())
        self.save_check.toggled.connect(_set_save_on_close)
        self.live_size = QComboBox()
        self.live_size.setToolTip(tr("Size of the live preview: smaller is faster."))
        for text, value in LIVE_SIZES:
            self.live_size.addItem(text, value)
        self.live_size.setCurrentIndex(self.live_size.findData(_live_size()))
        self.live_size.currentIndexChanged.connect(lambda _: Krita.instance().writeSetting(
            SETTINGS_GROUP, "live_size", str(self.live_size.currentData())))
        live_row = QHBoxLayout()
        live_row.addWidget(self.live_check, 1)
        live_row.addWidget(self.live_size)
        self.view_button = QPushButton()
        self.view_button.setToolTip(tr("Opens a panel with Painter's 3D view, updated live.\n"
                                       "Painter can stay hidden behind Krita, but not minimized.\n"
                                       "Hide it to free up the computer: nothing is captured anymore."))
        self.view_button.clicked.connect(self._toggle_view)
        self.guide_checks = [QCheckBox() for _ in range(max(map(len, GUIDES.values())))]
        for index, check in enumerate(self.guide_checks):
            check.clicked.connect(lambda visible, i=index: self._show_guide(i, visible))

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background-color: rgba(128, 128, 128, 90);")
        self.status = QLabel()
        self.status.setWordWrap(True)

        layout = QVBoxLayout(widget)
        for item in (self.title, self.normal_picker, self.send_button, self.message, self.auto_check):
            layout.addWidget(item)
        layout.addLayout(live_row)
        layout.addWidget(self.save_check)
        for check in self.guide_checks:
            layout.addWidget(check)
        layout.addWidget(self.view_button)
        layout.addStretch(1)
        layout.addWidget(line)
        layout.addWidget(self.status)
        self.setWidget(widget)
        _dockers.append(self)
        self.refresh()

    def refresh(self):
        """Met le panneau à jour d'après le document actif et son dernier envoi."""
        doc = Krita.instance().activeDocument()
        session, _ = session_for(doc)
        linked = session is not None
        self.send_button.setVisible(linked)
        self.normal_picker.setVisible(linked and session.get("channel") == "Normal")
        self.auto_check.setVisible(linked)
        # Aussi sur un document ordinaire si le panneau est ouvert, pour pouvoir le fermer.
        shown = self._view_shown()
        self.view_button.setVisible(linked or shown)
        self.view_button.setText(tr("Hide the Painter view") if shown else tr("Show the Painter view"))
        self.live_check.setVisible(linked)
        self.live_check.setChecked(_live().enabled)
        self.save_check.setVisible(linked)
        self.save_check.setEnabled(_live().enabled)
        self.live_size.setVisible(linked)
        if linked:
            uv = session.get("mode") != "view"
            title = "UV \u00b7 {}".format(session.get("texture_set", "?")) if uv else tr("3D view")
            if session.get("channel", "BaseColor") != "BaseColor":
                title += " \u00b7 {}".format(session["channel"])
            self.title.setText(title)
            text, color, message, error = _last_status.get(
                session.get("session_id"), (tr("Ready"), COLOR_OK, "", False))
        else:
            self.title.setText(tr("This document does not come from Painter. To start, click a Paint Over "
                                  "button in Painter."))
            text, color, message, error = tr("No session"), COLOR_IDLE, "", False
        self.message.setText(message)
        self.message.setStyleSheet("color: {};".format(COLOR_WARNING) if error else "")
        self.message.setVisible(bool(message))
        self.status.setText('<span style="color:{}">\u25cf</span> {}'.format(color, html.escape(text)))
        self._refresh_guides(doc, session)
        # La lecture du document bloque Krita : afficher l'état tout de suite.
        self.widget().layout().activate()
        self.widget().repaint()

    def _refresh_guides(self, doc, session):
        for index, check in enumerate(self.guide_checks):
            layers = _guide_layers(doc, session, index) if session is not None else []
            if layers:
                check.setText(GUIDES[session["mode"]][index])
            check.setVisible(bool(layers))
            check.setChecked(any(n.visible() for n in layers))
            check.setEnabled(not (_live().enabled and session is not None and session.get("mode") == "uv"))

    def _view_shown(self):
        from . import view_docker  # pylint: disable=import-outside-toplevel  # view_docker importe ce module
        return view_docker.is_shown(self.parent())

    def _toggle_view(self):
        from . import view_docker  # pylint: disable=import-outside-toplevel
        view_docker.toggle_view(self.parent())

    def _show_guide(self, index, visible):
        doc = Krita.instance().activeDocument()
        session, _ = session_for(doc)
        if session is None:
            return
        was_modified = doc.modified()
        for node in _guide_layers(doc, session, index):
            node.setVisible(visible)
        doc.refreshProjection()
        doc.setModified(was_modified)  # simple aide visuelle : rien à enregistrer

    def enterEvent(self, event):
        # Un guide a pu être affiché ou masqué depuis la pile de calques, et la couleur du pinceau changer.
        self.normal_picker.update()
        doc = Krita.instance().activeDocument()
        self._refresh_guides(doc, session_for(doc)[0])
        super().enterEvent(event)

    def _show_first_time(self):
        """Affiche le panneau à la première session, une seule fois : s'il est fermé, il le reste."""
        app = Krita.instance()
        if app.readSetting(SETTINGS_GROUP, "docker_shown", "false") != "true":
            app.writeSetting(SETTINGS_GROUP, "docker_shown", "true")
            self.setVisible(True)
            self.raise_()

    def canvasChanged(self, canvas):
        self.refresh()
        QTimer.singleShot(0, _track_documents)  # après la création de l'onglet
        if session_for(Krita.instance().activeDocument())[0] is not None:
            self._show_first_time()
