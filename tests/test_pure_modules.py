"""Tests des modules Python purs du plugin Painter (obj_uv, ora, reproject).

    python -m unittest discover -s tests -v
"""
import ast
import glob
import importlib.util
import os
import re
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import _common  # noqa: E402

_common.use_pure_modules()
import blend_modes  # noqa: E402
import obj_uv  # noqa: E402
import ora  # noqa: E402

try:
    import numpy as np
    import reproject
except ImportError:  # numpy absent
    np = reproject = None

QUAD_OBJ = """\
v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
vn 0 0 1
usemtl MatA
f 1/1/1 2/2/1 3/3/1 4/4/1
usemtl MatB
f -4/-4 -3/-3 -2/-2
"""


def _write_tmp(text, suffix=".obj"):
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class ObjUvTests(unittest.TestCase):
    def setUp(self):
        self.path = _write_tmp(QUAD_OBJ)

    def tearDown(self):
        os.remove(self.path)

    def test_vt_index_formats(self):
        self.assertEqual(obj_uv._vt_index("3/2", 5), 1)
        self.assertEqual(obj_uv._vt_index("3/2/1", 5), 1)
        self.assertIsNone(obj_uv._vt_index("3//1", 5))
        self.assertIsNone(obj_uv._vt_index("3", 5))
        self.assertEqual(obj_uv._vt_index("1/-1", 5), 4)

    def test_edges_filtered_by_material(self):
        uvs, edges, found = obj_uv.read_uv_edges(self.path, {"MatA"})
        self.assertEqual(found, {"MatA", "MatB"})
        self.assertEqual(len(uvs), 4)
        self.assertEqual(edges, {(0, 1), (1, 2), (2, 3), (0, 3)})

    def test_unknown_material_falls_back_to_all(self):
        _, edges, _ = obj_uv.read_uv_edges(self.path, {"Nope"})
        self.assertIn((0, 2), edges)  # arête du triangle MatB

    def test_read_mesh_fan_triangulation(self):
        mesh = obj_uv.read_mesh(self.path)
        self.assertEqual(len(mesh["tris"]), 3)  # quad -> 2 tris, + 1 tri
        self.assertEqual(mesh["materials"], ["", "MatA", "MatB"])
        self.assertEqual(mesh["tri_material"], [1, 1, 2])
        self.assertEqual(mesh["tris"][2][6:9], (-1, -1, -1))  # pas de normales sur MatB


class BlendModesTests(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(blend_modes.painter_mode("color"), "Color")
        self.assertEqual(blend_modes.painter_mode("hue_hsl"), "Tint")
        self.assertEqual(blend_modes.painter_mode("linear light"), "LinearLight")
        self.assertIsNone(blend_modes.painter_mode("erase"))

    def test_layers_to_delete_keeps_order(self):
        self.assertEqual(blend_modes.layers_to_delete([0, 1], [0, 1]), set())
        self.assertEqual(blend_modes.layers_to_delete([0], [0, 1]), set())        # ajout en haut
        self.assertEqual(blend_modes.layers_to_delete([0, 1, 2], [0]), {1, 2})    # calques retirés
        self.assertEqual(blend_modes.layers_to_delete([0, 2], [0, 1, 2]), {2})    # inséré au milieu


class TextsTests(unittest.TestCase):
    """Chaque tr("...") a une traduction française avec les mêmes champs, et aucune n'est orpheline."""

    def _check(self, folder):
        used = set()
        for path in glob.glob(os.path.join(ROOT, folder, "krita_bridge", "*.py")):
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr":
                    self.assertIsInstance(node.args[0], ast.Constant, "tr() attend un texte fixe : " + path)
                    used.add(node.args[0].value)
        spec = importlib.util.spec_from_file_location(
            "texts_" + folder, os.path.join(ROOT, folder, "krita_bridge", "texts.py"))
        texts = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(texts)
        self.assertEqual(used, set(texts.FRENCH))
        for english, french in texts.FRENCH.items():
            self.assertTrue(english.isascii(), english)
            self.assertEqual(re.findall(r"{[^}]*}", english), re.findall(r"{[^}]*}", french), english)

    def test_painter(self):
        self._check("painter_plugin")

    def test_krita(self):
        self._check("krita_plugin")


class OraTests(unittest.TestCase):
    def test_structure(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\0" * 16
        tree = [
            {"type": "group", "name": "PaintOver", "children": [
                {"type": "layer", "name": "Paint 1", "png": png, "selected": True}]},
            {"type": "layer", "name": 'UV "Guide" & co', "png": png, "opacity": 0.7},
        ]
        fd, path = tempfile.mkstemp(suffix=".ora")
        os.close(fd)
        try:
            ora.write_ora(path, 64, 32, tree, png, png)
            with zipfile.ZipFile(path) as z:
                first = z.infolist()[0]
                self.assertEqual(first.filename, "mimetype")
                self.assertEqual(first.compress_type, zipfile.ZIP_STORED)
                xml = z.read("stack.xml").decode("utf-8")
                self.assertIn('w="64" h="32"', xml)
                self.assertIn('selected="true"', xml)
                self.assertIn("""name='UV "Guide" &amp; co'""", xml)
                self.assertIn("data/layer2.png", z.namelist())
        finally:
            os.remove(path)


def _cube_mesh():
    """Cube [-1, 1]^3, une face par matériau impossible -> tout en matériau 1, UV en croix simple."""
    p = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
    quads = [(4, 5, 6, 7), (1, 0, 3, 2), (0, 4, 7, 3), (5, 1, 2, 6), (7, 6, 2, 3), (0, 1, 5, 4)]
    # Chaque face occupe une case d'une grille 3x2 dans l'UV.
    uvs, tris = [], []
    for f, q in enumerate(quads):
        u0, v0 = (f % 3) / 3.0, (f // 3) / 2.0
        base = len(uvs)
        uvs += [(u0, v0), (u0 + 1 / 3.0, v0), (u0 + 1 / 3.0, v0 + 0.5), (u0, v0 + 0.5)]
        for a, b in ((1, 2), (2, 3)):
            tris.append((q[0], q[a], q[b], base, base + a, base + b, -1, -1, -1))
    return {"positions": p, "uvs": uvs, "normals": [], "tris": tris,
            "tri_material": [1] * len(tris), "materials": ["", "Cube"]}


@unittest.skipIf(np is None, "numpy absent")
class ReprojectTests(unittest.TestCase):
    def test_rasterize_square_pixel_count(self):
        xs = np.array([[0, 10, 10], [0, 10, 0]], dtype=float)
        ys = np.array([[0, 0, 10], [0, 10, 10]], dtype=float)
        pixels = set()
        total = 0
        for _, px, py, *_ in reproject.rasterize(xs, ys, 32, 32):
            total += len(px)
            pixels.update(zip(px.tolist(), py.tolist()))
        self.assertEqual(len(pixels), 100)
        self.assertLessEqual(total, 110)  # la diagonale peut être comptée deux fois

    def test_camera_projects_center(self):
        cam = reproject.CameraModel((0, 0, 5), (0, 0, 0), 45, 2, True, 200, 100)
        sx, sy, depth = cam.project_camera(cam.to_camera(np.array([[0.0, 0.0, 0.0]])))
        self.assertAlmostEqual(sx[0], 100)
        self.assertAlmostEqual(sy[0], 50)
        self.assertAlmostEqual(depth[0], 5)

    def test_cube_front_face_only(self):
        mesh = reproject.Mesh(_cube_mesh())
        cam = reproject.CameraModel((0, 0, 6), (0, 0, 0), 40, 2, True, 128, 128)
        zbuf, pc = reproject.build_zbuffer(mesh, cam)
        paint = np.zeros((128, 128, 4), dtype=np.uint8)
        paint[...] = (255, 0, 0, 255)
        tex = reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, {1}, 96, 64, scene_radius=1.7, padding=0)
        alpha = tex[..., 3] > 0
        # Face +Z (face 0) : case u [0, 1/3], v [0, 0.5] -> en image, lignes du bas.
        front = alpha[32:64, 0:32]
        back = alpha[32:64, 32:64]
        self.assertGreater(front.mean(), 0.9)
        self.assertEqual(back.sum(), 0)
        self.assertLess(alpha.mean(), 0.25)

    def test_spread_stays_inside_the_image(self):
        rgba = np.zeros((5, 6, 4), dtype=np.float32)
        rgba[2, 0] = (1, 0.5, 0, 1)
        filled = rgba[..., 3] > 0
        reproject._spread(rgba, filled, 1, 4)
        self.assertEqual(sorted(zip(*(a.tolist() for a in np.nonzero(filled)))), [(1, 0), (2, 0), (2, 1), (3, 0)])
        self.assertTrue(np.allclose(rgba[2, 1], (1, 0.5, 0, 1)))

    def test_color_bleeds_without_alpha(self):
        mesh = reproject.Mesh(_cube_mesh())
        cam = reproject.CameraModel((0, 0, 6), (0, 0, 0), 40, 2, True, 128, 128)
        zbuf, pc = reproject.build_zbuffer(mesh, cam)
        paint = np.zeros((128, 128, 4), dtype=np.uint8)
        paint[54:74, 54:74] = (255, 0, 0, 255)
        tex = reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, {1}, 192, 128, scene_radius=1.7)
        painted = tex[..., 3] > 0
        bleed = ~painted & (tex[..., 0] > 0)
        self.assertTrue(painted.any() and bleed.any())
        self.assertTrue((tex[painted | bleed][:, 0] >= 254).all())

    def test_uv_outside_unit_tile_wraps(self):
        shifted = _cube_mesh()
        shifted["uvs"] = [(u + 1.0, v) for u, v in shifted["uvs"]]
        cam = reproject.CameraModel((0, 0, 6), (0, 0, 0), 40, 2, True, 128, 128)
        paint = np.zeros((128, 128, 4), dtype=np.uint8)
        paint[...] = (255, 0, 0, 255)
        results = []
        for mesh_d in (_cube_mesh(), shifted):
            mesh = reproject.Mesh(mesh_d)
            zbuf, pc = reproject.build_zbuffer(mesh, cam)
            results.append(reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, {1}, 96, 64,
                                                     scene_radius=1.7, padding=0))
        self.assertGreater(results[1][..., 3].sum(), 0)
        np.testing.assert_array_equal(results[0], results[1])

    def test_orthographic_scale(self):
        cam = reproject.CameraModel((0, 0, 5), (0, 0, 0), 45, 0.5, False, 100, 100, orthographic_scale=4.0)
        sx, sy, _ = cam.project_camera(cam.to_camera(np.array([[1.0, 1.0, 0.0]])))
        self.assertAlmostEqual(sx[0], 100)  # hauteur visible 0,5 x 4 = 2 -> x = 1 au bord
        self.assertAlmostEqual(sy[0], 0)

    def test_scene_alignment_same_scale_keeps_obj(self):
        scale, offset, _ = reproject.scene_alignment([(0, 0, 0), (2, 4, 2)], (1, 2, 1.3), (2, 4, 2))
        self.assertEqual(scale, 1.0)
        self.assertEqual(offset, [0.0, 0.0, 0.0])

    def test_scene_alignment(self):
        scale, offset, mismatch = reproject.scene_alignment([(0, 0, 0), (2, 4, 2)], (10, 10, 10), (1, 2, 1))
        self.assertAlmostEqual(scale, 0.5)
        self.assertEqual(offset, [9.5, 9.0, 9.5])
        self.assertAlmostEqual(mismatch, 0.0)


if __name__ == "__main__":
    unittest.main()
