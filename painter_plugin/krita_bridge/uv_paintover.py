"""Bouton 1 : paint over de l'UV dans Krita, et retour dans Painter sous forme de fill layer."""
import collections
import concurrent.futures
import ctypes
import itertools
import json
import math
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
from ctypes import wintypes

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QLineF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen

import substance_painter as sp

from . import background, blend_modes, launch, obj_uv, ora, storage
from .texts import tr

METADATA_CONTEXT = "krita_bridge"
MIN_PAINTER = 11  # TextureSet.name est une propriété depuis cette version
SENDS_BETWEEN_HINTS = 10  # rappel sur la taille du projet
PAINT_GROUP_NAME = "PaintOver"
LAYER_NAME = "Krita Paint Over"
FIX_SIZE, FIX_LIVE_SIZE = 2048, 1024  # taille de calcul de la correction des couleurs (envoi normal, Live)
MIRROR = "~mirror"  # après l'identifiant de session, dans la clé des calques posés par « Appliquer un miroir »
MAX_LAYERS = 64  # calques ayant un mode de fusion dans un message
OPEN_MARKER = "krita_open.txt"  # gardé ouvert par le plugin Krita tant que le document l'est
CAPTURE_NAME = "capture.png"  # vue 3D : image de départ, pour reconstruire le document
OPENING_S = 30  # temps laissé à Krita pour ouvrir un document

# Canaux du mode UV. ``label`` : nom affiché ; ``export`` : nom de la map dans un preset d'export ;
# ``gray`` : canal de données en niveaux de gris (valeurs brutes, sans conversion sRGB) ; ``normal`` : normal map.
Channel = collections.namedtuple("Channel", "label export gray normal", defaults=(False, False))
CHANNELS = {
    "BaseColor": Channel("Base Color", "basecolor"),
    "Roughness": Channel("Roughness", "roughness", gray=True),
    "Normal": Channel("Normal", "normal", normal=True),  # en UV seulement
}
DEFAULT_CHANNEL = "BaseColor"  # aussi celui des sessions sans "channel" dans session.json

UV_LINE_COLOR = QColor(0, 229, 255)
UV_LINE_OPACITY = 0.7
PNG_QUALITY = 80  # pour Qt, « qualité » d'un PNG = vitesse de compression (l'image reste identique)

# Cache du mesh exporté : clé (uuid projet, chemin mesh, mtime mesh) -> chemin OBJ
_mesh_cache = {}

# Dernier envoi reçu pendant que Painter était occupé (complet ou aperçu Live) : {session_id: fonction}.
# Chaque envoi contient tout le paint over, donc le plus récent remplace les précédents.
_pending = {}

# Dernier message reçu de chaque session : un envoi encore en préparation ne doit pas remplacer un plus récent.
_latest = {}

# Fonctions en attente de la fin d'un enregistrement du projet, dans l'ordre. Voir ``when_unlocked``.
_until_unlocked = []
UNLOCK_POLL_MS = 100

# Fonction du panneau, appelée avec l'erreur ou None quand un envoi différé (Painter occupé) est terminé.
deferred_listener = []
deferred_sends = []  # non vide si le dernier envoi traité attend que Painter soit libre

# Texture de départ réduite, pour ``color_fixes`` : {(fichier, largeur, hauteur): pixels}. Une seule à la fois.
_base_cache = {}

# Non vide si des images ont été ajoutées au projet depuis le dernier ``size_hint``.
_new_images = []

# Documents que Krita est en train d'ouvrir : {session_id: heure de l'ouverture}
_opening = {}


class BridgeError(Exception):
    """Erreur affichable à l'utilisateur."""


# --------------------------------------------------------------------------- utilitaires Qt

def _png_bytes(image):
    """PNG sans perte, peu compressé : environ 3 fois plus rapide en 8K, pour un fichier un peu plus lourd."""
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG", PNG_QUALITY)
    buf.close()
    return bytes(data.data())


def _empty_image(width, height):
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    return img


# --------------------------------------------------------------------------- sessions (communes aux deux modes)

def safe_name(name):
    """Nom utilisable dans un nom de fichier."""
    return "".join(c if c.isalnum() else "_" for c in name)


def check_ready(krita_path):
    installed = sp.application.version_info()
    if installed[0] < MIN_PAINTER:
        raise BridgeError(tr("This plugin needs Substance 3D Painter {} or later (installed: {}).").format(
            MIN_PAINTER, ".".join(map(str, installed))))
    if not sp.project.is_open():
        raise BridgeError(tr("No project is open."))
    if not krita_path or not os.path.isfile(krita_path):
        raise BridgeError(tr("Invalid path to Krita: {}").format(krita_path))


def new_session(mode, port):
    """Crée le dossier d'une session. Renvoie (champs communs de session.json, dossier)."""
    session_id = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    session_dir = os.path.join(storage.SESSIONS_ROOT, session_id)
    os.makedirs(session_dir, exist_ok=True)
    return {
        "version": 1,
        "mode": mode,
        "session_id": session_id,
        "token": secrets.token_hex(16),
        "port": port,
        "paint_group": PAINT_GROUP_NAME,
        "project_uuid": str(sp.project.get_uuid()),
    }, session_dir


def _write_session(session, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(session, f, indent=2)


def open_in_krita(session, ora_path, krita_path):
    """Écrit session.json à côté du .ora, puis ouvre celui-ci dans Krita."""
    session.setdefault("ora_time", os.path.getmtime(ora_path))
    _write_session(session, os.path.join(os.path.dirname(ora_path), "session.json"))
    try:
        launch.start_detached(krita_path, [ora_path])
    except OSError as exc:
        raise BridgeError(tr("Could not start Krita: {}").format(krita_path)) from exc
    _opening[session["session_id"]] = time.monotonic()
    sp.logging.info("[Krita Bridge] Session {} ({}) opened in Krita.".format(
        session["session_id"], session["mode"]))


def _load_session(session_id):
    if not isinstance(session_id, str) or not session_id or any(c in session_id for c in "/\\.:"):
        raise BridgeError(tr("Invalid session ID."))
    path = os.path.join(storage.session_dir(session_id), "session.json")
    if not os.path.exists(path):
        raise BridgeError(tr("Unknown session: {}").format(session_id))
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def session_for_message(message, mode=None):
    """Session visée par un message de Krita, une fois le jeton, le mode et le projet vérifiés.
    ``mode`` None : les deux modes conviennent."""
    session = _load_session(message.get("session_id"))
    if message.get("token") != session.get("token"):
        raise BridgeError(tr("Invalid session token."))
    if mode is not None and session.get("mode") != mode:
        raise BridgeError(tr("This message does not match the session mode."))
    _check_project(session)
    return session


def _check_project(session):
    if not sp.project.is_open() or str(sp.project.get_uuid()) != session.get("project_uuid"):
        raise BridgeError(tr("This session's Painter project is no longer open."))


def _project_locked():
    """Vrai pendant que Painter enregistre le projet : son API refuse alors même de donner l'identifiant du projet."""
    if not sp.project.is_open():
        return False
    try:
        sp.project.get_uuid()
    except sp.exception.ProjectError:
        return True
    return False


def when_unlocked(call):
    """Exécute ``call()``, tout de suite ou dès que le projet n'est plus verrouillé. L'ordre des appels est gardé.

    Pas ``execute_when_not_busy`` : Painter vide sa file à la fermeture du projet, et Krita n'aurait jamais de réponse."""
    if not _until_unlocked and not _project_locked():
        call()
        return
    _until_unlocked.append(call)
    if len(_until_unlocked) == 1:
        sp.logging.info("[Krita Bridge] Painter is saving the project: waiting for it to finish.")
        QTimer.singleShot(UNLOCK_POLL_MS, _run_unlocked)


def _run_unlocked():
    while _until_unlocked:
        if _project_locked():
            QTimer.singleShot(UNLOCK_POLL_MS, _run_unlocked)
            return
        call = _until_unlocked[0]
        try:
            call()
        except Exception as exc:  # pylint: disable=broad-except
            sp.logging.error("[Krita Bridge] Unexpected error: {}".format(exc))
        # Retiré après : un appel ajouté entre-temps se met à la suite, sans lancer un deuxième minuteur.
        if _until_unlocked and _until_unlocked[0] is call:
            _until_unlocked.pop(0)


def cancel_waiting():
    """Oublie les fonctions en attente, à l'arrêt du plugin."""
    _until_unlocked.clear()


def checked_image(path, session):
    """Chemin absolu d'une image envoyée par Krita ; refuse tout ce qui est hors du dossier de session."""
    path = os.path.abspath(str(path or ""))
    session_dir = os.path.abspath(storage.session_dir(session["session_id"]))
    if os.path.dirname(path) != session_dir or not os.path.isfile(path):
        raise BridgeError(tr("Image path rejected: {}").format(path))
    return path


def save_png(image, path):
    if not image.save(path, "PNG", PNG_QUALITY):
        raise BridgeError(tr("Could not write {}").format(path))


# --------------------------------------------------------------------------- export depuis Painter

def _stack_root_path(stack):
    texture_set = stack.material()
    root = str(texture_set.name)
    if stack.name():
        root += "/" + stack.name()
    return texture_set, root


def _export_parameters(size):
    params = {"paddingAlgorithm": "infinite"}
    if size:
        params["sizeLog2"] = int(round(math.log2(size)))
    return params


def _export_channel(channel, root_path, out_dir, size=None):
    """Exporte un canal (``Channel``) en PNG 8 bits. ``size`` : plus grand côté en pixels (puissance de 2), ou None pour
    la résolution du texture set."""
    preset_name = "KritaBridge_" + channel.export
    channels = [
        {"destChannel": c, "srcChannel": c, "srcMapType": "documentMap", "srcMapName": channel.export}
        for c in ("L" if channel.gray else "RGB")
    ]
    config = {
        "exportPath": out_dir,
        "exportShaderParams": False,
        "defaultExportPreset": preset_name,
        "exportPresets": [{
            "name": preset_name,
            "maps": [{
                "fileName": channel.export,
                "channels": channels,
                "parameters": {"fileFormat": "png", "bitDepth": "8", "dithering": False},
            }],
        }],
        "exportList": [{"rootPath": root_path}],
        "exportParameters": [{"parameters": _export_parameters(size)}],
    }
    result = sp.export.export_project_textures(config)
    if result.status != sp.export.ExportStatus.Success:
        raise BridgeError(tr("{} export failed: {}").format(channel.label, result.message))
    for files in result.textures.values():
        for path in files:
            return path
    raise BridgeError(tr("The {} export produced no file.").format(channel.label))


def normals_are_directx():
    """Vrai si les normals du projet sont au format DirectX (vert vers le bas).

    L'API ne donne pas ce réglage, et l'espace de couleur par défaut d'une image n'en dépend pas : on exporte un calque
    provisoire tourné vers le haut, et on regarde son vert."""
    channel = sp.textureset.ChannelType.Normal
    stack = sp.textureset.get_active_stack()
    layer = None
    folder = tempfile.mkdtemp(prefix="KritaBridge_normal_")
    try:
        up = QImage(16, 16, QImage.Format.Format_RGB888)
        up.fill(QColor(128, 218, 218))
        path = os.path.join(folder, "up.png")
        save_png(up, path)
        resource = sp.resource.import_session_resource(path, sp.resource.Usage.TEXTURE, "normal_up", "krita_bridge")
        with sp.layerstack.ScopedModification("Krita Bridge"):
            layer = sp.layerstack.insert_fill(sp.layerstack.InsertPosition.from_textureset_stack(stack))
            layer.active_channels = {channel}
            layer.set_blending_mode(sp.layerstack.BlendingMode.Normal, channel)
            set_opengl(layer.set_source(channel, resource.identifier()))
        image = QImage(_export_channel(CHANNELS["Normal"], _stack_root_path(stack)[1], folder, 128))
        return image.pixelColor(image.width() // 2, image.height() // 2).green() < 128
    finally:
        if layer is not None:
            sp.layerstack.delete_node(layer)
        shutil.rmtree(folder, ignore_errors=True)


def _flip_green(path):
    """Passe une normal map de DirectX à OpenGL, ou l'inverse."""
    image = QImage(path)
    if image.isNull():
        raise BridgeError(tr("Could not read back {}").format(path))
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Difference)
    painter.fillRect(image.rect(), QColor(0, 255, 0))
    painter.end()
    save_png(image, path)


def _export_mesh_obj():
    mesh_path = sp.project.last_imported_mesh_path() or ""
    mtime = os.path.getmtime(mesh_path) if mesh_path and os.path.exists(mesh_path) else 0
    key = (str(sp.project.get_uuid()), mesh_path, mtime)
    cached = _mesh_cache.get(key)
    if cached and os.path.exists(cached):
        return cached

    out_dir = os.path.join(tempfile.gettempdir(), "KritaBridge", "mesh")
    os.makedirs(out_dir, exist_ok=True)
    obj_path = os.path.join(out_dir, "{}.obj".format(key[0]))
    result = sp.export.export_mesh(obj_path, sp.export.MeshExportOption.BaseMesh)
    if result.status != sp.export.ExportStatus.Success or not os.path.exists(obj_path):
        raise BridgeError(tr("Mesh export failed: {}").format(result.message))
    _mesh_cache.clear()
    _mesh_cache[key] = obj_path
    return obj_path


def _draw_uv_guide(obj_path, texture_set, width, height):
    names = {str(texture_set.name)}
    try:
        names.add(str(texture_set.original_name))
    except Exception:  # pylint: disable=broad-except
        pass
    uvs, edges, found = obj_uv.read_uv_edges(obj_path, names)
    if found and not names & found:
        sp.logging.warning(
            "[Krita Bridge] Texture set '{}' not found in the OBJ (materials: {}). Drawing all UVs.".format(
                str(texture_set.name), ", ".join(sorted(found))))

    img = _empty_image(width, height)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(UV_LINE_COLOR)
    pen.setWidthF(max(1.0, width / 2048.0))
    painter.setPen(pen)
    lines = []
    for a, b, du, dv in edges:
        (u0, v0), (u1, v1) = uvs[a], uvs[b]
        # Face ramenée dans la tuile [0, 1] ; v inversé pour l'image.
        lines.append(QLineF((u0 - du) * width, (1.0 - v0 + dv) * height,
                            (u1 - du) * width, (1.0 - v1 + dv) * height))
        if len(lines) >= 20000:
            painter.drawLines(lines)
            lines = []
    if lines:
        painter.drawLines(lines)
    painter.end()
    return img


# --------------------------------------------------------------------------- lancement

def base_layer_name(channel_id):
    return "{} (Painter)".format(CHANNELS[channel_id].label)


def sent_paint(sent, width, height):
    """Peinture d'un envoi de Krita : la couleur, transparente hors du masque."""
    color, mask = (_load_scaled(path, width, height) for path in sent)
    color = color.convertToFormat(QImage.Format.Format_ARGB32)
    color.setAlphaChannel(mask.convertToFormat(QImage.Format.Format_Grayscale8))
    return color


def _write_document(session_dir, base_path, texture_set, channel_id, sent=None, ora_path=None):
    """Écrit le document Krita. Renvoie (chemin, largeur, hauteur).

    ``sent`` : (couleur, masque) d'un envoi précédent, à remettre dans un calque de peinture. ``ora_path`` : où
    l'écrire, si ce n'est pas l'emplacement habituel."""
    base_img = QImage(base_path)
    if base_img.isNull():
        raise BridgeError(tr("Could not read back {}").format(base_path))
    width, height = base_img.width(), base_img.height()
    paint = sent_paint(sent, width, height) if sent else None
    base_img = base_img.convertToFormat(QImage.Format.Format_ARGB32)

    sp.logging.info("[Krita Bridge] Exporting the mesh and drawing the UVs...")
    try:
        uv_img = _draw_uv_guide(_export_mesh_obj(), texture_set, width, height)
    except Exception as exc:  # pylint: disable=broad-except
        sp.logging.warning("[Krita Bridge] UV guide unavailable: {}".format(exc))
        uv_img = _empty_image(width, height)

    # Calque vide en 1x1 : Krita le crée vide (presque aucune mémoire) au lieu de stocker 8K
    # pixels transparents ; il s'agrandit tout seul quand on peint.
    empty_png = _png_bytes(_empty_image(1, 1))
    base_png = _png_bytes(base_img)  # sert deux fois : calque de référence et aperçu du .ora
    base_layer = base_layer_name(channel_id)
    tree = [
        {"type": "group", "name": PAINT_GROUP_NAME, "pass_through": True, "children": [
            {"type": "layer", "name": "Paint 1", "png": empty_png, "selected": True},
        ] + ([{"type": "layer", "name": tr("Recovered paint"), "png": _png_bytes(paint)}]
              if paint is not None else [])},
        {"type": "layer", "name": "UV Guide", "png": _png_bytes(uv_img), "opacity": UV_LINE_OPACITY,
         "visible": False},  # à afficher depuis le panneau Krita
        {"type": "layer", "name": base_layer, "png": base_png},
    ]
    thumb = base_img.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
    # Le canal est dans le nom : c'est le titre de l'onglet dans Krita.
    suffix = "" if channel_id == DEFAULT_CHANNEL else "_" + channel_id
    ora_path = ora_path or os.path.join(session_dir, "uv_paintover_{}{}.ora".format(
        safe_name(str(texture_set.name)), suffix))
    ora.write_ora(ora_path, width, height, tree, base_png, _png_bytes(thumb))
    return ora_path, width, height


def _krita_window(session_dir):
    """Fenêtre de Krita (0 si inconnue) si le document y est ouvert, sinon None. Voir ``_track_documents`` côté Krita."""
    path = os.path.join(session_dir, OPEN_MARKER)
    try:
        os.remove(path)
        return None  # reste d'un Krita fermé brutalement
    except FileNotFoundError:
        return None
    except OSError:
        pass  # Krita le garde ouvert
    try:
        with open(path, encoding="ascii") as f:
            return int(f.read() or 0)
    except (OSError, ValueError):
        return 0


def is_open(session_id, session_dir):
    """Fenêtre de Krita (0 si inconnue) si le document y est ouvert ou en train de s'ouvrir, sinon None."""
    window = _krita_window(session_dir)
    if window is not None:
        _opening.pop(session_id, None)
    elif time.monotonic() - _opening.get(session_id, -OPENING_S) < OPENING_S:
        return 0
    return window


def existing_document(channel_id):
    """Document UV le plus récent pour le texture set et le canal actifs (voir ``documents``), ou None."""
    if not sp.project.is_open():
        return None
    stack = sp.textureset.get_active_stack()
    return next(documents("uv", channel_id, (str(stack.material().name), stack.name())), None)


def documents(mode, channel_id, texture_set=None):
    """Documents Krita de ce mode et de ce canal, du plus récent au plus ancien : ceux d'un calque Krita Paint Over du
    projet, et ceux ouverts dans Krita pas encore envoyés. ``texture_set`` : (nom, stack), seulement en UV.

    ``{"session", "path", "window", "saved", "outdated", "sent", "base"}`` ; ``window`` None : pas ouvert dans Krita ;
    ``saved`` None : jamais enregistré ; ``sent`` : images qui permettent de le reconstruire (``recover_document``)."""
    if not sp.project.is_open():
        return
    project = str(sp.project.get_uuid())
    linked = {session_of_layer(key) for key in _stored_layers() if layer_exists(key)}
    for key in reversed(storage.list_sessions()):
        try:
            session = _load_session(key)
        except (BridgeError, OSError, ValueError):
            continue
        if session.get("mode") != mode or session_channel(session) != channel_id:
            continue
        if texture_set is not None and (session.get("texture_set"), session.get("stack", "")) != texture_set:
            continue
        if key not in linked and session.get("project_uuid") != project:
            continue
        session_dir = storage.session_dir(key)
        path = storage.latest_document(session_dir)
        window = is_open(key, session_dir)
        if path is None or (window is None and key not in linked):
            continue
        saved = storage.saved_time(session, path)
        outdated = window is None and saved is not None and storage.is_outdated(session_dir, saved)
        base_path = os.path.join(session_dir, CAPTURE_NAME if mode == "view" else CHANNELS[channel_id].export + ".png")
        sent = None
        if window is None and (saved is None or outdated) and os.path.isfile(base_path):
            sent = storage.last_view_sent(session_dir) if mode == "view" else storage.last_sent(session_dir)
        if window is None and saved is None and sent is None:  # le rouvrir montrerait un calque vide
            if mode == "uv":
                return
            continue
        yield {"session": session, "path": path, "window": window, "saved": saved, "outdated": outdated,
               "sent": sent, "base": base_path}


def recover_document(found, krita_path, port):
    """Reconstruit le document à partir de la peinture reçue de Krita, réunie dans un seul calque, puis l'ouvre."""
    session, session_dir = found["session"], os.path.dirname(found["path"])
    path = _write_document(session_dir, found["base"], sp.textureset.get_active_stack().material(),
                           session_channel(session), found["sent"], storage.recovery_path(found))[0]
    session["ora_time"] = os.path.getmtime(path)
    return reopen_document(dict(found, path=path), krita_path, port)


def reopen_document(found, krita_path, port):
    """Rouvre le document renvoyé par ``existing_document``, ou montre Krita s'il y est déjà ouvert."""
    session, path = found["session"], found["path"]
    session_path = os.path.join(os.path.dirname(path), "session.json")
    if "ora_time" not in session:
        session["ora_time"] = os.path.getmtime(session_path)
    # Le port et l'identifiant du projet peuvent changer quand on relance Painter. Le projet est le bon : c'est
    # lui qui contient le calque de cette session.
    session.update(port=port, project_uuid=str(sp.project.get_uuid()))
    window = is_open(session["session_id"], os.path.dirname(path))  # a pu changer pendant la question
    if window is None:
        open_in_krita(session, path, krita_path)
        return path
    _write_session(session, session_path)
    if window:
        user = ctypes.WinDLL("user32")
        user.IsIconic.argtypes = user.SetForegroundWindow.argtypes = [wintypes.HWND]
        user.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
        if user.IsIconic(window):
            user.ShowWindowAsync(window, 9)  # SW_RESTORE, sans attendre Krita qui attend peut-être Painter
        user.SetForegroundWindow(window)
    return path


def start_uv_paintover(krita_path, port, size=None, channel_id=DEFAULT_CHANNEL):
    """Prépare la session et ouvre Krita. Renvoie le chemin du fichier .ora.

    ``size`` : plus grand côté du document Krita (2048, 4096, 8192...) ou None pour garder la
    résolution du texture set. Painter réduit ensuite le calque à la résolution du texture set.
    ``channel_id`` : clé de ``CHANNELS``, le canal à peindre."""
    channel = CHANNELS[channel_id]
    check_ready(krita_path)

    stack = sp.textureset.get_active_stack()
    texture_set, root_path = _stack_root_path(stack)
    if texture_set.has_uv_tiles():
        raise BridgeError(tr("UDIMs are not supported by the UV paint-over yet."))
    if not stack.has_channel(getattr(sp.textureset.ChannelType, channel_id)):
        raise BridgeError(tr("Texture set '{}' has no {} channel.").format(root_path, channel.label))

    session, session_dir = new_session("uv", port)
    sp.logging.info("[Krita Bridge] Exporting the {} ({})...".format(channel.label, root_path))
    base_path = _export_channel(channel, root_path, session_dir, size)
    if channel.normal and normals_are_directx():
        _flip_green(base_path)  # toujours OpenGL dans Krita, comme ses pinceaux « Tangent normal »
    ora_path, width, height = _write_document(session_dir, base_path, texture_set, channel_id)

    session.update({
        "texture_set": str(texture_set.name),
        "stack": stack.name(),
        "channel": channel_id,
        "width": width,
        "height": height,
        # Calques de référence : tout le reste du document est envoyé à Painter. Ordre fixe : le guide,
        # puis l'image de départ, que Krita garde visible à l'envoi.
        "reference_layers": ["UV Guide", base_layer_name(channel_id)],
    })
    open_in_krita(session, ora_path, krita_path)
    return ora_path


# --------------------------------------------------------------------------- retour depuis Krita

def _load_scaled(path, width, height):
    img = QImage(path)
    if img.isNull():
        raise BridgeError(tr("Unreadable image: {}").format(path))
    if img.width() != width or img.height() != height:
        img = img.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    return img


def _split_color_and_mask(image_path, width, height, mask_path=None):
    """Couleur RGB + masque niveaux de gris.

    Avec ``mask_path`` (UV : Krita envoie une couleur pleine et un masque séparé), la couleur n'a
    pas de trou noir hors des traits, donc pas de liseré sombre une fois redimensionnée.
    Sans : l'alpha de ``image_path`` sert de masque.
    """
    img = _load_scaled(image_path, width, height)
    if mask_path:
        mask = _load_scaled(mask_path, width, height).convertToFormat(QImage.Format.Format_Grayscale8)
        probe = mask
    else:
        img = img.convertToFormat(QImage.Format.Format_RGBA8888)
        probe = img.convertToFormat(QImage.Format.Format_Alpha8)
    alpha_bytes = bytes(probe.constBits())[:probe.sizeInBytes()]
    if not mask_path:
        mask = QImage(alpha_bytes, width, height, probe.bytesPerLine(),
                      QImage.Format.Format_Grayscale8).copy()
    if not mask_path and not any(alpha_bytes):  # masque séparé vide : tout a été effacé dans Krita
        raise BridgeError(tr("Nothing to send: every layer except the reference layers is empty."))

    color = img.convertToFormat(QImage.Format.Format_RGB888)
    return color, mask


def _find_node(uid):
    if uid is None:
        return None
    try:
        node = sp.layerstack.get_node_by_uid(int(uid))
    except Exception:  # pylint: disable=broad-except
        return None
    if isinstance(node, list):
        node = node[0] if node else None
    return node


def session_channel(session):
    channel_id = session.get("channel", DEFAULT_CHANNEL)
    return channel_id if channel_id in CHANNELS else DEFAULT_CHANNEL


def layers_id(session):
    """Début de la clé des calques d'une session. Son miroir a les siens : les deux se mettent à jour séparément."""
    return session["session_id"] + (MIRROR if session.get("mirror") else "")


def message_layers(message):
    """Liste ``layers`` d'un message, dont la forme est contrôlée (pas les chemins). Vide si absente."""
    raw = message.get("layers") or []
    if not isinstance(raw, list) or len(raw) > MAX_LAYERS or not all(isinstance(e, dict) for e in raw):
        raise BridgeError(tr("Invalid layer list (at most {} layers with a blending mode).").format(MAX_LAYERS))
    return raw


def layer_identity(entry):
    ids = entry.get("ids")
    return {"ids": [str(i)[:64] for i in ids[:MAX_LAYERS]] if isinstance(ids, list) else [],
            "name": str(entry.get("name") or "")[:100], "blend": str(entry.get("blend", "normal"))}


def _uv_message(message, session):
    """(``[(image, masque, identité)]`` de bas en haut, remarque) d'un message UV, chemins contrôlés.
    Identité : ``{"ids", "name", "blend": mode Painter}``, voir ``blend_modes.match_layers``.

    Si un mode de fusion n'existe pas dans Painter, l'image complète vue dans Krita est utilisée."""
    mask = checked_image(message["mask"], session) if message.get("mask") else None
    whole = [(checked_image(message.get("image"), session), mask, {"blend": "Normal"})]
    layers = [(checked_image(entry.get("image"), session), checked_image(entry.get("mask"), session),
               layer_identity(entry)) for entry in message_layers(message)]
    channel = CHANNELS[session_channel(session)]
    unsupported = blend_modes.unsupported((item["blend"] for _, _, item in layers), channel.gray, channel.normal)
    if unsupported:
        note = tr("Painter cannot apply this blending mode: {}. The paint was sent as seen in Krita, with the texture "
                  "it was painted on.").format(", ".join(unsupported))
        sp.logging.warning("[Krita Bridge] " + note)
        return whole, " " + note
    for _, _, item in layers:
        item.update(krita=item["blend"], blend=blend_modes.painter_mode(item["blend"], channel.normal))
    return layers or whole, ""


def load_numpy():
    """numpy de Painter s'il y en a un, sinon celui posé par l'installeur dans ``_vendor``."""
    vendor = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vendor")
    if os.path.isdir(vendor) and vendor not in sys.path:
        sys.path.append(vendor)  # à la fin : un numpy déjà installé reste prioritaire
    try:
        import numpy  # pylint: disable=import-outside-toplevel
    except ImportError as exc:
        raise BridgeError(
            tr("numpy is not installed for Painter, and this tool needs it. Close Painter and Krita, "
               "then run Install.bat again.")) from exc
    return numpy


def qimage_to_rgba(np, image, width, height):
    if image.width() != width or image.height() != height:
        image = image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    raw = bytes(image.constBits())[:image.sizeInBytes()]
    arr = np.frombuffer(raw, dtype=np.uint8).reshape(height, image.bytesPerLine())
    return arr[:, :width * 4].reshape(height, width, 4)


def color_fixes(base_path, layers, size, prefix):
    """Images à mettre au-dessus de ``layers`` (``[(couleur, masque, mode Krita)]``, de bas en haut), en Multiply et
    Divide, pour retrouver l'image vue dans Krita : Painter ne mélange pas les couleurs comme lui (``blend_fix.py``).
    ``base_path`` : texture de départ. ``size`` : (largeur, hauteur) du calcul. ``prefix`` : début des fichiers écrits.

    Renvoie ``[(mode Painter, image, masque)]``, vide si les deux rendus sont assez proches. N'utilise pas l'API de
    Painter : peut tourner dans un thread."""
    np = load_numpy()
    from . import blend_fix  # pylint: disable=import-outside-toplevel
    width, height = size

    def pixels(path, channels, where=None):
        image = QImage(path)
        if image.isNull():
            raise BridgeError(tr("Unreadable image: {}").format(path))
        values = qimage_to_rgba(np, image, width, height)[..., :channels]
        return (values if where is None else values[where]).astype(np.float32) / 255

    with concurrent.futures.ThreadPoolExecutor(4) as pool:  # lire un PNG 8K prend une demi-seconde
        masks = list(pool.map(lambda layer: pixels(layer[1], 1), layers))
        where = np.any([mask[..., 0] > 0 for mask in masks], axis=0)
        if not where.any():
            return []
        colors = list(pool.map(lambda layer: pixels(layer[0], 3, where), layers))
    key = base_path, width, height
    base = _base_cache.get(key)  # un aperçu Live peut vider le cache pendant ce calcul
    if base is None:  # un document 8K est long à relire après chaque trait
        base = (pixels(base_path, 3) * 255).astype(np.uint8)
        _base_cache.clear()
        _base_cache[key] = base
    fixes = blend_fix.corrections(base[where].astype(np.float32) / 255, [
        (mode, color, mask[where]) for color, mask, (_, _, mode) in zip(colors, masks, layers)])

    result, white = [], prefix + "_fix_white.png"
    for mode, color in fixes:
        values = np.full((height, width, 3), 255, np.uint8)
        values[where] = np.rint(color * 255)
        path = "{}_fix_{}.png".format(prefix, mode.lower())
        save_png(QImage(values.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888), path)
        result.append((mode, path, white))
    if fixes:
        blank = np.full((height, width), 255, np.uint8)
        save_png(QImage(blank.tobytes(), width, height, width, QImage.Format.Format_Grayscale8), white)
    return result


def fix_size(width, height, limit):
    scale = min(1.0, limit / max(width, height))
    return max(1, int(width * scale)), max(1, int(height * scale))


def _needs_match(session, layers):
    """Vrai si ``_match_krita`` a quelque chose à calculer."""
    channel = CHANNELS[session_channel(session)]
    return "krita" in layers[0][2] and len(layers) <= MAX_LAYERS - 2 and not channel.gray and not channel.normal


def _match_krita(session, layers, limit):
    """Ajoute à ``layers`` (voir ``_uv_message``) les calques de ``color_fixes``, seulement s'il y a des modes de fusion.
    Calculé à ``limit`` pixels au plus.

    La texture de départ est celle du document Krita, pas celle du projet : la relire demanderait un export à chaque
    envoi. Renvoie (calques, avertissement pour le log) : sans numpy ou en cas d'erreur, les calques partent sans
    correction. N'utilise pas l'API de Painter : peut tourner dans un thread.

    Canal de données (Roughness, Normal) : aucune correction, Painter mélange les valeurs brutes comme Krita."""
    if not _needs_match(session, layers):
        return layers, ""
    try:
        size = fix_size(session["width"], session["height"], limit)
        base_path = os.path.join(storage.session_dir(session["session_id"]),
                                 CHANNELS[session_channel(session)].export + ".png")
        # Début du nom gardé : le nettoyage reconnaît ces fichiers comme ceux de l'envoi.
        fixes = color_fixes(base_path, [(color, mask, item["krita"]) for color, mask, item in layers], size,
                            layers[0][0][:-4])
        return layers + [(path, white, {"ids": ["fix/" + mode], "name": "fix/" + mode, "blend": mode,
                                        "label": "match Krita, " + mode, "size": size})
                         for mode, path, white in fixes], ""
    except Exception as exc:  # pylint: disable=broad-except
        return layers, "Colors not matched to Krita: {}".format(exc)


def _layer_settings(layer, entry, channel):
    """Réglages faits à la main dans Painter, à redonner au calque s'il est recréé."""
    settings = {"opacity": 1.0, "visible": True}
    try:
        settings = {"opacity": float(layer.get_opacity(channel)), "visible": bool(layer.is_visible())}
        mode = layer.get_blending_mode(channel).name
        if mode != entry.get("blend", "Normal"):
            settings["mode"] = mode
    except Exception as exc:  # pylint: disable=broad-except
        sp.logging.warning("[Krita Bridge] Could not read the layer settings: {}".format(exc))
    return settings


def _apply_settings(layer, settings, blend_mode, channel):
    try:
        layer.set_opacity(settings["opacity"], channel)
        layer.set_visible(settings["visible"])
        if settings.get("mode") and settings.get("blend") == blend_mode:  # sinon, le mode vient de changer dans Krita
            layer.set_blending_mode(getattr(sp.layerstack.BlendingMode, settings["mode"]), channel)
    except Exception as exc:  # pylint: disable=broad-except
        sp.logging.warning("[Krita Bridge] Could not restore the layer settings: {}".format(exc))


def _ordered_layers(base_key, channel_id, wanted):
    """Prépare les calques Painter ``base_key`` (session, ou session et texture set en vue 3D) pour recevoir ``wanted``
    (``{"ids", "name", "blend"}``, de bas en haut). Renvoie ``[(clé, options de _set_layer)]`` ; appeler ensuite ``_delete_replaced``.

    Un calque dont l'ordre n'a pas changé reste en place, avec tout ce que l'utilisateur y a ajouté. L'API de Painter
    ne sait pas déplacer un calque : les autres sont recréés avec leurs réglages (``_layer_settings``). Ceux d'un
    calque retiré sont gardés, pour le cas où il revient (calque masqué puis réaffiché dans Krita)."""
    _delete_replaced(base_key)  # reste d'un envoi interrompu
    channel = getattr(sp.textureset.ChannelType, channel_id)
    keys = [base_key] + ["{}#{}".format(base_key, i) for i in range(1, MAX_LAYERS)]
    metadata = sp.project.Metadata(METADATA_CONTEXT)
    layers, all_removed = _stored_layers(), metadata.get("removed") or {}
    if "/" in base_key:  # vue 3D jusqu'à la 0.3.4 : calques « match Krita » reconnus à leur numéro
        for key in keys[-2:]:
            if key in layers and not layers[key].get("ids"):
                fix = "fix/" + layers[key].get("blend", "")
                layers[key].update(ids=[fix], name=fix)
    old = [layers[key] for key in keys if layer_exists(key)]
    removed = all_removed.get(base_key, [])
    known = [dict(entry, blend=entry.get("blend", "Normal")) for entry in old] + removed
    found = blend_modes.match_layers(known, wanted)
    kept = dict(blend_modes.longest_in_order([(i, found[i]) for i in sorted(found) if found[i] < len(old)]))

    settings = {}
    for j, entry in enumerate(old):
        if j not in kept.values():
            settings[j] = dict(_layer_settings(_find_node(entry["layer"]), entry, channel), blend=known[j]["blend"])
    settings.update((len(old) + j, item["settings"]) for j, item in enumerate(removed))

    for key in keys:
        layers.pop(key, None)
    anchor = old[min(kept.values(), default=0)]["layer"] if old else None  # pour un nouveau calque tout en bas
    result = []
    for i, item in enumerate(wanted):
        before = known[found[i]] if i in found else {}
        identity = {"ids": item.get("ids") or before.get("ids") or [],
                    "name": item.get("name") or before.get("name") or ""}
        if i in kept:
            layers[keys[i]] = dict(old[kept[i]], **identity)
        result.append((keys[i], {"identity": identity, "settings": None if i in kept else settings.get(found.get(i)),
                                 "below": keys[i - 1] if i else None, "anchor": anchor}))
    for j, entry in enumerate(old):
        if j not in kept.values():
            layers["{}#old{}".format(base_key, j)] = entry
    gone = [{"ids": known[j].get("ids") or [], "name": known[j].get("name") or "", "blend": known[j]["blend"],
             "settings": settings[j]} for j in sorted(settings) if j not in found.values()]
    all_removed[base_key] = gone[:MAX_LAYERS]
    metadata.set("removed", all_removed)
    metadata.set("layers", layers)
    return result


def _delete_replaced(base_key):
    """Supprime les calques mis de côté par ``_ordered_layers``, une fois les nouveaux en place."""
    prefix = base_key + "#old"
    keys = [key for key in _stored_layers() if key.startswith(prefix)]
    if keys:
        delete_layers(keys)


def layer_name(base_name, channel_id, item):
    """Nom d'un calque dans Painter, avec son canal et son mode de fusion s'ils ne sont pas ceux par défaut."""
    name = base_name if channel_id == DEFAULT_CHANNEL else "{} ({})".format(base_name, CHANNELS[channel_id].label)
    label = item.get("label") or item["blend"]
    return name if label == "Normal" else "{} ({})".format(name, label)


def update_layers(session_id, base_key, texture_set, stack, base_name, channel_id, items):
    """Met à jour les calques ``base_key`` avec ``items`` : ``[(réglages, images)]``, de bas en haut.

    ``images`` : résultat de ``prepare_texture``, ou couple de ressources (couleur, masque) pour un aperçu."""
    prepared = _ordered_layers(base_key, channel_id, [item for item, _ in items])
    for (key, options), (item, images) in zip(prepared, items):
        name = layer_name(base_name, channel_id, item)
        if isinstance(images, dict):
            apply_texture(session_id, key, texture_set, stack, images, name, item["blend"], channel_id, options)
        else:
            _set_layer(key, texture_set, stack, name, *images, blend_mode=item["blend"], channel_id=channel_id, **options)
    _delete_replaced(base_key)


def import_preview(color_path, mask_path):
    """Images d'un aperçu Live, importées telles quelles comme ressources de session : elles n'alourdissent pas le projet."""
    name = os.path.splitext(os.path.basename(color_path))[0]
    return tuple(sp.resource.import_session_resource(path, sp.resource.Usage.TEXTURE, name + suffix, "krita_bridge")
                 for path, suffix in ((color_path, "_color"), (mask_path, "_mask")))


def _prepare(session, layers):
    """Images prêtes à importer : ``([(réglages du calque, images)], avertissement)``. Sans l'API de Painter : peut
    tourner dans un thread."""
    layers, warning = _match_krita(session, layers, FIX_SIZE)
    ready = []
    for index, (image, mask, item) in enumerate(layers):
        width, height = item.get("size") or (session["width"], session["height"])
        ready.append((item, prepare_texture(
            session["session_id"], session["texture_set"], width, height, image, mask, item["blend"],
            "_{}".format(index) if index else "", session_channel(session))))
    return ready, warning


def _apply(session, ready):
    """Importe les images de ``_prepare`` et met à jour les calques."""
    update_layers(session["session_id"], session["session_id"], session["texture_set"], session.get("stack", ""),
                  LAYER_NAME, session_channel(session), ready)


def _stored_layers():
    """Calques créés par le plugin dans ce projet : {clé: {"layer", "mask_fill", "blend"}}."""
    try:
        return sp.project.Metadata(METADATA_CONTEXT).get("layers") or {}
    except Exception:  # pylint: disable=broad-except
        return {}


def _already_applied(layer_key, digest, channel_id):
    """Vrai si le calque affiche déjà ces images : les réimporter alourdirait le projet pour rien.

    Les images du calque sont relues, car une annulation dans Painter ne change pas les métadonnées."""
    entry = _stored_layers().get(layer_key, {})
    layer, mask_fill = _find_node(entry.get("layer")), _find_node(entry.get("mask_fill"))
    if layer is None or mask_fill is None or entry.get("digest") != digest:
        return False
    try:
        sources = (layer.get_source(getattr(sp.textureset.ChannelType, channel_id)), mask_fill.get_source(None))
        return [source.resource_id.url() for source in sources] == entry.get("images")
    except Exception:  # pylint: disable=broad-except
        return False  # calque modifié à la main : tout réappliquer


def size_hint():
    """Rappel affiché dans Krita de temps en temps : Painter garde les images des envois précédents, et son API ne
    permet pas de les supprimer."""
    if not _new_images:
        return ""
    _new_images.clear()
    metadata = sp.project.Metadata(METADATA_CONTEXT)
    try:
        sends = int(metadata.get("sends") or 0) + 1
        metadata.set("sends", sends % SENDS_BETWEEN_HINTS)
        if sends < SENDS_BETWEEN_HINTS:
            return ""
    except Exception:  # pylint: disable=broad-except
        return ""  # simple rappel : ne pas faire échouer l'envoi
    return " " + tr("Each new send makes the Painter project file bigger. When your paint is final, use File > "
                    "Remove unused resources in Painter, then save.")


def layer_exists(layer_key):
    return _find_node(_stored_layers().get(layer_key, {}).get("layer")) is not None


def linked_sessions():
    """Sessions qui ont encore un calque dans le projet ouvert. BridgeError si Painter ne peut pas répondre : ne pas
    croire alors qu'il n'y en a aucune."""
    if not sp.project.is_open():
        return set()
    if sp.project.is_busy() or not sp.project.is_in_edition_state():
        raise BridgeError(tr("Painter is busy. Try again in a moment."))
    layers = sp.project.Metadata(METADATA_CONTEXT).get("layers") or {}  # une erreur doit arrêter le nettoyage
    return {session_of_layer(key) for key in layers if layer_exists(key)}


def session_of_layer(layer_key):
    """Identifiant de session au début d'une clé de calque (« <session> » en UV, « <session>/... » en vue 3D)."""
    return re.split(r"[^0-9a-zA-Z-]", layer_key, maxsplit=1)[0]


def delete_layers(layer_keys):
    """Supprime des calques créés par le plugin (jamais ceux de l'utilisateur)."""
    layers = _stored_layers()
    with sp.layerstack.ScopedModification("Krita Paint Over"):
        for key in layer_keys:
            node = _find_node(layers.pop(key, {}).get("layer"))
            if node is not None:
                sp.layerstack.delete_node(node)
    sp.project.Metadata(METADATA_CONTEXT).set("layers", layers)


def _same_png(image_path, mask_path, width, height, gray):
    """Vrai si ces deux images peuvent être importées telles quelles : bonne taille, couleur sans alpha, masque gris."""
    formats = (QImage.Format.Format_Grayscale8,) if gray else (QImage.Format.Format_RGB32, QImage.Format.Format_RGB888)
    for path, allowed in ((image_path, formats), (mask_path, (QImage.Format.Format_Grayscale8,))):
        reader = QImageReader(path)  # ne lit que l'en-tête
        size = reader.size()
        if (bytes(reader.format().data()) != b"png" or (size.width(), size.height()) != (width, height)
                or reader.imageFormat() not in allowed):
            return False
    return True


def _return_paths(session_id, texture_set_name, file_suffix):
    """(chemins de la couleur et du masque à importer, horodatage)."""
    now = time.time()
    stamp = "{}{:03d}{}".format(time.strftime("%H%M%S", time.localtime(now)), int(now * 1000) % 1000, file_suffix)
    return [os.path.join(storage.session_dir(session_id), "return_{}_{}_{}.png".format(
        kind, safe_name(texture_set_name), stamp)) for kind in ("color", "mask")], stamp


def _save_both(images, paths):
    """Écrit la couleur et le masque en même temps : compresser un PNG 8K prend une seconde."""
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        list(pool.map(save_png, images, paths))


def prepare_pixels(session_id, texture_set_name, rgba, blend_mode, file_suffix, channel_id):
    """Comme ``prepare_texture``, à partir d'une image numpy (H, W, 4) uint8 déjà à la bonne taille."""
    height, width = rgba.shape[:2]
    paths, stamp = _return_paths(session_id, texture_set_name, file_suffix)
    color_bytes, mask_bytes = rgba[..., :3].tobytes(), rgba[..., 3].tobytes()  # gardés : QImage ne les copie pas
    color = QImage(color_bytes, width, height, width * 3, QImage.Format.Format_RGB888)
    if CHANNELS[channel_id].gray:
        color = color.convertToFormat(QImage.Format.Format_Grayscale8)
    _save_both((color, QImage(mask_bytes, width, height, width, QImage.Format.Format_Grayscale8)), paths)
    return {"color": paths[0], "mask": paths[1], "stamp": stamp,
            "digest": storage.digest(paths, width, height, blend_mode, channel_id)}


def prepare_texture(session_id, texture_set_name, width, height, image_path, mask_path=None, blend_mode="Normal",
                    file_suffix="", channel_id=DEFAULT_CHANNEL):
    """Écrit la couleur et le masque à importer. Sans l'API de Painter : peut tourner dans un thread.

    ``blend_mode`` : nom d'un ``BlendingMode`` de Painter. ``file_suffix`` distingue les images de plusieurs calques
    envoyés au même moment."""
    digest = storage.digest(filter(None, (image_path, mask_path)), width, height, blend_mode, channel_id)
    paths, stamp = _return_paths(session_id, texture_set_name, file_suffix)
    if mask_path and _same_png(image_path, mask_path, width, height, CHANNELS[channel_id].gray):
        for source, path in zip((image_path, mask_path), paths):
            shutil.copyfile(source, path)
    else:
        color, mask = _split_color_and_mask(image_path, width, height, mask_path)
        if CHANNELS[channel_id].gray:  # de la couleur peinte par erreur devient du gris
            color = color.convertToFormat(QImage.Format.Format_Grayscale8)
        _save_both((color, mask), paths)
    return {"color": paths[0], "mask": paths[1], "stamp": stamp, "digest": digest}


def apply_texture(session_id, layer_key, texture_set_name, stack_name, images, layer_name, blend_mode="Normal",
                  channel_id=DEFAULT_CHANNEL, options=None):
    """Importe les images de ``prepare_texture`` et les met dans un fill layer masqué, sur un seul canal.

    ``layer_key`` identifie le calque à mettre à jour lors des envois suivants. ``options`` : arguments de plus pour
    ``_set_layer``."""
    if _already_applied(layer_key, images["digest"], channel_id):
        for path in (images["color"], images["mask"]):
            try:
                os.remove(path)
            except OSError:
                pass
        return
    base_name = "KritaPaintOver_{}_{}".format(safe_name(texture_set_name), session_id)
    color_res, mask_res = (sp.resource.import_project_resource(
        images[kind], sp.resource.Usage.TEXTURE, "{}_{}_{}".format(base_name, kind, images["stamp"]), "krita_bridge")
        for kind in ("color", "mask"))
    _set_layer(layer_key, texture_set_name, stack_name, layer_name, color_res, mask_res, blend_mode, channel_id,
               images["digest"], **(options or {}))
    _new_images.append(True)


def _use_raw_values(source):
    """Lit l'image comme des données : sans ça, un gris à 50 % pourrait être converti depuis le sRGB."""
    available = source.list_available_color_spaces()
    for color_space in (sp.colormanagement.DataColorSpace.Data, sp.colormanagement.GenericColorSpace.Raw):
        if color_space in available:
            source.set_color_space(color_space)
            return
    sp.logging.warning("[Krita Bridge] No raw color space for this image (available: {}).".format(
        ", ".join(map(str, available))))


def set_opengl(source):
    """Lit l'image comme une normal map OpenGL, quel que soit le format du projet : Painter la convertit."""
    source.set_color_space(sp.colormanagement.NormalColorSpace.NormalXYZRight)


def generated_layer(stack, key):
    """Calque généré par un bouton du panneau pour cette pile (``key`` : clé des métadonnées), ou None. Cherché parmi
    tous : le texture set a pu être renommé."""
    known = sp.project.Metadata(METADATA_CONTEXT).get(key) or {}
    return next((node for node in map(_find_node, known.values())
                 if node is not None and node.get_stack() == stack), None)


def _plugin_uids(*keys):
    metadata = sp.project.Metadata(METADATA_CONTEXT)
    return {int(uid) for key in keys for uid in (metadata.get(key) or {}).values()}


def _below_top_layers(stack, count):
    """Position sous les ``count`` premiers calques de la pile."""
    if not count:
        return sp.layerstack.InsertPosition.from_textureset_stack(stack)
    return sp.layerstack.InsertPosition.below_node(sp.layerstack.get_root_layer_nodes(stack)[count - 1])


def below_plugin_layers(stack):
    """En haut de la pile, mais sous la peinture de Krita et les calques générés qui s'y trouvent : ils restent au-dessus."""
    known = _plugin_uids("groups", "generated_normals", "generated_roughness")
    nodes = sp.layerstack.get_root_layer_nodes(stack)
    return _below_top_layers(stack, len(list(itertools.takewhile(lambda node: int(node.uid()) in known, nodes))))


def _root_layer(node):
    while node.get_parent() is not None:
        node = node.get_parent()
    return node


def _root_indexes(stack, uids):
    """Places dans la pile, 0 en haut, des calques racine qui sont ou contiennent un des calques ``uids``."""
    nodes = [node for node in map(_find_node, uids) if node is not None and node.get_stack() == stack]
    roots = {int(_root_layer(node).uid()) for node in nodes}
    return [i for i, node in enumerate(sp.layerstack.get_root_layer_nodes(stack)) if int(node.uid()) in roots]


def below_all_plugin_layers(stack):
    """Sous tous les calques du plugin, même s'il y a des calques de l'utilisateur entre eux : pour un calque opaque."""
    uids = _plugin_uids("groups", "generated_normals", "generated_roughness")
    uids |= {entry.get("layer") for entry in _stored_layers().values()}
    return _below_top_layers(stack, max(_root_indexes(stack, uids), default=-1) + 1)


def roughness_paint_below(layer):
    """Vrai si une Roughness peinte dans Krita est sous ``layer``."""
    stack = layer.get_stack()
    painted = [entry.get("layer") for entry in _stored_layers().values()]
    painted = [uid for uid in painted if sp.textureset.ChannelType.Roughness in
               getattr(_find_node(uid), "active_channels", ())]
    return max(_root_indexes(stack, painted), default=-1) > max(_root_indexes(stack, [int(layer.uid())]), default=-1)


def _layers_without_color(stack):
    """Calques du plugin en haut de la pile qui ne touchent pas à la Base Color, comme la Roughness peinte dans Krita."""
    groups, normals = _plugin_uids("groups"), _plugin_uids("generated_normals")
    color = sp.textureset.ChannelType.BaseColor

    def without_color(node):
        if int(node.uid()) in groups:
            return not any(color in getattr(layer, "active_channels", {color}) for layer in node.sub_layers())
        return int(node.uid()) in normals

    return list(itertools.takewhile(without_color, sp.layerstack.get_root_layer_nodes(stack)))


def above_base_color(stack):
    """Au-dessus de toute la Base Color, mais sous les autres calques du plugin."""
    return _below_top_layers(stack, len(_layers_without_color(stack)))


def _new_group_position(stack, channel):
    """Où créer un dossier de Krita : en haut de la pile. La Base Color va juste sous « Roughness from Base Color », si rien
    d'autre ne risque de la cacher : ce filtre ne voit que les calques en dessous de lui."""
    if channel == sp.textureset.ChannelType.BaseColor:
        roughness = generated_layer(stack, "generated_roughness")
        count = len(_layers_without_color(stack))
        if roughness is not None and roughness in sp.layerstack.get_root_layer_nodes(stack)[count:count + 1]:
            return sp.layerstack.InsertPosition.below_node(roughness)
    return sp.layerstack.InsertPosition.from_textureset_stack(stack)


def _group_position(layer_key, layers, stack, channel):
    """Où créer un calque sans voisin : en haut du dossier de sa session, créé au premier envoi.

    Hors dossier si la session a déjà des calques ailleurs (projet d'avant les dossiers, ou calques sortis par
    l'utilisateur) : l'API ne sait pas les déplacer, et ils doivent rester ensemble."""
    root = sp.layerstack.InsertPosition.from_textureset_stack(stack)
    group_key = layer_key.split("#")[0]
    metadata = sp.project.Metadata(METADATA_CONTEXT)
    groups = metadata.get("groups") or {}
    group = _find_node(groups.get(group_key))
    created = group is None
    if created:
        if any(key.split("#")[0] == group_key and _find_node(entry.get("layer")) is not None
               for key, entry in layers.items()):
            return root
        mirror = MIRROR + "/" in group_key
        # Un miroir va sous la peinture d'origine : elle reste visible là où les deux se touchent.
        original = _find_node(groups.get(group_key.replace(MIRROR, "", 1))) if mirror else None
        group = sp.layerstack.insert_group(_new_group_position(stack, channel) if original is None else
                                           sp.layerstack.InsertPosition.below_node(original))
        group.set_name(storage.group_name(session_of_layer(layer_key), "/" in layer_key, mirror))
        groups[group_key] = int(group.uid())
        metadata.set("groups", groups)
    # Un dossier est en Normal par défaut (NormalMapDetail dans le canal Normal) : les modes de ses calques n'agiraient
    # pas sur ce qu'il y a dessous. Un autre mode choisi par l'utilisateur est gardé.
    if created or group.get_blending_mode(channel) == sp.layerstack.BlendingMode.Normal:
        group.set_blending_mode(sp.layerstack.BlendingMode.Passthrough, channel)
    return sp.layerstack.InsertPosition.inside_node(group, sp.layerstack.NodeStack.Substack)


def delete_empty_group(group_key):
    """Supprime le dossier d'une session s'il ne contient plus rien."""
    metadata = sp.project.Metadata(METADATA_CONTEXT)
    groups = metadata.get("groups") or {}
    group = _find_node(groups.get(group_key))
    if group is not None and not group.sub_layers():
        sp.layerstack.delete_node(group)
        del groups[group_key]
        metadata.set("groups", groups)


def _set_layer(layer_key, texture_set_name, stack_name, layer_name, color_res, mask_res, blend_mode="Normal",
               channel_id=DEFAULT_CHANNEL, digest=None, below=None, anchor=None, identity=None, settings=None):
    """Crée ou met à jour le fill layer ``layer_key`` avec ces deux ressources. ``digest`` : voir
    ``_already_applied`` ; None pour un aperçu.

    Pour un calque à créer : ``below``, clé du calque juste en dessous ; sinon ``anchor``, identifiant du calque juste
    au-dessus ; sinon voir ``_group_position``. ``settings`` : réglages à lui redonner. ``identity`` : voir ``_ordered_layers``."""
    layers = _stored_layers()
    under = _find_node(layers.get(below, {}).get("layer"))
    over = _find_node(anchor)
    entry = layers.get(layer_key, {})
    layer = _find_node(entry.get("layer"))
    mask_fill = _find_node(entry.get("mask_fill"))

    channel = getattr(sp.textureset.ChannelType, channel_id)
    with sp.layerstack.ScopedModification("Krita Paint Over"):
        if layer is None or mask_fill is None:
            if layer is not None:
                sp.layerstack.delete_node(layer)
            stack = sp.textureset.Stack.from_name(texture_set_name, stack_name)
            if under is not None:
                position = sp.layerstack.InsertPosition.above_node(under)
            elif over is not None:
                position = sp.layerstack.InsertPosition.below_node(over)
            else:
                position = _group_position(layer_key, layers, stack, channel)
            layer = sp.layerstack.insert_fill(position)
            layer.set_name(layer_name)
            layer.active_channels = {channel}
            layer.add_mask(sp.layerstack.MaskBackground.Black)
            mask_fill = sp.layerstack.insert_fill(
                sp.layerstack.InsertPosition.inside_node(layer, sp.layerstack.NodeStack.Mask))
            mask_fill.set_name("Krita alpha")
            entry = {}
            created = True
        else:
            created = False
        # Seulement si le mode change dans Krita : un réglage fait à la main dans Painter est gardé. À la création, le
        # mode par défaut dépend du canal.
        if created or entry.get("blend", "Normal") != blend_mode:
            layer.set_blending_mode(getattr(sp.layerstack.BlendingMode, blend_mode), channel)
            layer.set_name(layer_name)
        if created and settings:
            _apply_settings(layer, settings, blend_mode, channel)
        source = layer.set_source(channel, color_res.identifier())
        if CHANNELS[channel_id].gray:
            _use_raw_values(source)
        elif CHANNELS[channel_id].normal:
            set_opengl(source)
        mask_source = mask_fill.set_source(None, mask_res.identifier())

    layers[layer_key] = {"layer": int(layer.uid()), "mask_fill": int(mask_fill.uid()),
                         "blend": blend_mode, **(identity or {})}
    if digest is not None:
        try:
            layers[layer_key].update(images=[s.resource_id.url() for s in (source, mask_source)], digest=digest)
        except Exception:  # pylint: disable=broad-except
            pass  # simple optimisation : le prochain envoi sera réimporté
    sp.project.Metadata(METADATA_CONTEXT).set("layers", layers)


def handle_return(message, done):
    """Callback du serveur TCP pour ``action == "apply_uv_paintover"``. Voir ``run_send``."""
    session = session_for_message(message, "uv")
    layers, note = _uv_message(message, session)
    run_send(message, session, lambda _check: _prepare(session, layers),
             lambda images: apply_or_defer(session, lambda: _apply(session, images)) + note, done)


def run_send(message, session, prepare, apply, done, label="Full send"):
    """Exécute ``prepare(check)`` dans un thread, puis ``apply(résultat)`` et ``done(texte, erreur)`` dans le thread
    principal.

    ``prepare`` renvoie (résultat, avertissement pour le log) et ne doit pas utiliser l'API de Painter. ``check()`` arrête
    un long calcul devenu inutile."""
    session_id = layers_id(session)
    _latest[session_id] = message
    start = time.perf_counter()

    def check():
        if background.stopping() or _latest.get(session_id) is not message:
            raise background.Cancelled()

    def ready(result, error):
        try:
            if _latest.get(session_id) is not message:
                done(tr("Replaced by a more recent send."), None)
                return
            if error is not None:
                raise error
            images, warning = result
            if warning:
                sp.logging.warning("[Krita Bridge] " + warning)
            _check_project(session)  # a pu changer pendant la préparation
            prepared = time.perf_counter()
            text = apply(images) + size_hint()
            sp.logging.info("[Krita Bridge] {}: images {:.0f} ms (in background), layers {:.0f} ms.".format(
                label, (prepared - start) * 1000, (time.perf_counter() - prepared) * 1000))
        except Exception as exc:  # pylint: disable=broad-except
            done(None, exc)
            return
        done(text, None)

    background.run(lambda: prepare(check), lambda result, error: when_unlocked(lambda: ready(result, error)))


def apply_or_defer(session, apply):
    """Exécute ``apply()``, tout de suite ou dès que Painter est libre. Renvoie le message pour Krita : celui que renvoie
    ``apply``, sinon une réussite."""
    session_id = layers_id(session)
    if sp.project.is_busy():
        _pending[session_id] = apply
        deferred_sends.append(session_id)
        # Une fonction par message, même si une autre attend déjà : Painter vide sa file à la fermeture du projet.
        sp.project.execute_when_not_busy(lambda: _apply_pending(session_id))
        return tr("Painter is busy: the paint-over will be applied as soon as possible.")
    _pending.pop(session_id, None)
    text = apply()
    return text or tr("Paint-over applied to '{}'.").format(session["texture_set"])


def deferred_done(error=None):
    deferred_sends.clear()
    for listener in deferred_listener:
        listener(error)


def _apply_pending(session_id):
    apply = _pending.pop(session_id, None)
    if apply is None:
        return  # déjà fait par la première fonction en attente
    try:
        apply()
        sp.logging.info("[Krita Bridge] Paint-over applied (deferred).")
    except Exception as exc:  # pylint: disable=broad-except
        sp.logging.error("[Krita Bridge] Deferred paint-over failed: {}".format(exc))
        deferred_done(exc)
    else:
        deferred_done()


# --------------------------------------------------------------------------- mode Live

def handle_live(message, done):
    """Callback du serveur TCP pour ``action == "live_uv_paintover"`` : aperçu réduit, après chaque trait.
    ``done`` : voir ``run_send``."""
    session = session_for_message(message, "uv")
    checked_image(message.get("mask"), session)  # obligatoire pour un aperçu
    layers, note = _uv_message(message, session)
    if _needs_match(session, layers):  # long : dans un thread
        run_send(message, session, lambda _check: _match_krita(session, layers, FIX_LIVE_SIZE),
                 lambda matched: apply_or_defer(session, lambda: _apply_live(session, matched)) + note, done,
                 "Live preview")
        return
    _latest[session["session_id"]] = message
    done(apply_or_defer(session, lambda: _apply_live(session, layers)) + note, None)


def _apply_live(session, layers):
    """Importe les images telles quelles, comme ressources de session : elles n'alourdissent pas le
    projet. L'envoi normal (Ctrl+S ou fin du Live) les remplace par des ressources du projet."""
    start = time.perf_counter()
    items = [(item, import_preview(image_path, mask_path)) for image_path, mask_path, item in layers]
    imported = time.perf_counter()
    _apply(session, items)
    sp.logging.info("[Krita Bridge] Live preview: import {:.0f} ms, layer {:.0f} ms.".format(
        (imported - start) * 1000, (time.perf_counter() - imported) * 1000))
