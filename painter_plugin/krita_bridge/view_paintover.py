"""Bouton 2 : paint over sur une capture de la vue 3D, puis reprojection dans les UV."""
import ctypes
import json
import math
import os
import shutil
import time
from ctypes import wintypes

import shiboken6
from PySide6.QtCore import QLineF, QPoint, QRect, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QGuiApplication, QImage, QPainter, QPen, QSurface
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QDialog, QDockWidget, QPushButton,
                               QToolButton, QWidget)

import substance_painter as sp

from . import blend_modes, obj_uv, ora, orbit, storage
from .texts import tr
from .uv_paintover import (CHANNELS, DEFAULT_CHANNEL, FIX_SIZE, BridgeError, MAX_LAYERS, PAINT_GROUP_NAME,
                           _empty_image, _export_channel, _export_mesh_obj, _png_bytes, apply_texture, check_ready,
                           checked_image, color_fixes, deferred_done, deferred_sends, delete_empty_group,
                           delete_layers, fix_size, layer_exists, load_numpy, message_layers, new_session, open_in_krita, prepare_texture,
                           qimage_to_rgba, run_send, safe_name, save_png, session_for_message)

LAYER_NAME = "Krita View Paint Over"
FIX_INDEX = MAX_LAYERS - 2  # numéros des deux calques « match Krita », toujours au-dessus des autres
CHECK_COLOR = QColor(255, 60, 200)
WIRE_COLOR = QColor(80, 255, 140)
WIRE_ZBUFFER_MAX = 900  # taille max (px) du z-buffer servant à cacher les arêtes masquées

# Classes Qt susceptibles d'héberger le rendu 3D (Vulkan / OpenGL / QML).
VIEWPORT_CLASSES = ("QWindowContainer", "QOpenGLWidget", "QQuickWidget", "QVulkanWindow")
VIEWPORT_NAME_HINTS = ("viewport", "view3d", "3dview", "renderview", "scene")

LAYOUT_SELECTOR, UNDOCK_ACTION = "layout-selector", "Layout3DUndock"  # noms internes dans Painter 12.2
UNDOCK_FAILED = tr("The 3D view could not be undocked. Open it in a window from the layout menu above "
                   "Painter's view.")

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


_logged_windows = []  # fenêtres séparées déjà notées dans le log


def _has_native_child(window_id):
    """Vrai si la fenêtre Windows contient une fenêtre native visible : le rendu 3D ou 2D de Painter."""
    user = ctypes.WinDLL("user32")  # copie privée : d'autres plugins utilisent aussi ctypes
    user.FindWindowExW.restype = wintypes.HWND
    user.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    child = user.FindWindowExW(window_id, None, None, None)
    while child:
        if user.IsWindowVisible(child):
            return True
        child = user.FindWindowExW(window_id, child, None, None)
    return False


def _detached_view():
    """Fenêtre (QWidget) de la vue 3D quand l'utilisateur l'a détachée de Painter, sinon None.

    Sur 12.2, cette fenêtre n'a pas de titre et le rendu la remplit. Les panneaux flottants ont un titre et
    pas de rendu. La vue 2D détachée se reconnaît au nom ``TextureViewer``. On évite les QWindow : lire leur
    parent peut les invalider. Ne pas garder le widget renvoyé."""
    main = sp.ui.get_main_window()
    app_names = ("", QGuiApplication.applicationDisplayName(), QGuiApplication.applicationName())
    skipped = (Qt.WindowType.Popup, Qt.WindowType.ToolTip, Qt.WindowType.SplashScreen)
    described, found = [], []
    for top in QApplication.topLevelWidgets():
        try:
            if (not _alive(top) or top is main or not top.isVisible() or top.width() < 200 or top.height() < 150
                    or isinstance(top, (QDockWidget, QDialog)) or top.windowType() in skipped):
                continue
            title = top.windowTitle().strip()
            if title not in app_names and "Viewport" not in title:
                continue  # panneau flottant
            names = {w.objectName() for w in [top] + top.findChildren(QWidget)}
            rendered = _has_native_child(int(top.winId()))
            described.append("{} title='{}' rendered={} names={}".format(
                _describe(top), title, rendered, sorted(n for n in names if n)[:20]))
            is_3d = "Viewer3D" in names or "3D Viewport" in title
            if not is_3d and ("TextureViewer" in names or "2D Viewport" in title):
                continue
            if is_3d or rendered:
                found.append((is_3d, top))
        except RuntimeError:
            continue  # fenêtre détruite pendant le parcours
    if described != _logged_windows:
        _logged_windows[:] = described
        sp.logging.info("[Krita Bridge] Separate views: {}".format("; ".join(described) or "none"))
    return max(found, key=lambda f: f[0])[1] if found else None


def _is_undock(name, text, data=None):
    # Nom interne d'abord : le texte dépend de la langue de Painter.
    return (name == UNDOCK_ACTION or isinstance(data, str) and data == UNDOCK_ACTION
            or text.replace("&", "").strip() == "Open 3D in window")


def _undock_from(widget, seen):
    """Déclenche l'entrée « Open 3D in window » si ``widget`` la contient. Renvoie True si c'est fait.

    Chaque entrée est lue et déclenchée tout de suite, sans être gardée : PySide invalide les objets
    enfants dès que l'objet Python de leur parent est libéré."""
    is_selector = widget.objectName() == LAYOUT_SELECTOR
    if is_selector:
        seen.append("selector " + _describe(widget))
        menu = widget.menu() if isinstance(widget, (QToolButton, QPushButton)) else None
        if menu is not None:
            menu.aboutToShow.emit()  # menu peut-être rempli seulement à l'ouverture
            if _undock_from(menu, seen):
                return True
        if isinstance(widget, QComboBox):
            for index in range(widget.count()):
                seen.append("item '{}' data={!r}".format(widget.itemText(index), widget.itemData(index)))
                if _is_undock("", widget.itemText(index), widget.itemData(index)):
                    widget.setCurrentIndex(index)
                    widget.activated.emit(index)
                    return True
    if isinstance(widget, QAbstractButton) and _is_undock(widget.objectName(), widget.text()):
        if widget.isEnabled():
            widget.click()
            return True
        seen.append("disabled button " + _describe(widget))
    children = widget.findChildren(QAction, options=Qt.FindChildOption.FindDirectChildrenOnly)
    for action in widget.actions() + children:
        try:
            name, text = action.objectName(), action.text()
            if is_selector or "3D" in text or "2D" in text or "ayout" in name:
                seen.append("action '{}' '{}' enabled={} in {}".format(name, text, action.isEnabled(),
                                                                     _describe(widget)))
            if _is_undock(name, text, action.data()) and action.isEnabled():
                action.trigger()
                return True
        except RuntimeError:
            continue  # entrée détruite pendant le parcours
    return False


def undock_view():
    """Détache la vue 3D comme le menu « Open 3D in window » de Painter. L'API n'a pas de fonction pour ça."""
    if _detached_view() is not None:
        return
    seen = []
    # Le sélecteur de disposition d'abord, puis tout le reste.
    for selector_only in (True, False):
        for widget in QApplication.allWidgets():
            try:
                if not _alive(widget) or (widget.objectName() == LAYOUT_SELECTOR) != selector_only:
                    continue
                if _undock_from(widget, seen):
                    sp.logging.info("[Krita Bridge] 3D view undocked from {}".format(_describe(widget)))
                    return
            except RuntimeError:
                continue  # widget détruit pendant le parcours
    sp.logging.warning("[Krita Bridge] Undock action not found. Seen: {}".format(
        "; ".join(dict.fromkeys(seen)) or "nothing"))
    raise BridgeError(UNDOCK_FAILED)


def _global_rect(widget):
    return QRect(widget.mapToGlobal(QPoint(0, 0)), widget.size())


def find_viewport_rect():
    """Cherche la zone écran de la vue 3D.

    Renvoie ``(rect global, description, candidats)``. On ne garde aucune référence vers les
    widgets : Painter en crée et détruit en permanence, une référence Python peut devenir invalide.
    """
    detached = _detached_view()
    if detached is not None:
        desc = "detached window " + _describe(detached)
        return _global_rect(detached), desc, [desc]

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
            if not central_rect.contains(rect.center()):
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


def locate_view(_message):
    """Callback du serveur TCP pour ``action == "locate_view"`` : où Krita peut photographier la vue 3D.

    JSON ``{"window": HWND, "area": [x, y, largeur, hauteur]}``, en pixels depuis le coin intérieur de la fenêtre."""
    window = _detached_view() or sp.ui.get_main_window()
    rect = find_viewport_rect()[0].translated(-window.mapToGlobal(QPoint(0, 0)))
    ratio = window.devicePixelRatioF()
    return json.dumps({"window": int(window.winId()),
                       "area": [round(v * ratio) for v in rect.getRect()]})


def _numbers(message, key, count, limit):
    """``count`` nombres de ``message[key]`` ramenés entre -limit et limit, ou None si le champ est absent."""
    values = message.get(key)
    if values is None:
        return None
    if not (isinstance(values, list) and len(values) == count
            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)):
        raise BridgeError(tr("Invalid camera movement."))
    return [max(-limit, min(limit, float(v))) for v in values]


def move_view(message):
    """Callback du serveur TCP pour ``action == "move_view"`` : déplace la caméra de Painter depuis Krita."""
    session_for_message(message)
    turn = _numbers(message, "orbit", 2, 360.0)
    pan = _numbers(message, "pan", 2, 10.0)
    zoom = _numbers(message, "zoom", 1, 100.0)
    visible = _numbers(message, "frame", 2, 1.0)

    camera = sp.display.Camera.get_default_camera()
    box = sp.project.get_scene_bounding_box()
    perspective = camera.projection_type == sp.display.CameraProjectionType.Perspective
    position, rotation = list(camera.position), list(camera.rotation)
    radius = max(float(box.radius), 1e-6)
    height = float(camera.orthographic_height)  # en multiples du rayon (voir CAMERA_CALIBRATION.md)
    tan_y = math.tan(math.radians(max(1.0, float(camera.field_of_view))) / 2)

    if visible is not None:
        view = find_viewport_rect()[0]
        fraction_x, fraction_y = (max(0.05, v) for v in visible)
        position, half = orbit.frame(rotation, box.center, box.dimensions,
                                     tan_y * fraction_x * view.width() / view.height(), tan_y * fraction_y)
        height = 2 * half / fraction_y / radius
        if not perspective:
            position = orbit.move(box.center, rotation, 0, 0, 3 * radius)
    if turn is not None:
        position, rotation = orbit.orbit(position, rotation, box.center, *turn)
    away = orbit.distance(position, rotation, box.center, radius)
    if zoom is not None:
        factor = max(0.05, zoom[0])
        if perspective:
            position = orbit.move(position, rotation, 0, 0, away * (factor - 1))
            away *= factor
        else:
            height *= factor
    if pan is not None:
        size = 2 * away * tan_y if perspective else height * radius  # hauteur visible au niveau du modèle
        position = orbit.move(position, rotation, pan[0] * size, pan[1] * size, 0)

    camera.position = position
    camera.rotation = rotation
    if not perspective:
        camera.orthographic_height = height
    return "OK"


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
    np = load_numpy()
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
            capture = self._poll()
        except Exception as exc:  # pylint: disable=broad-except
            self._finish(None, exc)  # remet aussi les résolutions d'origine
            return
        if capture is not None:
            self._finish(capture, None)

    def _poll(self):
        """Une capture de plus. La renvoie si c'est la bonne, sinon None."""
        current = capture_rect(self.rect)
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
                return current
            return None
        if elapsed >= self.MIN_WAIT_S and now - self.last_change >= self.STABLE_S:
            sp.logging.info("[Krita Bridge] Viewport stable after {:.1f}s (sharpness: {}).".format(
                elapsed, " ".join(self.trace)))
            return current
        if elapsed > self.TIMEOUT_S:
            sp.logging.warning("[Krita Bridge] The viewport is still changing after {:.0f}s: capturing "
                               "anyway (sharpness: {}).".format(elapsed, " ".join(self.trace)))
            return current
        return None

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

def load_scene_mesh(obj_path, align=None):
    """Charge l'OBJ exporté et l'aligne sur l'espace scène de Painter. Résultat mis en cache.

    ``align`` : alignement enregistré à la capture ; None le calcule avec la scène actuelle."""
    from . import reproject  # pylint: disable=import-outside-toplevel
    key = (obj_path, os.path.getmtime(obj_path))
    cached = _mesh_cache.get(key)  # une seule lecture : un autre thread peut vider le cache
    if cached is not None:
        return cached
    raw = obj_uv.read_mesh(obj_path)
    if not raw["tris"]:
        raise BridgeError(tr("The exported mesh has no faces."))
    if align is None:
        bbox = sp.project.get_scene_bounding_box()
        scale, offset, mismatch = reproject.scene_alignment(raw["positions"], bbox.center, bbox.dimensions)
        if mismatch > 0.02:
            sp.logging.warning("[Krita Bridge] The exported OBJ does not match the scene bounding box (off by "
                               "{:.1%}): the projection may be shifted.".format(mismatch))
        align = {"scale": scale, "offset": offset, "mismatch": mismatch, "radius": float(bbox.radius)}
    result = (reproject.Mesh(raw, align["scale"], align["offset"]), align)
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
    load_numpy()
    check_ready(krita_path)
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
    check_ready(krita_path)  # le projet a pu être fermé pendant l'attente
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

    session, session_dir = new_session("view", port)
    obj_path = os.path.join(session_dir, "mesh.obj")
    shutil.copyfile(_export_mesh_obj(), obj_path)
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
        {"type": "layer", "name": tr("Alignment check"), "png": _png_bytes(check), "opacity": 0.6,
         "visible": False},  # à afficher depuis le panneau Krita
        {"type": "layer", "name": tr("3D View (Painter)"), "png": capture_png},
    ]
    thumb = capture.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    ora_path = os.path.join(session_dir, "view_paintover.ora")
    ora.write_ora(ora_path, width, height, tree, capture_png, _png_bytes(thumb))

    session.update({
        # Calques de référence : tout le reste du document est envoyé à Painter.
        "reference_layers": [tr("Mesh (visible edges)"), tr("Alignment check"), tr("3D View (Painter)")],
        "camera": cam_info,
        "alignment": align,
        "targets": targets,
        "viewport_widget": viewport_desc,
    })
    _export_bases(session)
    open_in_krita(session, ora_path, krita_path)
    return ora_path


# --------------------------------------------------------------------------- retour

def _rgba_to_qimage(rgba):
    h, w = rgba.shape[:2]
    return QImage(rgba.tobytes(), w, h, w * 4, QImage.Format.Format_RGBA8888).copy()


def _layer_key(session, target, index):
    key = session["session_id"] + "/" + target["texture_set"]
    return key + "#{}".format(index) if index else key


def _base_path(session, target):
    return os.path.join(storage.session_dir(session["session_id"]),
                        "base_{}.png".format(safe_name(target["texture_set"])))


def _export_bases(session):
    """Exporte la Base Color de chaque texture set, sur laquelle ``_match_krita`` calcule les couleurs vues dans Krita.

    Rien si elle existe déjà, ou si le paint over est déjà dans le projet : il serait compté deux fois. Un échec
    n'empêche pas de peindre : il va dans le log, et le premier envoi réessaie."""
    for target in session["targets"]:
        path = _base_path(session, target)
        if os.path.exists(path) or any(layer_exists(_layer_key(session, target, i)) for i in range(MAX_LAYERS)):
            continue
        try:
            size = min(FIX_SIZE, max(target["width"], target["height"]))
            os.replace(_export_channel(CHANNELS[DEFAULT_CHANNEL], target["texture_set"], os.path.dirname(path), size),
                       path)
        except Exception as exc:  # pylint: disable=broad-except
            sp.logging.warning("[Krita Bridge] Could not export the Base Color of '{}', used to match Krita's "
                               "colors: {}".format(target["texture_set"], exc))


def _match_krita(session, target, items, krita_modes):
    """Calques « match Krita » d'un texture set (voir ``color_fixes``), sous la même forme que ``items`` (voir
    ``_project``). Renvoie (calques, avertissement pour le log)."""
    if all(item[3] == "Normal" for item in items) or items[-1][0] >= FIX_INDEX:
        return [], ""
    base_path = _base_path(session, target)
    if not os.path.exists(base_path):
        return [], ("Colors not matched to Krita on '{0}': its original Base Color is missing. Delete the '{1}' layers in "
                    "Painter, then send again.".format(target["texture_set"], LAYER_NAME))
    try:
        size = fix_size(target["width"], target["height"], FIX_SIZE)
        prefix = os.path.join(os.path.dirname(base_path), "projected_" + safe_name(target["texture_set"]))
        fixes = color_fixes(base_path, [(images["color"], images["mask"], krita_modes[index])
                                        for index, images, _, _ in items], size, prefix)
        return [(FIX_INDEX + (mode == "Divide"),
                 prepare_texture(session["session_id"], target["texture_set"], *size, path, white, mode,
                                 "_fix_" + mode.lower()), size[0], mode) for mode, path, white in fixes], ""
    except Exception as exc:  # pylint: disable=broad-except
        return [], "Colors not matched to Krita on '{}': {}".format(target["texture_set"], exc)


def _project(session, layers, factor, check):
    """Projette chaque image de ``layers`` (``[(chemin, mode Krita)]``, de bas en haut) sur les texture sets, et écrit les
    images à importer. ``factor`` : voir ``projection_scale``. Renvoie ((images, tailles idéales, modes inconnus),
    avertissement pour le log).

    Sans l'API de Painter : tourne dans un thread. ``check()`` l'interrompt si le résultat ne sert plus."""
    np = load_numpy()
    from . import reproject  # pylint: disable=import-outside-toplevel
    cam_info = session["camera"]
    session_dir = storage.session_dir(session["session_id"])
    mesh, align = load_scene_mesh(os.path.join(session_dir, "mesh.obj"), session.get("alignment"))
    if "orthographic_scale" not in cam_info:  # sessions créées avant ce champ
        cam_info = dict(cam_info, orthographic_scale=float(align["radius"]))
    cam = reproject.CameraModel.from_dict(cam_info)
    zsize = cam_info.get("zbuffer_size") or [cam_info["width"], cam_info["height"]]
    zcam = reproject.CameraModel.from_dict(cam_info, width=zsize[0], height=zsize[1])
    zbuf, _ = reproject.build_zbuffer(mesh, zcam)
    pc = cam.to_camera(mesh.positions)

    # Tout projeter avant de toucher au projet : une erreur ne laisse pas un résultat partiel.
    projected = {}  # numéro du texture set -> [(numéro de calque, images à importer, largeur, mode)]
    ideals, unknown, krita_modes = {}, set(), {}
    for index, (image_path, krita_mode) in enumerate(layers):
        mode = blend_modes.painter_mode(krita_mode)
        if mode is None:
            unknown.add(krita_mode)
            mode = krita_mode = "Normal"
        krita_modes[index] = krita_mode
        image = QImage(image_path)
        if image.isNull():
            raise BridgeError(tr("Unreadable image: {}").format(image_path))
        paint = qimage_to_rgba(np, image, cam_info["width"], cam_info["height"])
        if not paint[..., 3].any():
            continue
        for t_index, target in enumerate(session["targets"]):
            check()
            # Projection plus fine que le texture set : Painter réduit proprement, et le détail est
            # conservé si on augmente ensuite la résolution du texture set.
            needed = reproject.required_scale(mesh, cam, pc, paint, target["materials"],
                                              target["width"], target["height"])
            scale = _pow2_at_least(max(factor, needed))
            proj_w = min(int(target["width"] * scale), MAX_PROJECTION_SIZE)
            proj_h = min(int(target["height"] * scale), MAX_PROJECTION_SIZE)
            out = reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, target["materials"],
                                            proj_w, proj_h, align["radius"], zbuf_cam=zcam, check=check)
            if not out[..., 3].any():
                continue
            uv_path = os.path.join(session_dir, "projected_{}_{}.png".format(
                safe_name(target["texture_set"]), index))
            save_png(_rgba_to_qimage(out), uv_path)
            images = prepare_texture(session["session_id"], target["texture_set"], proj_w, proj_h, uv_path,
                                     blend_mode=mode, file_suffix="_{}".format(index))
            projected.setdefault(t_index, []).append((index, images, proj_w, mode))
            ideals[t_index] = max(ideals.get(t_index, 0), min(
                _pow2_at_least(target["width"] * needed), MAX_PROJECTION_SIZE))
    if not projected:
        raise BridgeError(tr("The paint-over does not touch any visible surface of the mesh."))
    warnings = []
    for t_index, items in projected.items():
        check()
        fixes, warning = _match_krita(session, session["targets"][t_index], items, krita_modes)
        items += fixes
        warnings += [warning] if warning else []
    return (projected, ideals, unknown), " ".join(warnings)


def _apply(session, result):
    """Crée ou met à jour un fill layer par image et par texture set, à partir du résultat de ``_project``."""
    projected, ideals, unknown = result
    applied = []
    for t_index, target in enumerate(session["targets"]):
        items = projected.get(t_index, [])
        existing = [i for i in range(MAX_LAYERS) if layer_exists(_layer_key(session, target, i))]
        stale = blend_modes.layers_to_delete(existing, [item[0] for item in items])
        if stale:
            delete_layers([_layer_key(session, target, i) for i in sorted(stale)])
        if not items:
            delete_empty_group(_layer_key(session, target, 0))
            continue
        below = None
        for index, images, _, mode in items:
            key, is_fix = _layer_key(session, target, index), index >= FIX_INDEX
            label = "match Krita, " + mode if is_fix else mode
            name = LAYER_NAME if mode == "Normal" else "{} ({})".format(LAYER_NAME, label)
            apply_texture(session["session_id"], key, target["texture_set"], target["stack"], images, name,
                          blend_mode=mode, options={"below": below} if is_fix else None)
            below = key
        label = target["texture_set"]
        modes = [item[3] for item in items if item[3] != "Normal" and item[0] < FIX_INDEX]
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
    sp.logging.info("[Krita Bridge] Projection applied to: {}".format(", ".join(applied)))
    message = tr("Projection applied to: {}.").format(", ".join(applied))
    if unknown:
        warning = tr("Blending mode with no equivalent in Painter, applied as Normal: {}.").format(
            ", ".join(sorted(unknown)))
        sp.logging.warning("[Krita Bridge] " + warning)
        message += " " + warning
    return message


def _message_layers(message, session):
    """Images du message, chemins contrôlés : ``layers`` ou, à défaut, la seule ``image``."""
    raw = message_layers(message) or [{"image": message.get("image", ""), "blend": "normal"}]
    return [(checked_image(entry.get("image"), session), str(entry.get("blend", "normal"))) for entry in raw]


def handle_return(message, done):
    """Callback du serveur TCP pour ``action == "apply_view_paintover"``. Voir ``run_send``."""
    session = session_for_message(message, "view")
    layers = _message_layers(message, session)
    load_numpy()
    if not session.get("alignment"):  # ancienne session : l'alignement se calcule avec l'API de Painter
        session["alignment"] = load_scene_mesh(
            os.path.join(storage.session_dir(session["session_id"]), "mesh.obj"))[1]
    if any(blend_modes.painter_mode(mode) not in (None, "Normal") for _, mode in layers):
        _export_bases(session)
    factor = projection_scale()
    run_send(message, session, lambda check: _project(session, layers, factor, check),
             lambda result: _apply_or_defer(session, result), done)


def _apply_or_defer(session, result):
    if not sp.project.is_busy():
        return _apply(session, result)

    def deferred():
        try:
            _apply(session, result)
        except Exception as exc:  # pylint: disable=broad-except
            sp.logging.error("[Krita Bridge] Deferred projection failed: {}".format(exc))
            deferred_done(exc)
        else:
            deferred_done()

    deferred_sends.append(session["session_id"])
    sp.project.execute_when_not_busy(deferred)
    return tr("Painter is busy: the projection will be applied as soon as possible.")
