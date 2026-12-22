"""Draw docs/images/demo.gif and demo.fr.gif: an animated illustration of the Live mode.

Usage: python tools/make_demo_gif.py
This is a drawing, not a recording of Painter or Krita. Needs numpy, Pillow and the Segoe UI fonts (Windows).
"""
import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = 2  # supersampling
W, H = 960, 540
FRAME_MS = 70

BG, PANEL, BAR = (24, 23, 28), (36, 34, 43), (47, 45, 56)
TEXT, MUTED = (244, 241, 234), (190, 187, 200)
ORANGE, TEAL, CREAM, YELLOW = (255, 139, 61), (47, 184, 172), (247, 238, 220), (255, 200, 87)
CLAY, RIM = (150, 92, 74), (112, 66, 54)
AMBIENT, DIFFUSE, GLOSS = 0.42, 0.70, 45

TEXTS = {
    "en": {
        "title": "Paint in Krita. See each stroke in Painter.",
        "live": "Live (experimental)",
        "layer": "Krita Paint Over",
        "base": "Clay",
        "captions": ["Open your texture in Krita",
                     "Paint with your own brushes",
                     "Your paint is an editable layer in Painter"],
        "note": "Animated illustration",
    },
    "fr": {
        "title": "Peindre dans Krita, voir chaque trait dans Painter.",
        "live": "Live (expérimental)",
        "layer": "Krita Paint Over",
        "base": "Argile",
        "captions": ["Ouvrir la texture dans Krita",
                     "Peindre avec ses propres brosses",
                     "La peinture arrive en calque modifiable dans Painter"],
        "note": "Illustration animée",
    },
}

LEFT, RIGHT = (32, 88, 468, 456), (492, 88, 928, 456)
CANVAS = (48, 134, 452, 410)
TW, TH = (CANVAS[2] - CANVAS[0]) * S, (CANVAS[3] - CANVAS[1]) * S

INTRO, STROKE, GAP, HOLD, FADE = 12, 17, 5, 34, 8


def font(size, bold=False):
    return ImageFont.truetype("seguibl.ttf" if bold else "segoeui.ttf", size * S)


def wave(v, amplitude, periods, phase=0.0):
    """A stroke across the whole texture; whole periods so it joins up around the model."""
    return [(u, v + amplitude * math.sin(2 * math.pi * periods * u + phase))
            for u in np.linspace(-0.03, 1.03, 160)]


def flowers():
    dabs = []
    for center in (1 / 6, 0.5, 5 / 6):
        for k in range(6):
            a = 2 * math.pi * k / 6
            for r in np.linspace(12, 34, 6):
                dabs.append((center + r * S * math.cos(a) / TW, 0.55 + r * S * math.sin(a) / TH))
    return dabs


def hearts():
    return [(c + d, 0.55) for c in (1 / 6, 0.5, 5 / 6) for d in (0, 0.0005, 0.001)]


STROKES = [
    (wave(0.27, 0.025, 3), 13, TEAL),
    (wave(0.36, 0.025, 3), 6, ORANGE),
    (flowers(), 9, CREAM),
    (hearts(), 9, YELLOW),
    (wave(0.80, 0.022, 6), 10, ORANGE),
]


def paint(texture, stroke, done):
    """Draw the first part of a stroke and return the brush position in UV."""
    points, radius, color = stroke
    count = max(1, round(len(points) * done))
    draw, r = ImageDraw.Draw(texture), radius * S
    for u, v in points[:count]:
        x, y = u * TW, v * TH
        draw.ellipse((x - r, y - r, x + r, y + r), fill=color)
    return points[count - 1]


def make_vase():
    """Orthographic view of a surface of revolution: UV lookup, shading and coverage per pixel."""
    height, width = 292 * S, 250 * S
    v = (np.arange(height) + 0.5) / height
    keys_v = [0, 0.05, 0.14, 0.24, 0.40, 0.55, 0.72, 0.88, 1.0]
    keys_r = [0.46, 0.42, 0.38, 0.56, 0.86, 0.95, 0.82, 0.56, 0.42]
    radius = np.polyval(np.polyfit(keys_v, keys_r, 7), v) * width / 2
    slope = np.gradient(radius)
    x = np.arange(width) + 0.5 - width / 2
    s = x[None, :] / radius[:, None]
    mask = np.abs(s) < 1
    s = np.clip(s, -1, 1)
    c = np.sqrt(1 - s * s)
    length = np.sqrt(1 + slope ** 2)[:, None]
    nx, ny, nz = s / length, -slope[:, None] / length, c / length
    light = np.array([-0.50, -0.45, 0.74])
    light = light / np.linalg.norm(light)
    diffuse = np.clip(nx * light[0] + ny * light[1] + nz * light[2], 0, 1)
    half = light + np.array([0, 0, 1.0])
    half = half / np.linalg.norm(half)
    gloss = np.clip(nx * half[0] + ny * half[1] + nz * half[2], 0, 1) ** 40
    u = np.arcsin(s) / math.pi  # the texture repeats twice around the vase, to keep the flowers round
    rows = np.broadcast_to((v * TH).astype(int)[:, None], s.shape)
    return u, rows, AMBIENT + DIFFUSE * diffuse, gloss * GLOSS, mask


VASE = make_vase()


def render_vase(texture, turn):
    u, rows, shade, gloss, mask = VASE
    cols = (((u + turn) % 1.0) * TW).astype(int) % TW
    rgb = np.asarray(texture)[rows, cols] * shade[..., None] + gloss[..., None]
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    return image, Image.fromarray((mask * 255).astype(np.uint8))


def box(b):
    return tuple(k * S for k in b)


def mix(a, b, t):
    return tuple(round(p + (q - p) * t) for p, q in zip(a, b))


def draw_frame(lang, krita, painter, turn, caption, brush=None, pulse=0.0, has_layer=False):
    t = TEXTS[lang]
    image = Image.new("RGB", (W * S, H * S), BG)
    d = ImageDraw.Draw(image)
    d.text((32 * S, 44 * S), t["title"], font=font(28, True), fill=TEXT, anchor="lm")
    for b, name in ((LEFT, "Krita"), (RIGHT, "Substance 3D Painter")):
        d.rounded_rectangle(box(b), 10 * S, fill=PANEL)
        d.rounded_rectangle(box((b[0], b[1], b[2], b[1] + 34)), 10 * S, fill=BAR)
        d.rectangle(box((b[0], b[1] + 20, b[2], b[1] + 34)), fill=BAR)
        d.text(((b[0] + 16) * S, (b[1] + 17) * S), name, font=font(15), fill=TEXT, anchor="lm")

    # Krita: the texture, the brush and the Live checkbox
    image.paste(krita, (CANVAS[0] * S, CANVAS[1] * S))
    if brush:
        point, radius = brush
        x, y = CANVAS[0] * S + point[0] * TW, CANVAS[1] * S + point[1] * TH
        r = (radius + 3) * S
        if CANVAS[0] * S + r < x < CANVAS[2] * S - r:
            d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 255, 255), width=2 * S)
    y = 433
    d.rounded_rectangle(box((48, y - 8, 64, y + 8)), 3 * S, fill=TEAL)
    d.line(box((52, y, 55, y + 4)) + box((60, y - 4)), fill=BG, width=2 * S, joint="curve")
    d.text((74 * S, y * S), t["live"], font=font(15), fill=MUTED, anchor="lm")

    # Painter: the model and its layers
    vase, mask = render_vase(painter, turn)
    image.paste(vase, (502 * S, 142 * S), mask)
    names = ([(t["layer"], TEAL)] if has_layer else []) + [(t["base"], CLAY)]
    for i, (name, color) in enumerate(names):
        top = 146 + i * 42
        d.rounded_rectangle(box((760, top, 914, top + 34)), 5 * S, fill=BAR)
        d.rounded_rectangle(box((767, top + 8, 785, top + 26)), 3 * S, fill=color)
        d.text((793 * S, (top + 17) * S), name, font=font(14), fill=TEXT, anchor="lm")

    # Arrow between the two windows, lit when a stroke is sent
    arrow = mix((110, 107, 122), ORANGE, pulse)
    d.line(box((472, 272, 487, 272)), fill=arrow, width=3 * S)
    d.line(box((481, 265, 488, 272)) + box((481, 279)), fill=arrow, width=3 * S, joint="curve")

    d.text((32 * S, 498 * S), t["captions"][caption], font=font(21), fill=TEXT, anchor="lm")
    d.text((928 * S, 499 * S), t["note"], font=font(13), fill=(140, 137, 152), anchor="rm")
    return image.resize((W, H), Image.LANCZOS)


def base_texture():
    texture = Image.new("RGB", (TW, TH), CLAY)
    d = ImageDraw.Draw(texture)
    d.rectangle((0, 0, TW, int(TH * 0.10)), fill=RIM)
    d.rectangle((0, int(TH * 0.92), TW, TH), fill=RIM)
    return texture


def make_frames(lang):
    total = INTRO + len(STROKES) * (STROKE + GAP) + HOLD + FADE
    frames = []

    def add(**kw):
        frames.append(draw_frame(lang, turn=len(frames) / total, **kw))

    clean = base_texture()
    krita, painter = clean.copy(), clean.copy()
    for _ in range(INTRO):
        add(krita=krita, painter=painter, caption=0)
    for index, stroke in enumerate(STROKES):
        for i in range(STROKE):
            point = paint(krita, stroke, (i + 1) / STROKE)
            add(krita=krita, painter=painter, caption=1, brush=(point, stroke[1]), has_layer=index > 0)
        painter = krita.copy()  # Live sends the paint once the stroke is finished
        for i in range(GAP):
            add(krita=krita, painter=painter, caption=1, pulse=1 - i / GAP, has_layer=True)
    for _ in range(HOLD):
        add(krita=krita, painter=painter, caption=2, has_layer=True)
    for i in range(FADE):
        faded = Image.blend(krita, clean, (i + 1) / (FADE + 1))
        add(krita=faded, painter=faded, caption=2, has_layer=True)
    return frames


def make_palette(frame):
    """One palette for all frames, so nothing flickers: a ramp per paint color, the rest for the interface."""
    colors = []
    for color, steps in ((CLAY, 40), (RIM, 18), (TEAL, 26), (ORANGE, 30), (CREAM, 26), (YELLOW, 12)):
        colors += [mix((0, 0, 0), color, k) for k in np.linspace(AMBIENT, AMBIENT + DIFFUSE, steps)]
        colors.append(color)
    colors += [tuple(round(c * 1.08 + g) for c in CLAY) for g in np.linspace(5, GLOSS, 10)]
    interface = frame.copy()
    draw = ImageDraw.Draw(interface)
    draw.rectangle(CANVAS, fill=BG)
    draw.rectangle((500, 140, 756, 440), fill=PANEL)
    free = 256 - len(colors)
    colors += list(np.array(interface.quantize(free).getpalette()[:free * 3]).reshape(-1, 3))
    palette = Image.new("P", (1, 1))
    palette.putpalette([int(min(255, c)) for color in colors for c in color])
    return palette


def save_gif(frames, path):
    palette = make_palette(frames[-FADE - 1])
    images = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    images[0].save(path, save_all=True, append_images=images[1:], duration=FRAME_MS, loop=0, optimize=False)


def main():
    for lang, name in (("en", "demo.gif"), ("fr", "demo.fr.gif")):
        frames = make_frames(lang)
        path = os.path.join(ROOT, "docs", "images", name)
        save_gif(frames, path)
        print("%s: %d frames, %.1f s, %.2f MB" % (name, len(frames), len(frames) * FRAME_MS / 1000,
                                                 os.path.getsize(path) / 1e6))


if __name__ == "__main__":
    main()
