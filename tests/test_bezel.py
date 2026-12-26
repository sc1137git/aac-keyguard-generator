from io import BytesIO

import pytest
import trimesh
from shapely import build_area, multilinestrings, set_precision, unary_union

from app.design import PRESETS, ModelRequest, plan
from app.printing import PrintRequest, arrange


CASE = dict(preset="custom", width_mm=100, height_mm=160,
            outer_width_mm=120, outer_height_mm=190, screen_left_mm=8, screen_top_mm=12)


@pytest.mark.parametrize("direction, ears, centers", [
    ("none", False, []),
    ("sides", False, [(4, 95), (114, 95)]),
    ("sides", True, [(6, 95), (116, 95)]),
    ("ends", False, [(60, 6), (60, 181)]),
])
def test_off_center_bezels(direction, ears, centers):
    design = plan(ModelRequest(**CASE, bezel_openings=direction, ears=ears))
    rings = design.plate.interiors
    assert len(rings) == len(centers)
    for (x, y), ring in zip(centers, sorted(rings, key=lambda r: r.bounds)):
        assert ring.bounds == pytest.approx((x - 3, y - 3, x + 3, y + 3))
    assert all(not t.intersects(r) for t in design.tabs for r in rings)


@pytest.mark.parametrize("direction, diameter", [("sides", 6.1), ("ends", 11)])
def test_bezels_need_one_mm_border(direction, diameter):
    with pytest.raises(ValueError, match="1 mm"):
        plan(ModelRequest(**CASE, bezel_openings=direction, bezel_diameter_mm=diameter))


@pytest.mark.parametrize("model, direction, diameter, count", [
    ("ipad-9", "sides", 15, 2),
    ("air-13", "ends", 6, 4),
])
def test_split_stls_preserve_bezel_openings(model, direction, diameter, count):
    w, h, d = PRESETS[model]["body_mm"]
    req = PrintRequest(preset=model, outer_width_mm=w, outer_height_mm=h, clip_depth_mm=d,
                       printer="a1-mini", mount="clips", bezel_openings=direction,
                       bezel_diameter_mm=diameter)
    _, pieces, error = arrange(req)
    assert error is None and len(pieces) == count
    sections = []
    for piece in pieces:
        mesh = trimesh.load_mesh(BytesIO(piece.export(file_type="stl")), file_type="stl")
        assert mesh.is_volume and max(mesh.extents) <= 180.0001
        lines = trimesh.intersections.mesh_plane(mesh, [0, 0, 1], [0, 0, 1.5])
        sections.append(build_area(set_precision(multilinestrings(lines[:, :, :2]), 1e-5)))
    assembled = unary_union(sections)
    for ring in plan(req).plate.interiors:
        assert assembled.distance(ring.centroid) == pytest.approx(diameter / 2, abs=.01)
