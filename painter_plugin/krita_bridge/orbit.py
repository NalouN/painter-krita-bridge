"""Déplacer la caméra de Painter depuis Krita : tourner, glisser, zoomer, cadrer (module pur, sans numpy).

Mêmes conventions que ``reproject.CameraModel`` : regard vers -Z, Y en haut, X à droite, ``R = Rx·Ry·Rz``.
Une matrice est une liste de lignes ; ses colonnes sont les axes droite, haut et arrière de la caméra.
"""
import math

MAX_ELEVATION = 89.0  # degrés : s'arrête avant la verticale, où la vue basculerait
FRAME_MARGIN = 1.08


def _multiply(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _apply(m, v):
    return [sum(m[i][k] * v[k] for k in range(3)) for i in range(3)]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _axis(m, index):
    return [row[index] for row in m]


def _around(axis, degrees):
    """Rotation autour d'un axe unitaire quelconque."""
    x, y, z = axis
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    t = 1 - c
    return [[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
            [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
            [t * x * z - s * y, t * y * z + s * x, t * z * z + c]]


def matrix(rotation):
    x, y, z = rotation
    return _multiply(_around((1, 0, 0), x), _multiply(_around((0, 1, 0), y), _around((0, 0, 1), z)))


def angles(m):
    """Angles d'Euler (degrés) tels que ``matrix(angles(m)) == m``."""
    y = math.asin(max(-1.0, min(1.0, m[0][2])))
    if abs(m[0][2]) < 1 - 1e-9:
        x, z = math.atan2(-m[1][2], m[2][2]), math.atan2(-m[0][1], m[0][0])
    else:  # X et Z tournent alors autour du même axe : tout mettre dans X
        x, z = math.atan2(m[2][1], m[1][1]), 0.0
    return [math.degrees(v) for v in (x, y, z)]


def orbit(position, rotation, center, yaw, pitch):
    """(position, rotation) après une rotation autour de ``center`` (degrés)."""
    m = matrix(rotation)
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, m[1][2]))))
    limit = max(MAX_ELEVATION, abs(elevation))
    pitch = elevation - max(-limit, min(limit, elevation - pitch))
    turn = _multiply(_around((0, 1, 0), yaw), _around(_axis(m, 0), pitch))
    offset = _apply(turn, [p - c for p, c in zip(position, center)])
    return [c + o for c, o in zip(center, offset)], angles(_multiply(turn, m))


def distance(position, rotation, center, radius):
    """Distance du modèle le long du regard, jamais nulle pour pouvoir toujours reculer."""
    back = _axis(matrix(rotation), 2)
    return max(_dot([p - c for p, c in zip(position, center)], back), 0.05 * radius)


def move(position, rotation, right, up, back):
    """Position déplacée le long des axes de la caméra."""
    m = matrix(rotation)
    return [p + r for p, r in zip(position, _apply(m, [right, up, back]))]


def frame(rotation, center, dimensions, tan_x, tan_y):
    """Cadre la boîte du modèle sans changer l'angle de vue.

    Renvoie (position, demi-hauteur) : la seconde sert à la vue orthographique. ``tan_x``, ``tan_y`` :
    tangentes des demi-angles de la partie visible (leur rapport suffit en orthographique)."""
    m = matrix(rotation)
    corners = [[sx * dimensions[0] / 2, sy * dimensions[1] / 2, sz * dimensions[2] / 2]
               for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    local = [[_dot(c, _axis(m, i)) for i in range(3)] for c in corners]
    away = max(max(abs(x) / tan_x, abs(y) / tan_y) + z for x, y, z in local) * FRAME_MARGIN
    half_height = max(max(abs(x) * tan_y / tan_x, abs(y)) for x, y, _ in local) * FRAME_MARGIN
    return move(center, rotation, 0, 0, away), half_height
