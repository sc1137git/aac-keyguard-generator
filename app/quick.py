"""Lift-off locators and blind hook-and-loop seats, all dimensions in mm."""
from dataclasses import replace

from manifold3d import CrossSection, Manifold
from shapely.geometry import Polygon, box

WALL = 2.0
HEIGHT = 5.0
SPAN = 14.0
SEAT_DEPTH = 1.0
PAD_LENGTH = 16.0
PAD_WIDTH = 6.0


def _rounded(x0, y0, x1, y1, r):
    return box(x0 + r, y0 + r, x1 - r, y1 - r).buffer(r, quad_segs=6)


def locator_tabs(width, height, radius, clearance, position):
    """Two short, independent lands per edge. Both ends remain open for fingers."""
    tabs = []
    extra = clearance + WALL
    for length, across, transpose in ((width, height, False), (height, width, True)):
        first = length * position / 100
        if first - SPAN / 2 < radius + 1 or length - 2 * first < SPAN + 2:
            raise ValueError("快拆擋片過於靠近圓角或彼此相碰，請調整位置或外框尺寸")
        for center in (first, length - first):
            for start, end in ((-extra, .8), (across - .8, across + extra)):
                a, b = center - SPAN / 2, center + SPAN / 2
                bounds = (start, a, end, b) if transpose else (a, start, b, end)
                tabs.append(_rounded(*bounds, .9))
    return tabs


def pad_seats(width, height, screen, inset=None):
    """Locate four seats on opposing bezels, independently of the grid."""
    sw, sh, left, top = screen
    # Start at the short ends. Keep a narrow land on each side of the seat.
    horizontal = width >= height
    sides = (left, width - sw - left)
    ends = (top, height - sh - top)
    if min(sides if horizontal else ends) < PAD_WIDTH + 2.4:
        horizontal = not horizontal
    margins = sides if horizontal else ends
    if min(margins) < PAD_WIDTH + 2.4:
        raise ValueError("快拆黏扣需要相對兩側各至少 8.4 mm 的平整邊框，請核對亮區與外框")
    length, across = (height, width) if horizontal else (width, height)
    if length < 90:
        raise ValueError("外框太短，無法安排四處快拆黏扣")
    offsets = [edge / 2 if inset is None else inset for edge in margins]
    if any(min(d, m - d) < PAD_WIDTH / 2 + 1.2 - 1e-7 for d, m in zip(offsets, margins)):
        raise ValueError("黏扣中心至外緣和亮區都需要至少 4.2 mm，請調整黏扣位置")
    pads = []
    for u in (offsets[0], across - offsets[1]):
        for v in (.27 * length, .73 * length):
            a, b = PAD_WIDTH / 2, PAD_LENGTH / 2
            bounds = (u-a, v-b, u+a, v+b) if horizontal else (v-b, u-a, v+b, u+a)
            pads.append(_rounded(*bounds, 1.0))
    return pads


def wall(tab, thickness):
    """Vertical non-hooking wall with rounded ends and a bevel on the free edge."""
    x0, y0, x1, y1 = tab.bounds
    if x1 - x0 < y1 - y0:
        if x0 < 0:
            x1 = x0 + WALL
        else:
            x0 = x1 - WALL
    elif y0 < 0:
        y1 = y0 + WALL
    else:
        y0 = y1 - WALL
    section = _rounded(x0, y0, x1, y1, .9)
    stem = CrossSection.even_odd([section.exterior.coords]).extrude(HEIGHT - .4 + .2)
    stem = stem.translate((0, 0, thickness - .2))
    # A convex hull between two nested levels chamfers the top without an overhang.
    cap = CrossSection.even_odd([section.buffer(-.4).exterior.coords]).extrude(.05)
    return Manifold.batch_hull([stem, cap.translate((0, 0, thickness + HEIGHT - .05))])


def description(design):
    """The preview uses the real seats, not positions estimated from screenshot pixels."""
    pads = []
    for seat in design.pads:
        x, y, r, b = seat.bounds
        pads.append(dict(x=x, y=y, w=r-x, h=b-y))
    return dict(pads=pads, padGap=design.req.pad_thickness_mm - SEAT_DEPTH,
                extension=WALL + design.req.clearance_mm, wallHeight=HEIGHT)


def trial_corner(design):
    """An L-shaped fit sample with the actual top and left stops and one pocket."""
    if design.mount != "quick":
        raise ValueError("試裝角樣僅適用快拆板")
    seat = min(design.pads, key=lambda p: p.centroid.x + p.centroid.y)
    top = min((t for t in design.tabs if t.bounds[1] < 0), key=lambda t: t.centroid.x)
    left = min((t for t in design.tabs if t.bounds[0] < 0), key=lambda t: t.centroid.y)
    w = max(top.bounds[2], seat.bounds[2]) + 4
    h = max(left.bounds[3], seat.bounds[3]) + 4
    # Avoid weak, dangling ribs from a partial cut through the AAC layout.
    vertical = seat.bounds[2] - seat.bounds[0] < PAD_LENGTH - .1
    x = max(12, seat.bounds[2]+2) if vertical else 12
    y = 12 if vertical else max(12, seat.bounds[3]+2)
    outline = box(0, 0, w, y).union(box(0, 0, x, h))
    outline = outline.buffer(-2).buffer(2)
    # The original outside corner is shared with the finished keyguard.
    outline = outline.intersection(Polygon(design.plate.exterior))
    if outline.geom_type != "Polygon" or not outline.contains(seat):
        raise ValueError("無法建立角樣，請檢查圓角、黏扣與外框")
    return replace(design, plate=outline, tabs=[top, left], pads=[seat]).mesh()
