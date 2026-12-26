"""Translate normalized screen coordinates into millimetres, once for all outputs."""
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from .mounts import build_mesh, side_tab
from . import quick

# Apple specifications: https://www.apple.com/tw/ipad/compare/
# Nominal landscape active area at 264 ppi. Enclosures are bare-device dimensions.
def _ipad(label, pixels, body):
    return dict(label=label, pixels=pixels, width_mm=round(pixels[0] * 25.4 / 264, 2),
                height_mm=round(pixels[1] * 25.4 / 264, 2), body_mm=body)


PRESETS = {
    **{f"ipad-{n}": _ipad(f"iPad {n}", [2160, 1620], [250.6, 174.1, 7.5]) for n in (7, 8, 9)},
    "ipad-10": _ipad("iPad 10", [2360, 1640], [248.6, 179.5, 7]),
    "air-4-5": _ipad("iPad Air 4 / 5（10.9 吋）", [2360, 1640], [247.6, 178.5, 6.1]),
    "air-11": _ipad("iPad Air 11 吋", [2360, 1640], [247.6, 178.5, 6.1]),
    "air-13": _ipad("iPad Air 13 吋", [2732, 2048], [280.6, 214.9, 6.1]),
    "air-3": _ipad("iPad Air 3（10.5 吋）", [2224, 1668], [250.6, 174.1, 6.1]),
    "air-2": _ipad("iPad Air 2（9.7 吋）", [2048, 1536], [240, 169.5, 6.1]),
    "air-1": _ipad("iPad Air 1（9.7 吋）", [2048, 1536], [240, 169.5, 7.5]),
}


class Hole(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class ModelRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    preset: str = "ipad-9"
    portrait: bool = False  # Only for presets. Custom dimensions are always in viewing order.
    width_mm: float | None = Field(default=None, ge=20, le=1000)
    height_mm: float | None = Field(default=None, ge=20, le=1000)
    outer_width_mm: float | None = Field(default=None, ge=20, le=1200)
    outer_height_mm: float | None = Field(default=None, ge=20, le=1200)
    screen_left_mm: float | None = Field(default=None, ge=0, le=1200)
    screen_top_mm: float | None = Field(default=None, ge=0, le=1200)
    bezel_openings: Literal["none", "sides", "ends", "right", "left", "top", "bottom"] = "none"
    bezel_diameter_mm: float = Field(default=6, ge=3, le=20)
    home_inset_mm: float | None = Field(default=None, ge=0, le=1200)
    holes: list[Hole] = Field(default_factory=list, max_length=600)
    body_thickness_mm: float | None = Field(default=None, ge=1, le=10)
    corner_radius_mm: float = Field(default=6, ge=0, le=50)
    corner_guard_mm: float = Field(default=0, ge=0, le=25)

    ears: bool = False  # Compatibility with the original API.
    mount: Literal["none", "ears", "strap", "clips", "quick"] | None = None
    stop_position_pct: float = Field(default=23, ge=15, le=27)
    pad_inset_mm: float | None = Field(default=None, ge=4.2, le=100)
    pad_thickness_mm: float = Field(default=1.6, ge=1.2, le=2.5)
    ear_thickness_mm: float = Field(default=0.8, ge=0.2, le=3)
    ear_extension_mm: float = Field(default=16, ge=6, le=20)
    ear_height_mm: float = Field(default=18, ge=10, le=24)
    mount_top_mm: float | None = Field(default=None, gt=0, le=1200)
    mount_bottom_mm: float | None = Field(default=None, gt=0, le=1200)
    strap_length_mm: float = Field(default=20, ge=6, le=50)
    clip_depth_mm: float | None = Field(default=None, ge=3, le=80)
    clip_width_mm: float = Field(default=14, ge=6, le=50)
    clip_wall_mm: float = Field(default=2, ge=1, le=5)
    clip_lip_mm: float = Field(default=3, ge=1, le=15)
    clearance_mm: float = Field(default=0.5, ge=0, le=3)


def rounded_plate(width, height, radius):
    if radius == 0:
        return box(0, 0, width, height)
    if radius >= min(width, height) / 2:
        raise ValueError("外框圓角半徑須小於短邊的一半")
    return box(radius, radius, width - radius, height - radius).buffer(radius)


def dimensions(req):
    if req.preset == "custom":
        sw, sh = req.width_mm, req.height_mm
        if sw is None or sh is None:
            raise ValueError("請輸入螢幕亮起區域的寬和高")
    elif req.preset in PRESETS:
        preset = PRESETS[req.preset]
        sw, sh = preset["width_mm"], preset["height_mm"]
        if req.portrait:
            sw, sh = sh, sw
    else:
        raise ValueError("找不到此裝置，請選擇自訂尺寸")

    if (req.outer_width_mm is None) != (req.outer_height_mm is None):
        raise ValueError("請同時輸入機身或保護殼外寬、外高")
    width = req.outer_width_mm or sw
    height = req.outer_height_mm or sh
    left = (width - sw) / 2 if req.screen_left_mm is None else req.screen_left_mm
    top = (height - sh) / 2 if req.screen_top_mm is None else req.screen_top_mm
    if left < 0 or top < 0 or left + sw > width + 1e-7 or top + sh > height + 1e-7:
        raise ValueError("螢幕超出外框，請檢查外寬、外高與螢幕左距、上距")
    return sw, sh, width, height, left, top


def make_tabs(req, mount, width, height):
    if mount == "none":
        return []
    if mount == "quick":
        if req.outer_width_mm is None:
            raise ValueError("快拆擋片需要機身或保護殼的完整外寬、外高")
        if not .2 <= req.clearance_mm <= 1:
            raise ValueError("快拆每側間隙請設 0.2 至 1 mm，避免卡住或晃動過大")
        return quick.locator_tabs(width, height, req.corner_radius_mm, req.clearance_mm,
                                  req.stop_position_pct)
    if mount == "clips":
        if req.outer_width_mm is None or req.clip_depth_mm is None:
            raise ValueError("側扣需要含殼外寬、外高和厚度")
        if req.clip_lip_mm <= req.clearance_mm or 2 * req.clip_lip_mm >= width + 2 * req.clearance_mm:
            raise ValueError("背勾須長於預留間隙，且兩側背勾不可相碰")
        span = req.clip_width_mm
        extension = req.clip_wall_mm + req.clearance_mm
    elif mount == "strap":
        span = req.strap_length_mm + 6
        extension = 12
    else:
        span = req.ear_height_mm
        extension = req.ear_extension_mm

    edge = req.corner_radius_mm + span / 2
    preferred = max(26, min(30, height * 0.20)) if mount == "ears" else height * 0.20
    default = max(edge, min(preferred, height / 4))
    upper = req.mount_top_mm or default
    lower = height - (req.mount_bottom_mm or default)
    if min(upper, height - lower) < edge - 1e-7:
        raise ValueError(f"固定點太靠近圓角。中心距板邊至少需 {edge:g} mm")
    if lower - upper <= span + 1e-7:
        raise ValueError("上下固定點相碰，請縮小中心邊距、扣寬或穿帶孔長度")

    tabs = []
    for cy in (upper, lower):
        if mount == "clips":
            y0, y1 = cy - span / 2, cy + span / 2
            tabs.extend([box(-extension, y0, 0.8, y1), box(width - 0.8, y0, width + extension, y1)])
        else:
            slot = req.strap_length_mm if mount == "strap" else None
            for side in ("left", "right"):
                tabs.append(side_tab(side, width, cy, extension, span, slot))
    return tabs


@dataclass
class Design:
    req: ModelRequest
    plate: Polygon
    thickness: float
    mount: str
    tabs: list[Polygon]
    pads: list[Polygon] = field(default_factory=list)

    def mesh(self):
        r = self.req
        return build_mesh(self.plate, self.thickness, self.mount, self.tabs,
                          r.clip_depth_mm, r.clip_wall_mm, r.clip_lip_mm,
                          r.clearance_mm, r.ear_thickness_mm, self.pads)

    def svg(self):
        # A single outline with true holes avoids laser cuts through overlapping tabs.
        shape = unary_union([self.plate, *self.tabs])
        x0, y0, x1, y1 = shape.bounds
        w, h = x1 - x0, y1 - y0
        rings = [shape.exterior, *shape.interiors]
        paths = ["M" + " L".join(f"{x-x0:.4f},{y-y0:.4f}" for x, y in ring.coords[:-1]) + " Z"
                 for ring in rings]
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.4f}mm" height="{h:.4f}mm" '
                f'viewBox="0 0 {w:.4f} {h:.4f}">'
                f'<path fill="black" fill-rule="evenodd" d="{" ".join(paths)}"/></svg>')


def plan(req: ModelRequest) -> Design:
    sw, sh, width, height, left, top = dimensions(req)
    mount = req.mount or ("ears" if req.ears else "none")
    thickness = req.body_thickness_mm or (5 if mount == "ears" else 3)
    if mount == "ears" and req.ear_thickness_mm > thickness:
        raise ValueError("耳朵厚度不可超過主體厚度")
    plate = rounded_plate(width, height, req.corner_radius_mm)
    tabs = make_tabs(req, mount, width, height)
    cutouts = []
    side = req.bezel_openings
    if side != "none":
        # Keep the original paired openings centred on the case. A single
        # Home button instead follows the screen, even in an asymmetric case.
        right, bottom = width - left - sw, height - top - sh
        radius = req.bezel_diameter_mm / 2
        if side == "sides":
            centers = [(left / 2, height / 2), (width - right / 2, height / 2)]
            clearance = min(left, right) / 2
        elif side == "ends":
            centers = [(width / 2, top / 2), (width / 2, height - bottom / 2)]
            clearance = min(top, bottom) / 2
        else:
            margin = {"left": left, "right": right, "top": top, "bottom": bottom}[side]
            inset = margin / 2 if req.home_inset_mm is None else req.home_inset_mm
            clearance = min(inset, margin - inset)
            if side in ("left", "right"):
                centers = [(left - inset if side == "left" else left + sw + inset, top + sh / 2)]
            else:
                centers = [(left + sw / 2, top - inset if side == "top" else top + sh + inset)]
        if clearance < radius + 1 - 1e-7:
            raise ValueError("邊框圓孔與螢幕、板邊各須保留 1 mm，請檢查外尺寸、圓心位置或縮小孔徑")
        for x, y in centers:
            center = Point(width - x if mount == "ears" else x, y)
            cut = center.buffer(radius, quad_segs=24)
            if (not plate.contains(center) or plate.boundary.distance(center) < radius + 1 - 1e-7
                    or any(t.intersects(cut) for t in tabs)):
                raise ValueError("邊框圓孔太靠近圓角或固定點，請調整圓角、孔徑或固定位置")
            cutouts.append(cut)
    # Only the inward quadrant intersects the active area. Anchor it at the
    # screen corner (not the case corner), mirrored with the AAC openings.
    guard = None
    if req.corner_guard_mm:
        right = left + sw
        guard = Point(width - right if mount == "ears" else right, top + sh).buffer(
            req.corner_guard_mm, quad_segs=48)
    for index, hole in enumerate(req.holes, 1):
        if hole.x + hole.w > 1 + 1e-7 or hole.y + hole.h > 1 + 1e-7:
            raise ValueError(f"第 {index} 孔超出螢幕範圍")
        x, y = left + hole.x * sw, top + hole.y * sh
        w, h = hole.w * sw, hole.h * sh
        if mount == "ears":
            x = width - x - w
        cut = box(x, y, x + w, y + h)
        if guard is not None and cut.intersects(guard):
            cut = cut.difference(guard)
            if cut.is_empty or not isinstance(cut, Polygon) or not cut.is_valid:
                raise ValueError(f"右下角遮片會擋住或分割第 {index} 孔，請縮小遮片半徑或調整孔位")
        if not plate.contains_properly(cut) or any(tab.intersects(cut) for tab in tabs):
            raise ValueError(f"第 {index} 孔碰到板邊、圓角或固定點，請移動孔位或加大外框")
        cutouts.append(cut)
    if cutouts:
        plate = plate.difference(unary_union(cutouts))
        if not isinstance(plate, Polygon) or not plate.is_valid or plate.is_empty:
            raise ValueError("孔位分割了板子，請調整重疊的孔位")
    pads = []
    if mount == "quick":
        if thickness < quick.SEAT_DEPTH + 1.6:
            raise ValueError("快拆黏扣淺槽深 1 mm，板厚請至少 2.6 mm")
        pads = quick.pad_seats(width, height, (sw, sh, left, top), req.pad_inset_mm)
        if any(not plate.contains(seat.buffer(1)) for seat in pads):
            raise ValueError("黏扣位置與孔位或外緣太接近，請核對邊框、螢幕偏移或 Home 位置")
    return Design(req, plate, thickness, mount, tabs, pads)


def build_plate(payload: ModelRequest):
    return plan(payload).mesh()
