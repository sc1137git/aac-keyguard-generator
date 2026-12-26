"""Manufacturing checks for narrow AAC dividers and the joint shoulders."""
from itertools import combinations

import pytest
import trimesh
from shapely import box, build_area, multilinestrings, set_precision, unary_union

from app.design import PRESETS, ModelRequest, plan
from app.split import _keys, split_design, split_quarters


@pytest.mark.parametrize("cols", [2, 3])
@pytest.mark.parametrize("model", ["ipad-9", "air-13"])
def test_long_toolbar_and_thin_dividers_survive_mini_split(cols, model):
    # A continuous toolbar above two rows of large touching AAC buttons.
    # The dividers are too thin to split lengthwise into two 1.6 mm rails.
    holes = [dict(x=.02, y=.035, w=.96, h=.115)]
    holes.extend(dict(x=.016 + col * .98 / cols, y=.176 + row * .405,
                      w=.98 / cols - .012, h=.393)
                 for row in range(2) for col in range(cols))
    width, height, depth = PRESETS[model]["body_mm"]
    design = plan(ModelRequest(preset=model, holes=holes, mount="clips",
                               outer_width_mm=width, outer_height_mm=height, clip_depth_mm=depth))
    if model == "ipad-9":
        first, second, axis, x = split_design(design, 180, 180, 180)
        assert axis == "x"
        parts, seams = [first, second], [("x", x)]
    else:
        parts, seams = split_quarters(design, 180, 180, 180)
    for axis, pos in seams:
        i = 0 if axis == "x" else 1
        for ring in design.plate.interiors:
            assert min(abs(pos - edge) for edge in ring.bounds[i::2]) >= 1.6 - 1e-5

    sections = []
    for part in parts:
        lines = trimesh.intersections.mesh_plane(part, [0, 0, 1], [0, 0, 1.5])
        section = build_area(set_precision(multilinestrings(lines[:, :, :2]), 1e-5))
        # A 1.5 mm probe should be able to travel between all structural lands.
        core = section.buffer(-.75)
        assert not core.is_empty and core.geom_type == "Polygon"
        sections.append(section)
    assert all(a.intersection(b).area < 1e-5 for a, b in combinations(sections, 2))
    expected = unary_union([design.plate, *design.tabs])
    assembled = unary_union(sections)
    assert expected.buffer(.0001).covers(assembled)
    assert assembled.buffer(.21).covers(expected)


@pytest.mark.parametrize("gap", [.1, .2, .5])
@pytest.mark.parametrize("rail,wall", [(7, .8), (14, 1.6)])
def test_dovetails_keep_their_shoulders_on_narrow_and_wide_rails(gap, rail, wall):
    plate = box(0, 0, 100, 100).difference(box(10, rail, 90, 100 - rail))
    keys = _keys(plate, seam=50, depth=5, gap=gap)
    assert len(keys) == 2
    for key in keys:
        pocket = key.buffer(gap, join_style="mitre")
        assert plate.contains_properly(pocket)
        assert pocket.distance(plate.boundary) >= wall - 1e-6
        # The head still has to be wider than the enlarged socket throat.
        throat = pocket.intersection(box(49.99, 0, 50, 100))
        assert key.bounds[3] - key.bounds[1] > throat.bounds[3] - throat.bounds[1]
