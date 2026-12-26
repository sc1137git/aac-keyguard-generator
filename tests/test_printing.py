from base64 import b64decode
from io import BytesIO
from itertools import combinations
from zipfile import ZipFile

import pytest
import trimesh
from fastapi.testclient import TestClient
from manifold3d import Manifold, Mesh
from shapely import Point, build_area, multilinestrings, set_precision, unary_union

from app.design import PRESETS, plan
from app.main import app
from app.printing import PrintRequest


@pytest.fixture
def client():
    with TestClient(app) as session:
        yield session


def clipped_grid(preset, printer, portrait=False):
    width, height, depth = PRESETS[preset]["body_mm"]
    if portrait:
        width, height = height, width
    holes = [dict(x=(col + .12) / 5, y=(row + .12) / 4, w=.76 / 5, h=.76 / 4)
             for row in range(4) for col in range(5)]
    return dict(preset=preset, portrait=portrait, printer=printer, holes=holes, mount="clips",
                outer_width_mm=width, outer_height_mm=height, clip_depth_mm=depth)


def download(client, payload, count):
    response = client.post("/api/print?download=true", json=payload)
    assert response.status_code == 200
    if count == 1:
        assert response.headers["content-type"] == "model/stl"
        return [response.content]
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(response.content)) as archive:
        assert archive.namelist() == [f"aac-keyguard-{i}-of-{count}.stl" for i in range(1, count + 1)]
        return [archive.read(name) for name in archive.namelist()]


def section(data):
    mesh = trimesh.load_mesh(BytesIO(data), file_type="stl")
    assert mesh.is_watertight and mesh.is_volume
    solid = Manifold(Mesh(mesh.vertices.astype("float32"), mesh.faces.astype("uint32")))
    assert len(solid.decompose()) == 1
    # Slice the actual STL halfway through the face plate, in assembly coordinates.
    lines = trimesh.intersections.mesh_plane(mesh, [0, 0, 1], [0, 0, 1.5])
    shape = build_area(set_precision(multilinestrings(lines[:, :, :2]), 1e-5))
    assert shape.geom_type == "Polygon" and not shape.is_empty
    return mesh, shape


@pytest.mark.parametrize("preset, printer, portrait, count", [
    ("ipad-9", "a1", False, 1),
    ("air-13", "a1", False, 2),
    ("ipad-7", "a1-mini", True, 2),
    ("ipad-10", "a1-mini", False, 2),
    ("air-11", "a1-mini", True, 4),
    ("air-13", "a1-mini", False, 4),
])
def test_printed_parts_match_preview_and_preserve_openings(client, preset, printer, portrait, count):
    payload = clipped_grid(preset, printer, portrait)
    preview = client.post("/api/print", json=payload).json()
    assert not preview["error"]
    assert len(preview["parts"]) == count
    files = download(client, payload, count)
    shapes = []
    for data, part in zip(files, preview["parts"], strict=True):
        mesh, shape = section(data)
        assert mesh.extents.max() <= (256 if printer == "a1" else 180) + 1e-4
        assert mesh.extents == pytest.approx(part["size"])
        assert mesh.bounds[0, 2] == pytest.approx(0)
        _, shown = section(b64decode(part["stl"]))
        assert shown.equals(shape)
        shapes.append(shape)

    for first, second in combinations(shapes, 2):
        assert first.intersection(second).area == pytest.approx(0, abs=1e-5)
    design = plan(PrintRequest(**payload))
    expected = unary_union([design.plate, *design.tabs])
    assembled = unary_union(shapes)
    assert assembled.bounds == pytest.approx(expected.bounds)
    # Nothing may extend into a hole. Only narrow joint clearances may be missing.
    assert expected.buffer(.0001).covers(assembled)
    assert assembled.buffer(.21).covers(expected)


@pytest.mark.parametrize("gap", [.1, .2, .5])
def test_dovetail_tip_clearance_in_exported_stl(client, gap):
    payload = clipped_grid("ipad-9", "a1-mini") | {"joint_gap_mm": gap}
    left, right = [section(data)[1] for data in download(client, payload, 2)]
    tip = Point(max(left.exterior.coords))
    assert tip.x > right.bounds[0] + 1  # tongue projects into the other half
    assert tip.distance(right) == pytest.approx(gap, abs=1e-4)


def test_unprintable_design_previews_but_cannot_download(client):
    payload = clipped_grid("air-13", "a1-mini") | {"outer_width_mm": 410}
    preview = client.post("/api/print", json=payload).json()
    assert preview["error"] and preview["parts"][0]["stl"]
    for invalid in [payload, {"printer": "unknown"}, {"joint_gap_mm": 0}, {"preset": "custom"}]:
        response = client.post("/api/print?download=true", json=invalid)
        assert response.status_code == 422
        assert response.json()["detail"]
        assert "content-disposition" not in response.headers


def test_allowance_for_brim_changes_split_without_rescaling(client):
    payload = clipped_grid("ipad-9", "a1")
    whole, _ = section(download(client, payload, 1)[0])
    # 255.6 mm fits a bare A1 plate but no longer fits with a 2 mm border.
    parts = [section(data)[0] for data in download(client, payload | {"bed_margin_mm": 2}, 2)]
    assert all(max(p.extents[:2]) <= 252 for p in parts)
    assert min(p.bounds[0, 0] for p in parts) == pytest.approx(whole.bounds[0, 0])
    assert max(p.bounds[1, 0] for p in parts) == pytest.approx(whole.bounds[1, 0])
