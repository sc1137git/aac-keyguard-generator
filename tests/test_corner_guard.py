"""The floating control shield must leave the communication keys accessible."""
from xml.etree import ElementTree

import pytest
import trimesh
from shapely import build_area, multilinestrings, set_precision, unary_union
from shapely.geometry import Point, Polygon, box

from app.design import ModelRequest, plan
from app.printing import PrintRequest, arrange
from app.template import fit_template


def request(**overrides):
    options = dict(
        preset="custom", width_mm=200, height_mm=150,
        outer_width_mm=240, outer_height_mm=175, screen_left_mm=15, screen_top_mm=8,
        holes=[dict(x=.015, y=.04, w=.97, h=.11),
               dict(x=.02, y=.6, w=.47, h=.38),
               dict(x=.51, y=.6, w=.47, h=.38)],
    )
    return ModelRequest(**{**options, **overrides})


@pytest.mark.parametrize("mount", ["none", "ears"])
def test_guard_is_anchored_to_the_screen_including_mirrored_exports(mount):
    normal = plan(request(mount=mount)).plate
    payload = request(mount=mount, corner_guard_mm=11)
    shielded = plan(payload).plate
    right = 25 if mount == "ears" else 215
    inward = 1 if mount == "ears" else -1
    added = shielded.difference(normal)
    assert added.contains(Point(right + inward * 6, 152))
    assert not added.covers(Point(right + inward * 9, 149))
    assert added.difference(Point(right, 158).buffer(11.01, quad_segs=48)).is_empty
    assert normal.difference(shielded).is_empty
    assert len(shielded.interiors) == 3

    # The paper template always shows the front, independent of manufacturing orientation.
    svg = ElementTree.fromstring(fit_template(payload))
    apertures = [Polygon([tuple(map(float, point.split(","))) for point in node.get("points").split()])
                 for node in svg.findall(".//*[@class='opening']")]
    assert any(poly.equals(box(18, 14, 212, 30.5)) for poly in apertures)
    assert any(poly.equals(box(19, 98, 113, 155)) for poly in apertures)
    assert not any(poly.covers(Point(209, 152)) for poly in apertures)
    assert any(poly.contains(Point(206, 149)) for poly in apertures)


def test_guard_cannot_delete_an_aperture():
    with pytest.raises(ValueError, match="縮小遮片"):
        plan(request(corner_guard_mm=15, holes=[dict(x=.96, y=.94, w=.02, h=.04)]))


@pytest.mark.parametrize("printer, count", [("a1", 1), ("a1-mini", 2)])
def test_guard_preserved_in_clipped_prints(printer, count):
    req = PrintRequest(**request(corner_guard_mm=11, mount="clips", clip_depth_mm=7).model_dump(),
                       printer=printer)
    whole, parts, error = arrange(req)
    assert error is None and whole.is_volume
    assert len(parts) == count and all(part.is_volume for part in parts)
    assert all(max(part.extents) <= (256 if printer == "a1" else 180) for part in parts)
    sections = []
    for part in parts:
        lines = trimesh.intersections.mesh_plane(part, [0, 0, 1], [0, 0, 1.5])
        sections.append(build_area(set_precision(multilinestrings(lines[:, :, :2]), 1e-5)))
    frame = unary_union(sections)
    assert frame.covers(Point(209, 152))
    assert not frame.covers(Point(206, 149))
