"""Écart de rendu entre Krita et Painter pour les modes de fusion (module pur, numpy).

Krita mélange les valeurs sRGB telles quelles. Painter mélange en linéaire (vérifié sur une capture de Painter 12.2) et
calcule Saturation, Color, Hue et Value en HSV. Le même calque donne donc une autre luminosité, une autre teinte et des
bords plus ou moins larges. ``corrections`` calcule les couleurs à appliquer tout en haut, en Multiply et en Divide, pour
retrouver l'image de Krita. Les couleurs sont des tableaux ``(N, 3)`` de 0 à 1."""
import numpy as np

LUMA = np.array([0.299, 0.587, 0.114], np.float32)
EPS = 1e-6
VALUE_GAIN = 2.0  # mesuré dans Painter 12.2 : ces quatre modes doublent la luminosité, contrairement à sa doc
MIN_DIVISOR = 0.02  # un Divide par presque 0 ferait des taches blanches
MIN_GAP, MIN_SHARE = 0.03, 0.002  # sans correction si moins de 0,2 % des pixels ont un écart de plus de 3 %

KINDS = ("color", "hue", "saturation")
# mode Krita -> (réglage, modèle)
HSX_MODES = {kind + suffix: (kind, model) for kind in KINDS
             for suffix, model in (("", "hsy"), ("_hsi", "hsi"), ("_hsl", "hsl"), ("_hsv", "hsv"))}
HSX_MODES.update({"luminize": ("light", "hsy"), "intensity": ("light", "hsi"), "lightness": ("light", "hsl"),
                  "value": ("light", "hsv")})


def _name(mode):
    return str(mode).strip().lower().replace(" ", "_")


def _light(c, model):
    if model == "hsy":
        return (c @ LUMA)[:, None]
    if model == "hsi":
        return c.mean(1, keepdims=True)
    high = c.max(1, keepdims=True)
    return high if model == "hsv" else (high + c.min(1, keepdims=True)) / 2


def _saturation(c, model):
    high, low = c.max(1, keepdims=True), c.min(1, keepdims=True)
    chroma = high - low
    if model == "hsy":
        return chroma
    if model == "hsi":
        return np.where(chroma > EPS, 1 - low / np.maximum(_light(c, "hsi"), EPS), 0)
    if model == "hsl":
        return chroma / np.maximum(1 - np.abs(high + low - 1), EPS)
    return chroma / np.maximum(high, EPS)


def _set_saturation(c, saturation):
    low = c.min(1, keepdims=True)
    return (c - low) / np.maximum(c.max(1, keepdims=True) - low, EPS) * saturation


def _set_light(c, light, model):
    """Décale la couleur vers cette luminosité, puis la ramène entre 0 et 1, comme Krita."""
    c = c + light - _light(c, model)
    light = _light(c, model)
    low, high = c.min(1, keepdims=True), c.max(1, keepdims=True)
    c = np.where(low < 0, light + (c - light) * light / np.maximum(light - low, EPS), c)
    c = np.where(high > 1, light + (c - light) * (1 - light) / np.maximum(high - light, EPS), c)
    return np.clip(c, 0, 1)


def krita_blend(below, top, mode):
    kind, model = HSX_MODES[_name(mode)]
    light = _light(below, model)
    if kind == "color":
        return _set_light(top, light, model)
    if kind == "saturation":
        return _set_light(_set_saturation(below, _saturation(top, model)), light, model)
    if kind == "hue":
        return _set_light(_set_saturation(top, _saturation(below, model)), light, model)
    return _set_light(below, _light(top, model), model)


def painter_blend(below, top, mode):
    """Modes Tint, Saturation, Color et Value de Painter : teinte, saturation et Value (HSV) prises à l'un ou à l'autre
    calque, puis luminosité doublée. Les quatre sont vérifiés sur des captures de Painter 12.2."""
    kind = HSX_MODES[_name(mode)][0]
    hue = top if kind in ("hue", "color") else below
    saturation = _saturation(top if kind in ("saturation", "color") else below, "hsv")
    value = _light(top if kind == "light" else below, "hsv")
    shape = _set_saturation(hue, 1.0)  # 0 : la plus petite composante, 1 : la plus grande
    gray = hue.max(1, keepdims=True) - hue.min(1, keepdims=True) < EPS
    return VALUE_GAIN * value * np.where(gray, 1.0, 1 - saturation * (1 - shape))


def _plain_blend(b, s, mode):
    """Modes calculés de la même façon dans les deux logiciels."""
    dodge = np.where(b <= 0, 0, np.minimum(1, b / np.maximum(1 - s, EPS)))
    burn = np.where(b >= 1, 1, 1 - np.minimum(1, (1 - b) / np.maximum(s, EPS)))
    if mode == "overlay":
        b, s, mode = s, b, "hard_light"
    if mode == "vivid_light":
        double = np.maximum(2 * s, EPS)
        return np.where(s < 0.5, 1 - np.minimum(1, (1 - b) / double),
                        np.minimum(1, b / np.maximum(2 - 2 * s, EPS)))
    results = {
        "normal": s, "dodge": dodge, "burn": burn,
        "multiply": b * s, "screen": b + s - b * s, "darken": np.minimum(b, s), "lighten": np.maximum(b, s),
        "add": b + s, "linear_dodge": b + s, "linear_burn": b + s - 1, "inverse_subtract": b + s - 1,
        "subtract": b - s, "diff": np.abs(b - s), "exclusion": b + s - 2 * b * s, "divide": b / np.maximum(s, EPS),
        "hard_light": np.where(s < 0.5, 2 * b * s, 1 - 2 * (1 - b) * (1 - s)),
        "soft_light": np.where(s > 0.5, b + (2 * s - 1) * (np.sqrt(b) - b), b - (1 - 2 * s) * b * (1 - b)),
        "linear_light": b + 2 * s - 1, "pin_light": np.maximum(np.minimum(b, 2 * s), 2 * s - 1),
    }
    return np.clip(results.get("soft_light" if mode == "soft_light_svg" else mode, b), 0, 1)


def to_linear(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(c):
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.maximum(c, EPS) ** (1 / 2.4) - 0.055).astype(np.float32)


def _composite(below, layers, hsx_blend, convert):
    result = convert(below)
    for mode, color, alpha in layers:
        mode = _name(mode)
        blend = hsx_blend if mode in HSX_MODES else _plain_blend
        result = result + (np.clip(blend(result, convert(color), mode), 0, 1) - result) * alpha
    return result


def krita_result(below, layers):
    return _composite(below, layers, krita_blend, lambda c: c)


def painter_result(below, layers):
    """Résultat de Painter, en linéaire."""
    return _composite(below, layers, painter_blend, to_linear)


def corrections(below, layers):
    """``below`` : texture de départ. ``layers`` : ``[(mode Krita, couleur, alpha (N, 1))]``, de bas en haut.

    Renvoie ``[(mode Painter, couleur sRGB (N, 3))]`` à appliquer par-dessus : Multiply assombrit, Divide éclaircit,
    blanc ne change rien. Vide si les deux rendus sont assez proches."""
    wanted, got = to_linear(krita_result(below, layers)), np.clip(painter_result(below, layers), 0, 1)
    result = []
    for mode, ratio in (("Multiply", wanted / np.maximum(got, EPS)), ("Divide", got / np.maximum(wanted, EPS))):
        ratio = np.clip(np.where((wanted < EPS) & (got < EPS), 1, ratio), MIN_DIVISOR if mode == "Divide" else 0, 1)
        color = to_srgb(ratio)
        if (color.min(1) < 1 - MIN_GAP).mean() > MIN_SHARE:
            result.append((mode, color))
    return result
