import unittest
from xml.etree import ElementTree

from shapely.geometry import Polygon

from app.design import ModelRequest
from app.template import fit_template


def _polygon(node):
    return Polygon([tuple(map(float, p.split(","))) for p in node.get("points").split()])


def _translation(node):
    return tuple(map(float, node.get("transform").removeprefix("translate(").removesuffix(")").split()))


class FitTemplateTests(unittest.TestCase):
    def test_asymmetric_screen_and_mounts_are_front_facing(self):
        options = dict(preset="custom", width_mm=200, height_mm=150,
                       outer_width_mm=240, outer_height_mm=176,
                       screen_left_mm=14, screen_top_mm=10,
                       holes=[dict(x=.1, y=.2, w=.15, h=.1)],
                       bezel_openings="sides", bezel_diameter_mm=8)
        for mount, extension in [
            (dict(mount="clips", clip_depth_mm=7), 2.5),
            (dict(mount="ears"), 16),
            (dict(ears=True), 16),
            (dict(mount="none"), 0),
            (dict(mount="strap"), 12),
        ]:
            with self.subTest(mount=mount):
                root = ElementTree.fromstring(fit_template(ModelRequest(**options, **mount)))
                guard = root.find(".//*[@id='guard']")
                screen = guard.find("*[@id='screen']")
                self.assertEqual(guard.get("fill"), "none")
                self.assertTrue(screen.get("stroke-dasharray"))
                self.assertEqual([float(screen.get(k)) for k in ("x", "y", "width", "height")],
                                 [14, 10, 200, 150])
                self.assertEqual(_polygon(guard.find("*[@id='outline']")).bounds,
                                 (-extension, 0, 240 + extension, 176))
                bounds = [_polygon(node).bounds for node in guard.findall("*[@class='opening']")]
                self.assertIn((34, 40, 64, 55), bounds)
                self.assertIn((3, 84, 11, 92), bounds)
                self.assertIn((223, 84, 231, 92), bounds)
                self.assertEqual(len(bounds), 7 if mount.get("mount") == "strap" else 3)

    def test_calibrated_pages_preserve_scale(self):
        for preset, w, h, page in [
            ("ipad-9", 250.6, 174.1, (297, 210)),
            ("ipad-10", 179.5, 248.6, (210, 297)),
            ("air-13", 280.6, 214.9, (299.6, 242.9)),
        ]:
            with self.subTest(preset=preset):
                payload = ModelRequest(preset=preset, portrait=w < h, mount="clips", clip_depth_mm=7,
                                       outer_width_mm=w, outer_height_mm=h)
                root = ElementTree.fromstring(fit_template(payload))
                pw, ph = [float(root.get(key).removesuffix("mm")) for key in ("width", "height")]
                self.assertEqual((pw, ph), page)
                self.assertEqual(list(map(float, root.get("viewBox").split())), [0, 0, pw, ph])
                guard, footer = root.findall("{*}g")
                x, y = _translation(guard)
                self.assertGreaterEqual(x - 2.5, 7)
                self.assertGreaterEqual(y, 7)
                self.assertLessEqual(x + w + 2.5, pw - 7)
                self.assertLessEqual(y + h, _translation(footer)[1])
                self.assertIn("100%", "".join(root.itertext()))
                self.assertIn("M0 5 H50", footer.find("*[@id='ruler']").get("d"))

    def test_invalid_design_rejected_before_template(self):
        with self.assertRaises(ValueError):
            fit_template(ModelRequest(mount="clips"))
