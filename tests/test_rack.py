from base64 import b64decode
from io import BytesIO

import pytest
import trimesh
from fastapi.testclient import TestClient
from manifold3d import Manifold, Mesh

from app.main import app
from app.rack import centers, gauge_stl, rack_stl


def read(data):
    mesh = trimesh.load_mesh(BytesIO(data), file_type="stl")
    assert mesh.is_volume and mesh.is_watertight
    assert mesh.bounds[0, 2] == pytest.approx(0)
    solid = Manifold(Mesh(mesh.vertices.astype("float32"), mesh.faces.astype("uint32")))
    assert len(solid.decompose()) == 1
    return mesh, solid


@pytest.mark.parametrize("slots,opening", [(4, 2.6), (6, 4), (6, 6), (9, 7.4)])
def test_slots_and_gauge_fit_the_same_nominal_width(slots, opening):
    rack, solid = read(rack_stl(slots, opening))
    assert rack.extents == pytest.approx([144, 25*slots+14, 82])
    gauge, trial = read(gauge_stl(opening))
    assert gauge.extents == pytest.approx([32, opening+14, 17])
    # Straight sections share the same clear gap. Probe both a fit and interference.
    for model, positions, z in [(solid, centers(slots), 36), (trial, [7+opening/2], 6)]:
        for center in positions:
            for delta in (-.02, .02):
                width = opening + delta
                probe = Manifold.cube((24, width, 6)).translate((-12, center-width/2, z))
                assert (model ^ probe).is_empty() == (delta < 0)


def test_preview_matches_stl_and_accepts_an_upright_keyguard_in_each_slot():
    with TestClient(app) as client:
        result = client.post("/api/rack", json={}).json()
        assert result["example"] and not result["warning"]
        assert result["size"] == [144, 164, 82]
        assert result["loaded"] == [255.6, 164, 204.6]
        download = client.post("/api/rack?download=true", json={})
        assert download.content == b64decode(result["stl"])
        _, rack = read(download.content)
        _, board = read(b64decode(result["board"]))
        # The same coordinate transform is used in the WebGL preview.
        standing = board.transform(((1, 0, 0, -125.3), (0, 0, 1, -1.5), (0, -1, 0, 174.1+28)))
        for y in centers(6):
            assert (rack ^ standing.translate((0, y, .001))).is_empty()
        assert (rack ^ standing.translate((0, centers(6)[0], -.1))).volume() > 0
        trial = client.post("/api/rack?gauge=true", json={"thickness_mm": 5})
        assert trial.content == gauge_stl(6) and trial.headers["content-type"] == "model/stl"


@pytest.mark.parametrize("req", [
    {"printer": "a1-mini", "slots": 9}, {"printer": "a1-mini", "slots": 6, "bed_margin_mm": 8.1},
    {"slots": 12}, {"thickness_mm": 7}, {"slot_play_mm": .4},
])
def test_impossible_shelf_is_not_downloaded(req):
    with TestClient(app) as client:
        assert client.post("/api/rack?download=true", json=req).status_code == 422


def test_incompatible_boards_do_not_get_a_misleading_fit_preview():
    base = dict(outer_width_mm=250.6, outer_height_mm=174.1, mount="quick")
    with TestClient(app) as client:
        for settings in [dict(body_thickness_mm=5), dict(mount="clips", clip_depth_mm=25),
                         dict(holes=[dict(x=.01, y=.02, w=.98, h=.96)])]:
            response = client.post("/api/rack", json={"board": {**base, **settings}})
            data = response.json()
            assert data["loaded"] is None
            assert data["stl"] and data["warning"] and not data["example"] and data["board"] is None

def test_portrait_insertion_has_the_same_shelf_height_as_landscape():
    with TestClient(app) as client:
        board = dict(preset="ipad-9", outer_width_mm=174.1, outer_height_mm=250.6,
                     portrait=True, mount="quick")
        data = client.post("/api/rack", json={"board": board, "slots": 4}).json()
        assert data["loaded"] == [255.6, 114, 204.6]
