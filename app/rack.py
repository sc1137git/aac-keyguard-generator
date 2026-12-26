"""An upright desktop file for keyguards, printed as one part with the feet flat."""
from base64 import b64encode
from functools import lru_cache
from typing import Literal

import trimesh
from manifold3d import CrossSection, Manifold, OpType
from pydantic import BaseModel, ConfigDict, Field
from shapely import LineString, Polygon, box
from shapely.affinity import affine_transform

from .design import ModelRequest, dimensions, plan
from .printing import BEDS

PITCH = 25
FLOOR = 28
HEIGHT = 82
WIDTH = 144
LABEL_HEIGHT = 22.5
# Keep the slot mouth continuous. Absence of a gap is important if the only
# divider in the keyguard is a thin centre rib. Tabs hang free outside ±45 mm.
CONTACT_HALF = 45


class RackRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    board: ModelRequest | None = None
    printer: Literal["a1", "a1-mini"] = "a1-mini"
    slots: Literal[4, 6, 9] = 6
    thickness_mm: float = Field(default=3, ge=2, le=6)
    slot_play_mm: float = Field(default=1, ge=.6, le=1.4)
    bed_margin_mm: float = Field(default=0, ge=0, le=15)

    @property
    def opening(self):
        return round(self.thickness_mm + self.slot_play_mm, 3)

    @property
    def length(self):
        return self.slots * PITCH + 14

    def validate_bed(self):
        if max(WIDTH, self.length) + 2 * self.bed_margin_mm > BEDS[self.printer]:
            raise ValueError("收納架超出平台可用範圍，請減少格數、調整留邊或改用 A1")


def centers(slots):
    return [7 + (i + .5) * PITCH for i in range(slots)]


def _along_x(polygon: Polygon, start, end):
    # Local u,v,w are world Y,Z,X. Extrude vertical sections along the rack depth.
    section = CrossSection.even_odd([polygon.exterior.coords, *[r.coords for r in polygon.interiors]])
    return section.extrude(end - start).transform(((0, 0, 1, start), (1, 0, 0, 0), (0, 1, 0, 0)))


def _comb(slots, opening, length):
    # 50 mm of parallel faces, then a 4 mm high lead-in that opens 3 mm per side.
    # Round the exposed shoulders and preserve the nominal slot width.
    line = [(0, 3), (0, HEIGHT - 4), (4, HEIGHT)]
    for y in centers(slots):
        a, b = y - opening / 2, y + opening / 2
        line.extend(((a-3, HEIGHT), (a, HEIGHT-4), (a, FLOOR),
                     (b, FLOOR), (b, HEIGHT-4), (b+3, HEIGHT)))
    line.extend(((length-4, HEIGHT), (length, HEIGHT-4), (length, 3)))
    return Polygon(line).buffer(-1.2, quad_segs=5).buffer(1.2, quad_segs=5)


def _foot(length):
    outline = box(-69, 3, 69, length-3).buffer(3, quad_segs=6)
    # Feet at both ends and under the rails, connected by transverse ties.
    for lo, hi in [(-65, -48.5), (-37.5, -5), (5, 37.5), (48.5, 65)]:
        for start, end in [(9, length/2-4), (length/2+4, length-9)]:
            outline = outline.difference(box(lo+2, start+2, hi-2, end-2).buffer(2, quad_segs=4))
    return CrossSection.even_odd([outline.exterior.coords, *[r.coords for r in outline.interiors]]).extrude(3.4)


def _supports(length, web):
    # Three upright webs widen at less than 45 degrees to form a single
    # continuous cap. This supports wide-open layouts without a heavy block.
    # Outer faces stay vertical down to the feet. Thus an overhanging tab
    # cannot drift under a ledge at the bottom and hook on its way back up.
    inner = CONTACT_HALF - web
    half = web / 2
    arch = [(-45, 83), (-45, 3), (-38.5, 3), (-inner, 9), (-inner, 50), (-21.5, 75),
            (-half, 50), (-half, 9), (-4.5, 3), (4.5, 3), (half, 9), (half, 50), (21.5, 75),
            (inner, 50), (inner, 9), (38.5, 3), (45, 3), (45, 83)]
    return CrossSection.even_odd([arch]).extrude(length+2).rotate((90, 0, 0)).translate((0, length+1, 0))


def _number(index, center):
    """Recessed numerals leave a flat 21 x 10 mm label area below each number."""
    segments = (
        [(1.2, 4.8), (2.6, 6), (2.6, 0)],  # 1
        [(0, 5.2), (.8, 6), (3.2, 6), (4, 5.2), (4, 4.1), (0, .6), (0, 0), (4, 0)],
        [(0, 6), (3.3, 6), (4, 5.3), (4, 3.7), (3.3, 3), (1.6, 3), (3.3, 3),
         (4, 2.3), (4, .7), (3.3, 0), (0, 0)],
        [(3, 0), (3, 6), (0, 2), (4, 2)],
        [(4, 6), (0, 6), (0, 3.2), (3, 3.2), (4, 2.2), (4, .8), (3.2, 0), (0, 0)],
        [(3.8, 6), (2, 6), (0, 4), (0, .8), (.8, 0), (3.2, 0), (4, .8), (4, 2.3),
         (3.2, 3.1), (0, 3.1)],
        [(0, 6), (4, 6), (1, 0)],
        [(2, 3), (0, 4), (0, 5.3), (.7, 6), (3.3, 6), (4, 5.3), (4, 4), (0, 2),
         (0, .7), (.7, 0), (3.3, 0), (4, .7), (4, 2), (2, 3)],
        [(0, 0), (2, 0), (4, 2), (4, 5.2), (3.2, 6), (.8, 6), (0, 5.2), (0, 3.7),
         (.8, 2.9), (4, 2.9)],
    )
    stroke = LineString([(center-2+y, 13.5+z) for y, z in segments[index]])
    # Narrow each engraving towards the bottom of its V-shaped recess. A
    # square ledge here would invite supports inside the small numerals.
    return Manifold.batch_boolean([
        _along_x(stroke.buffer(.75-.18*i, quad_segs=4), WIDTH/2 - .15*(i+1), WIDTH/2 + .1)
        for i in range(3)
    ], OpType.Add)


@lru_cache(maxsize=12)
def rack_stl(slots, opening):
    length = slots * PITCH + 14
    profile = _comb(slots, opening, length)
    front = Manifold.cube((3, length-6, LABEL_HEIGHT-3)).translate((WIDTH/2-3, 3, 3))
    for i, y in enumerate(centers(slots)):
        front -= _number(i, y)
    # Reinforce the longer webs in the nine-slot model without changing the
    # outside contact faces or the clearance for downward-pointing tabs.
    body = _along_x(profile, -CONTACT_HALF, CONTACT_HALF) ^ _supports(length, 5 if slots == 9 else 4)
    parts = [_foot(length), front, body]
    return _export(Manifold.batch_boolean(parts, OpType.Add))


@lru_cache(maxsize=12)
def gauge_stl(opening):
    """A short section with the rack's exact nominal gap and shoulder radii."""
    a, b = 7, 7 + opening
    shape = Polygon([(0, 0), (0, 17), (a-3, 17), (a, 13), (a, 3.4),
                     (b, 3.4), (b, 13), (b+3, 17), (b+7, 17), (b+7, 0)])
    shape = shape.buffer(-1.2, quad_segs=5).buffer(1.2, quad_segs=5)
    return _export(_along_x(shape, -16, 16))


def _export(solid):
    if len(solid.decompose()) != 1:
        raise ValueError("收納架未連成一體，請檢查槽寬")
    data = solid.to_mesh()
    mesh = trimesh.Trimesh(vertices=data.vert_properties[:, :3], faces=data.tri_verts)
    if not mesh.is_volume or not mesh.is_watertight:
        raise ValueError("收納架模型未封閉")
    return mesh.export(file_type="stl")


def _board_warning(design, width, height, opening, depth):
    """Check the space swept by the board in a vertical insertion, centred and upright."""
    if not .59 <= opening - design.thickness <= 1.41:
        return "目前板厚與槽寬不配合，請依單片平整處的實際厚度設定。"
    if depth > PITCH - 3:
        return "背扣突出量太大，可能碰到鄰板。請改用薄扣具或另外收納。"
    portrait = width < height
    w, h = (height, width) if portrait else (width, height)
    if w < 160 or h < 80 or h > 225 or w > 320:
        return "此板超出桌上架的建議尺寸，請另行確認穩定性。"

    def turn(shape):
        return affine_transform(shape, [0, -1, 1, 0, height, 0]) if portrait else shape

    x = w / 2
    guide = box(x-CONTACT_HALF-1, h-(HEIGHT-FLOOR)-1, x+CONTACT_HALF+1, h+100)
    for tab in map(turn, design.tabs):
        if tab.intersects(guide) or tab.bounds[3] > h + FLOOR - LABEL_HEIGHT - 1:
            return "下緣扣具可能卡住槽口或號碼牌，請調整固定位置。"
    if any(turn(pad).intersects(guide) for pad in design.pads):
        return "黏扣可能伸入槽口，請更改黏扣位置或先以實板試放。"
    plate = turn(design.plate)
    # A keyguard with one very wide lower opening could have no upper contact.
    for y in (h-1, h-(HEIGHT-FLOOR)+6):
        if plate.intersection(LineString([(x-44, y), (x+44, y)])).length < 1.5:
            return "此版面的下緣中央缺少支撐，可能傾斜。請用實板試放再決定。"
    return ""


def _loaded_size(req, mesh, width, height, thickness):
    """Bounding box of a full shelf. Mirror the portrait rotation in the viewer."""
    along, up = (1, 0) if width < height else (0, 1)
    last = centers(req.slots)[-1]
    depth = max(req.length, last + mesh.bounds[1, 2] - thickness / 2)
    top = FLOOR + min(width, height) - mesh.bounds[0, up]
    return [round(float(v), 3) for v in (mesh.extents[along], depth, top)]


def preview_rack(req, stl):
    """Display repeated copies of the actual guard. Neither the guard nor the
    reference tablet is part of the downloadable organiser."""
    board = req.board or ModelRequest(
        preset="ipad-9", outer_width_mm=250.6, outer_height_mm=174.1,
        body_thickness_mm=req.thickness_mm, bezel_openings="right", bezel_diameter_mm=15,
        mount="quick" if req.thickness_mm >= 2.6 else "none",
        holes=[dict(x=.02, y=.03, w=.96, h=.115)] + [
            dict(x=.02+i*.325, y=.18+j*.41, w=.31, h=.39) for j in range(2) for i in range(3)])
    loaded = None
    try:
        design = plan(board)
        _, _, width, height, _, _ = dimensions(board)
        mesh = design.mesh()
        warning = _board_warning(design, width, height, req.opening, mesh.extents[2])
        settings = dict(width=width, height=height, thickness=design.thickness)
        sample = None if warning else b64encode(mesh.export(file_type="stl")).decode()
        if sample:
            loaded = _loaded_size(req, mesh, width, height, design.thickness)
    except ValueError as exc:
        settings, sample, warning = {}, None, str(exc)
    return dict(stl=b64encode(stl).decode(), board=sample, example=req.board is None,
                size=[WIDTH, req.length, HEIGHT], loaded=loaded, opening=req.opening, warning=warning,
                config=dict(slots=req.slots, pitch=PITCH, floor=FLOOR, **settings))
