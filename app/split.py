"""Partition a keyguard in its original millimetre coordinates for small beds."""
from bisect import bisect_left, bisect_right
from dataclasses import replace
from math import isfinite

from shapely import Polygon, box, get_parts, unary_union
from shapely.affinity import affine_transform

from .design import Design
from . import quick

# Dovetail depths and minimum retaining wall (mm).
MIN_DEPTH, MAX_DEPTH, WALL = 1.2, 5.0, 0.8
# Aim for four nominal 0.4 mm lines beside a seam or socket when space permits.
PREFERRED_WALL = 1.6


def _orient(shape, axis):
    # Work with the seam at X, then transpose back before generating the STL.
    return shape if axis == 0 else affine_transform(shape, [0, 1, 1, 0, 0, 0])


def _keys(plate, seam, depth, gap):
    """Locate solid lands across each socket, including its retaining wall."""
    _, bottom, _, top = plate.bounds
    strip = box(seam - WALL, bottom, seam + depth + gap + WALL, top)
    voids = sorted((g.bounds[1], g.bounds[3]) for g in get_parts(strip.difference(plate))
                   if not g.is_empty)
    bands = []
    cursor = bottom
    for start, end in [*voids, (top, top)]:
        if start > cursor:
            bands.append((cursor, start))
        cursor = max(end, cursor)

    keys = []
    mid = (bottom + top) / 2
    for lo, hi in [(bottom, mid), (mid, top)]:
        target = (lo + hi) / 2
        choices = []
        for a, b in bands:
            # At slope 0.6 the mitred socket corner extends up to
            # (sqrt(1 + 0.6²) + 0.6) * gap along the seam.
            inset = WALL + 1.77 * gap
            a, b = max(a, lo) + inset, min(b, hi) - inset
            # On wide rails spend some of the spare width on both socket
            # shoulders. Keep a 5 mm head, or the full available width on
            # narrower rails where reducing the head could lose retention.
            extra = min(PREFERRED_WALL - WALL, max(0, (b - a - 5) / 2))
            a, b = a + extra, b - extra
            width = min(12, b - a)
            if width < 2 - 1e-6:
                continue
            center = max(a + width / 2, min(b - width / 2, target))
            score = width - 4 * abs(center - target) / (hi - lo)
            choices.append((score, center, width))
        if not choices:
            continue
        _, center, width = max(choices)
        reach = min(depth, width * 0.7)
        head = width / 2
        neck = head - min(reach * 0.6, width * 0.2)
        # The enlarged socket's throat must still retain the male head.
        if head - neck <= 1.17 * gap + 0.1:
            continue
        keys.append(Polygon([(seam, center - neck), (seam + reach, center - head),
                             (seam + reach, center + head), (seam, center + neck)]))
    return keys


def _seams(plate, low, high, blocked):
    """Avoid slicing thin dividers lengthwise, then favor balanced pieces."""
    edges = [(r.bounds[0], r.bounds[2]) for r in plate.interiors]
    starts = sorted(a for a, _ in edges)
    ends = sorted(b for _, b in edges)
    sides = sorted(starts + ends)
    stops = {low, high}
    for a, b in edges + blocked:
        stops.update(x for x in (a, b) if low < x < high)
    stops = sorted(stops)
    middle = (low + high) / 2
    choices = {middle, low, high}
    for a, b in zip(stops, stops[1:]):
        choices.add((a + b) / 2)
        for offset in (WALL, PREFERRED_WALL):
            if b - a > 2 * offset:
                choices.update((a + offset, b - offset))

    def rank(x):
        # Cutting across an opening may be safer than leaving two long
        # slivers. Keep tight positions as fallbacks for constrained beds.
        i = bisect_left(sides, x)
        clearance = min([PREFERRED_WALL] + [abs(x - s) for s in sides[max(0, i-1):i+1]])
        off_center = abs(x - middle) > (high - low) / 4
        cuts = bisect_left(starts, x) - bisect_right(ends, x)
        return -round(clearance, 6), off_center, cuts, abs(x - middle), x

    return sorted(choices, key=rank)


def _cuts(parts: list[Design], axis, limit, gap, reserved=(), original=None):
    """Yield candidate cuts shared by all parts in this row or column."""
    plates = [_orient(part.plate, axis) for part in parts]
    tabs = [tab for part in parts for tab in part.tabs]
    start, _, end, _ = plates[0].bounds
    left = min([start] + [t.bounds[axis] for t in tabs])
    right = max([end] + [t.bounds[axis + 2] for t in tabs])
    # The male part projects past the seam. Bias towards the centre of the bed.
    low = max(start + WALL, right - limit)
    high = min(end - MIN_DEPTH - gap - WALL, left + limit - MIN_DEPTH)
    if reserved:
        # Keep one of the original two dovetails in each finished row.
        low = max(low, reserved[0][1] + WALL)
        high = min(high, reserved[1][0] - WALL - MAX_DEPTH - gap)
    if low > high:
        return

    blocked = [(t.bounds[axis], t.bounds[axis + 2]) for t in tabs]
    if axis == 0 and parts[0].mount == "clips":
        lip = parts[0].req.clip_lip_mm
        blocked = [(a - lip, b + lip) for a, b in blocked]
    # Blind adhesive seats must stay on one piece. Keep the complete dovetail
    # and its tolerance clear of each seat, including on the second split axis.
    blocked.extend((p.bounds[axis] - MAX_DEPTH - gap, p.bounds[axis + 2])
                   for part in parts for p in part.pads)
    # A previous seam may have turned openings into notches. Use all
    # original opening edges for ranking, and each actual plate for keys.
    reference = _orient(original, axis) if original is not None else plates[0]
    for seam in _seams(reference, low, high, blocked):
        if any(a - WALL + 1e-6 < seam < b + WALL - 1e-6 for a, b in blocked):
            continue
        available = min(MAX_DEPTH, left + limit - seam, end - seam - gap - WALL)
        for depth in sorted({available, min(3, available), MIN_DEPTH}, reverse=True):
            if depth > available + 1e-7:
                continue
            first, second, occupied = [], [], []
            for part, plate in zip(parts, plates):
                keys = _keys(plate, seam, depth, gap)
                # On a dense grid only the perimeter may be wide enough for
                # keys. One per column still gives two along the shared seam.
                if not keys or (len(parts) == 1 and len(keys) < 2):
                    break
                x0, y0, _, y1 = plate.bounds
                half = box(x0 - 1, y0 - 1, seam, y1 + 1)
                # Flush shoulders preserve the assembled dimensions. Only the
                # receiving pockets are enlarged for printer fit clearance.
                male = plate.intersection(unary_union([half, *keys]))
                sockets = [key.buffer(gap, join_style="mitre") for key in keys]
                female = plate.difference(unary_union([half, *sockets]))
                if any(not isinstance(p, Polygon) or p.is_empty or not p.is_valid
                       for p in [male, female]):
                    break
                a = [t for t in part.tabs if t.bounds[axis + 2] < seam]
                b = [t for t in part.tabs if t.bounds[axis] > seam]
                pads_a = [p for p in part.pads if p.bounds[axis+2] < seam]
                pads_b = [p for p in part.pads if p.bounds[axis] > seam]
                first.append(replace(part, plate=_orient(male, axis), tabs=a, pads=pads_a))
                second.append(replace(part, plate=_orient(female, axis), tabs=b, pads=pads_b))
                occupied.extend((p.bounds[1], p.bounds[3]) for p in sockets)
            else:
                yield first + second, seam, occupied
                break


def _bed(design, width, depth, height, gap):
    if not all(isfinite(n) and n > 0 for n in (width, depth, height)) or not 0 <= gap <= 0.6:
        raise ValueError("請檢查列印範圍與接合間隙（0 至 0.6 mm）")
    z = design.thickness
    if design.mount == "clips":
        r = design.req
        z += r.clip_depth_mm + r.clearance_mm + r.clip_wall_mm
    elif design.mount == "quick":
        z += quick.HEIGHT
    if z > height + 1e-6:
        raise ValueError("模型高度超過列印高度，請檢查含殼厚度或更換列印機")
    x0, y0, x1, y1 = unary_union([design.plate, *design.tabs]).bounds
    return (x1 - x0, y1 - y0), sorted((width, depth))


def _meshes(parts, bed):
    try:
        meshes = [piece.mesh() for piece in parts]
    except ValueError:
        return None
    if all(all(n <= limit + 1e-4 for n, limit in zip(sorted(m.extents[:2]), bed))
           for m in meshes):
        return meshes
    return None


def split_design(design, bed_width, bed_depth, bed_height, gap=0.2):
    """Return two watertight meshes, seam axis and nominal seam coordinate."""
    size, bed = _bed(design, bed_width, bed_depth, bed_height, gap)
    for axis in sorted((0, 1), key=lambda i: -size[i]):
        span = size[1 - axis]
        if span > bed[1] + 1e-6:
            continue
        limit = bed[1] if span <= bed[0] + 1e-6 else bed[0]
        for parts, seam, _ in _cuts([design], axis, limit, gap):
            meshes = _meshes(parts, bed)
            if meshes:
                return *meshes, "xy"[axis], seam
    raise ValueError("無法分成兩片並保留接榫，請加寬實心邊框、調整固定位置或使用更大的列印平台")


def split_quarters(design, bed_width, bed_depth, bed_height, gap=0.2):
    """Return top-left, top-right, bottom-left, bottom-right and two seam positions."""
    size, bed = _bed(design, bed_width, bed_depth, bed_height, gap)
    for x_limit, y_limit in sorted(set([tuple(bed), tuple(reversed(bed))]), reverse=True):
        if size[0] > 2 * x_limit - MIN_DEPTH or size[1] > 2 * y_limit - MIN_DEPTH:
            continue
        for columns, x, reserved in _cuts([design], 0, x_limit, gap):
            for parts, y, _ in _cuts(columns, 1, y_limit, gap, reserved, design.plate):
                meshes = _meshes(parts, bed)
                if meshes:
                    return meshes, [("x", x), ("y", y)]
    raise ValueError("四片仍無法容納或缺少接榫空間，請加寬邊框、移動固定點或使用更大的列印平台")
