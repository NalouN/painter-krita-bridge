"""Reprojection d'un paint over fait sur une capture de la vue 3D vers l'espace UV.

numpy uniquement (aucune dépendance Qt / Painter) pour être testable hors de Painter.

Principe :
  1. Les sommets du mesh sont passés dans l'espace caméra puis projetés à l'écran.
  2. Un z-buffer écran est construit (rastérisation de tous les triangles).
  3. Chaque triangle est rastérisé dans l'espace UV de son texture set ; pour chaque texel
     on retrouve sa position 3D, sa position écran et sa profondeur.
  4. Le texel prend la couleur du paint over s'il est visible (z-buffer), face à la caméra
     (fondu sur les angles rasants) et dans le cadre.
"""
import copy
import math

import numpy as np

# Conventions de la caméra Painter.
DEFAULT_EULER_ORDER = "ZYX"      # Z appliquée en premier : R = Rx @ Ry @ Rz (vérifié sur Painter 12.2)
DEFAULT_FOV_AXIS = "vertical"    # vérifié sur Painter 12.2, vues large et haute

FADE_COS_START = 0.08   # ~85° : en dessous, rien n'est projeté
FADE_COS_FULL = 0.26    # ~75° : au-dessus, projection pleine
MIN_COS = 0.05          # limite la tolérance de profondeur sur les faces rasantes
MAX_CANDIDATES = 1 << 16  # pixels testés à la fois : petit, pour que les tableaux restent dans le cache du processeur
RENDER_PIXELS = 1 << 19  # pixels échantillonnés à la fois par render_textures
COLOR_BLEED = 8         # texels de couleur sans alpha autour du paint over
SYMMETRY_CELLS = 64     # précision du contrôle de symétrie : cases dans chaque dimension du modèle
SYMMETRY_SAMPLES = 200000
SYMMETRY_SEARCH = 40    # demi-cases essayées de chaque côté du centre du modèle
SYMMETRY_MARGIN = 0.05  # deux plans aussi bons, à cet écart près


# --------------------------------------------------------------------------- caméra

def _axis_matrix(axis, degrees):
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    if axis == "X":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float64)
    if axis == "Y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float64)


def euler_matrix(rotation, order=DEFAULT_EULER_ORDER):
    """Rotation caméra -> monde. ``order`` = ordre d'application des axes (``"XYZ"`` : X d'abord)."""
    angles = dict(zip("XYZ", rotation))
    r = np.eye(3)
    for axis in order:
        r = _axis_matrix(axis, angles[axis]) @ r
    return r


class CameraModel:
    """Caméra Painter : regarde vers -Z, Y en haut, X à droite (repère main droite)."""

    def __init__(self, position, rotation, field_of_view, orthographic_height, perspective,
                 width, height, euler_order=DEFAULT_EULER_ORDER, fov_axis=DEFAULT_FOV_AXIS,
                 orthographic_scale=1.0):
        """``orthographic_scale`` : Painter donne la hauteur orthographique en multiples du rayon de
        la sphère englobante de la scène (vérifié sur une capture : 0,786 x rayon 66,2 = 52 unités
        visibles). Passer ce rayon pour obtenir des unités de la scène."""
        self.position = np.asarray(position, dtype=np.float64)
        self.rotation = euler_matrix(rotation, euler_order)
        self.perspective = bool(perspective)
        self.width, self.height = int(width), int(height)
        aspect = self.width / float(self.height)
        if self.perspective:
            t = math.tan(math.radians(field_of_view) * 0.5)
            if fov_axis == "horizontal":
                self.tan_x, self.tan_y = t, t / aspect
            else:
                self.tan_x, self.tan_y = t * aspect, t
        else:
            half = orthographic_height * orthographic_scale * 0.5
            self.half_x, self.half_y = half * aspect, half

    @classmethod
    def from_dict(cls, d, **overrides):
        args = dict(d)
        args.update(overrides)
        return cls(args["position"], args["rotation"], args["field_of_view"],
                   args["orthographic_height"], args["perspective"], args["width"], args["height"],
                   args.get("euler_order", DEFAULT_EULER_ORDER), args.get("fov_axis", DEFAULT_FOV_AXIS),
                   args.get("orthographic_scale", 1.0))

    def to_camera(self, points):
        """Monde (N, 3) -> caméra (N, 3)."""
        return (points - self.position) @ self.rotation

    def project_camera(self, pc):
        """Caméra (N, 3) -> (sx, sy, depth) en pixels écran (origine en haut à gauche)."""
        depth = -pc[:, 2]
        if self.perspective:
            safe = np.where(np.abs(depth) < 1e-12, 1e-12, depth)
            x_ndc = pc[:, 0] / (safe * self.tan_x)
            y_ndc = pc[:, 1] / (safe * self.tan_y)
        else:
            x_ndc = pc[:, 0] / self.half_x
            y_ndc = pc[:, 1] / self.half_y
        sx = (x_ndc + 1.0) * 0.5 * self.width
        sy = (1.0 - y_ndc) * 0.5 * self.height
        return sx, sy, depth

    def closeness(self, depth):
        """Valeur interpolable linéairement à l'écran, plus grande = plus proche."""
        if self.perspective:
            return 1.0 / np.maximum(depth, 1e-12)
        return -depth

    def depth_from_closeness(self, c):
        if self.perspective:
            return 1.0 / np.maximum(c, 1e-12)
        return -c

    def pixel_size(self, depth):
        """Taille d'un pixel écran dans le monde à la profondeur donnée."""
        if self.perspective:
            return depth * 2.0 * self.tan_y / self.height
        return np.full_like(depth, 2.0 * self.half_y / self.height)


# --------------------------------------------------------------------------- mesh

class Mesh:
    def __init__(self, mesh_dict, scale=1.0, offset=(0.0, 0.0, 0.0)):
        self.positions = np.asarray(mesh_dict["positions"], dtype=np.float64).reshape(-1, 3)
        self.positions = self.positions * scale + np.asarray(offset, dtype=np.float64)
        self.uvs = np.asarray(mesh_dict["uvs"], dtype=np.float64).reshape(-1, 2)
        self.normals = np.asarray(mesh_dict["normals"], dtype=np.float64).reshape(-1, 3)
        tris = np.asarray(mesh_dict["tris"], dtype=np.int64).reshape(-1, 9)
        self.tri_pos = tris[:, 0:3]
        self.tri_uv = tris[:, 3:6]
        self.tri_nrm = tris[:, 6:9]
        self.tri_material = np.asarray(mesh_dict["tri_material"], dtype=np.int64)
        edges = mesh_dict.get("tri_edges")
        if edges is not None and len(edges) == len(tris):
            self.tri_edges = np.asarray(edges, dtype=bool).reshape(-1, 3)
        else:
            self.tri_edges = np.ones((len(tris), 3), dtype=bool)
        self.materials = list(mesh_dict["materials"])

    @staticmethod
    def bbox(points):
        lo, hi = points.min(axis=0), points.max(axis=0)
        return (lo + hi) * 0.5, hi - lo


def wrapped_tri_uvs(mesh, tri_uv_idx):
    """UV (n, 3, 2) de triangles ramenées dans la tuile [0, 1] : la texture d'un texture set sans
    UDIM se répète, on décale chaque triangle de la partie entière de son centre (et non pixel
    par pixel, pour ne pas couper un îlot posé pile sur un bord)."""
    uv = mesh.uvs[tri_uv_idx]
    return uv - np.floor(uv.mean(axis=1, keepdims=True))


def scene_alignment(obj_positions, scene_center, scene_dimensions):
    """Échelle uniforme + décalage pour amener l'OBJ exporté dans l'espace scène de Painter."""
    pts = np.asarray(obj_positions, dtype=np.float64).reshape(-1, 3)
    center, dims = Mesh.bbox(pts)
    scene_dims = np.asarray(scene_dimensions, dtype=np.float64)
    big = float(dims.max())
    scale = float(scene_dims.max()) / big if big > 0 else 1.0
    if abs(scale - 1.0) < 0.01:
        # Même échelle : l'OBJ de Painter est déjà dans l'espace de la scène. La boîte de la scène
        # peut différer légèrement de celle de l'OBJ (écart mesuré : 0,33 unité en Z sur un rayon
        # de 66) ; recentrer décalait la projection de 5 à 13 px en vue orthographique.
        scale = 1.0
        offset = np.zeros(3)
    else:
        offset = np.asarray(scene_center, dtype=np.float64) - center * scale
    # Contrôle : les proportions doivent correspondre, sinon les axes ne sont pas les mêmes.
    mismatch = float(np.abs(dims * scale - scene_dims).max() / max(float(scene_dims.max()), 1e-12))
    return scale, offset.tolist(), mismatch


# --------------------------------------------------------------------------- miroir

def mirrored(mesh, axis, offset):
    """Copie du mesh retournée par le plan ``axis`` (0 : X, 1 : Y, 2 : Z) = ``offset``, avec les mêmes UV.

    Projeter la peinture dessus la met de l'autre côté du modèle, sans que les deux moitiés aient les mêmes polygones."""
    result = copy.copy(mesh)
    result.positions = mesh.positions.copy()
    result.positions[:, axis] = 2.0 * offset - result.positions[:, axis]
    result.normals = mesh.normals.copy()
    result.normals[:, axis] *= -1.0
    # Un miroir retourne les faces : l'ordre des sommets est inversé pour qu'elles regardent toujours vers l'extérieur.
    result.tri_pos, result.tri_uv, result.tri_nrm = (
        tris[:, [0, 2, 1]] for tris in (mesh.tri_pos, mesh.tri_uv, mesh.tri_nrm))
    result.tri_edges = mesh.tri_edges[:, [2, 1, 0]]
    return result


def _surface_points(mesh, count):
    """Points répartis régulièrement sur la surface, toujours les mêmes pour un même mesh."""
    a, b, c = (mesh.positions[mesh.tri_pos[:, k]] for k in range(3))
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1).cumsum()
    rng = np.random.default_rng(0)
    tri = np.minimum(np.searchsorted(area, rng.random(count) * area[-1]), len(area) - 1)
    u, v = rng.random((2, count, 1))
    flip = u + v > 1
    u, v = np.where(flip, 1 - u, u), np.where(flip, 1 - v, v)
    return a[tri] + (b[tri] - a[tri]) * u + (c[tri] - a[tri]) * v


def _vertex_plane(mesh, axis, offset, reach, size):
    """Position exacte du plan, à ``reach`` près de ``offset`` : celle où le plus de sommets ont leur jumeau en face.
    ``offset`` si trop peu de sommets en ont un (moitiés aux polygones différents). ``size`` : taille du modèle."""
    points = mesh.positions[np.unique(mesh.tri_pos)]
    others = [k for k in range(3) if k != axis]
    keys = np.round(points[:, others] / (1e-4 * size)).astype(np.int64)
    order = np.lexsort((points[:, axis], keys[:, 1], keys[:, 0]))
    keys, values = keys[order], points[order, axis]
    middles = []
    for step in range(1, 17):  # sommets alignés dans la direction de l'axe, deux par deux
        same = (keys[step:] == keys[:-step]).all(axis=1) & (values[step:] - values[:-step] > 1e-3 * size)
        middles.append(((values[step:] + values[:-step]) * 0.5)[same])
    middles = np.sort(np.concatenate(middles))
    middles = middles[np.abs(middles - offset) <= reach]
    if not middles.size:
        return offset
    width = 1e-4 * size
    votes = np.searchsorted(middles, middles + width, side="right") - np.arange(middles.size)
    start = int(votes.argmax())
    if votes[start] < 0.05 * len(points):
        return offset
    return float(np.median(middles[start:start + votes[start]]))


def symmetry_plane(mesh, view, axis=None):
    """Plan de symétrie du modèle : (axe, position, part de la surface qui a son pareil de l'autre côté, de 0 à 1).

    La position est cherchée autour du centre : une pièce qui dépasse d'un seul côté le décale. ``axis`` : axe imposé. Si
    plusieurs axes conviennent, celui qui va le plus dans la direction ``view`` de la caméra : le côté peint passe derrière."""
    points = _surface_points(mesh, SYMMETRY_SAMPLES)
    low, high = points.min(axis=0), points.max(axis=0)
    size = max(float((high - low).max()), 1e-12)
    # Cases à la forme du modèle : sur un objet plat, un petit décalage dans l'épaisseur se voit aussi.
    cell = np.maximum(high - low, 1e-6 * size) / SYMMETRY_CELLS
    shape = np.floor((high - low) / cell).astype(np.int64) + 3  # une case vide autour
    cells = np.floor((points - low) / cell).astype(np.int64) + 1
    filled = np.zeros(shape, dtype=bool)
    filled[tuple(cells.T)] = True
    for k in range(3):  # une case de tolérance dans chaque direction
        moved = np.moveaxis(filled, k, 0)
        source = moved.copy()
        moved[1:] |= source[:-1]
        moved[:-1] |= source[1:]

    def score(k, offset, step=1):
        moved = 2.0 * offset - points[::step, k]
        moved = np.floor((moved - low[k]) / cell[k]).astype(np.int64) + 1
        inside = np.nonzero((moved >= 0) & (moved < shape[k]))[0]
        other = [cells[::step, i][inside] for i in range(3)]
        other[k] = moved[inside]
        return float(np.count_nonzero(filled[tuple(other)])) / len(moved)

    planes = []
    for k in range(3) if axis is None else (axis,):
        middle = float(low[k] + high[k]) * 0.5
        offsets = middle + cell[k] * 0.5 * np.arange(-SYMMETRY_SEARCH, SYMMETRY_SEARCH + 1)
        scores = np.array([score(k, offset, 8) for offset in offsets])
        # Milieu des positions aussi bonnes : la tolérance d'une case en donne plusieurs de suite.
        good = np.abs(offsets - offsets[scores.argmax()]) <= 2 * cell[k]
        good &= scores >= scores.max() - 0.02
        offset = _vertex_plane(mesh, k, float(offsets[good].mean()), 2 * cell[k], size)
        planes.append((k, offset, score(k, offset)))
    best = max(plane[2] for plane in planes)
    return max((plane for plane in planes if plane[2] >= best - SYMMETRY_MARGIN), key=lambda plane: abs(view[plane[0]]))


def without_painted(mirror, original):
    """Retire de ``mirror`` ce que ``original`` peint déjà au même endroit (images (H, W, 4) uint8, ``mirror`` est modifiée).

    Posée sous l'autre, elle n'épaissit alors ni les traits transparents, ni les UV communes aux deux moitiés."""
    rows, cols = np.nonzero((mirror[..., 3] > 0) & (original[..., 3] > 0))
    new, old = (image[rows, cols, 3].astype(np.float32) for image in (mirror, original))
    mirror[rows, cols, 3] = np.rint(255.0 * np.maximum(new - old, 0.0) / np.maximum(255.0 - old, 1.0))


# --------------------------------------------------------------------------- rastérisation

def rasterize(xs, ys, width, height):
    """Rastérise des triangles 2D (pixels dont le centre est à l'intérieur).

    ``xs``, ``ys`` : (T, 3). Génère des tuples ``(tri, px, py, w0, w1, w2)`` (tableaux 1D).
    Les triangles sont groupés par taille de boîte englobante pour vectoriser le calcul.
    """
    x0, x1, x2 = xs[:, 0], xs[:, 1], xs[:, 2]
    y0, y1, y2 = ys[:, 0], ys[:, 1], ys[:, 2]
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    with np.errstate(invalid="ignore"):
        i0 = np.maximum(np.ceil(xs.min(axis=1) - 0.5), 0)
        i1 = np.minimum(np.floor(xs.max(axis=1) - 0.5), width - 1)
        j0 = np.maximum(np.ceil(ys.min(axis=1) - 0.5), 0)
        j1 = np.minimum(np.floor(ys.max(axis=1) - 0.5), height - 1)
    ok = np.isfinite(area) & (np.abs(area) > 1e-12) & (i1 >= i0) & (j1 >= j0)
    ok &= np.isfinite(i0) & np.isfinite(i1) & np.isfinite(j0) & np.isfinite(j1)
    idx = np.nonzero(ok)[0]
    if idx.size == 0:
        return
    i0, i1, j0, j1 = (a[idx].astype(np.int64) for a in (i0, i1, j0, j1))
    bw, bh = i1 - i0 + 1, j1 - j0 + 1
    # Largeur et hauteur séparées : un triangle long et fin ne coûte pas un grand carré de pixels.
    bucket = np.ceil(np.log2(bw)).astype(np.int64) * 64 + np.ceil(np.log2(bh)).astype(np.int64)

    for b in np.unique(bucket):
        sel = np.nonzero(bucket == b)[0]
        size_x, size_y = int(bw[sel].max()), int(bh[sel].max())
        per = max(1, MAX_CANDIDATES // (size_x * size_y))
        offs_x, offs_y = np.arange(size_x), np.arange(size_y)
        for start in range(0, sel.size, per):
            s = sel[start:start + per]
            t = idx[s]
            px = i0[s][:, None, None] + offs_x[None, None, :]
            py = j0[s][:, None, None] + offs_y[None, :, None]
            valid = (px <= i1[s][:, None, None]) & (py <= j1[s][:, None, None])
            cx, cy = px + 0.5, py + 0.5
            ax0, ax1, ax2 = x0[t][:, None, None], x1[t][:, None, None], x2[t][:, None, None]
            ay0, ay1, ay2 = y0[t][:, None, None], y1[t][:, None, None], y2[t][:, None, None]
            ar = area[t][:, None, None]
            w0 = ((ax1 - cx) * (ay2 - cy) - (ax2 - cx) * (ay1 - cy)) / ar
            w1 = ((ax2 - cx) * (ay0 - cy) - (ax0 - cx) * (ay2 - cy)) / ar
            w2 = 1.0 - w0 - w1
            eps = -1e-7
            inside = valid & (w0 >= eps) & (w1 >= eps) & (w2 >= eps)
            k, r, c = np.nonzero(inside)
            if k.size == 0:
                continue
            yield (t[k], np.broadcast_to(px, inside.shape)[k, r, c],
                   np.broadcast_to(py, inside.shape)[k, r, c],
                   w0[k, r, c], w1[k, r, c], w2[k, r, c])


# --------------------------------------------------------------------------- étapes

def build_zbuffer(mesh, cam):
    """Z-buffer écran (closeness max). Renvoie aussi les données projetées des sommets."""
    pc = cam.to_camera(mesh.positions)
    sx, sy, depth = cam.project_camera(pc)
    zbuf = np.full((cam.height, cam.width), -np.inf, dtype=np.float64)

    tp = mesh.tri_pos
    tri_depth = depth[tp]
    near = 1e-6 * max(float(np.abs(mesh.positions).max()), 1.0)
    front = tri_depth.min(axis=1) > near if cam.perspective else np.ones(len(tp), dtype=bool)
    tris = np.nonzero(front)[0]
    close = cam.closeness(depth)
    for t, px, py, w0, w1, w2 in rasterize(sx[tp[tris]], sy[tp[tris]], cam.width, cam.height):
        tri = tp[tris[t]]
        val = w0 * close[tri[:, 0]] + w1 * close[tri[:, 1]] + w2 * close[tri[:, 2]]
        np.maximum.at(zbuf, (py, px), val)
    return zbuf, pc


def _bilinear(image, x, y):
    """Échantillonne ``image`` (H, W, C) en coordonnées pixel continues (centre = i + 0.5)."""
    h, w = image.shape[:2]
    fx, fy = x - 0.5, y - 0.5
    ix, iy = np.floor(fx).astype(np.int64), np.floor(fy).astype(np.int64)
    ax, ay = (fx - ix)[:, None], (fy - iy)[:, None]
    ix0, ix1 = np.clip(ix, 0, w - 1), np.clip(ix + 1, 0, w - 1)
    iy0, iy1 = np.clip(iy, 0, h - 1), np.clip(iy + 1, 0, h - 1)
    top = image[iy0, ix0] * (1 - ax) + image[iy0, ix1] * ax
    bottom = image[iy1, ix0] * (1 - ax) + image[iy1, ix1] * ax
    return top * (1 - ay) + bottom * ay


def _spread(rgba, filled, iterations, channels):
    """Étend sur place les ``channels`` premiers canaux aux texels vides voisins (4-connexité), une
    couronne par itération. Ne travaille que sur la frontière et ne traverse pas les bords."""
    h, w = filled.shape
    ys = xs = None
    for _ in range(iterations):
        if ys is None:
            near = np.zeros_like(filled)
            near[1:] |= filled[:-1]
            near[:-1] |= filled[1:]
            near[:, 1:] |= filled[:, :-1]
            near[:, :-1] |= filled[:, 1:]
            near &= ~filled
            ys, xs = np.nonzero(near)
        else:  # la couronne suivante touche forcément la précédente : inutile de relire toute l'image
            ny = np.concatenate([ys - 1, ys + 1, ys, ys])
            nx = np.concatenate([xs, xs, xs - 1, xs + 1])
            ok = (ny >= 0) & (ny < h) & (nx >= 0) & (nx < w)
            ny, nx = ny[ok], nx[ok]
            ok = ~filled[ny, nx]
            ys, xs = np.divmod(np.unique(ny[ok] * w + nx[ok]), w)
        if ys.size == 0:
            return
        acc = np.zeros((ys.size, channels), dtype=np.float64)
        count = np.zeros(ys.size, dtype=np.float64)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            ny, nx = ys + dy, xs + dx
            ok = (ny >= 0) & (ny < h) & (nx >= 0) & (nx < w)
            ok[ok] = filled[ny[ok], nx[ok]]
            acc[ok] += rgba[ny[ok], nx[ok], :channels]
            count[ok] += 1
        rgba[ys, xs, :channels] = acc / count[:, None]
        filled[ys, xs] = True


def _mip_count(width, height):
    """Nombre de niveaux de la pyramide complète d'une image."""
    side, count = min(width, height), 1
    while side > 1:
        side, count = (side + 1) // 2, count + 1
    return count


def _mip_pyramid(image, count=None):
    """Pyramide de réductions 2x2 (moyenne) : le niveau L couvre des blocs de 2^L pixels. Complète par défaut."""
    levels = [image]
    for _ in range((count or _mip_count(image.shape[1], image.shape[0])) - 1):
        a = levels[-1]
        if a.shape[0] % 2:
            a = np.concatenate([a, a[-1:]], axis=0)
        if a.shape[1] % 2:
            a = np.concatenate([a, a[:, -1:]], axis=1)
        levels.append((a[0::2, 0::2] + a[1::2, 0::2] + a[0::2, 1::2] + a[1::2, 1::2]) * 0.25)
    return levels


def _sample_trilinear(levels, x, y, lod):
    """Échantillonne la pyramide au niveau de détail ``lod`` (interpolé entre deux niveaux)."""
    lod = np.clip(lod, 0.0, len(levels) - 1.0)
    l0 = np.floor(lod).astype(np.int64)
    frac = (lod - l0)[:, None]
    out = np.zeros((len(x), levels[0].shape[2]), dtype=np.float64)
    for level in np.unique(l0):
        m = l0 == level
        s = float(2 ** int(level))
        c0 = _bilinear(levels[level], x[m] / s, y[m] / s)
        if level + 1 < len(levels):
            c1 = _bilinear(levels[level + 1], x[m] / (2 * s), y[m] / (2 * s))
        else:
            c1 = c0
        out[m] = c0 * (1.0 - frac[m]) + c1 * frac[m]
    return out


def _footprint_lod(us, vs, sx, sy):
    """Niveau de mipmap par triangle : nombre de pixels écran couverts par un texel (log2)."""
    tu1, tu2 = us[:, 1] - us[:, 0], us[:, 2] - us[:, 0]
    tv1, tv2 = vs[:, 1] - vs[:, 0], vs[:, 2] - vs[:, 0]
    su1, su2 = sx[:, 1] - sx[:, 0], sx[:, 2] - sx[:, 0]
    sv1, sv2 = sy[:, 1] - sy[:, 0], sy[:, 2] - sy[:, 0]
    det = tu1 * tv2 - tu2 * tv1
    det = np.where(np.abs(det) < 1e-12, 1e-12, det)
    # Jacobien (écran / texel) = E_screen @ inverse(E_texel)
    i00, i01, i10, i11 = tv2 / det, -tu2 / det, -tv1 / det, tu1 / det
    j00 = su1 * i00 + su2 * i10
    j01 = su1 * i01 + su2 * i11
    j10 = sv1 * i00 + sv2 * i10
    j11 = sv1 * i01 + sv2 * i11
    fro = j00 ** 2 + j01 ** 2 + j10 ** 2 + j11 ** 2
    jdet2 = (j00 * j11 - j01 * j10) ** 2
    disc = np.sqrt(np.maximum(fro * fro - 4.0 * jdet2, 0.0))
    smax = np.sqrt(np.maximum((fro + disc) * 0.5, 1e-12))
    smin = np.sqrt(np.maximum((fro - disc) * 0.5, 1e-12))
    # Axe principal pour éviter l'aliasing, limité pour ne pas trop flouter les zones rasantes.
    lod = np.minimum(np.log2(smax), np.log2(smin) + 1.5)
    return np.where(np.isfinite(lod), np.maximum(lod, 0.0), 0.0)


def required_scale(mesh, cam, pc, paint_rgba, material_indices, tex_width, tex_height):
    """Facteur de résolution (par rapport à ``tex_width``) pour qu'un texel ne couvre pas plus
    d'un pixel écran sous la zone peinte. Renvoie 1.0 si rien n'est concerné."""
    alpha = np.asarray(paint_rgba)[..., 3] > 0
    if not alpha.any():
        return 1.0
    sel = np.nonzero(np.isin(mesh.tri_material, list(material_indices)))[0]
    tuv = mesh.tri_uv[sel]
    ok = (tuv >= 0).all(axis=1)
    sel, tuv = sel[ok], tuv[ok]
    vsx, vsy, vdepth = cam.project_camera(pc)
    tp = mesh.tri_pos[sel]
    tsx, tsy = vsx[tp], vsy[tp]
    rows, cols = np.nonzero(alpha)
    ok = ((tsx.max(axis=1) >= cols.min()) & (tsx.min(axis=1) <= cols.max() + 1)
          & (tsy.max(axis=1) >= rows.min()) & (tsy.min(axis=1) <= rows.max() + 1)
          & np.isfinite(tsx).all(axis=1) & np.isfinite(tsy).all(axis=1))
    if cam.perspective:
        ok &= (vdepth[tp] > 0).all(axis=1)
    if not ok.any():
        return 1.0
    us = mesh.uvs[tuv[ok], 0] * tex_width
    vs = (1.0 - mesh.uvs[tuv[ok], 1]) * tex_height
    lod = _footprint_lod(us, vs, tsx[ok], tsy[ok])
    # 90e centile : ignore les quelques triangles rasants ou dégénérés.
    return float(2.0 ** np.percentile(lod, 90))


def _uv_triangles(mesh, cam, pc, material_indices, area, tex_width, tex_height):
    """Triangles de ces matériaux ayant des UV, devant la caméra et sous ``area`` (gauche, haut, droite, bas, en pixels
    écran) : (indices, u et v en texels, niveau de mipmap)."""
    sel = np.nonzero(np.isin(mesh.tri_material, list(material_indices)))[0]
    tuv = mesh.tri_uv[sel]
    ok = (tuv >= 0).all(axis=1)
    sel, tuv = sel[ok], tuv[ok]
    vsx, vsy, vdepth = cam.project_camera(pc)
    tp = mesh.tri_pos[sel]
    tsx, tsy = vsx[tp], vsy[tp]
    ok = ((tsx.max(axis=1) >= area[0]) & (tsx.min(axis=1) <= area[2])
          & (tsy.max(axis=1) >= area[1]) & (tsy.min(axis=1) <= area[3])
          & np.isfinite(tsx).all(axis=1) & np.isfinite(tsy).all(axis=1))
    if cam.perspective:
        ok &= (vdepth[tp] > 0).all(axis=1)
    sel, tuv, tsx, tsy = sel[ok], tuv[ok], tsx[ok], tsy[ok]
    wuv = wrapped_tri_uvs(mesh, tuv)
    us = wuv[..., 0] * tex_width
    vs = (1.0 - wuv[..., 1]) * tex_height
    return sel, us, vs, _footprint_lod(us, vs, tsx, tsy)


def _uv_window(left, top, right, bottom, pad, tex_width, tex_height):
    """Fenêtre (x0, y0, x1, y1) de la texture autour de ces texels, marge ``pad`` comprise. None si elle est vide."""
    x0, y0 = int(max(np.floor(left) - pad, 0)), int(max(np.floor(top) - pad, 0))
    x1, y1 = int(min(np.ceil(right) + pad, tex_width)), int(min(np.ceil(bottom) + pad, tex_height))
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def _paint_masks(levels):
    """Par niveau de la pyramide, les blocs dont la peinture peut être lue par un texel qui tombe dedans : eux et leurs
    voisins, car l'interpolation lit un bloc de plus de chaque côté."""
    masks = []
    for level in levels:
        near = level[..., 3] > 0
        for axis in (0, 1):
            source, near = near, near.copy()
            ahead, behind = [slice(None)] * 2, [slice(None)] * 2
            ahead[axis], behind[axis] = slice(1, None), slice(None, -1)
            near[tuple(ahead)] |= source[tuple(behind)]
            near[tuple(behind)] |= source[tuple(ahead)]
        masks.append(near)
    return masks


def _near_paint(masks, x, y, level):
    """Vrai pour les points dont l'échantillon au niveau de détail ``level`` (arrondi au-dessus) peut contenir de la
    peinture."""
    result = np.zeros(len(x), dtype=bool)
    for value in np.unique(level):
        m = level == value
        mask = masks[value]
        result[m] = mask[np.minimum(y[m].astype(np.int64) >> value, mask.shape[0] - 1),
                         np.minimum(x[m].astype(np.int64) >> value, mask.shape[1] - 1)]
    return result


def _painted_triangles(alpha, sx, sy, lod):
    """Vrai pour les triangles (T, 3) dont le rectangle à l'écran, élargi de ce que lit leur mipmap, contient de la
    peinture. ``alpha`` : pixels peints."""
    height, width = alpha.shape
    total = np.zeros((height + 1, width + 1), dtype=np.int64)  # nombre de pixels peints au-dessus et à gauche
    total[1:, 1:] = alpha.cumsum(axis=0, dtype=np.int64).cumsum(axis=1)
    reach = 2.0 * np.exp2(np.ceil(lod)) + 1.0
    x0, x1 = (np.clip(v, 0, width).astype(np.int64) for v in (
        np.floor(sx.min(axis=1) - reach), np.ceil(sx.max(axis=1) + reach)))
    y0, y1 = (np.clip(v, 0, height).astype(np.int64) for v in (
        np.floor(sy.min(axis=1) - reach), np.ceil(sy.max(axis=1) + reach)))
    return total[y1, x1] - total[y0, x1] - total[y1, x0] + total[y0, x0] > 0


def _visible_texels(mesh, cam, zbuf, pc, triangles, width, height, scene_radius, zbuf_cam=None, check=None, masks=None):
    """Texels qui voient la caméra : génère ``(lignes, colonnes, sx, sy, niveau de mipmap, poids)``.

    ``triangles`` : (indices, u, v, niveau) de ``_uv_triangles``, u et v relatifs à une fenêtre de ``width`` x ``height``
    texels. ``poids`` : fondu sur les angles rasants. Un texel sort plusieurs fois si des UV se superposent.
    ``masks`` : voir ``_paint_masks`` ; les texels loin de la peinture ne sortent pas.

    Les texels inutiles sont écartés le plus tôt possible, les tests les moins chers d'abord."""
    sel, us, vs, tri_lod = triangles
    # Le z-buffer peut avoir été calculé à une autre résolution (même caméra, même cadrage).
    zc = zbuf_cam or cam
    # Surface visible la plus éloignée sur un voisinage 3x3 (le fond est ignoré) :
    # tolère l'imprécision d'un pixel aux bords des triangles.
    padded = np.pad(np.where(np.isfinite(zbuf), zbuf, np.inf), 1, mode="edge")
    farthest = np.full(zbuf.shape, np.inf)
    for dy in range(3):
        for dx in range(3):
            np.minimum(farthest, padded[dy:dy + zbuf.shape[0], dx:dx + zbuf.shape[1]], out=farthest)
    tri_level = np.ceil(tri_lod).astype(np.int64)
    if masks is not None:
        tri_level = np.minimum(tri_level, len(masks) - 1)
    for local, tx, ty, b0, b1, b2 in rasterize(us, vs, width, height):
        if check is not None:
            check()
        vtx = mesh.tri_pos[sel[local]]
        p = (pc[vtx[:, 0]] * b0[:, None] + pc[vtx[:, 1]] * b1[:, None] + pc[vtx[:, 2]] * b2[:, None])
        sx, sy, depth = cam.project_camera(p)
        keep = np.nonzero((sx >= 0) & (sx < cam.width) & (sy >= 0) & (sy < cam.height) & (depth > 0))[0]
        if masks is not None:
            keep = keep[_near_paint(masks, sx[keep], sy[keep], tri_level[local[keep]])]
        if keep.size == 0:
            continue
        local, tx, ty, b0, b1, b2, vtx, p, sx, sy, depth = (
            values[keep] for values in (local, tx, ty, b0, b1, b2, vtx, p, sx, sy, depth))

        zx, zy, _ = zc.project_camera(p)
        ix = np.clip(np.nan_to_num(zx).astype(np.int64), 0, zc.width - 1)
        iy = np.clip(np.nan_to_num(zy).astype(np.int64), 0, zc.height - 1)
        zb = farthest[iy, ix]
        zb = np.where(np.isfinite(zb), zb, zc.closeness(depth))
        visible_depth = zc.depth_from_closeness(zb)
        pixel = zc.pixel_size(depth)
        # Tolérance la plus large possible (cos <= MIN_COS) : le test exact demande la normale, plus longue à calculer.
        keep = np.nonzero(depth <= visible_depth + 2e-3 * scene_radius + pixel * (1.5 + 2.0 / MIN_COS))[0]
        if keep.size == 0:
            continue
        local, tx, ty, b0, b1, b2, vtx, p, sx, sy, depth, visible_depth, pixel = (
            values[keep] for values in (local, tx, ty, b0, b1, b2, vtx, p, sx, sy, depth, visible_depth, pixel))

        # Normale (lissée si l'OBJ en a, sinon normale du triangle), en espace caméra.
        e1 = pc[vtx[:, 1]] - pc[vtx[:, 0]]
        e2 = pc[vtx[:, 2]] - pc[vtx[:, 0]]
        n = np.cross(e1, e2)
        if mesh.normals.size:
            tn = mesh.tri_nrm[sel[local]]
            okn = (tn >= 0).all(axis=1)
            if okn.any():
                nw = (mesh.normals[tn[okn, 0]] * b0[okn, None] + mesh.normals[tn[okn, 1]] * b1[okn, None]
                      + mesh.normals[tn[okn, 2]] * b2[okn, None])
                smooth = nw @ cam.rotation  # rotation seule : l'échelle uniforme ne change pas la direction
                # On garde l'orientation de la face géométrique pour éviter les inversions.
                sign = np.sign(np.einsum("ij,ij->i", smooth, n[okn]))
                n[okn] = smooth * np.where(sign == 0, 1, sign)[:, None]
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-20)[:, None]
        view = -p if cam.perspective else np.tile([0.0, 0.0, 1.0], (len(p), 1))
        view /= np.maximum(np.linalg.norm(view, axis=1), 1e-20)[:, None]
        cos = np.einsum("ij,ij->i", n, view)
        weight = np.clip((cos - FADE_COS_START) / (FADE_COS_FULL - FADE_COS_START), 0.0, 1.0)
        tan_a = np.sqrt(np.maximum(1.0 - cos * cos, 0.0)) / np.maximum(cos, MIN_COS)
        bias = 2e-3 * scene_radius + pixel * (1.5 + 2.0 * tan_a)
        keep = np.nonzero((depth <= visible_depth + bias) & (weight > 0))[0]
        if keep.size == 0:
            continue
        yield ty[keep], tx[keep], sx[keep], sy[keep], tri_lod[local[keep]], weight[keep]


def _keep_most_painted(out, rows, cols, color, alpha):
    """UV superposées (symétrie, pièces dupliquées) : plusieurs triangles visent le même texel. On garde celui qui
    reçoit le plus de peinture, jamais une face cachée ou non peinte. ``color`` : prémultipliée (N, 4)."""
    # À égalité, le dernier triangle gagne, dans un lot comme d'un lot à l'autre : le découpage ne change rien.
    order = np.nonzero((alpha > 0) & (alpha >= out[rows, cols, 3]))[0]
    order = order[np.argsort(alpha[order], kind="stable")]  # texel en double : le dernier écrit gagne
    rows, cols = rows[order], cols[order]
    out[rows, cols, :3] = color[order, :3] / np.maximum(color[order, 3:4], 1e-8)
    out[rows, cols, 3] = alpha[order]


def _finish_texture(result, out, window, padding, inner=None):
    """Prolonge la peinture autour des îlots et l'écrit dans la fenêtre de ``result`` (uint8), ou seulement dans sa
    partie ``inner``."""
    filled = out[..., 3] > 0
    _spread(out, filled, padding, 4)  # padding des îlots
    # Couleur seule, alpha nul : sans elle, le noir voisin assombrit les bords quand Painter
    # redimensionne la texture.
    _spread(out, filled, COLOR_BLEED, 3)
    left, top = window[:2]
    x0, y0, x1, y1 = inner or window
    out = out[y0 - top:y1 - top, x0 - left:x1 - left]
    filled = filled[y0 - top:y1 - top, x0 - left:x1 - left]
    # Le reste est vide : inutile de le convertir, la peinture couvre souvent une petite partie de la fenêtre.
    block = np.zeros(out.shape, dtype=np.uint8)
    block[filled] = np.clip(np.round(out[filled] * 255.0), 0, 255).astype(np.uint8)
    result[y0:y1, x0:x1] = block
    return result


def _premultiplied(paint_rgba):
    """Peinture (H, W, 4) uint8 ou float [0..1] en float prémultiplié."""
    paint_rgba = np.asarray(paint_rgba)
    paint = paint_rgba.astype(np.float32)
    if np.issubdtype(paint_rgba.dtype, np.integer):
        paint /= 255.0
    paint[..., :3] *= paint[..., 3:4]
    return paint


def _painted_box(alpha):
    """Rectangle (gauche, haut, droite, bas) des pixels peints, ou None."""
    rows, cols = np.nonzero(alpha.any(axis=1))[0], np.nonzero(alpha.any(axis=0))[0]
    return (cols[0], rows[0], cols[-1] + 1, rows[-1] + 1) if rows.size else None


def reproject_to_uv(mesh, cam, zbuf, pc, paint_rgba, material_indices, tex_width, tex_height,
                    scene_radius, padding=2, zbuf_cam=None, check=None):
    """Projette ``paint_rgba`` (H, W, 4) uint8 ou float [0..1] sur les UV des matériaux donnés.

    Seuls les triangles situés sous la zone peinte sont traités. Chaque texel moyenne les pixels
    écran qu'il couvre (mipmaps), ce qui évite le crénelage quand un texel couvre plusieurs pixels.
    Si des UV se superposent, chaque texel garde la face visible la plus peinte.
    Renvoie une image (tex_height, tex_width, 4) uint8 (couleurs non prémultipliées).
    ``check`` : appelée régulièrement ; une exception de sa part interrompt le calcul.
    """
    result = np.zeros((tex_height, tex_width, 4), dtype=np.uint8)
    paint = _premultiplied(paint_rgba)
    painted = paint[..., 3] > 0
    if not painted.any():
        return result
    sel, us, vs, tri_lod = _uv_triangles(mesh, cam, pc, material_indices, (0, 0, cam.width, cam.height), tex_width, tex_height)
    if sel.size:
        vsx, vsy, _ = cam.project_camera(pc)
        near = _painted_triangles(painted, vsx[mesh.tri_pos[sel]], vsy[mesh.tri_pos[sel]], tri_lod)
        sel, us, vs, tri_lod = sel[near], us[near], vs[near], tri_lod[near]
    if sel.size == 0:
        return result
    levels = _mip_pyramid(paint)
    # Fenêtre UV couvrant ces triangles (+ marge de padding) : on ne travaille que là.
    window = _uv_window(us.min(), vs.min(), us.max(), vs.max(), padding + COLOR_BLEED + 1, tex_width, tex_height)
    if window is None:
        return result
    x0, y0, x1, y1 = window
    out = np.zeros((y1 - y0, x1 - x0, 4), dtype=np.float32)
    for rows, cols, sx, sy, lod, weight in _visible_texels(
            mesh, cam, zbuf, pc, (sel, us - x0, vs - y0, tri_lod), x1 - x0, y1 - y0, scene_radius, zbuf_cam, check,
            _paint_masks(levels)):
        color = _sample_trilinear(levels, sx, sy, lod)
        _keep_most_painted(out, rows, cols, color, color[:, 3] * weight)
    return _finish_texture(result, out, window, padding)


class _Projected:
    """Dernière projection d'un calque : ce qu'il faut pour ne refaire que ce qui change."""

    def __init__(self, texels, screen, size):
        self.paint = np.zeros((screen[1], screen[0], 4), dtype=np.uint8)
        self.color = np.zeros((texels, 4), dtype=np.float32)  # prémultipliée ; alpha avant le fondu
        self.alpha = np.zeros(texels, dtype=np.float32)
        self.result = np.zeros((size[1], size[0], 4), dtype=np.uint8)


class ProjectionMap:
    """Projection préparée pour une caméra et un texture set : retient quel pixel écran voit chaque texel.

    La préparer prend quelques secondes ; ``project`` est ensuite assez rapide pour le mode Live. Même résultat que
    ``reproject_to_uv`` à la même taille."""

    def __init__(self, mesh, cam, zbuf, pc, material_indices, tex_width, tex_height, scene_radius, zbuf_cam=None,
                 check=None):
        self.size = tex_width, tex_height
        self.screen = cam.width, cam.height
        triangles = _uv_triangles(mesh, cam, pc, material_indices, (0, 0, cam.width, cam.height), tex_width, tex_height)
        kinds = np.int32, np.int32, np.float32, np.float32, np.float32, np.float32
        parts = [[np.asarray(values, dtype=kind) for values, kind in zip(texels, kinds)] for texels in _visible_texels(
            mesh, cam, zbuf, pc, triangles, tex_width, tex_height, scene_radius, zbuf_cam, check)]
        self.texels = ([np.concatenate(column) for column in zip(*parts)] if parts else
                       [np.zeros(0, dtype=kind) for kind in kinds])
        self._reach = 2.0 * np.exp2(np.ceil(self.texels[4])) + 1.0  # pixels lus autour d'un texel par le mipmap le plus flou
        self._projected = {}  # {clé: _Projected}

    def project(self, paint_rgba, padding=2, key=None):
        """Voir ``reproject_to_uv``. ``paint_rgba`` : uint8, à la taille de la caméra.

        ``key`` : calque, pour ne refaire que ce qui a changé depuis son dernier appel (jusqu'à 60 Mo gardés par calque en
        2K). Le résultat ne doit pas être modifié, et n'est valable que jusqu'au suivant."""
        last = self._projected.pop(key, None)
        if last is None:
            last = _Projected(len(self.texels[0]), self.screen, self.size)
        self._update(last, np.ascontiguousarray(paint_rgba), padding)
        if key is not None:  # remis seulement si le calcul a réussi
            self._projected[key] = last
        return last.result

    def _update(self, last, paint, padding):
        # Un pixel de quatre octets comparé d'un coup. La couleur ne compte pas là où rien n'est peint.
        changed = paint.view(np.uint32)[..., 0] != last.paint.view(np.uint32)[..., 0]
        changed &= (paint[..., 3] > 0) | (last.paint[..., 3] > 0)
        box = _painted_box(changed)
        if box is None:
            return
        last.paint = paint
        rows, cols, sx, sy, lod, weight = self.texels
        near = np.nonzero((sx >= box[0] - self._reach) & (sx <= box[2] + self._reach)
                          & (sy >= box[1] - self._reach) & (sy <= box[3] + self._reach))[0]
        if near.size == 0:
            return
        color = self._sample(paint, sx[near], sy[near], lod[near], self._reach[near].max())
        alpha = color[:, 3] * weight[near]
        touched = near[(alpha > 0) | (last.alpha[near] > 0)]
        last.color[near], last.alpha[near] = color, alpha
        if touched.size == 0:
            return
        reach = padding + COLOR_BLEED + 1
        bounds = cols[touched].min(), rows[touched].min(), cols[touched].max() + 1, rows[touched].max() + 1
        inner = _uv_window(*bounds, reach, *self.size)
        # La peinture voisine, inchangée, déborde aussi dans cette fenêtre.
        x0, y0, x1, y1 = window = _uv_window(*bounds, 2 * reach, *self.size)
        used = np.nonzero((last.alpha > 0) & (cols >= x0) & (cols < x1) & (rows >= y0) & (rows < y1))[0]
        out = np.zeros((y1 - y0, x1 - x0, 4), dtype=np.float32)
        _keep_most_painted(out, rows[used] - y0, cols[used] - x0, last.color[used], last.alpha[used])
        _finish_texture(last.result, out, window, padding, inner)

    def _sample(self, paint, x, y, lod, reach):
        """Échantillonne la peinture, en ne préparant que la partie lue par ces texels."""
        width, height = self.screen
        lod = np.clip(lod, 0.0, _mip_count(width, height) - 1.0)
        count = min(_mip_count(width, height), int(lod.max()) + 2)
        block = 2 ** (count - 1)  # aligné sur le niveau le plus flou : mêmes moyennes que sur l'image entière
        left, top = (int(max(value.min() - reach, 0)) // block * block for value in (x, y))
        right, bottom = (min(-(-int(value.max() + reach + 1) // block) * block, limit)
                         for value, limit in ((x, width), (y, height)))
        return _sample_trilinear(_mip_pyramid(_premultiplied(paint[top:bottom, left:right]), count),
                                 x - left, y - top, lod)


def render_textures(mesh, cam, textures):
    """Vue du mesh avec ses textures, sans éclairage : image (hauteur, largeur, 4) uint8, transparente hors du mesh.

    ``textures`` : ``[(matériaux, image (H, W, 3) uint8)]``. Montre les vraies valeurs d'un canal sous la peinture."""
    pc = cam.to_camera(mesh.positions)
    sx, sy, depth = cam.project_camera(pc)
    close = cam.closeness(depth)
    result = np.zeros((cam.height, cam.width, 4), dtype=np.uint8)
    zbuf = np.full((cam.height, cam.width), -np.inf, dtype=np.float32)
    owner = np.full((cam.height, cam.width), -1, dtype=np.int16)  # numéro de texture, -1 : aucune
    uvs = np.zeros((cam.height, cam.width, 2), dtype=np.float32)
    lods = np.zeros((cam.height, cam.width), dtype=np.float32)
    near = 1e-6 * max(float(np.abs(mesh.positions).max()), 1.0)
    front = depth[mesh.tri_pos].min(axis=1) > near if cam.perspective else np.ones(len(mesh.tri_pos), dtype=bool)
    # Les autres matériaux sont dessinés aussi : ils cachent ce qui est derrière eux.
    kinds = [(-1, ~np.isin(mesh.tri_material, [m for materials, _ in textures for m in materials]), (1, 1))]
    kinds += [(i, np.isin(mesh.tri_material, list(materials)), image.shape[:2])
              for i, (materials, image) in enumerate(textures)]
    for number, chosen, (tex_h, tex_w) in kinds:
        tris = np.nonzero(front & chosen)[0]
        has_uv = (mesh.tri_uv[tris] >= 0).all(axis=1)
        tuv = wrapped_tri_uvs(mesh, np.maximum(mesh.tri_uv[tris], 0)) if len(mesh.uvs) else np.zeros((len(tris), 3, 2))
        us, vs = tuv[..., 0] * tex_w, (1.0 - tuv[..., 1]) * tex_h
        tp = mesh.tri_pos[tris]
        tri_lod = _footprint_lod(sx[tp], sy[tp], us, vs)
        for t, px, py, w0, w1, w2 in rasterize(sx[tp], sy[tp], cam.width, cam.height):
            weights = np.stack([w0, w1, w2], axis=1)
            corners = close[tp[t]]
            value = (weights * corners).sum(axis=1)
            shown = np.nonzero(value > zbuf[py, px])[0]
            shown = shown[np.argsort(value[shown], kind="stable")]  # le plus proche est écrit en dernier
            t, px, py = t[shown], px[shown], py[shown]
            if cam.perspective:  # une UV n'est pas linéaire à l'écran
                weights = weights[shown] * corners[shown] / value[shown, None]
            else:
                weights = weights[shown]
            zbuf[py, px] = value[shown]
            owner[py, px] = np.where(has_uv[t], number, -1)
            uvs[py, px, 0] = (weights * us[t]).sum(axis=1)
            uvs[py, px, 1] = (weights * vs[t]).sum(axis=1)
            lods[py, px] = tri_lod[t]
    for number, (_, image) in enumerate(textures):
        levels = _mip_pyramid(image.astype(np.float32))
        band = max(1, RENDER_PIXELS // cam.width)
        for top in range(0, cam.height, band):  # par bandes, pour limiter la mémoire
            rows, cols = np.nonzero(owner[top:top + band] == number)
            rows += top
            color = _sample_trilinear(levels, uvs[rows, cols, 0], uvs[rows, cols, 1], lods[rows, cols])
            result[rows, cols, :3] = np.clip(np.rint(color), 0, 255)
            result[rows, cols, 3] = 255
    return result


def silhouette_edges(mesh, cam, pc=None):
    """Arêtes de silhouette et de bord, en coordonnées écran : tableau (E, 4) x0, y0, x1, y1."""
    if pc is None:
        pc = cam.to_camera(mesh.positions)
    sx, sy, depth = cam.project_camera(pc)
    tp = mesh.tri_pos
    if cam.perspective:
        ok = (depth[tp] > 0).all(axis=1)
    else:
        ok = np.ones(len(tp), dtype=bool)
    tp = tp[ok]
    e1 = pc[tp[:, 1]] - pc[tp[:, 0]]
    e2 = pc[tp[:, 2]] - pc[tp[:, 0]]
    n = np.cross(e1, e2)
    view = -pc[tp[:, 0]] if cam.perspective else np.array([0.0, 0.0, 1.0])
    front = (n * view).sum(axis=1) > 0

    edges = np.concatenate([tp[:, [0, 1]], tp[:, [1, 2]], tp[:, [2, 0]]])
    edges.sort(axis=1)
    efront = np.concatenate([front, front, front]).astype(np.int64)
    uniq, inv = np.unique(edges, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    n_tris = np.bincount(inv, minlength=len(uniq))
    n_front = np.bincount(inv, weights=efront, minlength=len(uniq))
    sil = ((n_front > 0) & (n_front < n_tris)) | ((n_tris == 1) & (n_front == 1))
    e = uniq[sil]
    return np.stack([sx[e[:, 0]], sy[e[:, 0]], sx[e[:, 1]], sy[e[:, 1]]], axis=1)


def wireframe_edges(mesh, cam, zbuf_cam, zbuf, scene_radius, samples=8):
    """Arêtes visibles du maillage (sans les diagonales de triangulation), en coordonnées écran.

    Chaque arête est découpée en ``samples`` segments ; un segment est gardé si ses deux bouts
    sont visibles d'après le z-buffer ``zbuf`` (calculé avec ``zbuf_cam``, éventuellement à plus
    basse résolution). Renvoie un tableau (S, 4) : x0, y0, x1, y1.
    """
    pc = cam.to_camera(mesh.positions)
    tp = mesh.tri_pos
    _, _, depth = cam.project_camera(pc)
    ok = (depth[tp] > 0).all(axis=1) if cam.perspective else np.ones(len(tp), dtype=bool)
    # Faces tournées vers la caméra uniquement.
    e1 = pc[tp[:, 1]] - pc[tp[:, 0]]
    e2 = pc[tp[:, 2]] - pc[tp[:, 0]]
    n = np.cross(e1, e2)
    view = -pc[tp[:, 0]] if cam.perspective else np.array([0.0, 0.0, 1.0])
    ok &= (n * view).sum(axis=1) > 0

    pairs = []
    for k, (a, b) in enumerate(((0, 1), (1, 2), (2, 0))):
        m = ok & mesh.tri_edges[:, k]
        pairs.append(np.stack([tp[m, a], tp[m, b]], axis=1))
    edges = np.concatenate(pairs)
    if edges.size == 0:
        return np.zeros((0, 4))
    edges.sort(axis=1)
    edges = np.unique(edges, axis=0)

    t = np.linspace(0.0, 1.0, samples + 1)
    pts = pc[edges[:, 0]][:, None, :] * (1 - t)[None, :, None] + pc[edges[:, 1]][:, None, :] * t[None, :, None]
    flat = pts.reshape(-1, 3)
    sx, sy, d = cam.project_camera(flat)
    zx, zy, _ = zbuf_cam.project_camera(flat)
    h, w = zbuf.shape
    ix = np.clip(np.nan_to_num(zx).astype(np.int64), 0, w - 1)
    iy = np.clip(np.nan_to_num(zy).astype(np.int64), 0, h - 1)
    inside = (zx >= 0) & (zx < w) & (zy >= 0) & (zy < h) & (d > 0)
    # Surface la plus proche sur un voisinage 3x3 : une arête est souvent au bord d'un pixel.
    zmax = np.full(len(flat), -np.inf)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            zmax = np.maximum(zmax, zbuf[np.clip(iy + dy, 0, h - 1), np.clip(ix + dx, 0, w - 1)])
    zmax = np.where(np.isfinite(zmax), zmax, zbuf_cam.closeness(np.maximum(d, 1e-12)))
    vis_depth = zbuf_cam.depth_from_closeness(zmax)
    bias = 4e-3 * scene_radius + zbuf_cam.pixel_size(np.maximum(d, 1e-12)) * 3.0
    visible = (inside & (d <= vis_depth + bias)).reshape(len(edges), samples + 1)
    sx = sx.reshape(len(edges), samples + 1)
    sy = sy.reshape(len(edges), samples + 1)
    keep = visible[:, :-1] & visible[:, 1:]
    e_idx, s_idx = np.nonzero(keep)
    return np.stack([sx[e_idx, s_idx], sy[e_idx, s_idx], sx[e_idx, s_idx + 1], sy[e_idx, s_idx + 1]], axis=1)
