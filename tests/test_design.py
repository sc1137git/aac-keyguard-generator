import unittest
from io import BytesIO
from xml.etree import ElementTree

import numpy as np
import trimesh
from fastapi.testclient import TestClient
from shapely import Polygon

from app.design import ModelRequest, plan
from app.main import app

CUSTOM = dict(
    preset="custom", width_mm=100, height_mm=160,
    outer_width_mm=120, outer_height_mm=190, screen_left_mm=8, screen_top_mm=12,
    holes=[dict(x=0.1, y=0.25, w=0.2, h=0.125)],
)


class DesignTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_screen_coordinates_and_legacy_mirror(self):
        for options, bounds in [
            ({}, (18, 52, 38, 72)),
            ({"ears": True}, (82, 52, 102, 72)),
            ({"mount": "strap"}, (18, 52, 38, 72)),
        ]:
            with self.subTest(options=options):
                design = plan(ModelRequest(**CUSTOM, **options))
                self.assertEqual(design.plate.interiors[0].bounds, bounds)

    def test_portrait_preset(self):
        design = plan(ModelRequest(preset="ipad-9", portrait=True, holes=CUSTOM["holes"]))
        np.testing.assert_allclose(design.plate.bounds, (0, 0, 155.86, 207.82), atol=1e-6)
        np.testing.assert_allclose(design.plate.interiors[0].bounds,
                                   (15.586, 51.955, 46.758, 77.9325))

    def test_strap_svg_single_outline_and_true_cutouts(self):
        payload = dict(CUSTOM, mount="strap", mount_top_mm=25, mount_bottom_mm=30)
        response = self.client.post("/api/export/svg", json=payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, self.client.post("/api/preview", json=payload).content)
        root = ElementTree.fromstring(response.content)
        self.assertEqual(float(root.attrib["width"].removesuffix("mm")), 144)
        self.assertEqual(float(root.attrib["height"].removesuffix("mm")), 190)
        path, = root
        self.assertEqual(path.attrib["fill-rule"], "evenodd")
        # Read the M/L/Z contours back in laser coordinates (12 mm left tab).
        rings = [[tuple(map(float, point.split(","))) for point in ring.split(" L")]
                 for ring in path.attrib["d"].strip("M Z").split(" Z M")]
        outline = Polygon(rings[0], rings[1:])
        self.assertTrue(outline.is_valid)
        self.assertEqual(outline.bounds, (0, 0, 144, 190))
        self.assertCountEqual([ring.bounds for ring in outline.interiors], [
            (30, 52, 50, 72),
            (4.25, 15, 7.75, 35), (136.25, 15, 139.75, 35),
            (4.25, 150, 7.75, 170), (136.25, 150, 139.75, 170),
        ])

    def test_clips_preview_and_stl_only(self):
        payload = dict(CUSTOM, mount="clips", clip_depth_mm=3, clip_wall_mm=1,
                       clip_lip_mm=1, clip_width_mm=6, clearance_mm=0.25, body_thickness_mm=1)
        self.assertEqual(self.client.post("/api/preview", json=payload).status_code, 200)
        self.assertEqual(self.client.post("/api/export/svg", json=payload).status_code, 422)
        response = self.client.post("/api/export/stl", json=payload)
        self.assertEqual(response.status_code, 200)
        mesh = trimesh.load_mesh(BytesIO(response.content), file_type="stl")
        self.assertTrue(mesh.is_volume)
        np.testing.assert_allclose(mesh.bounds, [[-1.25, 0, 0], [121.25, 190, 5.25]], atol=1e-6)

    def test_invalid_dimensions_and_mounts_return_422(self):
        for fields in [
            dict(width_mm=None), dict(height_mm=-1), dict(outer_width_mm=99),
            dict(outer_height_mm=None), dict(screen_left_mm=21),
            dict(mount="clips"), dict(mount="clips", clip_depth_mm=8, clearance_mm=3),
            dict(mount="strap", mount_top_mm=10),
            dict(mount="strap", mount_top_mm=90, mount_bottom_mm=80),
        ]:
            with self.subTest(fields=fields):
                response = self.client.post("/api/export/stl", json=CUSTOM | fields)
                self.assertEqual(response.status_code, 422)
                self.assertTrue(response.json()["detail"])
