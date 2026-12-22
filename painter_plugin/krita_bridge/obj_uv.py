"""Lecture minimale d'un OBJ pour en extraire les arêtes UV.

Pur Python (aucune dépendance Qt / Painter) pour pouvoir être testé hors de Painter.
"""
import math


def _vt_index(token, vt_count):
    """Renvoie l'index (0-based) de la coordonnée de texture d'un sommet de face OBJ.

    Formats acceptés : ``v``, ``v/vt``, ``v/vt/vn``, ``v//vn``. Gère les index négatifs.
    Renvoie ``None`` si le sommet n'a pas d'UV.
    """
    parts = token.split("/")
    if len(parts) < 2 or not parts[1]:
        return None
    idx = int(parts[1])
    return idx - 1 if idx > 0 else vt_count + idx


def read_uv_edges(obj_path, materials=None):
    """Lit un OBJ et renvoie ``(uvs, edges, found_materials)``.

    - ``uvs`` : liste de tuples ``(u, v)``.
    - ``edges`` : ensemble de ``(a, b, du, dv)`` sans doublons : index avec ``a < b``, et décalage entier
      à soustraire aux UV pour ramener la face dans la tuile [0, 1]. Il est calculé par face, pour ne pas
      couper un îlot posé pile sur un bord.
    - ``found_materials`` : ensemble des noms ``usemtl`` rencontrés.

    Si ``materials`` est fourni (ensemble de noms), seules les faces de ces matériaux
    sont prises en compte. Si aucun de ces noms n'existe dans le fichier, toutes les
    faces sont gardées (l'appelant peut le détecter via ``found_materials``).
    """
    uvs = []
    faces_by_mat = {}
    current = None
    with open(obj_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("vt "):
                p = line.split()
                uvs.append((float(p[1]), float(p[2])))
            elif line.startswith("f "):
                idx = [_vt_index(t, len(uvs)) for t in line.split()[1:]]
                if None in idx or len(idx) < 2:
                    continue
                faces_by_mat.setdefault(current, []).append(idx)
            elif line.startswith("usemtl"):
                p = line.split(maxsplit=1)
                current = p[1].strip() if len(p) > 1 else None

    found = {m for m in faces_by_mat if m is not None}
    if materials:
        selected = [m for m in faces_by_mat if m in materials]
        if not selected:
            selected = list(faces_by_mat)
    else:
        selected = list(faces_by_mat)

    edges = set()
    for m in selected:
        for face in faces_by_mat[m]:
            n = len(face)
            du = math.floor(sum(uvs[i][0] for i in face) / n)
            dv = math.floor(sum(uvs[i][1] for i in face) / n)
            for i in range(n):
                a, b = face[i], face[(i + 1) % n]
                if a != b:
                    edges.add((min(a, b), max(a, b), du, dv))
    return uvs, edges, found


def _corner(token, counts):
    """Index (v, vt, vn) 0-based d'un sommet de face ; vt/vn valent -1 si absents."""
    parts = token.split("/")
    out = []
    for k, count in enumerate(counts):
        if k < len(parts) and parts[k]:
            i = int(parts[k])
            out.append(i - 1 if i > 0 else count + i)
        else:
            out.append(-1)
    return out


def read_mesh(obj_path):
    """Lit un OBJ complet, triangulé en éventail.

    Renvoie un dict :
      - ``positions`` [(x, y, z)], ``uvs`` [(u, v)], ``normals`` [(x, y, z)]
      - ``tris`` : liste de 9-uplets (v0, v1, v2, t0, t1, t2, n0, n1, n2) (-1 si absent)
      - ``tri_material`` : index de matériau par triangle
      - ``tri_edges`` : par triangle, 3 booléens (a-b, b-c, c-a) vrais pour les arêtes du polygone
        d'origine (faux pour les diagonales ajoutées par la triangulation)
      - ``materials`` : noms des matériaux (``usemtl``), index 0 = sans matériau
    """
    positions, uvs, normals = [], [], []
    tris, tri_material, tri_edges = [], [], []
    materials = [""]
    mat_index = {"": 0}
    current = 0
    with open(obj_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                positions.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("vt "):
                p = line.split()
                uvs.append((float(p[1]), float(p[2])))
            elif line.startswith("vn "):
                p = line.split()
                normals.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                counts = (len(positions), len(uvs), len(normals))
                corners = [_corner(t, counts) for t in line.split()[1:]]
                last = len(corners) - 2
                for i in range(1, len(corners) - 1):
                    a, b, c = corners[0], corners[i], corners[i + 1]
                    tris.append((a[0], b[0], c[0], a[1], b[1], c[1], a[2], b[2], c[2]))
                    tri_material.append(current)
                    # Arêtes réelles du polygone (a-b, b-c, c-a) : les diagonales de la
                    # triangulation en éventail ne le sont pas.
                    tri_edges.append((i == 1, True, i == last))
            elif line.startswith("usemtl"):
                p = line.split(maxsplit=1)
                name = p[1].strip() if len(p) > 1 else ""
                if name not in mat_index:
                    mat_index[name] = len(materials)
                    materials.append(name)
                current = mat_index[name]
    return {
        "positions": positions,
        "uvs": uvs,
        "normals": normals,
        "tris": tris,
        "tri_material": tri_material,
        "tri_edges": tri_edges,
        "materials": materials,
    }
