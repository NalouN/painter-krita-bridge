"""Mode Live : taille de l'image envoyée et zones à relire dans le document (module pur, sans Qt ni Krita)."""

MAX_REGION = 2048  # côté maximal d'une zone traitée d'un coup : ne pas retenir Krita trop longtemps


def reduction(width, height, limit):
    """Diviseur entier qui ramène le plus grand côté à ``limit`` pixels au plus."""
    return max(1, -(-max(width, height) // limit))


def reduced_size(width, height, factor):
    return -(-width // factor), -(-height // factor)


def tiles(width, height, size):
    """Découpe le document en carrés de ``size`` pixels : ``(x, y, largeur, hauteur)``."""
    return [(x, y, min(size, width - x), min(size, height - y))
            for y in range(0, height, size) for x in range(0, width, size)]


def touching(all_tiles, bounds):
    """Carrés de ``all_tiles`` touchés par au moins un des rectangles ``bounds``."""
    return [(x, y, w, h) for x, y, w, h in all_tiles
            if any(bx < x + w and x < bx + bw and by < y + h and y < by + bh for bx, by, bw, bh in bounds)]


def regions(changed, width, height, factor):
    """Réunit les carrés voisins en rectangles d'au plus ``MAX_REGION`` pixels de côté : moins de lectures.

    Alignés sur ``factor`` pour que la réduction tombe toujours sur les mêmes pixels, et limités au document."""
    rows = {}
    for x, y, w, h in sorted(set(changed), key=lambda tile: (tile[1], tile[0])):
        runs = rows.setdefault((y, h), [])
        if runs and runs[-1][0] + runs[-1][1] == x and runs[-1][1] + w <= MAX_REGION:
            runs[-1][1] += w
        else:
            runs.append([x, w])
    merged, above = [], {}
    for (y, h), runs in rows.items():
        current = {}
        for x, w in runs:
            box = above.get((x, w))
            if box is not None and box[1] + box[3] == y and box[3] + h <= MAX_REGION:
                box[3] += h
            else:
                box = [x, y, w, h]
                merged.append(box)
            current[x, w] = box
        above = current
    result = []
    for x, y, w, h in merged:
        left, top = x // factor * factor, y // factor * factor
        right, bottom = min(width, -(-(x + w) // factor) * factor), min(height, -(-(y + h) // factor) * factor)
        result.append((left, top, right - left, bottom - top))
    return result
