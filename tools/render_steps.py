"""Dessine les images « trois étapes » des README (docs/images/steps*.png).

    python tools/render_steps.py

À relancer après un changement des noms de boutons, des canaux ou des versions prises en charge.
"""
import os

from PIL import Image, ImageDraw, ImageFont

IMAGES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "images")
FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
SIZE = (1280, 720)
BACKGROUND, CARD, TITLE, TEXT = "#18171c", "#24222b", "#f5f2ea", "#c5c2cc"
TEAL, ORANGE = "#5fd3c7", "#ffb04a"

STEPS = {
    "steps.png": (
        "Three steps, no manual export",
        [("Send", "Choose a channel, then\nclick UV or 3D view in\nthe Painter panel."),
         ("Paint", "Use your own brushes,\nlayers and blending\nmodes in Krita."),
         ("Live or Ctrl+S", "See each stroke on your\nmodel with Live, or\nsend it with Ctrl+S.")],
        "Windows · Substance 3D Painter 12.2 · Krita 5.3 · Base Color, Roughness and Normal"),
    "steps.fr.png": (
        "Trois étapes, sans export manuel",
        [("Envoie", "Choisis un canal, puis\nclique sur UV ou Vue 3D\ndans le panneau Painter."),
         ("Peins", "Avec tes brosses, tes\ncalques et tes modes de\nfusion dans Krita."),
         ("Live ou Ctrl+S", "Vois chaque trait sur ton\nmodèle avec Live, ou\nenvoie avec Ctrl+S.")],
        "Windows · Substance 3D Painter 12.2 · Krita 5.3 · Base Color, Roughness et Normal"),
}


def font(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), size)


def render(name, title, steps, footer):
    image = Image.new("RGB", SIZE, BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.text((80, 135), title, TITLE, font("seguibl.ttf", 58), anchor="ls")
    for index, (heading, body) in enumerate(steps):
        left = 80 + index * 385
        draw.rounded_rectangle((left, 215, left + 350, 565), 16, CARD)
        draw.text((left + 32, 300), str(index + 1), ORANGE if index == 1 else TEAL, font("seguibl.ttf", 62), anchor="ls")
        draw.text((left + 32, 365), heading, TITLE, font("seguisb.ttf", 32), anchor="ls")
        for row, line in enumerate(body.split("\n")):
            draw.text((left + 32, 412 + row * 36), line, TEXT, font("segoeui.ttf", 24), anchor="ls")
    draw.text((80, 640), footer, TEXT, font("segoeui.ttf", 24), anchor="ls")
    path = os.path.join(IMAGES, name)
    image.save(path, optimize=True)
    print(path)


if __name__ == "__main__":
    for file_name, content in STEPS.items():
        render(file_name, *content)
