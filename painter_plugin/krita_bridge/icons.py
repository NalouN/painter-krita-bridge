"""Icônes du panneau, dessinées au trait sur une grille de 16 x 16 : nettes à toutes les échelles, sans fichier image."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

GRID = 16
SCALES = (1, 2, 3)  # écrans normaux et haute densité
COLOR_DISABLED = "#808080"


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


def _brush():
    path = _lines([(6.5, 8), (12.5, 2), (14, 3.5), (8, 9.5)])
    path.moveTo(6.5, 8)
    path.cubicTo(3.5, 8, 4.5, 12, 2, 13)
    path.cubicTo(5, 14.5, 8.5, 13, 8, 9.5)
    path.closeSubpath()
    return path


def _drop():
    path = QPainterPath(QPointF(8, 1.5))
    path.cubicTo(10, 4.5, 12.5, 7, 12.5, 10)
    path.cubicTo(12.5, 12.5, 10.5, 14.5, 8, 14.5)
    path.cubicTo(5.5, 14.5, 3.5, 12.5, 3.5, 10)
    path.cubicTo(3.5, 7, 6, 4.5, 8, 1.5)
    return path


def _relief():
    return _lines([(1.5, 13), (6, 4), (9, 10), (11, 7), (14.5, 13), (1.5, 13)])


def _mirror():
    return _lines([(8, 1.5), (8, 4)], [(8, 6.75), (8, 9.25)], [(8, 12), (8, 14.5)],
                  [(5.5, 3.5), (5.5, 12.5), (1.5, 12.5), (5.5, 3.5)], [(10.5, 3.5), (10.5, 12.5), (14.5, 12.5), (10.5, 3.5)])


def _folder():
    return _lines([(1.5, 13), (1.5, 3.5), (6, 3.5), (7.5, 5.5), (14.5, 5.5), (14.5, 13), (1.5, 13)])


def _gear():
    points = []
    for tooth in range(8):
        for offset, radius in ((-15, 5), (-9, 6.7), (9, 6.7), (15, 5)):
            angle = math.radians(tooth * 45 + offset)
            points.append((8 + radius * math.cos(angle), 8 + radius * math.sin(angle)))
    path = _lines(points + points[:1])
    path.addEllipse(QPointF(8, 8), 2.2, 2.2)
    return path


SHAPES = {"uv": _uv, "cube": _cube, "brush": _brush, "drop": _drop, "relief": _relief, "mirror": _mirror, "folder": _folder, "gear": _gear}


def icon(name, color, color_on=None):
    """``color_on`` : couleur quand le bouton est coché."""
    result = QIcon()
    for mode, state, value in ((QIcon.Mode.Normal, QIcon.State.Off, color),
                               (QIcon.Mode.Normal, QIcon.State.On, color_on or color),
                               (QIcon.Mode.Disabled, QIcon.State.Off, COLOR_DISABLED)):
        for scale in SCALES:
            pixmap = QPixmap(GRID * scale, GRID * scale)
            pixmap.setDevicePixelRatio(scale)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(value), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(SHAPES[name]())
            painter.end()
            result.addPixmap(pixmap, mode, state)
    return result
