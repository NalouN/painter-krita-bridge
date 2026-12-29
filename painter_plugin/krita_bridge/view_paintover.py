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

from . import blend_modes, fast_png, obj_uv, ora, orbit, storage, window_capture
from .texts import tr
from .uv_paintover import (CAPTURE_NAME, CHANNELS, DEFAULT_CHANNEL, FIX_LIVE_SIZE, FIX_SIZE, BridgeError, MAX_LAYERS,
                           PAINT_GROUP_NAME, _empty_image, _export_channel, _export_mesh_obj, _png_bytes,
                           apply_or_defer, base_layer_name, check_ready, checked_image, color_fixes, delete_empty_group,
                           fix_size, import_preview, layer_exists, layer_identity, layers_id, load_numpy, message_layers,
                           new_session, open_in_krita, prepare_pixels, prepare_texture, qimage_to_rgba, reopen_document, run_send,
                           safe_name, save_png, sent_paint, session_channel, session_for_message, update_layers)

LAYER_NAME = "Krita View Paint Over"
CHECK_COLOR = QColor(255, 60, 200)
WIRE_COLOR = QColor(80, 255, 140)
WIRE_ZBUFFER_MAX = 900  # taille max (px) du z-buffer servant à cacher les arêtes masquées

# Classes Qt susceptibles d'héberger le rendu 3D (Vulkan / OpenGL / QML).
VIEWPORT_CLASSES = ("QWindowContainer", "QOpenGLWidget", "QQuickWidget", "QVulkanWindow")
VIEWPORT_NAME_HINTS = ("viewport", "view3d", "3dview", "renderview", "scene")

# Noms internes dans Painter 12.2, et texte anglais des entrées du menu de disposition.
LAYOUT_SELECTOR, VIEWER_3D, VIEWER_2D = "layout-selector", "Viewer3D", "TextureViewer"
UNDOCK_ENTRY = ("Layout3DUndock", "Open 3D in window")
ONLY_3D_ENTRY = ("Layout3DOnly", "3D only")
UNDOCK_FAILED = tr("The 3D view could not be undocked. Open it in a window from the layout menu above "
                   "Painter's view.")
VIEW_NOT_SHOWN = tr("Painter's 3D view could not be shown. Go back to the painting mode, choose \"3D only\" in the "
                    "layout menu above Painter's view (F2), then try again.")

MAX_PROJECTION_SIZE = 8192
PROJECTION_SIZES = (MAX_PROJECTION_SIZE, 4096, 2048)
MAX_DOCUMENT_SIZE = 8192  # plus grand côté du document Krita en vue 3D
VIEW_SCALES = [(tr("1x (screen)"), 1), ("2x", 2), ("3x", 3), ("4x", 4)]
DEFAULT_VIEW_SCALE = 2
LIVE_SIZES = (1024, 2048)  # plus grand côté d'une texture projetée en Live, selon la taille de l'aperçu
LIVE_FAST_LAYERS = 12  # projections gardées pour ne refaire que ce qui change, tous texture sets compris (80 Mo chacune)
LIVE_KEPT = 20  # aperçus projetés gardés sur le disque

_mesh_cache = {}
_live_bands = {}  # bandes de PNG déjà compressées pour ce document (voir fast_png)
_live_maps = {}  # projections préparées du dernier document en Live : {(session, largeur, hauteur): [ProjectionMap]}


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


def projection_limit():
    """Taille maximale d'une projection (réglage « Projection » du panneau)."""
    try:
        size = int(QSettings("KritaBridge", "SubstancePainter").value("projection_limit", MAX_PROJECTION_SIZE))
    except (TypeError, ValueError):
        return MAX_PROJECTION_SIZE
    return size if size in PROJECTION_SIZES else MAX_PROJECTION_SIZE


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
            is_3d = VIEWER_3D in names or "3D Viewport" in title
            if not is_3d and (VIEWER_2D in names or "2D Viewport" in title):
                continue
            if is_3d or rendered:
                found.append((is_3d, top))
        except RuntimeError:
            continue  # fenêtre détruite pendant le parcours
    if described != _logged_windows:
        _logged_windows[:] = described
        sp.logging.info("[Krita Bridge] Separate views: {}".format("; ".join(described) or "none"))
    return max(found, key=lambda f: f[0])[1] if found else None


def _is_entry(entry, name, text, data=None):
    # Nom interne d'abord : le texte dépend de la langue de Painter.
    return (name == entry[0] or isinstance(data, str) and data == entry[0]
            or text.replace("&", "").strip() == entry[1])


def _trigger_from(widget, entry, seen):
    """Déclenche ``entry`` (menu de disposition) si ``widget`` la contient. Renvoie True si c'est fait.

    Chaque entrée est lue et déclenchée tout de suite, sans être gardée : PySide invalide les objets
    enfants dès que l'objet Python de leur parent est libéré."""
    is_selector = widget.objectName() == LAYOUT_SELECTOR
    if is_selector:
        seen.append("selector " + _describe(widget))
        menu = widget.menu() if isinstance(widget, (QToolButton, QPushButton)) else None
        if menu is not None:
            menu.aboutToShow.emit()  # menu peut-être rempli seulement à l'ouverture
            if _trigger_from(menu, entry, seen):
                return True
        if isinstance(widget, QComboBox):
            for index in range(widget.count()):
                seen.append("item '{}' data={!r}".format(widget.itemText(index), widget.itemData(index)))
                if _is_entry(entry, "", widget.itemText(index), widget.itemData(index)):
                    widget.setCurrentIndex(index)
                    widget.activated.emit(index)
                    return True
    if isinstance(widget, QAbstractButton) and _is_entry(entry, widget.objectName(), widget.text()):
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
            if _is_entry(entry, name, text, action.data()) and action.isEnabled():
                action.trigger()
                return True
        except RuntimeError:
            continue  # entrée détruite pendant le parcours
    return False


def _trigger_layout(entry):
    """Choisit ``entry`` dans le menu de disposition de Painter (l'API n'a pas de fonction pour ça).
    Renvoie False si l'entrée est introuvable."""
    seen = []
    # Le sélecteur de disposition d'abord, puis tout le reste.
    for selector_only in (True, False):
        for widget in QApplication.allWidgets():
            try:
                if not _alive(widget) or (widget.objectName() == LAYOUT_SELECTOR) != selector_only:
                    continue
                source = _describe(widget)  # avant : le widget peut disparaître avec l'ancienne disposition
                if _trigger_from(widget, entry, seen):
                    sp.logging.info("[Krita Bridge] Layout '{}' chosen from {}".format(entry[0], source))
                    return True
            except RuntimeError:
                continue  # widget détruit pendant le parcours
    sp.logging.warning("[Krita Bridge] Layout '{}' not found. Seen: {}".format(
        entry[0], "; ".join(dict.fromkeys(seen)) or "nothing"))
    return False


def undock_view():
    """Détache la vue 3D, comme le menu « Open 3D in window » de Painter."""
    if _detached_view() is None and not _trigger_layout(UNDOCK_ENTRY):
        raise BridgeError(UNDOCK_FAILED)


def _global_rect(widget):
    return QRect(widget.mapToGlobal(QPoint(0, 0)), widget.size())


def _docked_view():
    """``(rect global, description)`` de la vue 3D dans la fenêtre principale, seule ou à côté de la vue 2D.
    None si elle est cachée, réduite à presque rien, ou si Painter la nomme autrement."""
    main = sp.ui.get_main_window()  # à garder : sans cette variable, PySide invalide aussitôt ``central``
    central = main.centralWidget()
    if central is None or not _alive(central):
        return None
    for w in central.findChildren(QWidget, VIEWER_3D):
        try:
            if _alive(w) and w.isVisible() and w.width() >= 200 and w.height() >= 150:
                return _global_rect(w), _describe(w)
        except RuntimeError:
            continue  # widget détruit pendant le parcours
    return None


def _view_hidden():
    """Vrai si la vue 3D n'est pas à l'écran (2D seule). Faux si Painter ne nomme pas ses vues comme sur 12.2 :
    on ne sait pas, et ``find_viewport_rect`` cherche autrement."""
    if _detached_view() is not None or _docked_view() is not None:
        return False
    main = sp.ui.get_main_window()
    if main.findChildren(QWidget, VIEWER_3D):
        return True
    return any(_alive(w) and w.isVisible() for w in main.findChildren(QWidget, VIEWER_2D))


def _in_edition_mode():
    return sp.ui.get_current_mode() == sp.ui.UIMode.Edition


def find_viewport_rect():
    """Cherche la zone écran de la vue 3D.

    Renvoie ``(rect global, description, candidats)``. On ne garde aucune référence vers les
    widgets : Painter en crée et détruit en permanence, une référence Python peut devenir invalide.
    """
    detached = _detached_view()
    if detached is not None:
        desc = "detached window " + _describe(detached)
        return _global_rect(detached), desc, [desc]
    docked = _docked_view()
    if docked is not None:
        return docked[0], docked[1], [docked[1]]

    # Autre version de Painter : recherche par type de rendu.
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


def _window_area(rect):
    """``(HWND, [x, y, largeur, hauteur])`` : la fenêtre de Painter qui contient ``rect`` (zone de la vue 3D), et cette
    zone en pixels depuis le coin intérieur de la fenêtre."""
    window = _detached_view() or sp.ui.get_main_window()
    ratio = window.devicePixelRatioF()
    local = rect.translated(-window.mapToGlobal(QPoint(0, 0)))
    return int(window.winId()), [round(v * ratio) for v in local.getRect()]


def locate_view(_message):
    """Callback du serveur TCP pour ``action == "locate_view"`` : où Krita peut photographier la vue 3D.

    JSON ``{"window": HWND, "area": [x, y, largeur, hauteur]}``, en pixels depuis le coin intérieur de la fenêtre."""
    window, area = _window_area(find_viewport_rect()[0])
    return json.dumps({"window": window, "area": area})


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
    """Photographie la vue 3D dans la fenêtre de Painter (fonctionne aussi pour un rendu Vulkan / OpenGL).

    Jamais l'écran, même en cas d'échec : une autre fenêtre passée devant Painter (navigateur, messages...) se
    retrouverait dans le document."""
    window, area = _window_area(rect)
    if window_capture.is_minimized(window):
        raise BridgeError(tr("Painter is minimized. Show its window, then try again: it can stay behind other windows."))
    grabbed = window_capture.grab(window, area, area[2], area[3])
    if grabbed is None:
        raise BridgeError(tr("Could not capture the 3D view."))
    pixels, width, height = grabbed
    image = QImage(pixels, width, height, width * 4, QImage.Format.Format_RGB32).convertToFormat(
        QImage.Format.Format_ARGB32)  # une copie : ``pixels`` est libéré ensuite
    expected = rect.width() / float(rect.height())
    got = image.width() / float(image.height())
    if abs(got - expected) > 0.01 * expected:
        sp.logging.warning("[Krita Bridge] Truncated capture ({}x{} instead of {}x{} logical): does the 3D "
                           "view extend past the window?".format(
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


class _ViewSwitch:
    """Affiche la vue 3D (mode peinture, puis disposition « 3D only » si elle est cachée), puis appelle
    ``on_ready(erreur)``. Painter change de disposition dans sa boucle d'événements et ne signale pas la fin : on
    attend que la zone de la vue, puis son image, ne bougent plus."""
    STEP_MS = 250
    HIDDEN_S = 0.5    # la vue peut mettre un instant à revenir après un changement de mode
    STABLE_S = 1.0
    REDRAW_S = 5.0    # l'image bouge toujours (curseur, animation) : on continue quand même
    MAX_STEPS = 60    # 15 s, sans compter le temps où Painter est figé

    def __init__(self, on_ready):
        self.on_ready = on_ready
        self.changed = []  # même interface que _DeferredCapture : aucune résolution à remettre
        self.layout_chosen = False
        self.hidden_since = self.rect = self.rect_since = self.image = None
        self.steps = 0
        if not _in_edition_mode():
            sp.logging.info("[Krita Bridge] Back to the painting mode for the capture.")
            sp.ui.switch_to_mode(sp.ui.UIMode.Edition)
        self.timer = QTimer()
        self.timer.setInterval(self.STEP_MS)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self):
        global _pending_capture  # pylint: disable=global-statement
        error = None
        try:
            if not self._ready():
                return
        except Exception as exc:  # pylint: disable=broad-except
            error = exc
        self.timer.stop()
        _pending_capture = None
        self.on_ready(error)

    def _keep_waiting(self):
        """La vue n'est pas encore là, ou change de taille. Erreur si cela dure trop longtemps."""
        if self.steps > self.MAX_STEPS:
            main = sp.ui.get_main_window()
            sp.logging.warning("[Krita Bridge] 3D view not ready: mode={}, last area={}, central area:\n  {}".format(
                sp.ui.get_current_mode(), self.rect, "\n  ".join(_central_children(main.centralWidget(), 4)) or "empty"))
            raise BridgeError(VIEW_NOT_SHOWN)
        return False

    def _ready(self):
        now = time.monotonic()
        self.steps += 1
        if not _in_edition_mode():
            return self._keep_waiting()
        if _view_hidden():
            self.rect = None
            self.hidden_since = self.hidden_since or now
            if not self.layout_chosen and now - self.hidden_since >= self.HIDDEN_S:
                self.layout_chosen = True
                if not _trigger_layout(ONLY_3D_ENTRY):
                    raise BridgeError(VIEW_NOT_SHOWN)
            return self._keep_waiting()
        rect = find_viewport_rect()[0]
        if rect != self.rect:
            self.rect, self.rect_since, self.image = rect, now, None
            return self._keep_waiting()
        previous, self.image = self.image, capture_rect(rect)
        waited = now - self.rect_since
        return waited >= self.STABLE_S and (self.image == previous or waited >= self.REDRAW_S)


_pending_capture = None  # _ViewSwitch, puis _DeferredCapture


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


def _has_channel(texture_set, channel_id):
    try:
        stack = sp.textureset.Stack.from_name(str(texture_set.name), "")
        return stack.has_channel(getattr(sp.textureset.ChannelType, channel_id))
    except Exception:  # pylint: disable=broad-except
        return False  # texture set à plusieurs stacks


def _texture_targets(mesh, channel_id):
    """Associe chaque texture set Painter (sans UDIM) à ses index de matériaux dans l'OBJ. Hors Base Color, seulement
    ceux qui ont le canal."""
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
        if channel_id != DEFAULT_CHANNEL and not _has_channel(ts, channel_id):
            sp.logging.warning("[Krita Bridge] Texture set '{}' has no {} channel, skipped.".format(
                str(ts.name), CHANNELS[channel_id].label))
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


def _channel_image(mesh, cam, session):
    """Le canal peint, plaqué sur le modèle sans éclairage : l'éclairage de la capture fausserait les gris à choisir."""
    from . import reproject  # pylint: disable=import-outside-toplevel
    np = load_numpy()
    # 4K au plus, puis agrandi : un document 8K demanderait plusieurs Go de mémoire.
    width, height = fix_size(cam.width, cam.height, MAX_TEXTURE_SET_SIZE)
    small = reproject.CameraModel.from_dict(session["camera"], width=width, height=height)
    textures = []
    for target in session["targets"]:
        image = QImage(_base_path(session, target))
        if not image.isNull():  # export échoué : la capture reste visible à cet endroit
            textures.append((target["materials"], qimage_to_rgba(np, image, image.width(), image.height())[..., :3]))
    return _rgba_to_qimage(reproject.render_textures(mesh, small, textures)).scaled(
        cam.width, cam.height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def start_view_paintover(krita_path, port, scale=1, capture_size=None, on_done=None, channel_id=DEFAULT_CHANNEL,
                         on_status=lambda _text: None):
    """``scale`` : agrandissement du document Krita par rapport au viewport (1, 2, 3, 4).
    La capture est agrandie comme référence ; on peint ainsi plus finement que l'écran.
    ``capture_size`` : résolution (plus grand côté) des texture sets pendant la capture, remise
    ensuite comme avant ; None : résolution actuelle. ``channel_id`` : clé de ``CHANNELS``, le canal à peindre.

    Renvoie le chemin du .ora. Si Painter doit d'abord afficher la vue 3D, ou si les texture sets doivent
    changer de résolution, la capture est différée : renvoie None et appelle ``on_done(ora_path, erreur)``
    plus tard. ``on_status(texte)`` annonce chaque attente."""
    global _pending_capture  # pylint: disable=global-statement
    load_numpy()
    check_ready(krita_path)
    if _pending_capture is not None:
        raise BridgeError(tr("A capture is already in progress."))

    if CHANNELS[channel_id].normal:  # ses couleurs dépendent du sens des UV, pas de l'écran
        raise BridgeError(tr("The Normal channel can only be painted in UV. Click 'UV', or choose another "
                             "channel."))
    if channel_id != DEFAULT_CHANNEL and not any(_has_channel(ts, channel_id) for ts in sp.textureset.all_texture_sets()):
        raise BridgeError(tr("No texture set has a {} channel.").format(CHANNELS[channel_id].label))

    capture_args = (krita_path, port, scale, capture_size, on_done, channel_id, on_status)
    if on_done is None or _in_edition_mode() and not _view_hidden():
        return _capture_view(*capture_args)

    def on_ready(error):
        ora_path = None
        if error is None:
            try:
                ora_path = _capture_view(*capture_args)
                if ora_path is None:
                    return  # la capture en haute résolution appellera on_done
            except Exception as exc:  # pylint: disable=broad-except
                error = exc
        on_done(ora_path, error)

    on_status(tr("Showing the 3D view for the capture..."))
    _pending_capture = _ViewSwitch(on_ready)
    return None


def _capture_view(krita_path, port, scale, capture_size, on_done, channel_id, on_status):
    """Suite de ``start_view_paintover`` une fois la vue 3D affichée."""
    global _pending_capture  # pylint: disable=global-statement
    check_ready(krita_path)  # le projet a pu être fermé pendant l'attente
    rect, viewport_desc, candidates = find_viewport_rect()
    sp.logging.info("[Krita Bridge] 3D view candidates:\n"
                    "  " + "\n  ".join(candidates))
    session_args = (krita_path, port, scale, channel_id, rect, viewport_desc)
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
            on_status(tr("Switching textures to high resolution for the capture..."))
            return None
    return _build_view_session(*session_args, capture_rect(rect))


def _build_view_session(krita_path, port, scale, channel_id, rect, viewport_desc, capture):
    """Suite de ``start_view_paintover`` une fois la capture faite."""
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
    targets = _texture_targets(mesh, channel_id)
    if not targets:
        raise BridgeError(tr("No compatible texture set found (UDIMs are not supported)."))

    # Vue orthographique : la hauteur donnée par Painter est relative au rayon de la scène.
    cam_info["orthographic_scale"] = float(align["radius"])
    references = [tr("Mesh (visible edges)"), tr("Alignment check"), tr("3D View (Painter)")]
    if channel_id != DEFAULT_CHANNEL:
        references.insert(2, base_layer_name(channel_id))
    session.update({
        # Calques de référence : tout le reste du document est envoyé à Painter.
        "reference_layers": references,
        "channel": channel_id,
        "camera": cam_info,
        "alignment": align,
        "targets": targets,
        "viewport_widget": viewport_desc,
    })
    _export_bases(session)
    save_png(capture, os.path.join(session_dir, CAPTURE_NAME))
    ora_path = _write_document(session, session_dir)
    open_in_krita(session, ora_path, krita_path)
    return ora_path


def _write_document(session, session_dir, sent=(), ora_path=None):
    """Écrit le document Krita d'une session, à partir des fichiers de son dossier. Renvoie son chemin.

    ``sent`` : calques d'un envoi précédent à y remettre (voir ``storage.last_view_sent``). ``ora_path`` : où l'écrire,
    si ce n'est pas l'emplacement habituel."""
    from . import reproject  # pylint: disable=import-outside-toplevel
    capture_path = os.path.join(session_dir, CAPTURE_NAME)
    capture = QImage(capture_path)
    if capture.isNull():
        raise BridgeError(tr("Could not read back {}").format(capture_path))
    cam_info = session["camera"]
    width, height, scale = cam_info["width"], cam_info["height"], cam_info.get("document_scale", 1.0)
    mesh, align = load_scene_mesh(os.path.join(session_dir, "mesh.obj"), session["alignment"])
    cam = reproject.CameraModel.from_dict(cam_info)
    check = _silhouette_image(mesh, cam, width, height, scale)
    t0 = time.time()
    wire = _wireframe_image(mesh, cam, cam_info, width, height, align["radius"], scale)
    sp.logging.info("[Krita Bridge] Wireframe computed in {:.1f}s".format(time.time() - t0))

    paint = [{"type": "layer", "name": "Paint 1", "png": _png_bytes(_empty_image(1, 1)), "selected": True}]
    for layer in reversed(sent):  # un .ora commence par le calque du dessus
        paint.append({"type": "layer", "name": layer["name"] or tr("Recovered paint"),
                      "png": _png_bytes(_sent_image(layer, width, height)),
                      "composite": "svg:src-over" if layer["blend"] == "normal" else "krita:" + layer["blend"]})
    names = session["reference_layers"]
    with open(capture_path, "rb") as f:
        capture_png = f.read()
    tree = [
        {"type": "group", "name": PAINT_GROUP_NAME, "pass_through": True, "children": paint},
        {"type": "layer", "name": names[0], "png": _png_bytes(wire), "opacity": 0.45},
        {"type": "layer", "name": names[1], "png": _png_bytes(check), "opacity": 0.6,
         "visible": False},  # à afficher depuis le panneau Krita
    ]
    if session_channel(session) != DEFAULT_CHANNEL:
        tree.append({"type": "layer", "name": names[2], "png": _png_bytes(_channel_image(mesh, cam, session))})
    tree.append({"type": "layer", "name": names[-1], "png": capture_png})
    thumb = capture.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    channel_id = session_channel(session)
    ora_path = ora_path or os.path.join(session_dir, "view_paintover{}.ora".format(
        "" if channel_id == DEFAULT_CHANNEL else "_" + channel_id))
    ora.write_ora(ora_path, width, height, tree, capture_png, _png_bytes(thumb))
    return ora_path


def _sent_image(layer, width, height):
    """Calque d'un envoi précédent : couleur et masque séparés pour un aperçu Live, une seule image sinon."""
    if layer["mask"]:
        return sent_paint((layer["image"], layer["mask"]), width, height)
    image = QImage(layer["image"])
    if image.isNull():
        raise BridgeError(tr("Unreadable image: {}").format(layer["image"]))
    return image


def recover_document(found, krita_path, port):
    """Comme ``uv_paintover.recover_document``, mais avec un calque par mode de fusion."""
    load_numpy()
    session = found["session"]
    path = _write_document(session, os.path.dirname(found["path"]), found["sent"], storage.recovery_path(found))
    session["ora_time"] = os.path.getmtime(path)
    return reopen_document(dict(found, path=path), krita_path, port)


# --------------------------------------------------------------------------- retour

def _rgba_to_qimage(rgba):
    h, w = rgba.shape[:2]
    return QImage(rgba.tobytes(), w, h, w * 4, QImage.Format.Format_RGBA8888).copy()


def _layer_key(session, target, index):
    key = layers_id(session) + "/" + target["texture_set"]
    return key + "#{}".format(index) if index else key


def _base_path(session, target):
    return os.path.join(storage.session_dir(session["session_id"]),
                        "base_{}.png".format(safe_name(target["texture_set"])))


def _export_bases(session):
    """Exporte le canal peint de chaque texture set : ``_match_krita`` y calcule les couleurs vues dans Krita, et
    ``_channel_image`` le montre dans le document.

    Rien si elle existe déjà, ou si le paint over est déjà dans le projet : il serait compté deux fois. Un échec
    n'empêche pas de peindre : il va dans le log, et le premier envoi réessaie."""
    channel = CHANNELS[session_channel(session)]
    limit = MAX_TEXTURE_SET_SIZE if channel.gray else FIX_SIZE
    for target in session["targets"]:
        path = _base_path(session, target)
        if os.path.exists(path) or _has_layers(session, target):
            continue
        try:
            size = min(limit, max(target["width"], target["height"]))
            os.replace(_export_channel(channel, target["texture_set"], os.path.dirname(path), size), path)
        except Exception as exc:  # pylint: disable=broad-except
            sp.logging.warning("[Krita Bridge] Could not export the {} of '{}': {}".format(
                channel.label, target["texture_set"], exc))


def _has_layers(session, target):
    return any(layer_exists(_layer_key(session, target, i)) for i in range(MAX_LAYERS))


def _match_krita(session, target, items, limit, prefix):
    """Calques « match Krita » d'un texture set (voir ``color_fixes``) : (``[(réglages, image, masque)]``, avertissement
    pour le log). ``items`` : même forme, de bas en haut. Rien pour un canal de données : Painter y mélange les valeurs
    brutes, comme Krita."""
    if (all(item["blend"] == "Normal" for item, _, _ in items) or len(items) > MAX_LAYERS - 2
            or CHANNELS[session_channel(session)].gray):
        return [], ""
    base_path = _base_path(session, target)
    if not os.path.exists(base_path):
        return [], ("Colors not matched to Krita on '{0}': its original Base Color is missing. Delete the '{1}' layers in "
                    "Painter, then send again.".format(target["texture_set"], LAYER_NAME))
    try:
        size = fix_size(target["width"], target["height"], limit)
        fixes = color_fixes(base_path, [(image, mask, item["krita"]) for item, image, mask in items], size, prefix)
        return [({"ids": ["fix/" + mode], "name": "fix/" + mode, "blend": mode, "label": "match Krita, " + mode,
                  "size": size}, path, white) for mode, path, white in fixes], ""
    except Exception as exc:  # pylint: disable=broad-except
        return [], "Colors not matched to Krita on '{}': {}".format(target["texture_set"], exc)


def _scene(session, width=None, height=None):
    """(mesh, caméra, z-buffer, sa caméra, sommets vus par la caméra, rayon). ``width``, ``height`` : taille de l'image à
    projeter, celle du document par défaut."""
    from . import reproject  # pylint: disable=import-outside-toplevel
    cam_info = session["camera"]
    mesh, align = load_scene_mesh(os.path.join(storage.session_dir(session["session_id"]), "mesh.obj"),
                                  session.get("alignment"))
    if "orthographic_scale" not in cam_info:  # sessions créées avant ce champ
        cam_info = dict(cam_info, orthographic_scale=float(align["radius"]))
    zsize = cam_info.get("zbuffer_size") or [cam_info["width"], cam_info["height"]]
    cam = reproject.CameraModel.from_dict(cam_info, width=width or cam_info["width"], height=height or cam_info["height"])
    zcam = reproject.CameraModel.from_dict(cam_info, width=zsize[0], height=zsize[1])
    zbuf, _ = reproject.build_zbuffer(mesh, zcam)
    return mesh, cam, zbuf, zcam, cam.to_camera(mesh.positions), align["radius"]


def _mirror_scene(mirror, mesh, cam, zcam):
    """(mesh, z-buffer, sommets vus par la caméra) du modèle retourné. ``mirror`` : voir ``mirror.start`` ; reçoit le plan
    trouvé."""
    from . import reproject  # pylint: disable=import-outside-toplevel
    axis, offset, score = reproject.symmetry_plane(mesh, cam.rotation[:, 2], mirror["axis"])
    mirror.update(found=axis, offset=offset, score=score)
    mesh = reproject.mirrored(mesh, axis, offset)
    return mesh, reproject.build_zbuffer(mesh, zcam)[0], cam.to_camera(mesh.positions)


def _painter_modes(session, layers):
    """Ajoute à chaque calque ses modes Painter (``blend``) et Krita (``krita``). Renvoie les modes sans équivalent,
    remplacés par Normal."""
    unknown = blend_modes.unsupported((layer["blend"] for layer in layers), CHANNELS[session_channel(session)].gray)
    for layer in layers:
        mode = "normal" if layer["blend"] in unknown else layer["blend"]
        layer.update(krita=mode, blend=blend_modes.painter_mode(mode))
    return unknown


def _project(session, layers, factor, limit, check):
    """Projette chaque calque de ``layers`` (voir ``_message_layers``) sur les texture sets, et écrit les
    images à importer. ``factor``, ``limit`` : voir ``projection_scale`` et ``projection_limit``. Renvoie ((images, tailles idéales, modes inconnus),
    avertissement pour le log). Avec ``session["mirror"]``, projette de l'autre côté du modèle.

    Sans l'API de Painter : tourne dans un thread. ``check()`` l'interrompt si le résultat ne sert plus."""
    np = load_numpy()
    from . import reproject  # pylint: disable=import-outside-toplevel
    session_id, session_dir = session["session_id"], storage.session_dir(session["session_id"])
    mesh, cam, zbuf, zcam, pc, radius = _scene(session)
    mirror = session.get("mirror")
    if mirror:
        original = mesh, zbuf, pc
        mesh, zbuf, pc = _mirror_scene(mirror, mesh, cam, zcam)
    unknown = _painter_modes(session, layers)

    # Tout projeter avant de toucher au projet : une erreur ne laisse pas un résultat partiel.
    projected = {}  # numéro du texture set -> [(réglages, images à importer)]
    ideals, painted = {}, False
    for index, layer in enumerate(layers):
        paint = qimage_to_rgba(np, _sent_image(layer, cam.width, cam.height), cam.width, cam.height)
        if not paint[..., 3].any():
            continue
        painted = True
        for t_index, target in enumerate(session["targets"]):
            check()
            # Projection plus fine que le texture set : Painter réduit proprement, et le détail est
            # conservé si on augmente ensuite la résolution du texture set.
            needed = reproject.required_scale(mesh, cam, pc, paint, target["materials"],
                                              target["width"], target["height"])
            scale = _pow2_at_least(max(factor, needed))
            largest = max(limit, target["width"], target["height"])  # jamais moins fin que le texture set
            proj_w = min(int(target["width"] * scale), largest)
            proj_h = min(int(target["height"] * scale), largest)
            out = reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, target["materials"],
                                            proj_w, proj_h, radius, zbuf_cam=zcam, check=check)
            if mirror and out[..., 3].any():
                reproject.without_painted(out, reproject.reproject_to_uv(
                    original[0], cam, original[1], original[2], paint, target["materials"], proj_w, proj_h, radius,
                    zbuf_cam=zcam, check=check))
            if not out[..., 3].any():
                continue
            images = prepare_pixels(session_id, target["texture_set"], out, layer["blend"], "_{}".format(index),
                                    session_channel(session))
            projected.setdefault(t_index, []).append((dict(layer, width=proj_w), images))
            ideals[t_index] = max(ideals.get(t_index, 0), min(
                _pow2_at_least(target["width"] * needed), largest))
    if mirror and not projected and mirror["exists"]:
        mirror["empty"] = True  # il ne correspond plus à la peinture : le vider
    elif mirror and not painted:
        raise BridgeError(tr("Nothing is painted in this paint-over."))
    elif mirror and not projected:
        raise BridgeError(tr("There is nothing to add on the other side: the paint is already there (both sides share the "
                             "same UVs), or the model has no matching surface. Try another direction."))
    if painted and not projected and not mirror:
        raise BridgeError(tr("The paint-over does not touch any visible surface of the mesh."))
    if not projected:  # tout a été effacé ou masqué : garder les calques de Painter, vides
        blank = os.path.join(session_dir, "projected_blank.png")
        _write_blank(blank)
        for t_index, target in enumerate(session["targets"]):
            projected[t_index] = [({"blend": "Normal"}, prepare_texture(
                session_id, target["texture_set"], 16, 16, blank, blank, channel_id=session_channel(session)))]
        return (projected, None, unknown), ""
    warnings = []
    for t_index, items in projected.items():
        check()
        target = session["targets"][t_index]
        fixes, warning = _match_krita(session, target, [(item, images["color"], images["mask"]) for item, images in items],
                                      FIX_SIZE, os.path.join(session_dir, "projected_" + safe_name(target["texture_set"])))
        items += [(item, prepare_texture(session_id, target["texture_set"], *item["size"], path, white, item["blend"],
                                         "_fix_" + item["blend"].lower())) for item, path, white in fixes]
        warnings += [warning] if warning else []
    return (projected, ideals, unknown), " ".join(warnings)


def _write_blank(path):
    """Image noire, qui sert de couleur et de masque à un texture set sans peinture."""
    image = QImage(16, 16, QImage.Format.Format_Grayscale8)
    image.fill(0)
    save_png(image, path)


def _update_target(session, target, items):
    """Calques d'un texture set : voir ``update_layers``."""
    update_layers(session["session_id"], _layer_key(session, target, 0), target["texture_set"], target["stack"],
                  LAYER_NAME, session_channel(session), items)


def _apply(session, result):
    """Crée ou met à jour un fill layer par calque et par texture set, à partir du résultat de ``_project``."""
    projected, ideals, unknown = result
    if ideals is None:  # rien n'est peint
        for t_index, target in enumerate(session["targets"]):
            if _has_layers(session, target):
                _update_target(session, target, projected[t_index])
        return tr("Nothing is painted anymore: the layers in Painter are now empty.")
    applied = []
    for t_index, target in enumerate(session["targets"]):
        items = projected.get(t_index, [])
        if items or _has_layers(session, target):
            _update_target(session, target, items)
        if not items:
            delete_empty_group(_layer_key(session, target, 0))
            continue
        label = target["texture_set"]
        modes = [item["blend"] for item, _ in items if item["blend"] != "Normal" and "label" not in item]
        if modes:
            label += " [{}]".format(", ".join(modes))
        proj_w, ideal = max(item.get("width", 0) for item, _ in items), ideals[t_index]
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
        warning = tr("Blending mode with no equivalent in Painter, applied as Normal: {}.").format(", ".join(unknown))
        sp.logging.warning("[Krita Bridge] " + warning)
        message += " " + warning
    return message


def _message_layers(message, session, preview=False):
    """Calques du message, chemins contrôlés : ``layers`` ou, à défaut, la seule ``image``. ``[{"image", "mask", "ids",
    "name", "blend": mode Krita}]``. ``preview`` : aperçu Live, avec un masque séparé obligatoire."""
    raw = message_layers(message) or [{"image": message.get("image", ""), "mask": message.get("mask")}]
    return [dict(layer_identity(entry), image=checked_image(entry.get("image"), session),
                 mask=checked_image(entry.get("mask"), session) if preview else None) for entry in raw]


def _prepare_session(session, layers):
    """Ce qui demande l'API de Painter avant de projeter dans un thread."""
    load_numpy()
    if not session.get("alignment"):  # ancienne session : l'alignement se calcule avec l'API de Painter
        session["alignment"] = load_scene_mesh(
            os.path.join(storage.session_dir(session["session_id"]), "mesh.obj"))[1]
    if any(blend_modes.painter_mode(layer["blend"]) not in (None, "Normal") for layer in layers):
        _export_bases(session)


def handle_return(message, done):
    """Callback du serveur TCP pour ``action == "apply_view_paintover"``. Voir ``run_send``."""
    session = session_for_message(message, "view")
    layers = _message_layers(message, session)
    _prepare_session(session, layers)
    factor, limit = projection_scale(), projection_limit()
    run_send(message, session, lambda check: _project(session, layers, factor, limit, check),
             lambda result: apply_or_defer(session, lambda: _apply(session, result)), done)


# --------------------------------------------------------------------------- mode Live

def handle_live(message, done):
    """Callback du serveur TCP pour ``action == "live_view_paintover"`` : aperçu réduit, après chaque trait."""
    session = session_for_message(message, "view")
    layers = _message_layers(message, session, preview=True)
    _prepare_session(session, layers)
    run_send(message, session, lambda check: _project_live(session, layers, check),
             lambda projected: apply_or_defer(session, lambda: _apply_live(session, projected)), done, "Live preview")


def _projection_maps(session, width, height, check):
    """Une ``ProjectionMap`` par texture set, gardées en mémoire pour les aperçus suivants de ce document."""
    from . import reproject  # pylint: disable=import-outside-toplevel
    key = session["session_id"], width, height
    if key not in _live_maps:
        limit = LIVE_SIZES[max(width, height) > LIVE_SIZES[0]]
        mesh, cam, zbuf, zcam, pc, radius = _scene(session, width, height)
        maps = [reproject.ProjectionMap(mesh, cam, zbuf, pc, target["materials"], *fix_size(
            target["width"], target["height"], limit), radius, zcam, check) for target in session["targets"]]
        _live_maps.clear()  # un seul document à la fois : plusieurs centaines de Mo
        _live_bands.clear()
        _live_maps[key] = maps
    return _live_maps[key]


def _project_live(session, layers, check):
    """Projette un aperçu et écrit les images à importer. Renvoie (``[[(réglages, couleur, masque)]]`` par texture set,
    avertissement pour le log). Un texture set sans peinture reçoit une image vide : ses calques ne sont pas supprimés à
    chaque annulation. Sans l'API de Painter : tourne dans un thread."""
    np = load_numpy()
    session_dir = storage.session_dir(session["session_id"])
    _painter_modes(session, layers)
    stamp = "projected_live_{}".format(int(time.time() * 1000))

    paints = []
    for layer in layers:
        color, mask = QImage(layer["image"]), QImage(layer["mask"])
        if color.isNull() or mask.isNull() or color.size() != mask.size():
            raise BridgeError(tr("Unreadable image: {}").format(layer["image"]))
        paint = qimage_to_rgba(np, color, color.width(), color.height()).copy()
        paint[..., 3] = qimage_to_rgba(np, mask, mask.width(), mask.height())[..., 0]
        paints.append(paint)
    maps = _projection_maps(session, paints[0].shape[1], paints[0].shape[0], check)

    blank = os.path.join(session_dir, stamp + "_blank.png")
    _write_blank(blank)
    projected, warnings = [], []
    for t_index, (target, projection) in enumerate(zip(session["targets"], maps)):
        items = []
        for index, (layer, paint) in enumerate(zip(layers, paints)):
            check()
            if paint.shape[:2] != projection.screen[::-1]:
                raise BridgeError(tr("Unreadable image: {}").format(layer["image"]))
            fast = index < max(1, LIVE_FAST_LAYERS // len(maps))
            out = projection.project(paint, key=index if fast else None)
            if not out[..., 3].any():
                continue
            height, width = out.shape[:2]
            paths = [os.path.join(session_dir, "{}_{}_{}{}.png".format(stamp, t_index, index, end)) for end in ("", "_mask")]
            for path, pixels, channels in ((paths[0], out[..., :3], 3), (paths[1], out[..., 3], 1)):
                with open(path, "wb") as f:
                    f.write(fast_png.encode(pixels.tobytes(), width, height, width * channels, channels,
                                            _live_bands.setdefault((t_index, index, channels), {}) if fast else None))
            items.append((layer, *paths))
        if items:
            fixes, warning = _match_krita(session, target, items, FIX_LIVE_SIZE,
                                          os.path.join(session_dir, "{}_{}".format(stamp, t_index)))
            items += fixes
            warnings += [warning] if warning else []
        projected.append(items or [({"blend": "Normal"}, blank, blank)])
    _remove_old_previews(session_dir)
    return projected, " ".join(warnings)


def _remove_old_previews(session_dir):
    """Garde les ``LIVE_KEPT`` derniers aperçus projetés."""
    names = [name for name in os.listdir(session_dir) if name.startswith("projected_live_")]
    stamp = lambda name: name[:-4].split("_")[2]  # plusieurs fichiers par aperçu
    kept = sorted(set(map(stamp, names)))[-LIVE_KEPT:]
    for name in names:
        if stamp(name) not in kept:
            try:
                os.remove(os.path.join(session_dir, name))
            except OSError:
                pass  # encore lu par Painter : il partira au prochain aperçu


def _apply_live(session, projected):
    for target, items in zip(session["targets"], projected):
        if "name" in items[0][0] or _has_layers(session, target):  # sans nom : texture set sans peinture
            _update_target(session, target, [(item, import_preview(image, mask)) for item, image, mask in items])
    return tr("Projection applied to: {}.").format(", ".join(target["texture_set"] for target in session["targets"]))
