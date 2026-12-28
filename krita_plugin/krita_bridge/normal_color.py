"""Couleurs d'une normal map, au format OpenGL : vert vers le haut (module pur)."""
import math

FLAT = (128, 128, 255)
SNAP = 0.06  # autour du centre, la direction est exactement à plat


def color_at(x, y):
    """Couleur (r, g, b) d'une surface tournée vers ``x`` (droite) et ``y`` (haut), de -1 à 1. Au-delà du bord de la
    sphère, le point du bord le plus proche."""
    length = math.hypot(x, y)
    if length < SNAP:
        return FLAT
    if length > 1:
        x, y = x / length, y / length
    z = math.sqrt(max(0.0, 1 - x * x - y * y))
    return tuple(int(round((value * 0.5 + 0.5) * 255)) for value in (x, y, z))


def position_of(color):
    """Position (x, y) d'une couleur sur la sphère : l'inverse de ``color_at``. None si ce n'est pas une normal."""
    x, y, z = (value / 127.5 - 1 for value in color)
    length = math.sqrt(x * x + y * y + z * z)
    if z < -0.05 or not 0.8 < length < 1.2:
        return None
    x, y = x / length, y / length
    return (0.0, 0.0) if math.hypot(x, y) < SNAP else (x, y)


def sphere(size):
    """Pixels BGRA d'une sphère de ``size`` pixels, transparente autour."""
    pixels, half = bytearray(size * size * 4), size / 2
    for row in range(size):
        y = (half - row - 0.5) / half
        for column in range(size):
            x = (column + 0.5 - half) / half
            edge = (1 - math.hypot(x, y)) * half + 0.5  # bord adouci
            if edge > 0:
                r, g, b = color_at(x, y)
                offset = (row * size + column) * 4
                pixels[offset:offset + 4] = bytes((b, g, r, min(255, int(edge * 255))))
    return bytes(pixels)
