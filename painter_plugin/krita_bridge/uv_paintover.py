"""Bouton 1 : paint over de l'UV dans Krita, et retour dans Painter sous forme de fill layer."""
import json
import math
import os
import secrets
import tempfile
import time

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QLineF, QProcess, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen

import substance_painter as sp

from . import obj_uv, ora
from .texts import tr

SESSIONS_ROOT = os.path.join(tempfile.gettempdir(), "KritaBridge", "sessions")
METADATA_CONTEXT = "krita_bridge"
PAINT_GROUP_NAME = "PaintOver"
LAYER_NAME = "Krita Paint Over"

UV_LINE_COLOR = QColor(0, 229, 255)
UV_LINE_OPACITY = 0.7
PNG_QUALITY = 80  # pour Qt, « qualité » d'un PNG = vitesse de compression (l'image reste identique)

# Cache du mesh exporté : clé (uuid projet, chemin mesh, mtime mesh) -> chemin OBJ
_mesh_cache = {}

# Mode Live : dernier aperçu reçu pendant que Painter était occupé, {session_id: (session, image, masque)}
_pending_live = {}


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
    if not sp.project.is_open():
        raise BridgeError(tr("No project is open."))
    if not krita_path or not os.path.isfile(krita_path):
        raise BridgeError(tr("Invalid path to Krita: {}").format(krita_path))


def new_session(mode, port):
    """Crée le dossier d'une session. Renvoie (champs communs de session.json, dossier)."""
    session_id = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    session_dir = os.path.join(SESSIONS_ROOT, session_id)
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


def open_in_krita(session, ora_path, krita_path):
    """Écrit session.json à côté du .ora, puis ouvre celui-ci dans Krita."""
    with open(os.path.join(os.path.dirname(ora_path), "session.json"), "w", encoding="utf-8") as f:
        json.dump(session, f, indent=2)
    if not QProcess.startDetached(krita_path, [ora_path]):
        raise BridgeError(tr("Could not start Krita: {}").format(krita_path))
    sp.logging.info("[Krita Bridge] Session {} ({}) opened in Krita.".format(
        session["session_id"], session["mode"]))


def _load_session(session_id):
    if not isinstance(session_id, str) or not session_id or any(c in session_id for c in "/\\.:"):
        raise BridgeError(tr("Invalid session ID."))
    path = os.path.join(SESSIONS_ROOT, session_id, "session.json")
    if not os.path.exists(path):
        raise BridgeError(tr("Unknown session: {}").format(session_id))
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def session_for_message(message, mode):
    """Session visée par un message de Krita, une fois le jeton, le mode et le projet vérifiés."""
    session = _load_session(message.get("session_id"))
    if message.get("token") != session.get("token"):
        raise BridgeError(tr("Invalid session token."))
    if session.get("mode") != mode:
        raise BridgeError(tr("This message does not match the session mode."))
    if not sp.project.is_open() or str(sp.project.get_uuid()) != session.get("project_uuid"):
        raise BridgeError(tr("This session's Painter project is no longer open."))
    return session


def checked_image(path, session):
    """Chemin absolu d'une image envoyée par Krita ; refuse tout ce qui est hors du dossier de session."""
    path = os.path.abspath(str(path or ""))
    session_dir = os.path.abspath(os.path.join(SESSIONS_ROOT, session["session_id"]))
    if os.path.dirname(path) != session_dir or not os.path.isfile(path):
        raise BridgeError(tr("Image path rejected: {}").format(path))
    return path


def save_png(image, path):
    if not image.save(path, "PNG"):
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


def _export_basecolor(root_path, out_dir, size=None):
    """Exporte la Base Color. ``size`` : plus grand côté en pixels (puissance de 2), ou None pour
    la résolution du texture set."""
    preset_name = "KritaBridge_BaseColor"
    channels = [
        {"destChannel": c, "srcChannel": c, "srcMapType": "documentMap", "srcMapName": "basecolor"}
        for c in ("R", "G", "B")
    ]
    config = {
        "exportPath": out_dir,
        "exportShaderParams": False,
        "defaultExportPreset": preset_name,
        "exportPresets": [{
            "name": preset_name,
            "maps": [{
                "fileName": "basecolor",
                "channels": channels,
                "parameters": {"fileFormat": "png", "bitDepth": "8", "dithering": False},
            }],
        }],
        "exportList": [{"rootPath": root_path}],
        "exportParameters": [{"parameters": _export_parameters(size)}],
    }
    result = sp.export.export_project_textures(config)
    if result.status != sp.export.ExportStatus.Success:
        raise BridgeError(tr("Base Color export failed: {}").format(result.message))
    for files in result.textures.values():
        for path in files:
            return path
    raise BridgeError(tr("The Base Color export produced no file."))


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

def start_uv_paintover(krita_path, port, size=None):
    """Prépare la session et ouvre Krita. Renvoie le chemin du fichier .ora.

    ``size`` : plus grand côté du document Krita (2048, 4096, 8192...) ou None pour garder la
    résolution du texture set. Painter réduit ensuite le calque à la résolution du texture set."""
    check_ready(krita_path)

    stack = sp.textureset.get_active_stack()
    texture_set, root_path = _stack_root_path(stack)
    if texture_set.has_uv_tiles():
        raise BridgeError(tr("UDIMs are not supported by the UV paint-over yet."))
    if not stack.has_channel(sp.textureset.ChannelType.BaseColor):
        raise BridgeError(tr("Texture set '{}' has no Base Color channel.").format(root_path))

    session, session_dir = new_session("uv", port)
    sp.logging.info("[Krita Bridge] Exporting the Base Color ({})...".format(root_path))
    base_path = _export_basecolor(root_path, session_dir, size)
    base_img = QImage(base_path)
    if base_img.isNull():
        raise BridgeError(tr("Could not read back {}").format(base_path))
    width, height = base_img.width(), base_img.height()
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
    tree = [
        {"type": "group", "name": PAINT_GROUP_NAME, "pass_through": True, "children": [
            {"type": "layer", "name": "Paint 1", "png": empty_png, "selected": True},
        ]},
        {"type": "layer", "name": "UV Guide", "png": _png_bytes(uv_img), "opacity": UV_LINE_OPACITY},
        {"type": "layer", "name": "Base Color (Painter)", "png": base_png},
    ]
    thumb = base_img.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
    ora_path = os.path.join(session_dir, "uv_paintover_{}.ora".format(safe_name(str(texture_set.name))))
    ora.write_ora(ora_path, width, height, tree, base_png, _png_bytes(thumb))

    session.update({
        "texture_set": str(texture_set.name),
        "stack": stack.name(),
        "width": width,
        "height": height,
        # Calques de référence : tout le reste du document est envoyé à Painter.
        "reference_layers": ["UV Guide", "Base Color (Painter)"],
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
    if not any(alpha_bytes):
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


def _apply(session, image_path, mask_path=None):
    apply_texture(session["session_id"], session["session_id"], session["texture_set"],
                  session.get("stack", ""), session["width"], session["height"], image_path,
                  LAYER_NAME, mask_path=mask_path)


def _stored_layers():
    """Calques créés par le plugin dans ce projet : {clé: {"layer", "mask_fill", "blend"}}."""
    try:
        return sp.project.Metadata(METADATA_CONTEXT).get("layers") or {}
    except Exception:  # pylint: disable=broad-except
        return {}


def layer_exists(layer_key):
    return _find_node(_stored_layers().get(layer_key, {}).get("layer")) is not None


def delete_layers(layer_keys):
    """Supprime des calques créés par le plugin (jamais ceux de l'utilisateur)."""
    layers = _stored_layers()
    with sp.layerstack.ScopedModification("Krita Paint Over"):
        for key in layer_keys:
            node = _find_node(layers.pop(key, {}).get("layer"))
            if node is not None:
                sp.layerstack.delete_node(node)
    sp.project.Metadata(METADATA_CONTEXT).set("layers", layers)


def apply_texture(session_id, layer_key, texture_set_name, stack_name, width, height, image_path,
                  layer_name, mask_path=None, blend_mode="Normal", file_suffix=""):
    """Applique une image RGBA (espace UV) en fill layer Base Color + masque.

    ``layer_key`` identifie le calque à mettre à jour lors des envois suivants.
    ``blend_mode`` : nom d'un ``BlendingMode`` de Painter. ``file_suffix`` distingue les images
    de plusieurs calques envoyés dans la même seconde.
    """
    session_dir = os.path.join(SESSIONS_ROOT, session_id)
    stamp = time.strftime("%H%M%S") + file_suffix
    color, mask = _split_color_and_mask(image_path, width, height, mask_path)
    safe_ts = safe_name(texture_set_name)
    color_path = os.path.join(session_dir, "return_color_{}_{}.png".format(safe_ts, stamp))
    mask_path = os.path.join(session_dir, "return_mask_{}_{}.png".format(safe_ts, stamp))
    save_png(color, color_path)
    save_png(mask, mask_path)

    base_name = "KritaPaintOver_{}_{}".format(safe_ts, session_id)
    color_res = sp.resource.import_project_resource(
        color_path, sp.resource.Usage.TEXTURE, base_name + "_color_" + stamp, "krita_bridge")
    mask_res = sp.resource.import_project_resource(
        mask_path, sp.resource.Usage.TEXTURE, base_name + "_mask_" + stamp, "krita_bridge")
    _set_layer(layer_key, texture_set_name, stack_name, layer_name, color_res, mask_res, blend_mode)


def _set_layer(layer_key, texture_set_name, stack_name, layer_name, color_res, mask_res, blend_mode="Normal"):
    """Crée ou met à jour le fill layer ``layer_key`` avec ces deux ressources."""
    layers = _stored_layers()
    entry = layers.get(layer_key, {})
    layer = _find_node(entry.get("layer"))
    mask_fill = _find_node(entry.get("mask_fill"))

    base_color = sp.textureset.ChannelType.BaseColor
    with sp.layerstack.ScopedModification("Krita Paint Over"):
        if layer is None or mask_fill is None:
            if layer is not None:
                sp.layerstack.delete_node(layer)
            stack = sp.textureset.Stack.from_name(texture_set_name, stack_name)
            layer = sp.layerstack.insert_fill(sp.layerstack.InsertPosition.from_textureset_stack(stack))
            layer.set_name(layer_name)
            layer.active_channels = {base_color}
            layer.add_mask(sp.layerstack.MaskBackground.Black)
            mask_fill = sp.layerstack.insert_fill(
                sp.layerstack.InsertPosition.inside_node(layer, sp.layerstack.NodeStack.Mask))
            mask_fill.set_name("Krita alpha")
            entry = {}
        # Seulement si le mode change dans Krita : un réglage fait à la main dans Painter est gardé.
        if entry.get("blend", "Normal") != blend_mode:
            layer.set_blending_mode(getattr(sp.layerstack.BlendingMode, blend_mode), base_color)
            layer.set_name(layer_name)
        layer.set_source(base_color, color_res.identifier())
        mask_fill.set_source(None, mask_res.identifier())

    layers[layer_key] = {"layer": int(layer.uid()), "mask_fill": int(mask_fill.uid()),
                         "blend": blend_mode}
    sp.project.Metadata(METADATA_CONTEXT).set("layers", layers)


def handle_return(message):
    """Callback du serveur TCP pour ``action == "apply_uv_paintover"``."""
    session = session_for_message(message, "uv")
    image_path = checked_image(message.get("image"), session)
    mask_path = checked_image(message["mask"], session) if message.get("mask") else None
    _pending_live.pop(session["session_id"], None)  # cet envoi remplace l'aperçu en attente

    if sp.project.is_busy():
        sp.project.execute_when_not_busy(lambda: _apply_logged(session, image_path, mask_path))
        return tr("Painter is busy: the paint-over will be applied as soon as possible.")
    _apply(session, image_path, mask_path)
    return tr("Paint-over applied to '{}'.").format(session["texture_set"])


def _apply_logged(session, image_path, mask_path=None):
    try:
        _apply(session, image_path, mask_path)
        sp.logging.info("[Krita Bridge] Paint-over applied (deferred).")
    except Exception as exc:  # pylint: disable=broad-except
        sp.logging.error("[Krita Bridge] Deferred paint-over failed: {}".format(exc))


# --------------------------------------------------------------------------- mode Live

def handle_live(message):
    """Callback du serveur TCP pour ``action == "live_uv_paintover"`` : aperçu réduit, après chaque trait."""
    session = session_for_message(message, "uv")
    images = checked_image(message.get("image"), session), checked_image(message.get("mask"), session)
    session_id = session["session_id"]
    if sp.project.is_busy():
        # Seul le dernier aperçu compte : une seule application en attente par session.
        if session_id not in _pending_live:
            sp.project.execute_when_not_busy(lambda: _apply_pending_live(session_id))
        _pending_live[session_id] = (session, *images)
        return tr("Painter is busy: the paint-over will be applied as soon as possible.")
    _pending_live.pop(session_id, None)
    _apply_live(session, *images)
    return tr("Paint-over applied to '{}'.").format(session["texture_set"])


def _apply_pending_live(session_id):
    pending = _pending_live.pop(session_id, None)
    if pending is None:
        return
    try:
        _apply_live(*pending)
    except Exception as exc:  # pylint: disable=broad-except
        sp.logging.error("[Krita Bridge] Deferred live preview failed: {}".format(exc))


def _apply_live(session, image_path, mask_path):
    """Importe les images telles quelles, comme ressources de session : elles n'alourdissent pas le
    projet. L'envoi normal (Ctrl+S ou fin du Live) les remplace par des ressources du projet."""
    start = time.perf_counter()
    name = os.path.splitext(os.path.basename(image_path))[0]
    resources = [sp.resource.import_session_resource(path, sp.resource.Usage.TEXTURE, name + suffix, "krita_bridge")
                 for path, suffix in ((image_path, "_color"), (mask_path, "_mask"))]
    imported = time.perf_counter()
    _set_layer(session["session_id"], session["texture_set"], session.get("stack", ""), LAYER_NAME, *resources)
    sp.logging.info("[Krita Bridge] Live preview: import {:.0f} ms, layer {:.0f} ms.".format(
        (imported - start) * 1000, (time.perf_counter() - imported) * 1000))
