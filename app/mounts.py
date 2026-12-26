"""Solid keyguard fasteners. All dimensions and coordinates are millimetres."""

import trimesh
from manifold3d import CrossSection, Manifold, OpType
from shapely.affinity import affine_transform
from shapely.geometry import LineString, Polygon, box

from . import quick


def side_tab(
    side: str, width: float, center_y: float, extension: float,
    ear_height: float, slot_length: float | None = None,
) -> Polygon:
    """A flat tab with square shoulders and rounded outer corners."""
    overlap = 0.8
    radius = min(4.0, ear_height / 4, (extension + overlap) / 2)
    y0, y1 = center_y - ear_height / 2, center_y + ear_height / 2
    x = -extension + radius
    end = LineString([(x, y0 + radius), (x, y1 - radius)])
    tab = box(x, y0, overlap, y1).union(end.buffer(radius, quad_segs=20))

    if slot_length is not None:
        # The supplied slot length includes the two semicircular ends.
        r = 3.5 / 2
        dy = slot_length / 2 - r
        if dy <= 0 or slot_length > ear_height - 4 or extension < 8:
            raise ValueError("穿帶孔尺寸不合，請增加固定片的寬度或高度")
        cx = -extension / 2
        slot = LineString([(cx, center_y - dy), (cx, center_y + dy)])
        tab = tab.difference(slot.buffer(r, quad_segs=20))

    if side == "right":
        return affine_transform(tab, [-1, 0, 0, 1, width, 0])
    return tab


def _extrude(shape: Polygon, height: float) -> Manifold:
    # Shapely can return rings in either winding order after a difference.
    rings = [ring.coords for ring in (shape.exterior, *shape.interiors)]
    return CrossSection.even_odd(rings).extrude(height)


def _clip(
    tab: Polygon, thickness: float, depth: float,
    wall: float, lip: float, clearance: float,
) -> Manifold:
    """Extrude one C-shaped XZ section along its tab's Y interval."""
    x0, y0, x1, y1 = tab.bounds
    outside, root = (x0, x1) if x0 < 0 else (x1, x0)
    inward = 1 if x0 < 0 else -1
    inside = outside + inward * wall
    tip = inside + inward * lip
    back = thickness + depth + clearance
    top = back + wall
    # A lead-in ramp on the back helps the device slide past the lip.
    bevel = min(wall * 0.6, lip * 0.5)
    profile = CrossSection.even_odd([
        (outside, 0), (root, 0), (root, thickness), (inside, thickness),
        (inside, back), (tip - inward * bevel / 3, back),
        (tip, back + bevel / 3), (tip, top - bevel),
        (tip - inward * bevel, top), (outside + inward * bevel, top),
        (outside, top - bevel),
    ])
    # +90° about X maps the section's Y to +Z and the extrusion to -Y.
    return profile.extrude(y1 - y0).rotate((90, 0, 0)).translate((0, y1, 0))


def build_mesh(
    plate: Polygon, thickness: float, mount: str, tabs: list[Polygon],
    clip_depth: float | None, clip_wall: float, clip_lip: float, clearance: float,
    ear_thickness: float, pads: list[Polygon] | None = None,
) -> trimesh.Trimesh:
    """Fuse overlapping mounts to the face plate, avoiding internal STL walls."""
    parts = [_extrude(plate, thickness)]
    if mount == "clips":
        if clip_depth is None:
            raise ValueError("側扣需要機身或保護殼厚度")
        parts.extend(
            _clip(tab, thickness, clip_depth, clip_wall, clip_lip, clearance)
            for tab in tabs
        )
    elif mount == "quick":
        for tab in tabs:
            parts.extend((_extrude(tab, thickness), quick.wall(tab, thickness)))
    elif mount in ("ears", "strap"):
        height = min(thickness, ear_thickness) if mount == "ears" else thickness
        parts.extend(_extrude(tab, height) for tab in tabs)
    elif mount != "none":
        raise ValueError("不支援的固定方式")

    solid = Manifold.batch_boolean(parts, OpType.Add)
    if pads:
        for pad in pads:
            if not plate.contains(pad.buffer(.8)):
                raise ValueError("接縫與黏扣槽距離太近，請調整分件或板尺寸")
            pocket = _extrude(pad, quick.SEAT_DEPTH + .1)
            solid -= pocket.translate((0, 0, thickness - quick.SEAT_DEPTH))
    if len(solid.decompose()) != 1:
        raise ValueError("固定片與板子未連接，請調整固定位置或外框圓角")
    # Check the same single-precision coordinates used by binary STL.
    data = solid.to_mesh()
    mesh = trimesh.Trimesh(vertices=data.vert_properties[:, :3], faces=data.tri_verts)
    if not mesh.is_volume:
        raise ValueError("無法建立封閉模型，請檢查孔位與固定位置")
    return mesh
