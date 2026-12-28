"""Image de la fenêtre « Normal depuis la Base Color » : zoom, déplacement et direction de la lumière.

PySide6 seulement, sans l'API de Painter. Les positions dans l'image vont de 0 à 1, première ligne en haut."""
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QSizePolicy, QWidget

from .texts import tr

MAX_ZOOM = 32.0
WHEEL_STEP, BUTTON_STEP = 1.25, 1.5
LIGHT_RADIUS, LIGHT_MARGIN = 22, 8
MAX_TILT = 0.9  # une lumière rasante rendrait l'aperçu noir
DEFAULT_LIGHT = (-0.5, 0.5)
BACKGROUND = "#262626"
OVERLAY_BUTTON = """
QPushButton { background: rgba(40, 40, 40, 210); color: #e0e0e0; border: 1px solid #555555; border-radius: 3px;
              padding: 2px 8px; min-width: 12px; max-width: 2000px; }
QPushButton:hover { background: #585858; }
QPushButton:focus { border-color: #5fd3c7; }
"""


class ReliefView(QWidget):
    view_changed = Signal()  # zoom, déplacement ou taille
    light_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(260, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(tr("Wheel: zoom. Drag: move. Double-click: see the whole texture."))
        self.light = DEFAULT_LIGHT  # (droite, haut)
        self.show_light = True
        self._image = None  # texture entière
        self._detail = None  # (image plus nette, QRectF de sa zone)
        self._message = ""
        self._zoom, self._center = 1.0, QPointF(0.5, 0.5)
        self._grab = None  # "light", ou dernière position de la souris pendant un déplacement

        self.zoom_out, self.fit_button, self.zoom_in = QPushButton("-"), QPushButton(), QPushButton("+")
        row = QHBoxLayout()
        row.setSpacing(4)
        for button, name, action in ((self.zoom_out, tr("Zoom out"), lambda: self.zoom_by(1 / BUTTON_STEP)),
                                     (self.fit_button, tr("See the whole texture"), self.fit),
                                     (self.zoom_in, tr("Zoom in"), lambda: self.zoom_by(BUTTON_STEP))):
            button.setAutoDefault(False)
            button.setStyleSheet(OVERLAY_BUTTON)
            button.setCursor(Qt.CursorShape.ArrowCursor)
            button.setToolTip(name)
            button.setAccessibleName(name)
            button.clicked.connect(action)
            row.addWidget(button)
        row.addStretch(1)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addLayout(row)
        layout.setAlignment(row, Qt.AlignmentFlag.AlignBottom)
        self._update_label()

    def sizeHint(self):  # pylint: disable=invalid-name
        return QSize(420, 380)

    # ------------------------------------------------------------------ images

    def set_image(self, image):
        first = self._image is None
        self._image = image
        if first:
            self._move()
        self.update()

    def set_detail(self, image, area):
        """``image`` : la zone ``area`` (gauche, haut, droite, bas) en plus net. None pour l'enlever."""
        self._detail = None if image is None else (image, QRectF(QPointF(*area[:2]), QPointF(*area[2:])))
        self.update()

    def set_message(self, text):
        if text != self._message:
            self._message = text
            self.update()

    # ------------------------------------------------------------------ zoom

    def _target(self):
        """Place de la texture entière dans le widget."""
        ratio = self._image.width() / self._image.height()
        width = min(self.width(), self.height() * ratio) * self._zoom
        size = QPointF(width, width / ratio)
        return QRectF(self.width() / 2 - self._center.x() * size.x(), self.height() / 2 - self._center.y() * size.y(),
                      size.x(), size.y())

    def visible_area(self):
        """Partie visible de la texture : (gauche, haut, droite, bas)."""
        if self._image is None:
            return 0.0, 0.0, 1.0, 1.0
        place = self._target()
        return (max(0.0, -place.x() / place.width()), max(0.0, -place.y() / place.height()),
                min(1.0, (self.width() - place.x()) / place.width()),
                min(1.0, (self.height() - place.y()) / place.height()))

    def magnification(self):
        """Pixels d'écran pour un pixel de l'image."""
        if self._image is None:
            return 0.0
        return self._target().width() * self.devicePixelRatioF() / self._image.width()

    def _move(self):
        """Garde la texture dans le widget : centrée si elle est plus petite."""
        if self._image is not None:
            place = self._target()

            def limit(value, size, shown):
                half = shown / (2 * size)
                return 0.5 if half >= 0.5 else min(1 - half, max(half, value))

            self._center = QPointF(limit(self._center.x(), place.width(), self.width()),
                                   limit(self._center.y(), place.height(), self.height()))
        self._update_label()
        self.update()
        self.view_changed.emit()

    def _update_label(self):
        self.fit_button.setText("{} %".format(round(self._zoom * 100)))

    def fit(self):
        self._zoom, self._center = 1.0, QPointF(0.5, 0.5)
        self._move()

    def zoom_by(self, factor, position=None):
        """``position`` : point du widget qui reste en place, le centre par défaut."""
        if self._image is None:
            return
        position = position or QPointF(self.width() / 2, self.height() / 2)
        before = self._target()
        point = QPointF((position.x() - before.x()) / before.width(), (position.y() - before.y()) / before.height())
        self._zoom = min(MAX_ZOOM, max(1.0, self._zoom * factor))
        after = self._target()
        self._center = QPointF(point.x() - (position.x() - self.width() / 2) / after.width(),
                               point.y() - (position.y() - self.height() / 2) / after.height())
        self._move()

    # ------------------------------------------------------------------ souris

    def _light_center(self):
        return QPointF(self.width() - LIGHT_MARGIN - LIGHT_RADIUS, LIGHT_MARGIN + LIGHT_RADIUS)

    def _set_light(self, position):
        offset = (position - self._light_center()) / LIGHT_RADIUS
        scale = min(1.0, MAX_TILT / max(1e-6, math.hypot(offset.x(), offset.y())))
        self.light = (offset.x() * scale, -offset.y() * scale)
        self.update()
        self.light_changed.emit()

    def _on_light(self, position):
        offset = position - self._light_center()
        return self.show_light and math.hypot(offset.x(), offset.y()) <= LIGHT_RADIUS

    def mousePressEvent(self, event):  # pylint: disable=invalid-name
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._on_light(event.position()):
            self._grab = "light"
            self._set_light(event.position())
        else:
            self._grab = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):  # pylint: disable=invalid-name
        if self._grab == "light":
            self._set_light(event.position())
        elif self._grab is not None and self._image is not None:
            place, moved = self._target(), event.position() - self._grab
            self._center -= QPointF(moved.x() / place.width(), moved.y() / place.height())
            self._grab = event.position()
            self._move()

    def mouseReleaseEvent(self, _event):  # pylint: disable=invalid-name
        self._grab = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, event):  # pylint: disable=invalid-name
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._on_light(event.position()):
            self.light = DEFAULT_LIGHT
            self.update()
            self.light_changed.emit()
        else:
            self.fit()

    def wheelEvent(self, event):  # pylint: disable=invalid-name
        steps = event.angleDelta().y() / 120
        if steps:
            self.zoom_by(WHEEL_STEP ** steps, event.position())
        event.accept()

    def resizeEvent(self, event):  # pylint: disable=invalid-name
        super().resizeEvent(event)
        self._move()

    # ------------------------------------------------------------------ dessin

    def paintEvent(self, _event):  # pylint: disable=invalid-name
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(BACKGROUND))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._image is not None:
            place = self._target()
            self._draw(painter, self._image, place)
            if self._detail is not None:
                image, area = self._detail
                self._draw(painter, image, QRectF(place.x() + area.x() * place.width(),
                                                  place.y() + area.y() * place.height(),
                                                  area.width() * place.width(), area.height() * place.height()))
        if self.show_light:
            center, (x, y) = self._light_center(), self.light
            painter.setPen(QPen(QColor("#a5a5a5"), 1))
            painter.setBrush(QColor(40, 40, 40, 210))
            painter.drawEllipse(center, LIGHT_RADIUS, LIGHT_RADIUS)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#ffd873"))
            painter.drawEllipse(center + QPointF(x, -y) * LIGHT_RADIUS, 5, 5)
        if self._message:
            box = QRectF(painter.fontMetrics().boundingRect(self._message)).adjusted(-8, -4, 8, 4)
            box.moveTopLeft(QPointF(8, 8))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(40, 40, 40, 210))
            painter.drawRoundedRect(box, 3, 3)
            painter.setPen(QColor("#e0e0e0"))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self._message)
        painter.end()

    def _draw(self, painter, image, place):
        """Dessine ``image`` dans ``place``. Très réduite, elle est d'abord rétrécie : Qt sauterait des pixels."""
        ratio = self.devicePixelRatioF()
        width, height = round(place.width() * ratio), round(place.height() * ratio)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if 0 < width < image.width() * 0.75 and height > 0:
            image = image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        painter.drawImage(place, image, QRectF(image.rect()))
