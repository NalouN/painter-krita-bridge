"""Tests des modules Python purs du plugin Painter (obj_uv, ora, reproject).

    python -m unittest discover -s tests -v
"""
import ast
import glob
import importlib.util
import math
import os
import re
import sys
import tempfile
import unittest
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import _common  # noqa: E402

_common.use_pure_modules()
import blend_modes  # noqa: E402
import launch  # noqa: E402
import obj_uv  # noqa: E402
import ora  # noqa: E402
import orbit  # noqa: E402
import storage  # noqa: E402
import version  # noqa: E402

try:
    import numpy as np
    import blend_fix
    import normal_map
    import reproject
except ImportError:  # numpy absent
    np = blend_fix = normal_map = reproject = None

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
        self.assertEqual(edges, {(0, 1, 0, 0), (1, 2, 0, 0), (2, 3, 0, 0), (0, 3, 0, 0)})

    def test_unknown_material_falls_back_to_all(self):
        _, edges, _ = obj_uv.read_uv_edges(self.path, {"Nope"})
        self.assertIn((0, 2, 0, 0), edges)  # arête du triangle MatB

    def test_edges_outside_unit_tile_are_shifted_per_face(self):
        path = _write_tmp("vt 1 -1\nvt 2 -1\nvt 2 0\nvt 1 0\nf 1/1 2/2 3/3 4/4\n")
        try:
            uvs, edges, _ = obj_uv.read_uv_edges(path)
        finally:
            os.remove(path)
        self.assertEqual(len(edges), 4)
        self.assertEqual({(uvs[i][0] - du, uvs[i][1] - dv) for a, b, du, dv in edges for i in (a, b)},
                         {(0, 0), (1, 0), (1, 1), (0, 1)})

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
        self.assertEqual(blend_modes.painter_mode("inverse_subtract"), "LinearBurn")
        self.assertIsNone(blend_modes.painter_mode("erase"))

    def test_match_layers(self):
        a, b, c = ({"ids": [n], "name": n, "blend": "Multiply"} for n in "abc")
        self.assertEqual(blend_modes.match_layers([a, b], [b, a]), {0: 1, 1: 0})
        self.assertEqual(blend_modes.match_layers([a, b], [a, c]), {0: 0})  # c est un nouveau calque
        self.assertEqual(blend_modes.match_layers([a], [dict(a, blend="Overlay")]), {0: 0})  # mode changé
        reopened = [dict(b, ids=["1"]), dict(a, ids=["2"])]  # .ora rouvert : autres identifiants
        self.assertEqual(blend_modes.match_layers([a, b], reopened), {0: 1, 1: 0})
        flat = {"blend": "Normal"}  # une seule image, sans identité
        self.assertEqual(blend_modes.match_layers([flat], [a, dict(b, blend="Normal")]), {1: 0})

    def test_longest_in_order(self):
        self.assertEqual(blend_modes.longest_in_order([]), [])
        self.assertEqual(blend_modes.longest_in_order([(0, 0), (2, 1)]), [(0, 0), (2, 1)])  # insertion au milieu
        self.assertEqual(blend_modes.longest_in_order([(0, 2), (1, 0), (2, 1)]), [(1, 0), (2, 1)])

    def test_unsupported_modes(self):
        self.assertEqual(blend_modes.unsupported(["normal", "multiply", "color"]), [])
        self.assertEqual(blend_modes.unsupported(["normal", "multiply", "color"], gray=True), ["color"])
        self.assertEqual(blend_modes.unsupported(["erase", "multiply", "dissolve", "erase"]), ["dissolve", "erase"])

    def test_normal_map_modes(self):
        self.assertEqual(blend_modes.painter_mode("combine_normal", normal_map=True), "NormalMapInverseDetail")
        self.assertEqual(blend_modes.unsupported(["normal", "combine_normal", "multiply"], normal_map=True), ["multiply"])
        self.assertEqual(blend_modes.unsupported(["combine_normal"]), ["combine_normal"])  # sans objet ailleurs

    def test_layers_to_delete_keeps_order(self):
        self.assertEqual(blend_modes.layers_to_delete([0, 1], [0, 1]), set())
        self.assertEqual(blend_modes.layers_to_delete([0], [0, 1]), set())        # ajout en haut
        self.assertEqual(blend_modes.layers_to_delete([0, 1, 2], [0]), {1, 2})    # calques retirés
        self.assertEqual(blend_modes.layers_to_delete([0, 2], [0, 1, 2]), {2})    # inséré au milieu


@unittest.skipIf(np is None, "numpy absent")
class BlendFixTests(unittest.TestCase):
    BELOW, TOP = (200, 120, 60), (70, 180, 90)

    @staticmethod
    def _color(rgb):
        return np.array([rgb], np.float32) / 255

    def test_same_as_krita(self):
        # Valeurs relevées dans Krita 5.3 avec ces deux couleurs.
        for mode, expected in {
                "color": (70, 180, 90), "hue": (52, 192, 77), "saturation": (187, 124, 77), "color_hsi": (83, 193, 103),
                "saturation_hsl": (186, 122, 74), "hue_hsv": (21, 200, 54), "luminize": (200, 120, 60),
                "intensity": (187, 107, 47), "lightness": (195, 115, 55)}.items():
            got = blend_fix.krita_blend(self._color(self.BELOW), self._color(self.TOP), mode)[0] * 255
            np.testing.assert_allclose(got, expected, atol=1, err_msg=mode)

    def test_painter_saturation(self):
        # Mesuré dans la vue Base Color de Painter 12.2 (valeurs linéaires) : gris, puis rouge vif.
        for below, top, expected in (((0.485, 0.188, 0.063), (0.105, 0.105, 0.105), (0.95, 0.95, 0.95)),
                                     ((0.462, 0.168, 0.063), (0.371, 0.024, 0.032), (0.914, 0.284, 0.060))):
            got = blend_fix.painter_blend(np.array([below], np.float32), np.array([top], np.float32), "saturation")[0]
            np.testing.assert_allclose(got, expected, atol=0.03)

    def test_painter_doubles_brightness(self):
        below, top = np.array([[0.4, 0.2, 0.1]], np.float32), np.array([[0.1, 0.3, 0.2]], np.float32)
        for mode, value in (("saturation", 0.4), ("color", 0.4), ("hue_hsl", 0.4), ("lightness", 0.3)):
            self.assertAlmostEqual(float(blend_fix.painter_blend(below, top, mode).max()), 2 * value, places=5)

    def test_corrections(self):
        below, gray = self._color((198, 132, 75)), self._color((75, 75, 75))
        opaque, half = np.ones((1, 1), np.float32), np.full((1, 1), 0.5, np.float32)
        layers = [("normal", self._color((40, 60, 160)), half), ("saturation", gray, half), ("color", gray * 2, half)]
        fixes = dict(blend_fix.corrections(below, layers))
        got = blend_fix.painter_result(below, layers) * blend_fix.to_linear(fixes.get("Multiply", np.ones((1, 3))))
        got = blend_fix.to_srgb(got / blend_fix.to_linear(fixes.get("Divide", np.ones((1, 3)))))
        np.testing.assert_allclose(got, blend_fix.krita_result(below, layers), atol=0.005)
        self.assertGreater(abs(blend_fix.to_srgb(blend_fix.painter_result(below, layers)) - got).max(), 0.05)
        self.assertEqual(blend_fix.corrections(below, [("normal", gray, opaque)]), [])  # opaque : déjà identique
        self.assertEqual(blend_fix.corrections(below, [("saturation", gray, opaque * 0)]), [])


@unittest.skipIf(np is None, "numpy absent")
class NormalMapTests(unittest.TestCase):
    @staticmethod
    def _bump(size, sign=1):
        """Tache ronde au centre, sur un fond gris."""
        y, x = np.mgrid[:size, :size] / size - 0.5
        return (0.5 + sign * 0.3 * np.exp(-(x * x + y * y) * 800)).astype(np.float32)

    def test_blur(self):
        flat = np.full((40, 60), 0.3, np.float32)
        np.testing.assert_allclose(normal_map.blur(flat, 5), flat, atol=1e-6)
        point = np.zeros((101, 101), np.float32)
        point[50, 50] = 1
        blurred, x = normal_map.blur(point, 6), np.arange(101) - 50
        self.assertAlmostEqual(float(blurred.sum()), 1, places=4)
        self.assertAlmostEqual(math.sqrt((blurred.sum(0) * x * x).sum()), 6, delta=0.5)

    def test_flat_color_gives_flat_normal(self):
        vectors = normal_map.generate(normal_map.height(np.full((64, 64), 0.7, np.float32), 12), 1.0)
        np.testing.assert_allclose(vectors, np.broadcast_to([0, 0, 1], vectors.shape), atol=1e-4)

    def test_light_spot_is_raised_in_opengl(self):
        for invert, sign in ((False, 1), (True, -1)):
            vectors = normal_map.generate(normal_map.height(self._bump(256), 32), 1.0, invert) * sign
            self.assertGreater(vectors[118, 128, 1], 0.05)  # au-dessus du centre : tourné vers le haut (vert)
            self.assertLess(vectors[138, 128, 1], -0.05)
            self.assertGreater(vectors[128, 138, 0], 0.05)  # à droite : tourné vers la droite (rouge)
            self.assertLess(vectors[128, 118, 0], -0.05)

    def test_same_relief_at_every_resolution(self):
        small = normal_map.generate(normal_map.height(self._bump(512), 24), 0.5)
        large = normal_map.generate(normal_map.height(self._bump(1024), 24), 0.5)
        np.testing.assert_allclose(small, large[::2, ::2], atol=0.06)

    def test_painted_shading_is_ignored(self):
        x = np.linspace(0, 40, 256)
        occlusion = np.tile((np.sin(x) * 0.5 + 0.5).astype(np.float32), (256, 1))
        spot = self._bump(256) - 0.5
        cleaned = normal_map.without_shading(0.4 + occlusion * 0.3 + spot, [occlusion])
        self.assertLess(float(np.abs(cleaned - cleaned.mean() - (spot - spot.mean())).max()), 0.03)
        constant = np.ones((256, 256), np.float32)  # map vide : aucun effet
        np.testing.assert_allclose(normal_map.without_shading(spot, [constant]), spot, atol=1e-5)

    def test_baked_maps(self):
        flat = normal_map.height(np.full((256, 256), 0.5, np.float32), 12)
        vectors = normal_map.generate(flat, 1.0, baked=[(normal_map.baked_height(self._bump(256)), 0.5)])
        self.assertGreater(vectors[118, 128, 1], 0.05)  # arête claire : en relief

    def test_ignore_noise(self):
        grain = np.random.default_rng(1).normal(0, 0.01, (256, 256)).astype(np.float32)
        relief = normal_map.height(self._bump(256) + grain, 32)
        cleaned = normal_map.clean(relief, 0.5, 0)
        self.assertGreater(float(np.abs(relief[:40, :40]).max()), 0)
        self.assertEqual(float(np.abs(cleaned[:40, :40]).max()), 0)
        self.assertGreater(float(cleaned[128, 128]), 0.05)  # le vrai détail reste
        np.testing.assert_array_equal(normal_map.clean(relief, 0, 0), relief)

    def test_softness_is_progressive(self):
        relief = normal_map.height(self._bump(1024), 12)
        tops = [float(normal_map.clean(relief, 0, value / 20).max()) for value in range(21)]
        steps = [before - after for before, after in zip(tops, tops[1:])]
        self.assertGreater(min(steps), 0)
        self.assertLess(max(steps), 0.25 * (tops[0] - tops[-1]))

    def test_part_of_the_texture_is_identical(self):
        light = np.random.default_rng(2).random((900, 700), np.float32)
        scale = normal_map.scale_of(light)

        def vectors(image):
            relief = normal_map.clean(normal_map.height(image, 20, scale), 0.2, 1.0, scale)
            return normal_map.generate(relief, 1.0, scale=scale)

        margin = normal_map.reach(20, scale)
        part = vectors(light[300 - margin:400 + margin, 250 - margin:330 + margin])
        np.testing.assert_allclose(part[margin:-margin, margin:-margin], vectors(light)[300:400, 250:330], atol=1e-4)

    def test_light_direction(self):
        up = np.array([[[0, 0.6, 0.8]]], np.float32)
        self.assertGreater(normal_map.shade(up, (0, 0.6))[0, 0], normal_map.shade(up, (0, -0.6))[0, 0])

    def test_combine_and_formats(self):
        up, flat = np.array([[[0, 0.6, 0.8]]], np.float32), np.array([[[0, 0, 1]]], np.float32)
        np.testing.assert_allclose(normal_map.combine(up, flat), up, atol=1e-6)
        np.testing.assert_allclose(normal_map.combine(flat, up), up, atol=1e-6)
        rgb = (normal_map.encode16(up) >> 8).astype(np.uint8)
        np.testing.assert_allclose(normal_map.decode(rgb), up, atol=0.01)
        np.testing.assert_allclose(normal_map.decode(rgb, directx=True), up * [1, -1, 1], atol=0.01)


class NormalColorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "normal_color", os.path.join(ROOT, "krita_plugin", "krita_bridge", "normal_color.py"))
        cls.colors = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.colors)

    def test_directions(self):
        self.assertEqual(self.colors.color_at(0.02, -0.02), self.colors.FLAT)
        self.assertEqual(self.colors.color_at(0, 1)[:2], (128, 255))  # OpenGL : vert vers le haut
        self.assertEqual(self.colors.color_at(1, 0)[:2], (255, 128))
        self.assertEqual(self.colors.color_at(0, 5), self.colors.color_at(0, 1))  # hors de la sphère

    def test_round_trip(self):
        for point in ((0.5, 0.3), (-0.7, 0.1), (0.2, -0.9)):
            for got, expected in zip(self.colors.position_of(self.colors.color_at(*point)), point):
                self.assertAlmostEqual(got, expected, delta=0.02)
        self.assertEqual(self.colors.position_of(self.colors.FLAT), (0.0, 0.0))
        for color in ((0, 0, 0), (255, 255, 255), (128, 128, 0)):  # pas des normals
            self.assertIsNone(self.colors.position_of(color))

    def test_sphere(self):
        pixels = self.colors.sphere(40)
        self.assertEqual(pixels[:4], bytes(4))
        middle = (20 * 40 + 20) * 4
        self.assertEqual(pixels[middle:middle + 4], bytes((255, 128, 128, 255)))


class VersionTests(unittest.TestCase):
    def test_current_version_is_valid(self):
        self.assertIsNotNone(version.parse(version.VERSION))

    def test_is_newer(self):
        self.assertTrue(version.is_newer("v0.2.0", "0.1.0"))
        self.assertTrue(version.is_newer("0.10.0", "0.9.0"))
        self.assertFalse(version.is_newer("v0.1.0", "0.1.0"))
        self.assertFalse(version.is_newer("0.1.0", "0.2.0"))
        for bad in ("", None, "latest", "0.2", "0.2.0<b>"):
            self.assertFalse(version.is_newer(bad, "0.1.0"))

    def test_latest_from_reply(self):
        self.assertEqual(version.latest_from_reply(b'{"tag_name": "v0.2.0"}'), "0.2.0")
        for bad in (b"", b"<html>", b"[]", b"{}", b'{"tag_name": null}', b"\xff\xfe\xfa"):
            with self.assertRaises(ValueError):
                version.latest_from_reply(bad)


class FastPngTests(unittest.TestCase):
    """Aperçus du mode Live : le PNG doit rester valide et identique aux pixels."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "fast_png", os.path.join(ROOT, "krita_plugin", "krita_bridge", "fast_png.py"))
        cls.fast_png = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.fast_png)

    def _check(self, data, rows):
        chunks, position = {}, 8
        while position < len(data):
            length = int.from_bytes(data[position:position + 4], "big")
            kind, body = data[position + 4:position + 8], data[position + 8:position + 8 + length]
            self.assertEqual(int.from_bytes(data[position + 8 + length:position + 12 + length], "big"),
                             zlib.crc32(kind + body))
            chunks[kind] = body
            position += 12 + length
        # zlib vérifie aussi la somme de contrôle finale.
        self.assertEqual(zlib.decompress(chunks[b"IDAT"]), b"".join(b"\0" + r for r in rows))

    def test_round_trip(self):
        width, height = 37, 700
        for channels in (1, 3):
            size, stride = width * channels, (width * channels + 3) // 4 * 4
            cache = {}  # gardé d'une image à l'autre : seules les bandes changées sont refaites
            for painted in ((), (0,), (699,), range(700), (3, 4, 5, 300, 698), (3, 4, 5, 300), ()):
                rows = [bytes((x * 7 + y) % 255 + 1 for x in range(size)) if y in painted else bytes(size)
                        for y in range(height)]
                pixels = b"".join(r + b"x" * (stride - size) for r in rows)
                self._check(self.fast_png.encode(pixels, width, height, stride, channels), rows)
                self._check(self.fast_png.encode(pixels, width, height, stride, channels, cache), rows)

    def test_cache_follows_the_size(self):
        cache = {}
        for width in (8, 12):
            self._check(self.fast_png.encode(b"\x05" * width * 100, width, 100, width, 1, cache), [b"\x05" * width] * 100)

    def test_same_file_in_both_plugins(self):
        copies = []
        for plugin in ("krita_plugin", "painter_plugin"):
            with open(os.path.join(ROOT, plugin, "krita_bridge", "fast_png.py"), encoding="utf-8") as f:
                copies.append(f.read())
        self.assertEqual(*copies)


class LiveAreaTests(unittest.TestCase):
    """Zone lue dans Krita par le mode Live."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "live_area", os.path.join(ROOT, "krita_plugin", "krita_bridge", "live_area.py"))
        cls.live_area = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.live_area)

    def test_tiles_cover_the_document_once(self):
        tiles = self.live_area.tiles(1100, 600, 512)
        self.assertEqual(sum(w * h for _, _, w, h in tiles), 1100 * 600)
        self.assertEqual(tiles[-1], (1024, 512, 76, 88))

    def test_reduction(self):
        self.assertEqual(self.live_area.reduction(8192, 4096, 2048), 4)
        self.assertEqual(self.live_area.reduction(1024, 1024, 2048), 1)
        self.assertEqual(self.live_area.reduction(5000, 5000, 2048), 3)
        self.assertEqual(self.live_area.reduced_size(5000, 3000, 3), (1667, 1000))

    def test_touching(self):
        tiles = self.live_area.tiles(1100, 600, 512)
        self.assertEqual(self.live_area.touching(tiles, [(0, 0, 0, 0), (2000, 0, 50, 50), (-10, -10, 10, 10)]), [])
        self.assertEqual(self.live_area.touching(tiles, [(500, 20, 13, 5)]), [(0, 0, 512, 512), (512, 0, 512, 512)])
        self.assertEqual(self.live_area.touching(tiles, [(-50, -50, 9999, 9999)]), tiles)

    def test_regions(self):
        regions = self.live_area.regions
        self.assertEqual(regions([], 1100, 600, 1), [])
        tiles = self.live_area.tiles(8192, 8192, 512)
        merged = regions(tiles + tiles[:3], 8192, 8192, 4)
        self.assertEqual(len(merged), 16)  # carrés de 2048 pixels
        self.assertEqual(sum(w * h for _, _, w, h in merged), 8192 * 8192)
        for size, factor in (((5000, 3000), 3), ((1100, 600), 2)):
            tiles = self.live_area.tiles(*size, 512)
            for changed in (tiles, tiles[::2], tiles[-1:], tiles[1:4] + tiles[-2:]):
                found = regions(changed, *size, factor)
                for x, y, w, h in found:
                    self.assertEqual((x % factor, y % factor), (0, 0))
                    self.assertTrue(x + w == size[0] or (x + w) % factor == 0)
                    self.assertTrue(x + w <= size[0] and y + h <= size[1])
                for x, y, w, h in changed:  # chaque carré est couvert, même à cheval sur deux zones
                    for px, py in ((x, y), (x + w - 1, y + h - 1), (x + w // 2, y + h // 2)):
                        self.assertTrue(any(a <= px < a + c and b <= py < b + d for a, b, c, d in found))


class ReferencesTests(unittest.TestCase):
    REFS = ("UV Guide", "Base Color (Painter)")

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "references", os.path.join(ROOT, "krita_plugin", "krita_bridge", "references.py"))
        cls.references = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.references)

    def test_references_outside_paint_group(self):
        check = self.references.is_reference
        self.assertTrue(check("Base Color (Painter)", ["root"], self.REFS))
        self.assertTrue(check("UV Guide Copy", ["Group 1", "root"], self.REFS))
        self.assertFalse(check("Paint 1", ["root"], self.REFS))
        self.assertFalse(check("UV Guidelines", ["root"], self.REFS))

    def test_everything_in_paint_group_is_paint(self):
        check = self.references.is_reference
        for name in ("Base Color (Painter)", "Base Color (Painter) Copy", "UV Guide", "Paint 1"):
            self.assertFalse(check(name, ["PaintOver", "root"], self.REFS))
            self.assertFalse(check(name, ["Group 1", "PaintOver", "root"], self.REFS))


class WindowCaptureTests(unittest.TestCase):
    def test_same_file_in_both_plugins(self):
        contents = []
        for plugin in ("krita_plugin", "painter_plugin"):
            with open(os.path.join(ROOT, plugin, "krita_bridge", "window_capture.py"), encoding="utf-8") as f:
                contents.append(f.read())
        self.assertEqual(*contents)

    def test_fit(self):
        spec = importlib.util.spec_from_file_location(
            "window_capture", os.path.join(ROOT, "krita_plugin", "krita_bridge", "window_capture.py"))
        window_capture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(window_capture)
        self.assertEqual(window_capture.fit(1600, 800, 400, 400), (400, 200))
        self.assertEqual(window_capture.fit(800, 1600, 400, 400), (200, 400))
        self.assertEqual(window_capture.fit(100, 50, 400, 400), (100, 50))
        self.assertEqual(window_capture.fit(5000, 1, 100, 100), (100, 1))
        self.assertEqual(window_capture.crop((10, 20, 1600, 800), 400, 400), (410, 20, 800, 800))
        self.assertEqual(window_capture.crop((0, 0, 800, 800), 400, 200), (0, 200, 800, 400))


class OrbitTests(unittest.TestCase):
    CENTER, SIZE = [5.0, 2.0, -3.0], [40.0, 10.0, 20.0]

    def assertClose(self, a, b, places=6):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places)

    def test_angles(self):
        for rotation in ([0, 0, 0], [-30, 45, 0], [20, -120, 15], [170, 60, -80], [10, 90, 0], [35, -90, 20]):
            m = orbit.matrix(rotation)
            for row, again in zip(m, orbit.matrix(orbit.angles(m))):
                self.assertClose(row, again)

    @unittest.skipIf(np is None, "numpy absent")
    def test_same_convention_as_projection(self):
        for row, expected in zip(orbit.matrix([-25, 130, 12]), reproject.euler_matrix([-25, 130, 12])):
            self.assertClose(row, expected)

    def test_orbit(self):
        position, rotation = orbit.move(self.CENTER, [0, 0, 0], 0, 0, 50), [0, 0, 0]
        moved, turned = orbit.orbit(position, rotation, self.CENTER, 90, 0)
        self.assertClose(moved, [55, 2, -3])  # toujours à la même distance, tourné vers le centre
        self.assertClose(orbit.move(moved, turned, 0, 0, -50), self.CENTER)
        above, turned = orbit.orbit(position, rotation, self.CENTER, 0, -500)
        self.assertGreater(above[1], 2 + 49)  # arrêté juste avant la verticale
        self.assertClose(orbit.move(above, turned, 0, 0, -50), self.CENTER)

    @unittest.skipIf(np is None, "numpy absent")
    def test_frame(self):
        rotation = [-30, 40, 0]
        position, half = orbit.frame(rotation, self.CENTER, self.SIZE, 0.5 * 1.5, 0.5)
        corners = np.array([[c + s * d / 2 for c, s, d in zip(self.CENTER, signs, self.SIZE)]
                            for signs in np.ndindex(2, 2, 2) for signs in [[2 * v - 1 for v in signs]]])
        for perspective in (True, False):
            cam = reproject.CameraModel(position, rotation, 2 * np.degrees(np.arctan(0.5)), 2 * half, perspective, 300, 200)
            sx, sy, depth = cam.project_camera(cam.to_camera(corners))
            self.assertTrue((depth > 0).all() and sx.min() >= 0 and sx.max() <= 300 and sy.min() >= 0 and sy.max() <= 200)
            self.assertGreater(max((sx.max() - sx.min()) / 300, (sy.max() - sy.min()) / 200), 0.7)


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for name in ("SESSIONS_ROOT", "OLD_SESSIONS_ROOT"):
            self.addCleanup(setattr, storage, name, getattr(storage, name))
            setattr(storage, name, os.path.join(temp.name, name))

    @staticmethod
    def _create(root, session_id, content="{}"):
        folder = os.path.join(root, session_id)
        os.makedirs(folder)
        with open(os.path.join(folder, "session.json"), "w", encoding="utf-8") as f:
            f.write(content)
        return folder

    def test_nothing_to_move(self):
        self.assertEqual(storage.move_old_sessions(), (0, 0))
        self.assertEqual(storage.list_sessions(), [])
        self.assertFalse(os.path.exists(storage.SESSIONS_ROOT))

    def test_moves_old_sessions(self):
        self._create(storage.OLD_SESSIONS_ROOT, "2026-b", "12345")
        self._create(storage.SESSIONS_ROOT, "2026-a")
        os.makedirs(os.path.join(storage.OLD_SESSIONS_ROOT, "autre"))  # pas une session : laissé tel quel
        self.assertEqual(storage.move_old_sessions(), (1, 0))
        self.assertEqual(storage.list_sessions(), ["2026-a", "2026-b"])
        self.assertEqual(storage.session_dir("2026-b"), os.path.join(storage.SESSIONS_ROOT, "2026-b"))
        self.assertEqual(os.listdir(storage.OLD_SESSIONS_ROOT), ["autre"])
        self.assertEqual(storage.folder_size(storage.SESSIONS_ROOT), 7)

    def test_never_overwrites(self):
        old = self._create(storage.OLD_SESSIONS_ROOT, "2026-a", "ancien")
        new = self._create(storage.SESSIONS_ROOT, "2026-a", "nouveau")
        self.assertEqual(storage.move_old_sessions(), (0, 1))
        self.assertTrue(os.path.isdir(old))
        with open(os.path.join(new, "session.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "nouveau")

    def test_work_files_keep_documents_and_last_sent(self):
        folder = self._create(storage.SESSIONS_ROOT, "2026-a")
        old = ["krita_live_100.png", "krita_live_100_mask.png", "krita_return_200.png", "krita_return_200_mask.png",
               "return_color_TS_1.png", "return_mask_TS_1.png", "projected_TS_1.png", "a.ora~"]
        kept = ["krita_live_300.png", "krita_live_300_mask.png", "krita_return_400.png",  # 400 : envoi incomplet
                "a.ora", "b.ora~", "basecolor.png", "mesh.obj", "krita_open.txt"]
        for index, name in enumerate(old + kept):
            path = os.path.join(folder, name)
            with open(path, "w", encoding="ascii"):
                pass
            if name == "a.ora":
                with zipfile.ZipFile(path, "w") as z:
                    z.writestr("mimetype", "image/openraster")
            os.utime(path, (1000 + index, 1000 + index))
        self.assertEqual({os.path.basename(path) for path in storage.work_files(folder)}, set(old))
        with open(os.path.join(folder, "a.ora"), "w", encoding="ascii") as f:
            f.write("incomplet")  # Krita a planté en enregistrant : la copie de secours est la seule bonne
        self.assertNotIn("a.ora~", {os.path.basename(path) for path in storage.work_files(folder)})
        self.assertEqual([os.path.basename(path) for path in storage.last_sent(folder)],
                         ["krita_live_300.png", "krita_live_300_mask.png"])

    def _session(self, files, saved=True, ora_time=1000):
        """Session dont les fichiers ont la date donnée (en secondes)."""
        folder = self._create(storage.SESSIONS_ROOT, "2026-{}".format(len(storage.list_sessions())),
                              '{"ora_time": %d}' % ora_time if ora_time else "{}")
        os.utime(os.path.join(folder, "session.json"), (1000, 1000))
        for name, date in dict(files, **{"uv_paintover_TS.ora": 1100 if saved else 1000, "basecolor.png": 990}).items():
            path = os.path.join(folder, name)
            if name.endswith(".ora"):
                with zipfile.ZipFile(path, "w") as z:
                    z.writestr("mimetype", "image/openraster")
            else:
                with open(path, "w", encoding="ascii"):
                    pass
            os.utime(path, (date, date))
        return folder

    def test_last_sent_removed_only_if_in_document(self):
        def last_sent_removed(files, **options):
            files = {"krita_return_5.png": files.pop("sent"), "krita_return_5_mask.png": 1105, **files}
            names = {os.path.basename(path) for path in storage.work_files(self._session(files, **options))}
            self.assertNotIn("basecolor.png", names)
            return "krita_return_5.png" in names

        self.assertTrue(last_sent_removed({"sent": 1105}))
        self.assertTrue(last_sent_removed({"sent": 1105, "unsaved_send.txt": 1050}))
        self.assertFalse(last_sent_removed({"sent": 1105}, saved=False))
        self.assertFalse(last_sent_removed({"sent": 1105, "unsaved_send.txt": 1104}))
        self.assertFalse(last_sent_removed({"sent": 1105, "krita_live_4.png": 1103}))
        self.assertFalse(last_sent_removed({"sent": 1300}))
        self.assertFalse(last_sent_removed({"sent": 1105}, ora_time=None))

    def test_digest_depends_on_content_and_details(self):
        paths = []
        for name, content in (("a.png", b"1"), ("b.png", b"1"), ("c.png", b"2")):
            paths.append(os.path.join(os.path.dirname(storage.SESSIONS_ROOT), name))
            with open(paths[-1], "wb") as f:
                f.write(content)
        first, same, other = paths
        self.assertEqual(storage.digest([first], 1024, "Normal"), storage.digest([same], 1024, "Normal"))
        self.assertNotEqual(storage.digest([first], 1024, "Normal"), storage.digest([other], 1024, "Normal"))
        self.assertNotEqual(storage.digest([first], 1024, "Normal"), storage.digest([first], 1024, "Multiply"))
        self.assertNotEqual(storage.digest([first, other]), storage.digest([other, first]))

    def test_recovery_never_replaces_a_saved_document(self):
        folder = self._create(storage.SESSIONS_ROOT, "2026-a")
        saved = os.path.join(folder, "view_paintover.ora")
        with open(saved, "w", encoding="ascii"):
            pass
        first = storage.recovery_path({"path": saved, "saved": 1100})
        self.assertEqual(os.path.basename(first), "view_paintover_recovered1.ora")
        with open(first, "w", encoding="ascii"):
            pass
        self.assertEqual(storage.recovery_path({"path": first, "saved": None}), first)  # pas enregistré dans Krita
        self.assertEqual(os.path.basename(storage.recovery_path({"path": first, "saved": 1200})),
                         "view_paintover_recovered2.ora")

    def test_last_view_sent(self):
        folder = self._create(storage.SESSIONS_ROOT, "2026-a")

        def write(name, content=""):
            with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                f.write(content)

        def sent():
            layers = storage.last_view_sent(folder)
            return layers and [(os.path.basename(layer["image"]), os.path.basename(layer["mask"] or ""), layer["blend"])
                               for layer in layers]

        self.assertIsNone(sent())
        write("krita_return_300.json", '[{"image": "krita_return_300.png", "blend": "multiply", "mask": ""}]')
        self.assertIsNone(sent())  # image supprimée
        write("krita_return_300.png")
        self.assertEqual(sent(), [("krita_return_300.png", "", "multiply")])
        write("krita_return_350.png")  # envoi interrompu avant d'écrire sa liste
        self.assertEqual(sent(), [("krita_return_300.png", "", "multiply")])
        self.assertEqual(storage.work_files(folder), [])  # l'interrompu, le plus récent, et le dernier complet
        write("krita_live_400.json", '[{"image": "../krita_live_400_1.png", "mask": "krita_live_400_mask_1.png"}]')
        write("krita_live_400_1.png")
        write("krita_live_400_mask_1.png")
        self.assertEqual(sent(), [("krita_live_400_1.png", "krita_live_400_mask_1.png", "normal")])
        removed = {os.path.basename(path) for path in storage.work_files(folder)}
        self.assertEqual(removed, {"krita_return_300.png", "krita_return_300.json", "krita_return_350.png"})

    def test_unused_documents(self):
        self.assertTrue(storage.is_unused(self._session({"mesh.obj": 990}, saved=False)))
        self.assertTrue(storage.is_unused(self._session({"mesh.obj": 990, "base_Riffle_Tree.png": 990, "capture.png": 990}, saved=False)))
        self.assertFalse(storage.is_unused(self._session({})))
        for name in ("krita_live_4.png", "krita_return_4.png", "copie.kra", ".uv_paintover_TS.ora-autosave.kra", "notes.txt"):
            self.assertFalse(storage.is_unused(self._session({name: 1000}, saved=False)), name)

    def test_group_name(self):
        self.assertEqual(storage.group_name("20261223-134704-f1b255", True), "Krita 3D View (2026-12-23 13:47)")
        self.assertEqual(storage.group_name("ancien", False), "Krita UV")
        self.assertEqual(storage.group_name("20261223-134704-f1b255", True, True),
                         "Krita 3D View - mirror (2026-12-23 13:47)")

    @unittest.skipUnless(os.name == "nt", "verrouillage de fichiers Windows")
    def test_open_document_stays_usable(self):
        old = self._create(storage.OLD_SESSIONS_ROOT, "2026-a")
        with open(os.path.join(old, "krita_open.txt"), "w", encoding="ascii"):
            self.assertEqual(storage.move_old_sessions(), (0, 1))
            self.assertEqual(storage.session_dir("2026-a"), old)
            self.assertEqual(storage.list_sessions(), ["2026-a"])
        self.assertEqual(storage.move_old_sessions(), (1, 0))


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


class MaterialsTests(unittest.TestCase):
    def test_substance_files_are_there(self):
        folder = os.path.join(ROOT, "painter_plugin", "krita_bridge")
        with open(os.path.join(folder, "generators.py"), encoding="utf-8") as f:
            names = re.findall(r'"(\w+\.sbsar)"', f.read())
        self.assertEqual(sorted(names), sorted(os.listdir(os.path.join(folder, "materials"))))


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

    def test_spread_ring_by_ring(self):
        """Chaque couronne part de la précédente : même résultat que de repartir de toute l'image à chaque fois."""
        rng = np.random.default_rng(3)
        for _ in range(20):
            once = np.zeros((23, 31, 4), dtype=np.float32)
            ys, xs = rng.integers(0, 23, 6), rng.integers(0, 31, 6)
            once[ys, xs] = rng.random((6, 4)) + 0.01
            filled = once[..., 3] > 0
            steps, steps_filled = once.copy(), filled.copy()
            reproject._spread(once, filled, 7, 4)
            for _ in range(7):
                reproject._spread(steps, steps_filled, 1, 4)
            np.testing.assert_array_equal(filled, steps_filled)
            np.testing.assert_array_equal(once, steps)

    def test_small_strokes_are_not_skipped(self):
        """Écarter ce qui est loin de la peinture ne doit rien changer, même pour un seul pixel et des mipmaps floues."""
        rng = np.random.default_rng(5)
        mesh = reproject.Mesh(_cube_mesh())
        cam = reproject.CameraModel((2, 1.5, 6), (-12, 18, 0), 40, 4, True, 131, 97)
        zbuf, pc = reproject.build_zbuffer(mesh, cam)
        for size in ((96, 64), (24, 16), (6, 4)):
            # Ne connaît pas la peinture quand elle choisit ses texels : rien n'y est écarté.
            prepared = reproject.ProjectionMap(mesh, cam, zbuf, pc, {1}, *size, scene_radius=1.7)
            seen = 0
            for _ in range(30):
                paint = np.zeros((97, 131, 4), dtype=np.uint8)
                x, y, side = rng.integers(40, 90), rng.integers(25, 70), rng.integers(1, 4)
                paint[y:y + side, x:x + side] = 255
                direct = reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, {1}, *size, scene_radius=1.7)
                np.testing.assert_allclose(prepared.project(paint).astype(int), direct, atol=1)
                seen += bool(direct[..., 3].any())
            self.assertGreater(seen, 0)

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

    def _overlapped(self, quads, paint):
        """Alpha projeté pour des carrés ``(x, z)`` face caméra qui partagent tous les mêmes UV."""
        positions, tris = [], []
        for x, z in quads:
            base = len(positions)
            positions += [(x - 1, -1, z), (x + 1, -1, z), (x + 1, 1, z), (x - 1, 1, z)]
            for a, b in ((1, 2), (2, 3)):
                tris.append((base, base + a, base + b, 0, a, b, -1, -1, -1))
        mesh = reproject.Mesh({"positions": positions, "uvs": [(0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9)],
                               "normals": [], "tris": tris, "tri_material": [0] * len(tris), "materials": [""]})
        cam = reproject.CameraModel((0, 0, 10), (0, 0, 0), 45, 2, True, 128, 128)
        zbuf, pc = reproject.build_zbuffer(mesh, cam)
        return reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, {0}, 64, 64, scene_radius=2.0)[..., 3]

    def test_overlapping_uvs_keep_the_visible_face(self):
        paint = np.full((128, 128, 4), 255, dtype=np.uint8)
        alone = self._overlapped([(0, 1)], paint)
        self.assertGreater((alone > 0).mean(), 0.6)
        for quads in ([(0, 1), (0, -1)], [(0, -1), (0, 1)]):  # la face cachée est devant ou derrière dans l'OBJ
            np.testing.assert_array_equal(self._overlapped(quads, paint), alone)

    def test_overlapping_uvs_do_not_depend_on_batches(self):
        """Deux faces peintes qui partagent leurs UV : une seule couleur, quelle que soit la taille des lots."""
        paint = np.full((128, 128, 4), (255, 0, 0, 255), dtype=np.uint8)
        paint[:, 64:] = (0, 0, 255, 255)
        positions, tris = [], []
        for x in (-1.5, 1.5):
            base = len(positions)
            positions += [(x - 1, -1, 0), (x + 1, -1, 0), (x + 1, 1, 0), (x - 1, 1, 0)]
            tris += [(base, base + 1, base + 2, 0, 1, 2, -1, -1, -1), (base, base + 2, base + 3, 0, 2, 3, -1, -1, -1)]
        mesh = reproject.Mesh({"positions": positions, "uvs": [(0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9)],
                               "normals": [], "tris": tris, "tri_material": [0] * 4, "materials": [""]})
        cam = reproject.CameraModel((0, 0, 10), (0, 0, 0), 45, 2, True, 128, 128)
        zbuf, pc = reproject.build_zbuffer(mesh, cam)
        results, before = [], reproject.MAX_CANDIDATES
        try:
            for reproject.MAX_CANDIDATES in (1 << 8, 1 << 14, 1 << 22):
                results.append(reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, {0}, 128, 128, scene_radius=2.0))
        finally:
            reproject.MAX_CANDIDATES = before
        for other in results[1:]:
            np.testing.assert_array_equal(results[0], other)
        painted = results[0][results[0][..., 3] == 255]
        self.assertEqual(len(np.unique(painted, axis=0)), 1)

    def test_overlapping_uvs_keep_the_painted_face(self):
        paint = np.zeros((128, 128, 4), dtype=np.uint8)
        paint[:, :64] = 255  # seul le carré de gauche est peint, les deux sont visibles
        paint[0, 127] = 255  # point hors du mesh : la zone peinte englobe aussi le carré de droite
        for quads in ([(-1.5, 0), (1.5, 0)], [(1.5, 0), (-1.5, 0)]):
            self.assertGreater((self._overlapped(quads, paint) > 0).mean(), 0.6)

    def test_projection_map_gives_the_same_result(self):
        mesh = reproject.Mesh(_cube_mesh())
        paint = np.zeros((96, 128, 4), dtype=np.uint8)
        paint[30:60, 40:90] = (200, 120, 40, 255)
        paint[50:80, 60:70] = (10, 220, 90, 128)
        for perspective in (True, False):
            cam = reproject.CameraModel((2, 1.5, 6), (-12, 18, 0), 40, 4, perspective, 128, 96)
            zbuf, pc = reproject.build_zbuffer(mesh, cam)
            prepared = reproject.ProjectionMap(mesh, cam, zbuf, pc, {1}, 96, 64, scene_radius=1.7)
            direct = reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, {1}, 96, 64, scene_radius=1.7)
            self.assertTrue(direct[..., 3].any())
            np.testing.assert_allclose(prepared.project(paint).astype(int), direct, atol=1)
            self.assertFalse(prepared.project(np.zeros_like(paint)).any())

    def test_mirror_paints_the_other_side(self):
        """Peinte sur la face avant, au-dessus et à droite : le miroir la met derrière, à la même hauteur et du même côté."""
        mesh = reproject.Mesh(_cube_mesh())
        cam = reproject.CameraModel((0, 0, 6), (0, 0, 0), 40, 4, False, 128, 128)
        paint = np.zeros((128, 128, 4), dtype=np.uint8)
        paint[36:60, 70:92] = (200, 120, 40, 255)
        axis, offset, score = reproject.symmetry_plane(mesh, cam.rotation[:, 2])
        self.assertEqual(axis, 2)  # le cube est symétrique dans les trois directions : celle de la caméra
        self.assertAlmostEqual(offset, 0, places=6)
        self.assertGreater(score, 0.95)
        images = []
        for side in (mesh, reproject.mirrored(mesh, axis, offset)):
            zbuf, pc = reproject.build_zbuffer(side, cam)
            images.append(reproject.reproject_to_uv(side, cam, zbuf, pc, paint, {1}, 96, 64, scene_radius=1.7))
        front, back = (image[..., 3] > 0 for image in images)
        self.assertTrue(front.any() and back.any())
        self.assertFalse((front & back).any())
        behind = reproject.CameraModel((0, 0, -6), (0, 180, 0), 40, 4, False, 128, 128)
        for view, image, columns in ((cam, images[0], slice(72, 90)), (behind, images[1], slice(38, 56))):
            seen = reproject.render_textures(mesh, view, [({1}, image[..., :3])])
            np.testing.assert_allclose(seen[40:56, columns, :3].reshape(-1, 3).mean(axis=0), (200, 120, 40), atol=8)

    def test_symmetry_plane_ignores_a_part_on_one_side(self):
        """Une petite pièce d'un seul côté décale le centre du modèle, mais pas le plan de symétrie."""
        body, part = _cube_mesh(), _cube_mesh()
        body["positions"] = [(x * 4 + 0.5, y * 2, z) for x, y, z in body["positions"]]
        body["positions"] += [(x * 0.2 + 5, y * 0.2 + 1, z * 0.2) for x, y, z in part["positions"]]
        body["tris"] = body["tris"] + [tuple(i + 8 for i in t[:3]) + t[3:] for t in part["tris"]]
        body["tri_material"] = [1] * len(body["tris"])
        axis, offset, score = reproject.symmetry_plane(reproject.Mesh(body), (0, 0, 1), axis=0)
        self.assertEqual(axis, 0)
        self.assertAlmostEqual(offset, 0.5, places=6)
        self.assertGreater(score, 0.9)

    def test_mirror_under_the_original_is_not_thicker(self):
        mirror = np.array([[[9, 9, 9, a] for a in (128, 200, 50, 255, 100)]], dtype=np.uint8)
        original = np.array([[[1, 1, 1, a] for a in (128, 100, 100, 255, 0)]], dtype=np.uint8)
        reproject.without_painted(mirror, original)
        over, under = original[..., 3] / 255, mirror[..., 3] / 255
        np.testing.assert_allclose((over + (1 - over) * under) * 255, [[128, 200, 100, 255, 100]], atol=1)

    def test_projection_map_updates_only_what_changed(self):
        """Une suite de traits doit donner la même texture qu'une projection complète."""
        rng = np.random.default_rng(4)
        for mesh, materials in ((reproject.Mesh(_cube_mesh()), {1}), (reproject.Mesh(_cube_mesh()), {0, 1})):
            for size in ((96, 64), (24, 16)):  # texture petite : mipmaps floues
                cam = reproject.CameraModel((2, 1.5, 6), (-12, 18, 0), 40, 4, True, 131, 97)
                zbuf, pc = reproject.build_zbuffer(mesh, cam)
                prepared = reproject.ProjectionMap(mesh, cam, zbuf, pc, materials, *size, scene_radius=1.7)
                paint = np.zeros((97, 131, 4), dtype=np.uint8)
                for step in range(25):
                    x, y, w, h = rng.integers(0, 120), rng.integers(0, 90), rng.integers(1, 30), rng.integers(1, 30)
                    paint = paint.copy()
                    paint[y:y + h, x:x + w] = 0 if step % 4 == 3 else rng.integers(0, 256, 4)
                    result = prepared.project(paint, key="layer").astype(int)
                    full = prepared.project(paint).astype(int)
                    np.testing.assert_allclose(result[..., 3], full[..., 3], atol=1)
                    np.testing.assert_allclose(result[..., :3], full[..., :3], atol=2)
                self.assertTrue(full.any())
                self.assertFalse(prepared.project(np.zeros_like(paint), key="layer").any())

    def test_render_textures(self):
        mesh = reproject.Mesh(_cube_mesh())
        rng = np.random.default_rng(1)
        texture = np.repeat(np.repeat(rng.integers(0, 256, (8, 12, 3), dtype=np.uint8), 16, 0), 16, 1)
        for perspective in (True, False):
            cam = reproject.CameraModel((2, 1.5, 6), (-12, 18, 0), 40, 4, perspective, 256, 192)
            image = reproject.render_textures(mesh, cam, [([1], texture)])
            self.assertTrue(0.05 < (image[..., 3] == 255).mean() < 0.9)
            # Projeter ce rendu doit redonner la texture, sauf aux limites de ses carreaux.
            zbuf, pc = reproject.build_zbuffer(mesh, cam)
            back = reproject.reproject_to_uv(mesh, cam, zbuf, pc, image, {1}, 192, 128, scene_radius=1.7, padding=0)
            full = back[..., 3] == 255
            self.assertTrue(full.any())
            self.assertLess(np.median(np.abs(back[full][:, :3].astype(int) - texture[full])), 6)
        hidden = reproject.render_textures(mesh, cam, [([5], texture)])  # aucune face n'a ce matériau
        self.assertFalse(hidden.any())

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


class LaunchTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_launched_program_does_not_lock_open_files(self):
        """Painter doit pouvoir renommer son projet pendant que Krita est ouvert."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "project.spp")
            with open(path, "wb") as project:
                os.set_inheritable(project.fileno(), True)
                process = launch.start_detached(sys.executable, ["-c", "import time; time.sleep(30)"])
            try:
                os.rename(path, path + ".old")
                self.assertIsNone(process.poll())  # sinon le test ne prouve rien
            finally:
                process.kill()
                process.wait()

    def test_missing_program(self):
        with self.assertRaises(OSError):
            launch.start_detached(os.path.join(ROOT, "missing.exe"), [])


if __name__ == "__main__":
    unittest.main()
