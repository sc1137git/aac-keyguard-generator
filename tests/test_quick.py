"""Measurements on the final STL, including the stops and the blind pad seats."""
from io import BytesIO

import pytest
import trimesh
from fastapi.testclient import TestClient
from manifold3d import Manifold, Mesh
from shapely import Point, build_area, multilinestrings, set_precision, unary_union

from app.design import ModelRequest, PRESETS, plan
from app.main import app
from app.printing import PrintRequest, arrange


def layout(model="ipad-9", portrait=False, columns=3, **overrides):
    width, height, depth = PRESETS[model]["body_mm"]
    holes = [dict(x=.02, y=.03, w=.96, h=.12)]
    holes += [dict(x=(col+.03)/columns, y=.18+row*.41, w=.94/columns, h=.39)
              for row in range(2) for col in range(columns)]
    home = model in {"ipad-7", "ipad-8", "ipad-9"}
    if portrait:
        width, height = height, width
        holes = [dict(x=1-h["y"]-h["h"], y=h["x"], w=h["h"], h=h["w"]) for h in holes]
    return dict(preset=model, portrait=portrait, mount="quick", outer_width_mm=width,
                outer_height_mm=height, clip_depth_mm=depth, holes=holes,
                bezel_openings=("bottom" if portrait else "right") if home else "none",
                bezel_diameter_mm=15, **overrides)


def section(mesh, z):
    lines = trimesh.intersections.mesh_plane(mesh, [0, 0, 1], [0, 0, z])
    return build_area(set_precision(multilinestrings(lines[:, :, :2]), 1e-5))


def test_motion_is_limited_in_plane_and_open_perpendicular_to_the_screen():
    mesh = plan(ModelRequest(**layout())).mesh()
    assert mesh.extents == pytest.approx([255.6, 179.1, 8])
    assert mesh.is_volume and mesh.is_watertight
    solid = Manifold(Mesh(mesh.vertices.astype("float32"), mesh.faces.astype("uint32")))
    device = Manifold.cube((250.6, 174.1, 7.5))
    # Extruding the reference device along the full lift path checks the absence of hooks.
    path = Manifold.cube((250.6, 174.1, 60)).translate((0, 0, 3.6))
    assert (solid ^ path).is_empty()
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        assert (solid ^ device.translate((dx*.49, dy*.49, 3.6))).is_empty()
        assert (solid ^ device.translate((dx*.51, dy*.51, 3.6))).volume() > 0


@pytest.mark.parametrize("model,portrait,count", [
    ("ipad-9", False, 2), ("ipad-7", True, 2), ("ipad-10", False, 4),
    ("air-11", True, 4), ("air-13", False, 4),
])
def test_split_keeps_all_eight_stops_and_four_recesses(model, portrait, count):
    payload = PrintRequest(**layout(model, portrait, 2, printer="a1-mini"))
    design = plan(payload)
    whole, parts, error = arrange(payload)
    assert not error and len(parts) == count
    assert all(p.is_volume and max(p.extents) <= 180.0001 for p in parts)
    assert len(design.pads) == 4 and len(design.tabs) == 8
    for z in (1.9, 2.1, 4.0):
        expected = section(whole, z)
        joined = unary_union([section(part, z) for part in parts])
        assert expected.buffer(.0001).covers(joined)
        assert joined.buffer(.21).covers(expected)
        if z > 3:
            assert len(joined.geoms) == 8
        else:
            assert all(joined.contains(p.centroid) == (z < 2) for p in design.pads)


def test_quick_api_preserves_home_and_reports_actual_pad_locations():
    with TestClient(app) as client:
        req = layout(pad_thickness_mm=1.8, pad_inset_mm=5)
        output = client.post("/api/print", json=req).json()["quick"]
        assert output["padGap"] == pytest.approx(.8)
        assert len(output["pads"]) == 4
        assert output["pads"][0]["x"] == pytest.approx(2)
        svg = client.post("/api/template", json=req).text
        assert svg.count('class="opening"') == 8 and svg.count('class="pad"') == 4
        assert client.post("/api/export/svg", json=req).status_code == 422
        sample = client.post("/api/fit-corner", json=req)
        mesh = trimesh.load_mesh(BytesIO(sample.content), file_type="stl")
        assert mesh.is_volume and mesh.extents[0] < 80 and mesh.extents[1] < 70
        assert len(section(mesh, 5).geoms) == 2
        center = Point(5, 174.1*.27)
        assert section(mesh, 1.99).contains(center)
        assert not section(mesh, 2.01).contains(center)
        assert client.post("/api/fit-corner", json={**req, "mount": "none"}).status_code == 422


@pytest.mark.parametrize("settings", [
    dict(body_thickness_mm=2.5), dict(clearance_mm=0), dict(clearance_mm=1.5),
    dict(pad_inset_mm=20), dict(outer_width_mm=None, outer_height_mm=None),
    dict(screen_left_mm=1, screen_top_mm=1),
])
def test_unsafe_geometry_is_rejected(settings):
    with pytest.raises(ValueError):
        plan(ModelRequest(**{**layout(), **settings}))
