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


@pytest.mark.parametrize("side, inset, x, y", [
    ("left", None, 4, 92), ("right", None, 114, 92),
    ("top", None, 58, 6), ("bottom", None, 58, 181),
    ("right", 4, 112, 92), ("right", 8, 116, 92),
    ("top", 5, 58, 7), ("bottom", 14, 58, 186),
])
@pytest.mark.parametrize("mount", ["none", "ears"])
def test_single_home_follows_active_area(side, inset, x, y, mount):
    req = ModelRequest(**CASE, bezel_openings=side, home_inset_mm=inset, mount=mount)
    (ring,) = plan(req).plate.interiors
    if mount == "ears":
        x = req.outer_width_mm - x
    assert ring.bounds == pytest.approx((x - 3, y - 3, x + 3, y + 3))


@pytest.mark.parametrize("side, inset", [
    ("right", 3.99), ("right", 8.01), ("left", 0), ("bottom", 100), ("top", 8.1),
])
def test_single_home_requires_space_on_both_sides(side, inset):
    with pytest.raises(ValueError, match="1 mm"):
        plan(ModelRequest(**CASE, bezel_openings=side, home_inset_mm=inset))


def test_single_home_does_not_depend_on_opposite_margin():
    req = ModelRequest(**CASE, bezel_openings="right", bezel_diameter_mm=10)
    (ring,) = plan(req).plate.interiors
    assert ring.bounds == pytest.approx((109, 87, 119, 97))


@pytest.mark.parametrize("model, direction, diameter, count", [
    ("ipad-9", "sides", 15, 2),
    ("ipad-9", "right", 15, 2),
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
