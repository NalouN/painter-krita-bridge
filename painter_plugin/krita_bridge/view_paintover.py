"""Bouton 2 : paint over sur une capture de la vue 3D, puis reprojection dans les UV."""
import json
import math
import os
import secrets
import shutil
import sys
import time

import shiboken6
from PySide6.QtCore import QLineF, QPoint, QProcess, QRect, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen, QSurface
from PySide6.QtWidgets import QDockWidget, QWidget

import substance_painter as sp

from . import blend_modes, obj_uv, ora
from .texts import tr
from .uv_paintover import (BridgeError, PAINT_GROUP_NAME, SESSIONS_ROOT, _empty_image,
                           _export_mesh_obj, _png_bytes, apply_texture, delete_layers, layer_exists,
                           load_session)

LAYER_NAME = "Krita View Paint Over"
CHECK_COLOR = QColor(255, 60, 200)
WIRE_COLOR = QColor(80, 255, 140)
WIRE_ZBUFFER_MAX = 900  # taille max (px) du z-buffer servant à cacher les arêtes masquées

# Classes Qt susceptibles d'héberger le rendu 3D (Vulkan / OpenGL / QML).
VIEWPORT_CLASSES = ("QWindowContainer", "QOpenGLWidget", "QQuickWidget", "QVulkanWindow")
VIEWPORT_NAME_HINTS = ("viewport", "view3d", "3dview", "renderview", "scene")

MAX_PROJECTION_SIZE = 8192
MAX_DOCUMENT_SIZE = 8192  # plus grand côté du document Krita en vue 3D
VIEW_SCALES = [(tr("1x (screen)"), 1), ("2x", 2), ("3x", 3), ("4x", 4)]
DEFAULT_VIEW_SCALE = 2

_mesh_cache = {}


def _pow2_at_least(value):
    return float(2 ** max(0, math.ceil(math.log2(max(value, 1.0)) - 1e-6)))


def _res_label(size):
    size = int(size)
    return "{}K".format(size // 1024) if size >= 1024 else str(size)


def projection_scale():
    """Facteur de résolution de la projection par rapport au texture set (réglage, 2 par défaut)."""
    try:
        return max(1.0, float(QSettings("KritaBridge", "SubstancePainter").value("projection_scale", 2)))
    except (TypeError, ValueError):
        return 2.0


def _np():
    """numpy de Painter s'il y en a un, sinon celui posé par l'installeur dans ``_vendor``."""
    vendor = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vendor")
    if os.path.isdir(vendor) and vendor not in sys.path:
        sys.path.append(vendor)  # à la fin : un numpy déjà installé reste prioritaire
    try:
        import numpy  # pylint: disable=import-outside-toplevel
    except ImportError as exc:
        raise BridgeError(
            tr("numpy is not installed for Painter, and the 3D view needs it. Close Painter and Krita, "
               "then run Install.bat again.")) from exc
    return numpy


# --------------------------------------------------------------------------- capture

def _describe(w):
    return "{} '{}' ({}) {}x{}".format(type(w).__name__, w.objectName(), w.metaObject().className(),
                                      w.width(), w.height())


def _alive(w):
    try:
        return shiboken6.isValid(w)
    except Exception:  # pylint: disable=broad-except
        return False


def _in_dock(w):
    parent = w.parentWidget()
    while parent is not None:
        if isinstance(parent, QDockWidget):
            return True
        parent = parent.parentWidget()
    return False


def _central_children(central, depth=2):
    """Description des enfants de la zone centrale (diagnostic, pour le log)."""
    out = []
    if central is None or not _alive(central):
        return out

    def walk(w, level):
        for child in w.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            try:
                if not _alive(child) or not child.isVisible():
                    continue
                pos = child.mapTo(central, QPoint(0, 0))
                out.append("{}[center] {} @({},{})".format("  " * level, _describe(child), pos.x(), pos.y()))
                if level + 1 < depth:
                    walk(child, level + 1)
            except RuntimeError:
                continue

    walk(central, 0)
    return out[:40]


def find_viewport_rect():
    """Cherche la zone écran de la vue 3D.

    Renvoie ``(rect global, description, candidats)``. On ne garde aucune référence vers les
    widgets : Painter en crée et détruit en permanence, une référence Python peut devenir invalide.
    """
    main = sp.ui.get_main_window()
    central = main.centralWidget()
    central_rect = None
    if central is not None and _alive(central):
        central_rect = QRect(central.mapToGlobal(QPoint(0, 0)), central.size())

    candidates = []
    rejected = []
    for w in main.findChildren(QWidget):
        try:
            if not _alive(w) or not w.isVisible() or w.width() < 200 or w.height() < 150:
                continue
            cls = type(w).__name__
            meta = w.metaObject().className()
            name = w.objectName().lower()
            score = 0
            if cls in VIEWPORT_CLASSES or meta in VIEWPORT_CLASSES:
                score += 2
            if any(h in name for h in VIEWPORT_NAME_HINTS) or "viewport" in meta.lower():
                score += 1
            if not score:
                continue
            rect = QRect(w.mapToGlobal(QPoint(0, 0)), w.size())
            # Le viewport est au centre de la fenêtre, jamais dans un panneau ancré (Properties,
            # Layers, Shelf... qui sont aussi des rendus QML).
            if _in_dock(w) or (central_rect is not None and not central_rect.contains(rect.center())):
                rejected.append("{} (panel, skipped)".format(_describe(w)))
                continue
            candidates.append((w.width() * w.height(), score, rect, _describe(w)))
        except RuntimeError:
            continue  # widget détruit pendant le parcours

    # Le rendu 3D (Vulkan / OpenGL) est souvent une fenêtre native intégrée, invisible pour
    # findChildren(QWidget) : on parcourt aussi les QWindow.
    main_handle = main.windowHandle()
    gpu_surfaces = {QSurface.SurfaceType.OpenGLSurface, QSurface.SurfaceType.VulkanSurface}
    if hasattr(QSurface.SurfaceType, "Direct3DSurface"):
        gpu_surfaces.add(QSurface.SurfaceType.Direct3DSurface)
    for win in QGuiApplication.allWindows():
        try:
            if win == main_handle or not win.isVisible() or win.width() < 200 or win.height() < 150:
                continue
            if win.metaObject().className() == "QWidgetWindow":
                continue  # fenêtre native d'un widget, déjà examiné plus haut
            if central_rect is None:
                continue
            rect = QRect(win.mapToGlobal(QPoint(0, 0)), win.size())
            desc = "QWindow {} '{}' surface={} {}x{}".format(
                win.metaObject().className(), win.objectName(), win.surfaceType().name,
                win.width(), win.height())
            if central_rect is not None and not central_rect.contains(rect.center()):
                rejected.append(desc + " (outside the central area, skipped)")
                continue
            score = 3 if win.surfaceType() in gpu_surfaces else 1
            candidates.append((win.width() * win.height(), score, rect, desc))
        except RuntimeError:
            continue

    # Le meilleur score (rendu GPU) puis le plus grand de la zone centrale est la vue 3D.
    candidates.sort(key=lambda c: (-c[1], -c[0]))
    log = ["{} score={}".format(c[3], c[1]) for c in candidates[:8]] + rejected[:8]
    log += _central_children(central)
    if not candidates:
        if central_rect is None:
            raise BridgeError(tr("3D view not found."))
        rect, trimmed = _strip_toolbars(central, central_rect)
        desc = "(no candidate, using the central widget, bars removed: {}) {}".format(
            ", ".join(trimmed) or "none", _describe(central))
        return rect, desc, [desc] + log
    return candidates[0][2], candidates[0][3], log


def _strip_toolbars(central, rect):
    """Retire de ``rect`` les barres collées aux bords de la zone centrale (barre d'outils du
    viewport, barre d'état...). Renvoie (rect réduit, descriptions des barres retirées)."""
    top, bottom, left, right = 0, 0, 0, 0
    trimmed = []
    w, h = central.width(), central.height()
    for child in central.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
        try:
            if not _alive(child) or not child.isVisible():
                continue
            g = child.geometry()
            if g.width() >= 0.8 * w and g.height() < 0.15 * h:
                if g.top() <= 2:
                    top = max(top, g.bottom() + 1)
                elif g.bottom() >= h - 3:
                    bottom = max(bottom, h - g.top())
                else:
                    continue
            elif g.height() >= 0.8 * h and g.width() < 0.15 * w:
                if g.left() <= 2:
                    left = max(left, g.right() + 1)
                elif g.right() >= w - 3:
                    right = max(right, w - g.left())
                else:
                    continue
            else:
                continue
            trimmed.append(_describe(child))
        except RuntimeError:
            continue
    return rect.adjusted(left, top, -right, -bottom), trimmed


def capture_rect(rect):
    """Capture une zone de l'écran (fonctionne aussi pour un rendu Vulkan / OpenGL)."""
    screen = QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()
    geo = screen.geometry()
    pixmap = screen.grabWindow(0, rect.x() - geo.x(), rect.y() - geo.y(), rect.width(), rect.height())
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    if image.isNull() or image.width() == 0:
        raise BridgeError(tr("Could not capture the 3D view."))
    expected = rect.width() / float(rect.height())
    got = image.width() / float(image.height())
    if abs(got - expected) > 0.01 * expected:
        sp.logging.warning("[Krita Bridge] Truncated capture ({}x{} instead of {}x{} logical): does the 3D "
                           "view extend past the screen?".format(
                               image.width(), image.height(), rect.width(), rect.height()))
    return image


# Painter n'accepte pas plus pour un texture set (le 8K n'existe qu'à l'export).
MAX_TEXTURE_SET_SIZE = 4096


def _raise_resolutions(size):
    """Passe les texture sets plus petits que ``size`` (plus grand côté) à ``size``.
    Renvoie [(texture set, résolution d'origine)] (TextureSet n'est pas forcément hachable).
    Un texture set que Painter refuse d'agrandir garde sa résolution : la capture a lieu quand même."""
    size = min(size, MAX_TEXTURE_SET_SIZE)
    changed = []
    for ts in sp.textureset.all_texture_sets():
        if ts.has_uv_tiles():
            continue
        res = ts.get_resolution()
        longest = max(res.width, res.height)
        if longest < size:
            factor = int(size // longest)
            try:
                ts.set_resolution(sp.textureset.Resolution(res.width * factor, res.height * factor))
            except Exception as exc:  # pylint: disable=broad-except
                sp.logging.warning("[Krita Bridge] '{}' stays at {} for the capture: {}".format(
                    str(ts.name), _res_label(longest), exc))
                continue
            changed.append((ts, res))
    return changed


def _restore_resolutions(changed):
    for ts, res in changed:
        try:
            ts.set_resolution(res)
        except Exception as exc:  # pylint: disable=broad-except
            sp.logging.error("[Krita Bridge] Could not restore '{}' to {}x{}: {}. Set it back by hand "
                             "(Texture Set Settings > Size).".format(
                                 str(ts.name), res.width, res.height, exc))


def _sharpness(image):
    """Netteté d'une capture : énergie moyenne des différences entre pixels voisins (gris).
    Monte quand une texture plus fine s'affiche dans le viewport."""
    np = _np()
    small = image.convertToFormat(QImage.Format.Format_Grayscale8)
    h, w, bpl = small.height(), small.width(), small.bytesPerLine()
    a = np.frombuffer(small.constBits(), dtype=np.uint8, count=h * bpl).reshape(h, bpl)[:, :w]
    a = a.astype(np.float32)
    return float(np.abs(np.diff(a, axis=0)).mean() + np.abs(np.diff(a, axis=1)).mean())


class _DeferredCapture:
    """Capture la vue 3D après un passage temporaire des texture sets en haute résolution.

    Painter recalcule les textures dans sa propre boucle d'événements, par étapes, et ne signale
    pas la fin du recalcul : on rend la main, puis on compare des captures successives. On attend
    que le viewport ait changé, puis qu'il ne change plus pendant ``STABLE_S`` secondes.
    La netteté de chaque image est journalisée pour vérifier que la texture fine est arrivée.
    """
    STEP_MS = 400
    MIN_WAIT_S = 3.0
    STABLE_S = 2.0
    NO_CHANGE_S = 12.0   # le viewport n'a pas bougé : la texture était peut-être déjà nette
    TIMEOUT_S = 45.0

    def __init__(self, rect, changed, reference, on_capture):
        self.rect, self.changed, self.on_capture = rect, changed, on_capture
        self.reference = reference
        self.previous = reference
        self.seen_change = False
        self.last_change = time.time()
        self.start = time.time()
        self.trace = ["0.0s:{:.2f}".format(_sharpness(reference))]
        self.timer = QTimer()
        self.timer.setInterval(self.STEP_MS)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self):
        try:
            current = capture_rect(self.rect)
        except Exception as exc:  # pylint: disable=broad-except
            self._finish(None, exc)
            return
        now = time.time()
        elapsed = now - self.start
        if current != self.previous:
            self.seen_change = True
            self.last_change = now
            self.previous = current
            self.trace.append("{:.1f}s:{:.2f}".format(elapsed, _sharpness(current)))
        if not self.seen_change:
            if elapsed > self.NO_CHANGE_S:
                sp.logging.warning("[Krita Bridge] The viewport did not change after switching to high "
                                   "resolution: capturing as is.")
                self._finish(current, None)
            return
        if elapsed >= self.MIN_WAIT_S and now - self.last_change >= self.STABLE_S:
            sp.logging.info("[Krita Bridge] Viewport stable after {:.1f}s (sharpness: {}).".format(
                elapsed, " ".join(self.trace)))
            self._finish(current, None)
        elif elapsed > self.TIMEOUT_S:
            sp.logging.warning("[Krita Bridge] The viewport is still changing after {:.0f}s: capturing "
                               "anyway (sharpness: {}).".format(elapsed, " ".join(self.trace)))
            self._finish(current, None)

    def _finish(self, capture, error):
        global _pending_capture  # pylint: disable=global-statement
        self.timer.stop()
        _pending_capture = None
        _restore_resolutions(self.changed)
        self.on_capture(capture, error)


_pending_capture = None


def cancel_pending_capture():
    """Arrêt du plugin pendant une capture différée : remet les résolutions d'origine."""
    global _pending_capture  # pylint: disable=global-statement
    if _pending_capture is not None:
        _pending_capture.timer.stop()
        _restore_resolutions(_pending_capture.changed)
        _pending_capture = None


def camera_dict(width, height):
    cam = sp.display.Camera.get_default_camera()
    perspective = cam.projection_type == sp.display.CameraProjectionType.Perspective
    fov = float(cam.field_of_view)
    focal = float(cam.focal_length)
    settings = QSettings("KritaBridge", "SubstancePainter")
    return {
        "position": [float(v) for v in cam.position],
        "rotation": [float(v) for v in cam.rotation],
        "field_of_view": fov,
        "focal_length": focal,
        "sensor_mm": 2.0 * focal * math.tan(math.radians(fov) * 0.5),
        "orthographic_height": float(cam.orthographic_height),
        "perspective": perspective,
        "width": width,
        "height": height,
        "euler_order": settings.value("euler_order", "ZYX"),
        "fov_axis": settings.value("fov_axis", "vertical"),
    }


# --------------------------------------------------------------------------- mesh

def load_scene_mesh(obj_path):
    """Charge l'OBJ exporté et l'aligne sur l'espace scène de Painter. Résultat mis en cache."""
    from . import reproject  # pylint: disable=import-outside-toplevel
    key = (obj_path, os.path.getmtime(obj_path))
    if key in _mesh_cache:
        return _mesh_cache[key]
    raw = obj_uv.read_mesh(obj_path)
    if not raw["tris"]:
        raise BridgeError(tr("The exported mesh has no faces."))
    bbox = sp.project.get_scene_bounding_box()
    scale, offset, mismatch = reproject.scene_alignment(raw["positions"], bbox.center, bbox.dimensions)
    if mismatch > 0.02:
        sp.logging.warning("[Krita Bridge] The exported OBJ does not match the scene bounding box (off by "
                           "{:.1%}): the projection may be shifted.".format(mismatch))
    mesh = reproject.Mesh(raw, scale, offset)
    result = (mesh, {"scale": scale, "offset": offset, "mismatch": mismatch,
                     "radius": float(bbox.radius)})
    _mesh_cache.clear()
    _mesh_cache[key] = result
    return result


def _texture_targets(mesh):
    """Associe chaque texture set Painter (sans UDIM) à ses index de matériaux dans l'OBJ."""
    targets = []
    all_sets = sp.textureset.all_texture_sets()
    for ts in all_sets:
        names = {str(ts.name)}
        try:
            names.add(str(ts.original_name))
        except Exception:  # pylint: disable=broad-except
            pass
        idx = [i for i, m in enumerate(mesh.materials) if m in names]
        if not idx and len(all_sets) == 1:
            idx = list(range(len(mesh.materials)))
        if not idx:
            sp.logging.warning("[Krita Bridge] Texture set '{}' missing from the OBJ, skipped.".format(str(ts.name)))
            continue
        if ts.has_uv_tiles():
            sp.logging.warning("[Krita Bridge] Texture set '{}' uses UDIMs, skipped.".format(str(ts.name)))
            continue
        res = ts.get_resolution()
        targets.append({"texture_set": str(ts.name), "stack": "", "materials": idx,
                        "width": res.width, "height": res.height})
    return targets


# --------------------------------------------------------------------------- lancement

def _lines_image(segments, width, height, color, pen_width):
    img = _empty_image(width, height)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(color)
    pen.setWidthF(pen_width)
    painter.setPen(pen)
    lines = [QLineF(float(e[0]), float(e[1]), float(e[2]), float(e[3])) for e in segments]
    for i in range(0, len(lines), 20000):
        painter.drawLines(lines[i:i + 20000])
    painter.end()
    return img


def _line_width(base, scale):
    """Épaisseur de trait : un peu plus épaisse quand le document est agrandi."""
    return base * max(1.0, scale * 0.75)


def _silhouette_image(mesh, cam, width, height, scale=1.0):
    from . import reproject  # pylint: disable=import-outside-toplevel
    return _lines_image(reproject.silhouette_edges(mesh, cam), width, height, CHECK_COLOR,
                        _line_width(1.5, scale))


def _wireframe_image(mesh, cam, cam_info, width, height, radius, scale=1.0):
    """Fil de fer des arêtes visibles. Le z-buffer est calculé à basse résolution (rapide)."""
    from . import reproject  # pylint: disable=import-outside-toplevel
    factor = min(1.0, WIRE_ZBUFFER_MAX / float(max(width, height)))
    zcam = reproject.CameraModel.from_dict(cam_info, width=max(1, int(width * factor)),
                                           height=max(1, int(height * factor)))
    zbuf, _ = reproject.build_zbuffer(mesh, zcam)
    segments = reproject.wireframe_edges(mesh, cam, zcam, zbuf, radius)
    return _lines_image(segments, width, height, WIRE_COLOR, _line_width(1.0, scale))


def start_view_paintover(krita_path, port, scale=1, capture_size=None, on_done=None):
    """``scale`` : agrandissement du document Krita par rapport au viewport (1, 2, 3, 4).
    La capture est agrandie comme référence ; on peint ainsi plus finement que l'écran.
    ``capture_size`` : résolution (plus grand côté) des texture sets pendant la capture, remise
    ensuite comme avant ; None : résolution actuelle.

    Renvoie le chemin du .ora. Si les texture sets doivent changer de résolution, la capture
    est différée (Painter doit recalculer) : renvoie None et appelle ``on_done(ora_path, erreur)``
    plus tard."""
    global _pending_capture  # pylint: disable=global-statement
    _np()
    if not sp.project.is_open():
        raise BridgeError(tr("No project is open."))
    if not krita_path or not os.path.isfile(krita_path):
        raise BridgeError(tr("Invalid path to Krita: {}").format(krita_path))
    if _pending_capture is not None:
        raise BridgeError(tr("A capture is already in progress."))

    rect, viewport_desc, candidates = find_viewport_rect()
    sp.logging.info("[Krita Bridge] 3D view candidates:\n"
                    "  " + "\n  ".join(candidates))
    session_args = (krita_path, port, scale, rect, viewport_desc)
    if capture_size and on_done is not None:
        reference = capture_rect(rect)
        changed = _raise_resolutions(capture_size)
        if changed:
            sp.logging.info("[Krita Bridge] Texture sets temporarily switched to {} for the capture: {}".format(
                _res_label(capture_size), ", ".join(str(ts.name) for ts, _ in changed)))

            def on_capture(capture, error):
                if error is None:
                    try:
                        on_done(_build_view_session(*session_args, capture), None)
                        return
                    except Exception as exc:  # pylint: disable=broad-except
                        error = exc
                on_done(None, error)

            try:
                _pending_capture = _DeferredCapture(rect, changed, reference, on_capture)
            except Exception:
                _restore_resolutions(changed)
                raise
            return None
    return _build_view_session(*session_args, capture_rect(rect))


def _build_view_session(krita_path, port, scale, rect, viewport_desc, capture):
    """Suite de ``start_view_paintover`` une fois la capture faite."""
    from . import reproject  # pylint: disable=import-outside-toplevel
    capture_w, capture_h = capture.width(), capture.height()
    scale = max(1.0, min(float(scale), MAX_DOCUMENT_SIZE / float(max(capture_w, capture_h))))
    width, height = int(round(capture_w * scale)), int(round(capture_h * scale))
    if (width, height) != (capture_w, capture_h):
        capture = capture.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
    cam_info = camera_dict(width, height)
    # Le z-buffer du retour reste à la taille de la capture : la précision de l'occlusion n'a
    # pas besoin de plus, et le calcul reste rapide.
    cam_info["zbuffer_size"] = [capture_w, capture_h]
    cam_info["document_scale"] = scale
    sp.logging.info("[Krita Bridge] Camera: {}".format(json.dumps(cam_info)))

    session_id = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    session_dir = os.path.join(SESSIONS_ROOT, session_id)
    os.makedirs(session_dir, exist_ok=True)

    obj_src = _export_mesh_obj()
    obj_path = os.path.join(session_dir, "mesh.obj")
    shutil.copyfile(obj_src, obj_path)
    mesh, align = load_scene_mesh(obj_path)
    targets = _texture_targets(mesh)
    if not targets:
        raise BridgeError(tr("No compatible texture set found (UDIMs are not supported)."))

    # Vue orthographique : la hauteur donnée par Painter est relative au rayon de la scène.
    cam_info["orthographic_scale"] = float(align["radius"])
    cam = reproject.CameraModel.from_dict(cam_info)
    check = _silhouette_image(mesh, cam, width, height, scale)
    t0 = time.time()
    wire = _wireframe_image(mesh, cam, cam_info, width, height, align["radius"], scale)
    sp.logging.info("[Krita Bridge] Wireframe computed in {:.1f}s".format(time.time() - t0))

    capture_png = _png_bytes(capture)
    tree = [
        {"type": "group", "name": PAINT_GROUP_NAME, "pass_through": True, "children": [
            {"type": "layer", "name": "Paint 1", "png": _png_bytes(_empty_image(1, 1)),
             "selected": True},
        ]},
        {"type": "layer", "name": tr("Mesh (visible edges)"), "png": _png_bytes(wire), "opacity": 0.45},
        {"type": "layer", "name": tr("Alignment check"), "png": _png_bytes(check), "opacity": 0.6},
        {"type": "layer", "name": tr("3D View (Painter)"), "png": capture_png},
    ]
    thumb = capture.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    ora_path = os.path.join(session_dir, "view_paintover.ora")
    ora.write_ora(ora_path, width, height, tree, capture_png, _png_bytes(thumb))

    session = {
        "version": 1,
        "mode": "view",
        "session_id": session_id,
        "token": secrets.token_hex(16),
        "port": port,
        "paint_group": PAINT_GROUP_NAME,
        # Calques de référence : tout le reste du document est envoyé à Painter.
        "reference_layers": [tr("Mesh (visible edges)"), tr("Alignment check"), tr("3D View (Painter)")],
        "project_uuid": str(sp.project.get_uuid()),
        "camera": cam_info,
        "alignment": align,
        "targets": targets,
        "viewport_widget": viewport_desc,
    }
    with open(os.path.join(session_dir, "session.json"), "w", encoding="utf-8") as f:
        json.dump(session, f, indent=2)

    if not QProcess.startDetached(krita_path, [ora_path]):
        raise BridgeError(tr("Could not start Krita: {}").format(krita_path))
    sp.logging.info("[Krita Bridge] 3D view session {} opened in Krita.".format(session_id))
    return ora_path


# --------------------------------------------------------------------------- retour

def _qimage_to_rgba(np, image, width, height):
    if image.width() != width or image.height() != height:
        image = image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    raw = bytes(image.constBits())[:image.sizeInBytes()]
    arr = np.frombuffer(raw, dtype=np.uint8).reshape(height, image.bytesPerLine())
    return arr[:, :width * 4].reshape(height, width, 4)


def _rgba_to_qimage(rgba):
    h, w = rgba.shape[:2]
    return QImage(rgba.tobytes(), w, h, w * 4, QImage.Format.Format_RGBA8888).copy()


MAX_LAYERS = 64


def _layer_key(session, target, index):
    key = session["session_id"] + "/" + target["texture_set"]
    return key + "#{}".format(index) if index else key


def _apply(session, layers):
    """Projette chaque image de ``layers`` (``[(chemin, mode Krita)]``, de bas en haut) sur les texture
    sets, puis crée ou met à jour un fill layer par image et par texture set."""
    np = _np()
    from . import reproject  # pylint: disable=import-outside-toplevel
    t0 = time.time()
    cam_info = session["camera"]
    session_dir = os.path.join(SESSIONS_ROOT, session["session_id"])
    mesh, align = load_scene_mesh(os.path.join(session_dir, "mesh.obj"))
    if "orthographic_scale" not in cam_info:  # sessions créées avant ce champ
        cam_info = dict(cam_info, orthographic_scale=float(align["radius"]))
    cam = reproject.CameraModel.from_dict(cam_info)
    zsize = cam_info.get("zbuffer_size") or [cam_info["width"], cam_info["height"]]
    zcam = reproject.CameraModel.from_dict(cam_info, width=zsize[0], height=zsize[1])
    zbuf, _ = reproject.build_zbuffer(mesh, zcam)
    pc = cam.to_camera(mesh.positions)
    factor = projection_scale()

    # Tout projeter avant de toucher au projet : une erreur ne laisse pas un résultat partiel.
    projected = {}  # numéro du texture set -> [(numéro de calque, chemin, largeur, hauteur, mode)]
    ideals, unknown = {}, set()
    for index, (image_path, krita_mode) in enumerate(layers):
        mode = blend_modes.painter_mode(krita_mode)
        if mode is None:
            unknown.add(krita_mode)
            mode = "Normal"
        paint = _qimage_to_rgba(np, QImage(image_path), cam_info["width"], cam_info["height"])
        if not paint[..., 3].any():
            continue
        for t_index, target in enumerate(session["targets"]):
            # Projection plus fine que le texture set : Painter réduit proprement, et le détail est
            # conservé si on augmente ensuite la résolution du texture set.
            needed = reproject.required_scale(mesh, cam, pc, paint, target["materials"],
                                              target["width"], target["height"])
            scale = _pow2_at_least(max(factor, needed))
            proj_w = min(int(target["width"] * scale), MAX_PROJECTION_SIZE)
            proj_h = min(int(target["height"] * scale), MAX_PROJECTION_SIZE)
            out = reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, target["materials"],
                                            proj_w, proj_h, align["radius"], zbuf_cam=zcam)
            if not out[..., 3].any():
                continue
            safe = "".join(c if c.isalnum() else "_" for c in target["texture_set"])
            uv_path = os.path.join(session_dir, "projected_{}_{}.png".format(safe, index))
            _rgba_to_qimage(out).save(uv_path, "PNG")
            projected.setdefault(t_index, []).append((index, uv_path, proj_w, proj_h, mode))
            ideals[t_index] = max(ideals.get(t_index, 0), min(
                _pow2_at_least(target["width"] * needed), MAX_PROJECTION_SIZE))
    if not projected:
        raise BridgeError(tr("The paint-over does not touch any visible surface of the mesh."))

    applied = []
    for t_index, target in enumerate(session["targets"]):
        items = projected.get(t_index, [])
        existing = [i for i in range(MAX_LAYERS) if layer_exists(_layer_key(session, target, i))]
        stale = blend_modes.layers_to_delete(existing, [item[0] for item in items])
        if stale:
            delete_layers([_layer_key(session, target, i) for i in sorted(stale)])
        if not items:
            continue
        for index, uv_path, proj_w, proj_h, mode in items:
            name = LAYER_NAME if mode == "Normal" else "{} ({})".format(LAYER_NAME, mode)
            apply_texture(session["session_id"], _layer_key(session, target, index),
                          target["texture_set"], target["stack"], proj_w, proj_h, uv_path, name,
                          blend_mode=mode, file_suffix="_{}".format(index))
        label = target["texture_set"]
        modes = [item[4] for item in items if item[4] != "Normal"]
        if modes:
            label += " [{}]".format(", ".join(modes))
        proj_w, ideal = max(item[2] for item in items), ideals[t_index]
        if ideal > target["width"] and target["width"] < MAX_TEXTURE_SET_SIZE:
            label += tr(" (projected at {}, switch the texture set to {} to see more detail)").format(
                _res_label(proj_w), _res_label(min(ideal, MAX_TEXTURE_SET_SIZE)))
        elif ideal > target["width"]:
            label += tr(" (projected at {}, export at {} to keep all the detail)").format(
                _res_label(proj_w), _res_label(ideal))
        applied.append(label)
    sp.logging.info("[Krita Bridge] Projection done in {:.1f}s on: {}".format(
        time.time() - t0, ", ".join(applied)))
    message = tr("Projection applied to: {}.").format(", ".join(applied))
    if unknown:
        warning = tr("Blending mode with no equivalent in Painter, applied as Normal: {}.").format(
            ", ".join(sorted(unknown)))
        sp.logging.warning("[Krita Bridge] " + warning)
        message += " " + warning
    return message


def _message_layers(message, session_dir):
    """Images du message, chemins contrôlés : ``layers`` ou, à défaut, la seule ``image``."""
    raw = message.get("layers") or [{"image": message.get("image", ""), "blend": "normal"}]
    if not isinstance(raw, list) or len(raw) > MAX_LAYERS or not all(isinstance(e, dict) for e in raw):
        raise BridgeError(tr("Invalid layer list (at most {} layers with a blending mode).").format(
            MAX_LAYERS))
    layers = []
    for entry in raw:
        path = os.path.abspath(str(entry.get("image", "")))
        if os.path.dirname(path) != session_dir or not os.path.isfile(path):
            raise BridgeError(tr("Image path rejected: {}").format(path))
        layers.append((path, str(entry.get("blend", "normal"))))
    return layers


def handle_return(message):
    """Callback du serveur TCP pour ``action == "apply_view_paintover"``."""
    session = load_session(message.get("session_id"))
    if session.get("mode") != "view":
        raise BridgeError(tr("This session is not a 3D view session."))
    if message.get("token") != session.get("token"):
        raise BridgeError(tr("Invalid session token."))
    if not sp.project.is_open() or str(sp.project.get_uuid()) != session.get("project_uuid"):
        raise BridgeError(tr("This session's Painter project is no longer open."))

    session_dir = os.path.abspath(os.path.join(SESSIONS_ROOT, session["session_id"]))
    layers = _message_layers(message, session_dir)

    if sp.project.is_busy():
        def deferred():
            try:
                _apply(session, layers)
            except Exception as exc:  # pylint: disable=broad-except
                sp.logging.error("[Krita Bridge] Deferred projection failed: {}".format(exc))
        sp.project.execute_when_not_busy(deferred)
        return tr("Painter is busy: the projection will run as soon as possible.")
    return _apply(session, layers)
