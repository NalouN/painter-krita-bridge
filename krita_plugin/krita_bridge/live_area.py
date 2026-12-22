"""Mode Live : taille de l'image envoyée et zone à lire dans le document (module pur, sans Qt ni Krita)."""

MARGIN = 8  # pixels de couleur gardés autour de la peinture (à la taille envoyée) : évite un liseré sombre


def reduction(width, height, limit):
    """Diviseur entier qui ramène le plus grand côté à ``limit`` pixels au plus."""
    return max(1, -(-max(width, height) // limit))


def reduced_size(width, height, factor):
    return -(-width // factor), -(-height // factor)


def tiles(width, height, size):
    """Découpe le document en carrés de ``size`` pixels : ``(x, y, largeur, hauteur)``."""
    return [(x, y, min(size, width - x), min(size, height - y))
            for y in range(0, height, size) for x in range(0, width, size)]


def painted_area(bounds, width, height, factor):
    """Zone ``(x, y, largeur, hauteur)`` à lire pour couvrir les rectangles ``bounds`` avec une marge.

    Alignée sur ``factor`` pour que la réduction tombe toujours sur les mêmes pixels, et limitée au
    document. None si rien n'est peint dans le document."""
    boxes = []
    for x, y, w, h in bounds:
        left, top, right, bottom = max(x, 0), max(y, 0), min(x + w, width), min(y + h, height)
        if left < right and top < bottom:
            boxes.append((left, top, right, bottom))
    if not boxes:
        return None
    margin = MARGIN * factor
    left = max(0, min(b[0] for b in boxes) - margin) // factor * factor
    top = max(0, min(b[1] for b in boxes) - margin) // factor * factor
    right = min(width, -(-(max(b[2] for b in boxes) + margin) // factor) * factor)
    bottom = min(height, -(-(max(b[3] for b in boxes) + margin) // factor) * factor)
    return left, top, right - left, bottom - top
