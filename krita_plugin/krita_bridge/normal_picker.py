"""Sphère du panneau Krita : choisit la direction à peindre dans une normal map."""
from krita import Krita, ManagedColor
from PyQt5.QtCore import QPointF, QSize, Qt
from PyQt5.QtGui import QColor, QImage, QPainter, QPen
from PyQt5.QtWidgets import QSizePolicy, QWidget

from . import normal_color
from .texts import tr

SIZE = 140


def _foreground():
    """Couleur du pinceau (r, g, b) de 0 à 255, ou None."""
    window = Krita.instance().activeWindow()
    view = window.activeView() if window is not None else None
    color = view.foregroundColor() if view is not None and view.document() is not None else None
    if color is None or color.colorModel() != "RGBA":
        return None
    return tuple(value * 255 for value in color.componentsOrdered()[:3])


def _set_foreground(rgb):
    window = Krita.instance().activeWindow()
    view = window.activeView() if window is not None else None
    doc = view.document() if view is not None else None
    if doc is None or doc.colorModel() != "RGBA":
        return
    # Profil du document : une conversion changerait la couleur, donc la direction.
    color = ManagedColor(doc.colorModel(), doc.colorDepth(), doc.colorProfile())
    r, g, b = (value / 255 for value in rgb)
    # Krita range les composantes en bleu, vert, rouge pour les entiers, en rouge, vert, bleu pour les flottants.
    color.setComponents([b, g, r, 1.0] if doc.colorDepth().startswith("U") else [r, g, b, 1.0])
    view.setForeGroundColor(color)


class NormalPicker(QWidget):
    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setToolTip(tr("Click where the surface should face: the brush takes this color.\n"
                           "Center: flat. Top: facing up. Edge: very steep.\n"
                           "Works with any brush. Krita's 'Tangent normal' brushes follow the pen tilt instead."))
        self._ratio = 0
        self._image = None

    def sizeHint(self):  # pylint: disable=invalid-name
        return QSize(SIZE, SIZE + 4)

    def _origin(self):
        return QPointF((self.width() - SIZE) / 2, (self.height() - SIZE) / 2)

    def paintEvent(self, _event):  # pylint: disable=invalid-name
        ratio = self.devicePixelRatioF()
        if ratio != self._ratio:
            size = round(SIZE * ratio)
            self._image = QImage(normal_color.sphere(size), size, size, size * 4, QImage.Format_ARGB32).copy()
            self._image.setDevicePixelRatio(ratio)
            self._ratio = ratio
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        origin = self._origin()
        painter.drawImage(origin, self._image)
        color = _foreground()
        position = normal_color.position_of(color) if color is not None else None
        if position is not None:
            center = origin + QPointF(1 + position[0], 1 - position[1]) * (SIZE / 2)
            for tint, radius in ((QColor(0, 0, 0), 6), (QColor(255, 255, 255), 5)):
                painter.setPen(QPen(tint, 1.5))
                painter.drawEllipse(center, radius, radius)
        painter.end()

    def _pick(self, event):
        point = (event.localPos() - self._origin()) / (SIZE / 2)
        _set_foreground(normal_color.color_at(point.x() - 1, 1 - point.y()))
        self.update()

    def mousePressEvent(self, event):  # pylint: disable=invalid-name
        if event.button() == Qt.LeftButton:
            self._pick(event)

    def mouseMoveEvent(self, event):  # pylint: disable=invalid-name
        if event.buttons() & Qt.LeftButton:
            self._pick(event)
