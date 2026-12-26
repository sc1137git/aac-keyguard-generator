from io import BytesIO

import pytest
import trimesh
from shapely import LineString, box, multilinestrings

from app.mounts import build_mesh, side_tab

WIDTH, HEIGHT = 207.82, 155.86
CENTERS = [30, HEIGHT - 30]
PLATE = box(6, 6, WIDTH - 6, HEIGHT - 6).buffer(6).difference(box(10, 10, 35, 25))


def exported(mount, tabs):
    mesh = build_mesh(PLATE, 3, mount, tabs, clip_depth=12, clip_wall=2,
                      clip_lip=4, clearance=0.4, ear_thickness=0.8)
    data = BytesIO(mesh.export(file_type="stl"))
    result = trimesh.load_mesh(data, file_type="stl")
    assert result.is_watertight and result.is_volume
    # One AAC opening, plus four through-slots when requested.
    assert result.euler_number == (-8 if mount == "strap" else 0)
    return result


def boundaries(mesh, y, z):
    """X positions where a line intersects the exported model at fixed Y, Z."""
    lines = trimesh.intersections.mesh_plane(mesh, [0, 0, 1], [0, 0, z])
    cut = multilinestrings(lines[:, :, :2])
    points = cut.intersection(LineString([(-50, y), (WIDTH + 50, y)]))
    return sorted(p.x for p in points.geoms)


def test_plain_plate_retains_opening():
    mesh = exported("none", [])
    assert boundaries(mesh, 15, 1) == pytest.approx([0, 10, 35, WIDTH])
    assert mesh.volume == pytest.approx(PLATE.area * 3)


@pytest.mark.parametrize("mount", ["ears", "strap"])
def test_tabs_and_slots(mount):
    tabs = [side_tab(side, WIDTH, cy, 16, 18, 12 if mount == "strap" else None)
            for side in ["left", "right"] for cy in CENTERS]
    mesh = exported(mount, tabs)
    assert mesh.extents == pytest.approx([WIDTH + 32, HEIGHT, 3])
    for cy in CENTERS:
        if mount == "strap":
            for z in (0.1, 2.9):
                assert boundaries(mesh, cy, z) == pytest.approx(
                    [-16, -9.75, -6.25, WIDTH + 6.25, WIDTH + 9.75, WIDTH + 16])
        else:
            assert boundaries(mesh, cy, 0.79) == pytest.approx([-16, WIDTH + 16])
            assert boundaries(mesh, cy, 0.81) == pytest.approx([0, WIDTH])


def test_clip_cavity_clearance_and_retaining_lips():
    tabs = [box(x0, cy - 9, x1, cy + 9)
            for x0, x1 in [(-2.4, 0.8), (WIDTH - 0.8, WIDTH + 2.4)] for cy in CENTERS]
    mesh = exported("clips", tabs)
    assert mesh.extents == pytest.approx([WIDTH + 4.8, HEIGHT, 17.4])
    for cy in CENTERS:
        assert boundaries(mesh, cy, 2.99) == pytest.approx([-2.4, WIDTH + 2.4])
        for z in (3.01, 15.39):
            assert boundaries(mesh, cy, z) == pytest.approx(
                [-2.4, -0.4, WIDTH + 0.4, WIDTH + 2.4])
        assert boundaries(mesh, cy, 16) == pytest.approx(
            [-2.4, 3.6, WIDTH - 3.6, WIDTH + 2.4])
