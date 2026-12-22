"""Panneau Krita : renvoie le paint over (tous les calques hors références) vers Substance 3D Painter."""
import html
import json
import os
import socket
import threading
import time

from krita import DockWidget, Extension, Krita
from PyQt5.QtCore import QEvent, QObject, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QImage, QPainter
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QMessageBox,
                             QPushButton, QVBoxLayout, QWidget)

from . import live_area
from .texts import tr

SETTINGS_GROUP = "krita_bridge"
TIMEOUT_S = 600  # une projection 3D par mode de fusion : quelques dizaines de secondes chacune

# Pas encore testé dans les vrais logiciels : case masquée ici, action "live_uv_paintover" non routée dans Painter.
LIVE_AVAILABLE = False
LIVE_TIMEOUT_S = 60
LIVE_DELAY_MS = 150  # pause après le trait : regroupe les traits rapprochés
LIVE_SIZES = [("1K", 1024), ("2K", 2048)]  # l'envoi normal (Ctrl+S) garde la pleine résolution
DEFAULT_LIVE_SIZE = 2048

_dockers = []
_last_status = {}  # session_id -> dernier état affiché, retrouvé en revenant sur le document

# Lisibles sur les thèmes sombres de Krita (thème par défaut).
COLOR_OK, COLOR_WARNING, COLOR_IDLE = "#5fd3c7", "#ffa033", "#a5a5a5"

# Pour les sessions créées avant que Painter n'écrive "reference_layers" dans session.json.
DEFAULT_REFERENCES = {
    "uv": ("UV Guide", "Base Color (Painter)"),
    "view": ("Maillage (arêtes visibles)", "Contrôle alignement", "Vue 3D (Painter)"),
}
UV_BASE_LAYER = "Base Color (Painter)"  # référence gardée visible à l'envoi en mode UV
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


def _live_size():
    try:
        size = int(Krita.instance().readSetting(SETTINGS_GROUP, "live_size", str(DEFAULT_LIVE_SIZE)))
    except ValueError:
        size = 0
    return size if size in [value for _, value in LIVE_SIZES] else DEFAULT_LIVE_SIZE


def _session_for(doc):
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


def _send_message(port, message, timeout=TIMEOUT_S):
    with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout) as sock:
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


def _is_reference(name, references):
    # startswith : une référence dupliquée par Krita (« ... Copy ») reste une référence.
    return any(name == ref or name.startswith(ref + " ") for ref in references)


def _references(session):
    return tuple(session.get("reference_layers") or DEFAULT_REFERENCES.get(session.get("mode"), ()))


def _guide_layers(doc, session, index):
    """Calques affichés ou masqués par la case ``index`` de ``GUIDES``. Liste vide s'ils ont été supprimés."""
    references = _references(session)
    if doc is None or index >= min(len(references), len(GUIDES.get(session.get("mode"), ()))):
        return []
    return [n for n, _ in _walk(doc.topLevelNodes()) if _is_reference(n.name(), references[index:index + 1])]


def _bgra_image(raw, width, height):
    """QImage indépendante à partir des pixels BGRA 8 bits de Krita (= QImage.Format_ARGB32)."""
    data = bytes(raw)
    if len(data) != width * height * 4:
        raise BridgeError(tr("Unexpected pixel data ({} bytes).").format(len(data)))
    return QImage(data, width, height, width * 4, QImage.Format_ARGB32).copy()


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
    alpha = acc.convertToFormat(QImage.Format_Alpha8)
    del acc
    ptr = alpha.constBits()
    ptr.setsize(alpha.byteCount())
    bits = bytes(ptr)
    if not any(bits):
        return None
    # Seuil : alpha > 0 -> opaque. Table de couleurs = seuillage fait en C++, rapide même en 8K.
    index = QImage(bits, width, height, alpha.bytesPerLine(), QImage.Format_Indexed8)
    index.setColorTable([0xFF000000] + [0xFFFFFFFF] * 255)
    return index.convertToFormat(QImage.Format_Grayscale8)


def _is_empty(image):
    probe = image.convertToFormat(QImage.Format_Alpha8)
    ptr = probe.constBits()
    ptr.setsize(probe.byteCount())
    return not any(bytes(ptr))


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


def _blend_passes(units, width, height):
    """Images ``[(mode Krita, QImage)]`` de bas en haut : une par calque ayant un mode de fusion,
    les calques Normal qui se suivent étant réunis. Les calques vides sont ignorés."""
    passes = []
    for node, mode, opacity in units:
        # projectionPixelData : masques et contenu du groupe compris, sans l'opacité du calque.
        image = _bgra_image(node.projectionPixelData(0, 0, width, height), width, height)
        if opacity <= 0 or _is_empty(image):
            continue
        merge = mode == "normal" and passes and passes[-1][0] == "normal"
        if merge or opacity < 1.0:
            if merge:
                target = passes.pop()[1].convertToFormat(QImage.Format_ARGB32_Premultiplied)
            else:
                target = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
                target.fill(Qt.transparent)
            painter = QPainter(target)
            painter.setOpacity(opacity)
            painter.drawImage(0, 0, image)
            painter.end()
            image = target.convertToFormat(QImage.Format_ARGB32)
        passes.append((mode, image))
    if not passes:
        raise BridgeError(tr("Nothing to send: every layer except the reference layers is empty."))
    return passes


def _export_images(doc, session, width, height):
    """(images, masque, remarque) à envoyer à Painter. ``images`` : ``[(mode de fusion, QImage)]`` ;
    masque = None en vue 3D (l'alpha de chaque image sert de masque).

    - Mode UV : ce que tu vois dans Krita (Base Color de référence + tes calques, avec leurs modes
      de fusion), guides masqués, limité à la zone couverte par tes calques. Un calque en mode
      Color recolore donc bien la texture.
    - Mode vue 3D : tes calques seuls sur fond transparent (la capture contient l'éclairage du
      viewport, elle ne doit pas partir dans la texture). Les calques ayant un mode de fusion
      partent séparément : Painter l'applique lui-même sur sa Base Color.

    Les calques de référence sont masqués le temps de la lecture puis réaffichés, même rangés
    dans un groupe ou dupliqués.
    """
    mode = session.get("mode")
    references = _references(session)
    keep = (UV_BASE_LAYER,) if mode == "uv" else ()
    nodes = list(_walk(doc.topLevelNodes()))
    refs = [n for n, _ in nodes if _is_reference(n.name(), references)]
    ref_ids = {id(n) for n in refs}
    hidden = [n for n in refs if n.visible() and not _is_reference(n.name(), keep)]
    user = [n for n, vis in nodes if vis and id(n) not in ref_ids and n.type() != "grouplayer"]
    if not user:
        raise BridgeError(tr("No visible layer to send: paint on a layer other than the reference "
                             "layers ({}).").format(", ".join(references)))
    note = ""
    units = []
    if mode != "uv":
        units = list(_units(doc.topLevelNodes(), lambda n: _is_reference(n.name(), references)))
        if all(blend == "normal" for _, blend, _ in units):
            units = []  # aucun mode particulier : l'image composée par Krita suffit
        elif any(n.type() == "filterlayer" for n, _, _ in units):
            units = [u for u in units if u[0].type() != "filterlayer"]
            note = tr(" Filter layers were skipped (not compatible with blending modes in the 3D view).")
    was_modified = doc.modified()
    for node in hidden:
        node.setVisible(False)
    try:
        doc.refreshProjection()
        doc.waitForDone()
        if units:
            return _blend_passes(units, width, height), None, note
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
        mask = _coverage_mask(user, 0, 0, width, height)
        if mask is None:
            raise BridgeError(tr("Nothing to send: every layer except the reference layers is empty."))
        return [("normal", image.convertToFormat(QImage.Format_RGB32))], mask, note
    if _is_empty(image):
        raise BridgeError(tr("Nothing to send: every layer except the reference layers is empty."))
    return [("normal", image)], None, note


def _check_format(doc):
    if doc.colorModel() != "RGBA" or doc.colorDepth() != "U8":
        raise BridgeError(tr("The document must stay in 8-bit RGBA (currently: {} {}).").format(
            doc.colorModel(), doc.colorDepth()))


def send_to_painter(doc):
    """Exporte le paint over (voir ``_export_images``) et l'envoie à Painter.
    Renvoie le message de Painter."""
    session, session_dir = _session_for(doc)
    if session is None:
        raise BridgeError(tr("This document was not opened from Substance Painter (session.json not found)."))

    _check_format(doc)
    width, height = doc.width(), doc.height()
    images, mask, note = _export_images(doc, session, width, height)
    stamp = int(time.time() * 1000)
    layers = []
    while images:  # chaque image est libérée dès qu'elle est écrite (256 Mo en 8K)
        blend, image = images.pop(0)
        suffix = "_{}".format(len(layers)) if layers else ""
        out_path = os.path.join(session_dir, "krita_return_{}{}.png".format(stamp, suffix))
        saved = image.save(out_path, "PNG")
        del image
        if not saved:
            raise BridgeError(tr("Could not write {}").format(out_path))
        layers.append({"image": out_path, "blend": blend})
    message = {
        "action": "apply_uv_paintover" if session.get("mode") == "uv" else "apply_view_paintover",
        "session_id": session["session_id"],
        "token": session["token"],
        "image": layers[0]["image"],
    }
    if session.get("mode") != "uv":
        message["layers"] = layers
    if mask is not None:
        mask_path = os.path.join(session_dir, "krita_return_{}_mask.png".format(stamp))
        if not mask.save(mask_path, "PNG"):
            raise BridgeError(tr("Could not write {}").format(mask_path))
        message["mask"] = mask_path

    try:
        return _send_message(session["port"], message) + note
    except ConnectionRefusedError:
        raise BridgeError(tr("Could not reach Painter on port {}. Is Painter open with the plugin "
                             "enabled?").format(session["port"]))
    except OSError as exc:
        raise BridgeError(tr("Could not reach Painter on port {} ({}). Is Painter open with the plugin "
                             "enabled?").format(session["port"], exc))


def _live_images(doc, session, limit):
    """(couleur, masque) réduits à ``limit`` pixels, sans lire les parties du document jamais peintes.

    Même contenu que l'envoi UV normal. Le document doit être verrouillé et ses guides masqués."""
    width, height = doc.width(), doc.height()
    factor = live_area.reduction(width, height, limit)
    size = live_area.reduced_size(width, height, factor)
    color = QImage(size[0], size[1], QImage.Format_RGB32)
    color.fill(Qt.black)
    mask = QImage(color)

    references = _references(session)
    user = [n for n, visible in _walk(doc.topLevelNodes())
            if visible and n.type() != "grouplayer" and not _is_reference(n.name(), references)]
    # Un masque enfant (transformation, filtre...) peut déborder du calque : tout lire dans ce cas.
    bounds = [n.bounds().getRect() if n.type() == "paintlayer" and not n.childNodes() else (0, 0, width, height)
              for n in user]
    area = live_area.painted_area(bounds, width, height, factor)
    if area is not None:
        coverage = _coverage_mask(user, *area)
        if coverage is not None:
            pixels = _bgra_image(doc.pixelData(*area), area[2], area[3]).convertToFormat(QImage.Format_RGB32)
            part = live_area.reduced_size(area[2], area[3], factor)
            for target, source in ((color, pixels), (mask, coverage)):
                painter = QPainter(target)
                painter.drawImage(area[0] // factor, area[1] // factor, source.scaled(
                    part[0], part[1], Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
                painter.end()
    return color, mask.convertToFormat(QImage.Format_Grayscale8)


def _post_live(session, session_dir, color, mask, capture_ms):
    """Écrit les images et les envoie à Painter. Appelé dans un thread : ne touche pas à l'API Krita."""
    start = time.perf_counter()
    stamp = int(time.time() * 1000)
    paths = [os.path.join(session_dir, "krita_live_{}{}.png".format(stamp, suffix)) for suffix in ("", "_mask")]
    for image, path in zip((color, mask), paths):
        if not image.save(path, "PNG", 90):  # 90 : compression rapide, image identique
            raise BridgeError(tr("Could not write {}").format(path))
    written = time.perf_counter()
    try:
        _send_message(session["port"], {
            "action": "live_uv_paintover", "session_id": session["session_id"], "token": session["token"],
            "image": paths[0], "mask": paths[1]}, LIVE_TIMEOUT_S)
    except OSError as exc:
        raise BridgeError(tr("Could not reach Painter on port {} ({}). Is Painter open with the plugin "
                             "enabled?").format(session["port"], exc))
    done = time.perf_counter()
    times = (capture_ms, (written - start) * 1000, (done - written) * 1000)
    with open(os.path.join(session_dir, "live_timings.csv"), "a", encoding="utf-8") as f:
        f.write("{},{},{:.0f},{:.0f},{:.0f}\n".format(stamp, color.width(), *times))
    return sum(times)


class LiveSender(QObject):
    """Envoie un aperçu à Painter après chaque trait (mode UV).

    Le moindre relâchement de stylet, de souris ou de touche déclenche une vérification, et l'image
    n'est envoyée que si elle a changé : annuler, masquer un calque ou l'effacer compte donc aussi."""

    _finished = pyqtSignal(str, float, str)  # session, durée en ms, erreur

    _PRESS = (QEvent.TabletPress, QEvent.MouseButtonPress)
    _RELEASE = (QEvent.TabletRelease, QEvent.MouseButtonRelease)

    def __init__(self):
        super().__init__()
        self.enabled = False
        self._pen_down = False
        self._thread = None
        self._last = {}  # session_id -> dernières images envoyées
        self._previews = set()  # sessions dont Painter affiche un aperçu, pas la pleine résolution
        self._guides = set()  # sessions dont le Live a masqué le guide UV
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(LIVE_DELAY_MS)
        self._timer.timeout.connect(self._tick)
        self._finished.connect(self._on_finished, Qt.QueuedConnection)

    def start(self):
        if self.enabled:
            return
        self.enabled = True
        self._pen_down = False
        self._last.clear()
        QApplication.instance().installEventFilter(self)
        self._timer.start()
        _refresh_dockers()

    def stop(self, send_final=True):
        """Arrête le Live. ``send_final`` : remplace les aperçus par un envoi en pleine résolution."""
        if not self.enabled:
            return
        self.enabled = False
        self._timer.stop()
        QApplication.instance().removeEventFilter(self)
        self.wait()
        for doc in Krita.instance().documents():
            session, _ = _session_for(doc)
            if session is None:
                continue
            if session["session_id"] in self._guides:
                self._show_guides(doc, session, True)
            if send_final and session["session_id"] in self._previews:
                _send(doc)
        self._guides.clear()
        _refresh_dockers()

    def wait(self):
        """Attend l'aperçu en cours d'envoi, pour qu'il n'arrive pas après un envoi normal."""
        if self._thread is not None:
            self._thread.join()

    def on_full_send(self, doc, session):
        """Painter a la pleine résolution : ne pas la remplacer par un aperçu identique."""
        self._previews.discard(session["session_id"])
        if self.enabled and session.get("mode") == "uv":
            self._last[session["session_id"]] = _live_images(doc, session, _live_size())

    def eventFilter(self, _obj, event):  # pylint: disable=invalid-name
        kind = event.type()
        if kind in self._PRESS:
            self._pen_down = True
            self._timer.stop()
        elif kind in self._RELEASE:
            self._pen_down = False
            self._timer.start()
        elif kind == QEvent.KeyRelease and not self._pen_down:
            self._timer.start()
        return False

    @staticmethod
    def _show_guides(doc, session, visible):
        """Affiche ou masque le guide UV. Renvoie True si quelque chose a changé."""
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
            return  # _on_finished relance une vérification
        session = None
        try:
            doc = Krita.instance().activeDocument()
            session, session_dir = _session_for(doc)
            if session is not None and session.get("mode") == "uv":
                self._send_if_changed(doc, session, session_dir)
        except Exception as exc:  # pylint: disable=broad-except
            self._fail(session["session_id"] if session else None, str(exc))

    def _send_if_changed(self, doc, session, session_dir):
        _check_format(doc)
        session_id = session["session_id"]
        # Le guide est au-dessus de la peinture : visible, il partirait dans la texture.
        if self._show_guides(doc, session, False):
            self._guides.add(session_id)
            _refresh_dockers()
        # Pas waitForDone() : il validerait une transformation en cours. Ici on réessaie plus tard.
        if not doc.tryBarrierLock():
            self._timer.start()
            return
        start = time.perf_counter()
        try:
            images = _live_images(doc, session, _live_size())
        finally:
            doc.unlock()
        previous = self._last.get(session_id)
        if images == previous or (previous is None and _is_black(images[1])):
            return
        self._last[session_id] = images
        self._previews.add(session_id)
        capture_ms = (time.perf_counter() - start) * 1000

        def work():
            elapsed, error = 0.0, ""
            try:
                elapsed = _post_live(session, session_dir, images[0], images[1], capture_ms)
            except Exception as exc:  # pylint: disable=broad-except
                error = str(exc) or type(exc).__name__
            self._finished.emit(session_id, elapsed, error)

        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def _on_finished(self, session_id, elapsed, error):
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        if not self.enabled:
            return
        if error:
            self._fail(session_id, error)
            return
        _set_status(session_id, tr("Live: sent in {} ms").format(int(round(elapsed))))
        if not self._pen_down:
            self._timer.start()  # un trait a pu être posé pendant l'envoi

    def _fail(self, session_id, error):
        self.stop(send_final=False)
        _set_status(session_id, tr("Live stopped"), COLOR_WARNING, error, error=True)


def _is_black(image):
    """Image en niveaux de gris entièrement noire (masque vide)."""
    ptr = image.constBits()
    ptr.setsize(image.byteCount())
    return not any(bytes(ptr))


_live_senders = []


def _live():
    """L'unique LiveSender, créé à la première utilisation."""
    if not _live_senders:
        _live_senders.append(LiveSender())
    return _live_senders[0]


def _set_status(session_id, text, color=COLOR_OK, message="", error=False):
    if session_id is not None:
        _last_status[session_id] = (text, color, message, error)
    _refresh_dockers()


def _report(doc, text, color=COLOR_OK, message="", error=False):
    """``text`` : état court en bas du panneau. ``message`` : texte complet sous le bouton."""
    session, _ = _session_for(doc)
    _set_status(session.get("session_id") if session else None, text, color, message, error)
    if error and (session is None or not _dockers):
        QMessageBox.warning(None, "Krita Bridge", message)


def _refresh_dockers():
    for docker in list(_dockers):
        try:
            docker.refresh()
        except RuntimeError:
            _dockers.remove(docker)


def _send(doc):
    """Envoie ``doc`` et affiche le résultat dans le panneau. L'envoi bloque Krita jusqu'à la réponse."""
    session, _ = _session_for(doc)
    if session is not None:
        _report(doc, tr("Sending to Painter..."), COLOR_WARNING)
    try:
        _live().wait()
        reply = send_to_painter(doc)
        _live().on_full_send(doc, session)
    except Exception as exc:  # pylint: disable=broad-except
        _report(doc, tr("Failed at {}").format(time.strftime("%H:%M")), COLOR_WARNING, str(exc), error=True)
    else:
        _report(doc, tr("Sent at {}").format(time.strftime("%H:%M")), message=reply)


def _send_active_document():
    _send(Krita.instance().activeDocument())


class KritaBridgeExtension(Extension):
    def setup(self):
        notifier = Krita.instance().notifier()
        notifier.setActive(True)
        notifier.imageSaved.connect(self._on_image_saved)

    def createActions(self, window):
        action = window.createAction("krita_bridge_send", tr("Send to Substance Painter"), "tools/scripts")
        action.triggered.connect(_send_active_document)

    def _on_image_saved(self, filename):
        if not _auto_send_enabled():
            return
        target = os.path.normcase(os.path.abspath(filename))
        for doc in Krita.instance().documents():
            if doc.fileName() and os.path.normcase(os.path.abspath(doc.fileName())) == target:
                if _session_for(doc)[0] is not None:
                    _send(doc)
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

        self.send_button = QPushButton(tr("Send to Painter"))
        self.send_button.setToolTip(tr("Paint on any layer: everything is sent except the reference layers."))
        self.send_button.clicked.connect(_send_active_document)
        self.message = QLabel()
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)

        self.auto_check = QCheckBox(tr("Send automatically with Ctrl+S"))
        self.auto_check.setChecked(_auto_send_enabled())
        self.auto_check.toggled.connect(_set_auto_send)
        self.live_check = QCheckBox(tr("Live (experimental)"))
        self.live_check.setToolTip(tr("Updates Painter after each stroke, at a reduced size.\n"
                                      "The UV guide is hidden meanwhile. Untick to send at full resolution."))
        self.live_check.clicked.connect(lambda checked: _live().start() if checked else _live().stop())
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
        self.guide_checks = [QCheckBox() for _ in range(max(map(len, GUIDES.values())))]
        for index, check in enumerate(self.guide_checks):
            check.clicked.connect(lambda visible, i=index: self._show_guide(i, visible))

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background-color: rgba(128, 128, 128, 90);")
        self.status = QLabel()
        self.status.setWordWrap(True)

        layout = QVBoxLayout(widget)
        for item in (self.title, self.send_button, self.message, self.auto_check):
            layout.addWidget(item)
        layout.addLayout(live_row)
        for check in self.guide_checks:
            layout.addWidget(check)
        layout.addStretch(1)
        layout.addWidget(line)
        layout.addWidget(self.status)
        self.setWidget(widget)
        _dockers.append(self)
        self.refresh()

    def refresh(self):
        """Met le panneau à jour d'après le document actif et son dernier envoi."""
        doc = Krita.instance().activeDocument()
        session, _ = _session_for(doc)
        linked = session is not None
        self.send_button.setVisible(linked)
        self.auto_check.setVisible(linked)
        live_visible = LIVE_AVAILABLE and linked and session.get("mode") == "uv"
        self.live_check.setVisible(live_visible)
        self.live_check.setChecked(_live().enabled)
        self.live_size.setVisible(live_visible)
        if linked:
            uv = session.get("mode") != "view"
            self.title.setText("UV \u00b7 {}".format(session.get("texture_set", "?")) if uv else tr("3D view"))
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
        # L'envoi bloque Krita : afficher l'état tout de suite.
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

    def _show_guide(self, index, visible):
        doc = Krita.instance().activeDocument()
        session, _ = _session_for(doc)
        if session is None:
            return
        was_modified = doc.modified()
        for node in _guide_layers(doc, session, index):
            node.setVisible(visible)
        doc.refreshProjection()
        doc.setModified(was_modified)  # simple aide visuelle : rien à enregistrer

    def enterEvent(self, event):
        # Un guide a pu être affiché ou masqué depuis la pile de calques.
        doc = Krita.instance().activeDocument()
        self._refresh_guides(doc, _session_for(doc)[0])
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
        if _session_for(Krita.instance().activeDocument())[0] is not None:
            self._show_first_time()
