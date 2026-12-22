"""Panneau « Painter View » : image en direct de la vue 3D de Painter, même cachée derrière Krita."""
import json
import os
import socket
import threading
import time
import traceback

from krita import DockWidget, Krita
from PyQt5.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QImage, QPainter
from PyQt5.QtWidgets import QSizePolicy, QWidget

from . import docker, window_capture
from .texts import tr

INTERVAL_S = 0.15  # entre deux images
LOCATE_S = 3.0  # entre deux demandes à Painter : la vue bouge quand on ouvre ou ferme un de ses panneaux
PAINTER_TIMEOUT_S = 2  # Painter ne répond pas pendant un long calcul : ne pas figer l'image pour autant
MAX_FAILURES = 10  # captures ratées de suite avant d'afficher un message
MOVING_S = 0.5  # après un mouvement, images plus rapprochées pendant ce temps
DEGREES_PER_PIXEL = 0.4

_views = []


def _view_of(window):
    """Panneau de cette fenêtre de Krita, ou None."""
    for view in list(_views):
        try:
            if view.parent() is window:
                return view
        except RuntimeError:
            _views.remove(view)  # fenêtre fermée
    return None


def is_shown(window):
    view = _view_of(window)
    return view is not None and view.shown


def toggle_view(window):
    """Affiche le panneau (au premier plan s'il est derrière un autre onglet), ou le ferme s'il est visible."""
    view = _view_of(window)
    if view is None:
        return
    if view.shown:
        view.set_wanted(False)
        view.setVisible(False)
    else:
        view.set_wanted(True)
        view.setVisible(True)
        view.raise_()


class _Watcher(threading.Thread):
    """Photographie Painter en boucle, hors du thread principal. Ne touche pas à l'API Krita."""

    def __init__(self, session, session_dir, size, emit):
        super().__init__(daemon=True)
        self.size = size  # taille disponible en pixels, mise à jour par le panneau
        self._session = session
        self._session_path = os.path.join(session_dir, "session.json")
        self._port = session["port"]
        self._moves = {}  # mouvements de caméra pas encore envoyés
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self.displayed = threading.Event()  # l'image précédente est affichée : la suivante peut partir
        self.displayed.set()
        self._emit = emit
        self._stopped = threading.Event()

    def stop(self):
        self._stopped.set()
        self._wake.set()

    def move(self, kind, *values):
        """Ajoute un mouvement. Ceux qui arrivent pendant un envoi sont réunis dans le suivant."""
        with self._lock:
            old = self._moves.get(kind)
            if kind == "frame":
                self._moves = {}  # le cadrage annule les mouvements en attente
            elif old:
                values = [old[0] * values[0]] if kind == "zoom" else [a + b for a, b in zip(old, values)]
            self._moves[kind] = list(values)
        self._wake.set()

    def _reload_port(self):
        """Painter a pu redémarrer sur un autre port : il l'écrit dans session.json quand on y rouvre le document."""
        try:
            with open(self._session_path, "r", encoding="utf-8") as f:
                self._port = int(json.load(f)["port"])
        except (OSError, ValueError, KeyError, TypeError):
            pass  # garder le port connu

    def _send_moves(self, area):
        """Envoie les mouvements en attente. Renvoie False s'il n'y en a pas."""
        with self._lock:
            moves, self._moves = self._moves, {}
        if not moves:
            return False
        _, _, width, height = window_capture.crop(area, *self.size)
        if "frame" in moves:
            moves["frame"] = [width / area[2], height / area[3]]
        if "pan" in moves:  # fraction du panneau -> fraction de toute la vue, dont une partie est rognée
            moves["pan"] = [v * height / area[3] for v in moves["pan"]]
        docker.send_message(self._port, dict(
            moves, action="move_view", session_id=self._session["session_id"], token=self._session["token"]),
                            PAINTER_TIMEOUT_S)
        return True

    def run(self):
        place, located, previous, moved, failures = None, 0.0, None, 0.0, 0
        while not self._stopped.is_set():
            self._wake.clear()
            start = time.monotonic()
            pixels, text = None, ""
            try:
                if place is None or start - located > LOCATE_S:
                    place = json.loads(docker.send_message(
                        self._port, {"action": "locate_view"}, PAINTER_TIMEOUT_S))
                    located = start
                if not window_capture.is_open(place["window"]):
                    place = None
                elif window_capture.is_minimized(place["window"]):
                    text = tr("Painter is minimized: restore its window. It can stay behind Krita.")
                else:
                    if self._send_moves(place["area"]):
                        moved = start
                    size = self.size
                    pixels = window_capture.grab(place["window"], window_capture.crop(place["area"], *size), *size)
                    failures = 0 if pixels else failures + 1
                    if failures >= MAX_FAILURES:
                        text = tr("The Painter view cannot be captured.")
            except socket.timeout:
                located = time.monotonic()  # garder la dernière position connue
                if place is None:
                    text = tr("Painter is busy: its view will appear when it answers.")
            except docker.BridgeError as exc:
                place, text = None, str(exc)
            except (OSError, ValueError, KeyError, TypeError):
                place, text = None, tr("Painter is not reachable. Open it with the plugin enabled.")
                self._reload_port()
            except Exception as exc:  # pylint: disable=broad-except  # sinon le panneau resterait figé sans rien dire
                print("[Krita Bridge] Painter view: {}".format(traceback.format_exc()))
                place, text = None, str(exc) or type(exc).__name__
            current = (pixels, text)
            if (pixels or text) and current != previous and self.displayed.is_set() and not self._stopped.is_set():
                previous = current
                self.displayed.clear()
                try:
                    self._emit(self, pixels, text)
                except (RuntimeError, AttributeError):
                    return  # panneau détruit
            # Au moins autant de repos que de travail ; inutile d'insister si Painter est absent.
            worked = time.monotonic() - start
            if place is None:
                self._stopped.wait(LOCATE_S)
            elif start - moved < MOVING_S:
                self._stopped.wait(0.02)
            else:
                self._wake.wait(max(INTERVAL_S, worked))


class _Picture(QWidget):
    """Image centrée, ou texte s'il n'y en a pas. La souris déplace la caméra de Painter."""

    def __init__(self, move):
        super().__init__()
        self._move = move
        self._drag = None  # dernière position pendant un glisser
        self.setToolTip(tr("Drag: turn the model. Right or middle drag: move. Wheel: zoom.\n"
                           "Double-click: frame the model. This moves the camera in Painter too."))
        self.image = None
        self.text = ""
        self.setMinimumSize(120, 90)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def sizeHint(self):  # pylint: disable=invalid-name
        return QSize(360, 260)

    def mousePressEvent(self, event):  # pylint: disable=invalid-name
        self._drag = event.pos()

    def mouseReleaseEvent(self, _event):  # pylint: disable=invalid-name
        self._drag = None

    def mouseMoveEvent(self, event):  # pylint: disable=invalid-name
        if self._drag is None or not event.buttons():
            return
        delta, self._drag = event.pos() - self._drag, event.pos()
        if event.buttons() & Qt.LeftButton:
            self._move("orbit", -delta.x() * DEGREES_PER_PIXEL, -delta.y() * DEGREES_PER_PIXEL)
        else:
            height = max(1, self.height())
            self._move("pan", -delta.x() / height, delta.y() / height)

    def mouseDoubleClickEvent(self, _event):  # pylint: disable=invalid-name
        self._drag = None
        self._move("frame", 1.0, 1.0)

    def contextMenuEvent(self, event):  # pylint: disable=invalid-name
        event.accept()  # le clic droit sert à déplacer la vue

    def wheelEvent(self, event):  # pylint: disable=invalid-name
        self._move("zoom", 0.9 ** (event.angleDelta().y() / 120))
        event.accept()

    def paintEvent(self, _event):  # pylint: disable=invalid-name
        painter = QPainter(self)
        if self.image is not None:
            # Entre deux images, la taille du panneau peut avoir changé.
            size = self.image.size().scaled(self.size(), Qt.KeepAspectRatio)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.translate((self.width() - size.width()) // 2, (self.height() - size.height()) // 2)
            painter.scale(size.width() / self.image.width(), size.height() / self.image.height())
            painter.drawImage(0, 0, self.image)
        else:
            painter.drawText(self.rect().adjusted(8, 8, -8, -8), Qt.AlignCenter | Qt.TextWordWrap, self.text)
        painter.end()


class PainterViewDocker(DockWidget):
    _frame = pyqtSignal(object, object, str)  # _Watcher, (pixels, largeur, hauteur) ou None, message

    def __init__(self):
        super().__init__()
        self.setWindowTitle(tr("Painter View"))
        self._watcher = None
        self._session_id = None
        self._wanted = False  # demandé par l'utilisateur depuis le démarrage de Krita
        self.shown = False  # isVisible() reste vrai derrière un autre onglet
        self._picture = _Picture(self._move_camera)
        self.setWidget(self._picture)
        self._frame.connect(self._on_frame, Qt.QueuedConnection)
        self.visibilityChanged.connect(self._on_visibility)
        self.toggleViewAction().triggered.connect(self.set_wanted)  # menu Configuration > Panneaux
        _views.append(self)

    def set_wanted(self, wanted):
        self._wanted = wanted
        self._on_visibility(self.shown)

    def _hide_unwanted(self):
        if not self._wanted:
            self.setVisible(False)

    def _pixels_available(self):
        ratio = self._picture.devicePixelRatioF()
        return int(self._picture.width() * ratio), int(self._picture.height() * ratio)

    def _update_watcher(self):
        """Surveille Painter seulement si le panneau est visible et le document lié à Painter."""
        session, session_dir = docker.session_for(Krita.instance().activeDocument())
        session_id = session.get("session_id") if session is not None and self.shown and self._wanted else None
        if self._watcher is not None and self._watcher.is_alive() and session_id == self._session_id:
            return
        self._stop()
        self._session_id = session_id
        if session_id is not None:
            self._watcher = _Watcher(session, session_dir, self._pixels_available(), self._frame.emit)
            self._watcher.start()
        else:
            self._picture.image = None
            self._picture.text = tr("Open a document from Painter to see its 3D view here.")
            self._picture.update()

    def _move_camera(self, kind, *values):
        # Sans image, les gestes s'accumuleraient et la caméra sauterait au retour de Painter.
        if self._watcher is not None and self._picture.image is not None:
            self._watcher.move(kind, *values)

    def _stop(self):
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None

    def _on_frame(self, watcher, pixels, text):
        watcher.displayed.set()
        if watcher is not self._watcher:
            return  # image d'une surveillance arrêtée
        if pixels is None:
            self._picture.image = None
        else:
            data, width, height = pixels
            self._picture.image = QImage(data, width, height, width * 4, QImage.Format_RGB32).copy()
        self._picture.text = text
        self._picture.update()

    def _on_visibility(self, visible):
        self.shown = visible
        if visible and self._wanted:
            self._update_watcher()
        else:
            self._stop()
        docker.refresh_dockers()  # texte du bouton afficher / masquer

    def showEvent(self, event):  # pylint: disable=invalid-name
        super().showEvent(event)
        # Krita rouvre les panneaux de la dernière fois : celui-ci reste caché tant qu'on ne le demande pas.
        # Après coup, car le menu affiche le panneau avant de prévenir, et Krita est en train de tout replacer.
        if not self._wanted:
            QTimer.singleShot(0, self._hide_unwanted)

    def closeEvent(self, event):  # pylint: disable=invalid-name
        self._wanted = False
        super().closeEvent(event)

    def hideEvent(self, event):  # pylint: disable=invalid-name
        super().hideEvent(event)
        self._stop()

    def resizeEvent(self, event):  # pylint: disable=invalid-name
        super().resizeEvent(event)
        if self._watcher is not None:
            self._watcher.size = self._pixels_available()

    def canvasChanged(self, _canvas):  # pylint: disable=invalid-name
        self._update_watcher()
