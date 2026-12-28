"""Normal map calculée à partir de la Base Color et des maps bakées (numpy, sans Qt ni l'API de Painter).

Les images sont des tableaux (hauteur, largeur), première ligne en haut. Les normals sont au format OpenGL : vert vers le
haut. Les distances sont données pour une texture de 1024 pixels, pour un même relief à toutes les résolutions."""
import math

import numpy as np

REFERENCE = 1024
NOISE = 0.7  # lissage qui efface les paliers d'une image 8 bits
SLOPE = 20.0  # pente pour un réglage à 100 %
MAX_THRESHOLD = 0.12  # écart de clarté ignoré quand « Ignorer le bruit » est à 100 %
MAX_SOFTNESS = 4.0  # flou quand « Adoucir » est à 100 %
CAVITIES = 0.5  # force de l'AO par rapport à la Curvature, pour un même réglage
SAMPLES = 200000  # pixels suffisants pour estimer l'effet du bake


def scale_of(image):
    return max(image.shape[:2]) / REFERENCE


def _box(image, radius, axis):
    pad = [(0, 0), (0, 0)]
    pad[axis] = (radius + 1, radius)
    total = np.cumsum(np.pad(image, pad, mode="edge"), axis=axis, dtype=np.float64)
    width = 2 * radius + 1
    after, before = [slice(None)] * 2, [slice(None)] * 2
    after[axis], before[axis] = slice(width, None), slice(None, -width)
    return ((total[tuple(after)] - total[tuple(before)]) / width).astype(np.float32)


def blur(image, sigma):
    """Flou proche d'un flou gaussien, dont la durée ne dépend pas de ``sigma``. Sans effet sous 0,5 pixel."""
    if sigma < 0.5:
        return image
    radius = max(1, round((math.sqrt(4 * sigma * sigma + 1) - 1) / 2))
    for _ in range(3):
        for axis in (0, 1):
            image = _box(image, radius, axis)
    return image


def luminance(rgb):
    """Clarté de 0 à 1 d'une image RVB 8 bits."""
    return (rgb[..., :3] @ np.array([0.2126, 0.7152, 0.0722], np.float32) / 255).astype(np.float32)


def without_shading(light, maps):
    """Retire de ``light`` ce qui s'explique par les maps bakées (``maps`` : tableaux de 0 à 1) : une ombre peinte d'après
    l'AO, par exemple, ne doit pas devenir un creux."""
    if not maps:
        return light
    step = max(1, math.ceil(math.sqrt(light.size / SAMPLES)))
    columns = [part[::step, ::step].ravel() for part in maps]
    means = [float(column.mean()) for column in columns]
    target = light[::step, ::step].ravel()
    matrix = np.stack([column - mean for column, mean in zip(columns, means)], axis=1).astype(np.float64)
    weights = np.linalg.lstsq(matrix, target - target.mean(), rcond=1e-4)[0]
    result = light.copy()
    for part, mean, weight in zip(maps, means, weights):
        result -= (part - mean) * np.float32(weight)
    return result


def _soften(image, sigma):
    """Comme ``blur``, mais progressif : ``blur`` travaille par pixels entiers, et un curseur avancerait par à-coups."""
    variance = sigma * sigma
    if variance <= 0:
        return image
    low = int((math.sqrt(4 * variance + 1) - 1) / 2)  # rayon r : variance r * (r + 1)
    weight = np.float32((variance - low * (low + 1)) / (2 * (low + 1)))
    first, second = image, image
    for _ in range(3):
        for axis in (0, 1):
            first = _box(first, low, axis) if low else first
            second = _box(second, low + 1, axis)
    return first + (second - first) * weight


def height(light, detail, scale=None):
    """Relief tiré des détails de ``light`` : clair = en relief. ``detail`` : taille des plus grands détails gardés, en
    pixels. Les grandes zones claires ou sombres sont ignorées. ``scale`` : échelle de la texture entière
    (``scale_of``), quand ``light`` n'en est qu'un morceau."""
    scale = scale or scale_of(light)
    smooth = blur(light, NOISE * scale)
    return smooth - blur(smooth, detail * scale)


def clean(relief, noise, softness, scale=None):
    """Aplatit les petites variations de ``height`` puis adoucit les bords. ``noise`` et ``softness`` : de 0 à 1."""
    if noise:
        threshold = np.float32(noise * MAX_THRESHOLD)
        relief = np.sign(relief) * np.maximum(np.abs(relief) - threshold, 0)
    return _soften(relief, softness * MAX_SOFTNESS * (scale or scale_of(relief)))


def reach(detail, scale):
    """Distance en pixels jusqu'où un pixel agit sur le relief : marge à garder autour d'un morceau de texture."""
    return math.ceil(3 * (detail + NOISE + MAX_SOFTNESS) * scale) + 12


def baked_height(baked_map):
    """Relief d'une map bakée : clair = en relief (arêtes de la Curvature), sombre = en creux (cavités de l'AO)."""
    return blur(baked_map, NOISE * scale_of(baked_map))


def normals(relief, scale=None):
    """Normals (hauteur, largeur, 3) d'un relief déjà multiplié par son intensité."""
    down, right = np.gradient(relief)
    slope = np.float32(SLOPE * (scale or scale_of(relief)))
    result = np.stack([-right * slope, down * slope, np.ones_like(relief)], axis=-1)
    return result / np.linalg.norm(result, axis=-1, keepdims=True)


def generate(relief, strength, invert=False, baked=(), scale=None):
    """Normal map complète. ``relief`` : résultat de ``height`` ou ``clean``. ``strength`` : de 0 à 1. ``baked`` :
    ``[(résultat de baked_height, intensité)]``."""
    relief = relief * np.float32(-strength if invert else strength)
    for part, amount in baked:
        if amount:
            relief = relief + part * np.float32(amount)
    return normals(relief, scale)


def decode(rgb, directx=False):
    """Normals d'une image 8 bits."""
    result = rgb[..., :3].astype(np.float32) / 127.5 - 1
    if directx:
        result[..., 1] *= -1
    return result / np.maximum(np.linalg.norm(result, axis=-1, keepdims=True), 1e-6)


def encode16(vectors):
    """Image 16 bits : en 8 bits, un relief doux se verrait en paliers sur une surface brillante."""
    return np.rint((vectors * 0.5 + 0.5) * 65535).astype(np.uint16)


def combine(base, detail):
    """Ajoute ``detail`` sur ``base``, comme le mode NormalMapDetail de Painter (Reoriented Normal Mapping)."""
    t = base + np.array([0, 0, 1], np.float32)
    u = detail * np.array([-1, -1, 1], np.float32)
    result = t * (np.sum(t * u, axis=-1, keepdims=True) / np.maximum(t[..., 2:], 1e-3)) - u
    return result / np.maximum(np.linalg.norm(result, axis=-1, keepdims=True), 1e-6)


def shade(vectors, light=(-0.5, 0.5)):
    """Aperçu en gris 8 bits. ``light`` : direction de la lumière (droite, haut), de longueur inférieure à 1."""
    x, y = light
    direction = np.array([x, y, math.sqrt(max(0.0, 1 - x * x - y * y))], np.float32)
    return (np.clip(vectors @ direction, 0, 1) * 255).astype(np.uint8)
