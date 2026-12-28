"""Icônes du panneau, dans le même style que celles du plugin Painter (son icons.py, en PySide6)."""
import math

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

GRID = 16
SCALES = (1, 2, 3)  # écrans normaux et haute densité


def _lines(*polylines):
    path = QPainterPath()
    for points in polylines:
        path.moveTo(*points[0])
        for point in points[1:]:
            path.lineTo(*point)
    return path


def _uv():
    path = _lines([(8, 2), (8, 14)], [(2, 8), (14, 8)])
    path.addRect(QRectF(2, 2, 12, 12))
    return path


def _cube():
    return _lines([(8, 1.5), (14, 4.75), (14, 11.25), (8, 14.5), (2, 11.25), (2, 4.75), (8, 1.5)],
                  [(2, 4.75), (8, 8), (14, 4.75)], [(8, 8), (8, 14.5)])


def _send():
    return _lines([(8, 10.5), (8, 2)], [(4.5, 5.5), (8, 2), (11.5, 5.5)], [(2, 10), (2, 14), (14, 14), (14, 10)])


def _live():
    return _lines([(9, 1.5), (3.5, 9), (7.5, 9), (7, 14.5), (12.5, 7), (8.5, 7), (9, 1.5)])


def _gear():
    points = []
    for tooth in range(8):
        for offset, radius in ((-15, 5), (-9, 6.7), (9, 6.7), (15, 5)):
            angle = math.radians(tooth * 45 + offset)
            points.append((8 + radius * math.cos(angle), 8 + radius * math.sin(angle)))
    path = _lines(points + points[:1])
    path.addEllipse(QPointF(8, 8), 2.2, 2.2)
    return path


SHAPES = {"uv": _uv, "cube": _cube, "send": _send, "live": _live, "gear": _gear}


def pixmap(name, color, scale=1):
    result = QPixmap(round(GRID * scale), round(GRID * scale))
    result.setDevicePixelRatio(scale)
    result.fill(Qt.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor(color), 1.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawPath(SHAPES[name]())
    painter.end()
    return result


def icon(name, color, color_on=None):
    """``color_on`` : couleur quand le bouton est coché."""
    result = QIcon()
    for state, value in ((QIcon.Off, color), (QIcon.On, color_on or color)):
        for scale in SCALES:
            result.addPixmap(pixmap(name, value, scale), QIcon.Normal, state)
    return result
