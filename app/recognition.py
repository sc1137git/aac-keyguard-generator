"""Identify AAC regions in full-screen captures. Coordinates stay relative to the screen."""
import cv2
import numpy as np

from .buttons import find_buttons

Box = tuple[float, float, float, float]


def _inset_rect(x: float, y: float, w: float, h: float, factor: float = .025) -> dict:
    ix, iy = min(w * factor, .006), min(h * factor, .006)
    return dict(x=x + ix, y=y + iy, w=w - 2 * ix, h=h - 2 * iy)


def _lines(edges: np.ndarray, fraction: float) -> list[tuple[float, np.ndarray]]:
    """Project long, uninterrupted vertical edges. Keep each line's actual range."""
    h, w = edges.shape
    eligible = np.flatnonzero(edges.sum(axis=0) >= fraction * h * 255)
    if not eligible.size or eligible.size > .45 * w:
        return []
    kernel = np.ones((int(fraction * h) | 1, 1), np.uint8)
    long = cv2.morphologyEx(edges[:, eligible], cv2.MORPH_OPEN, kernel,
                            borderType=cv2.BORDER_CONSTANT, borderValue=0)
    indices = eligible[long.sum(axis=0) >= fraction * h * 255]
    groups = np.split(indices, np.flatnonzero(np.diff(indices) > max(2, .005 * w)) + 1)
    return [((int(g[0]) + int(g[-1]) + 1) / 2, long[:, np.searchsorted(eligible, g)].max(axis=1) > 0)
            for g in groups if g.size and g[-1] - g[0] < max(7, .022 * w)]


def _shared_grid(edges: np.ndarray, ink: np.ndarray | None = None) -> list[Box]:
    """Line intersections survive icons touching borders and obscured corners.

    Require both axes to span the board and check each segment, so a short
    divider in a merged row cannot silently create new holes in the other rows.
    """
    h, w = edges.shape
    vertical = _lines(edges, .48)
    if not 3 <= len(vertical) <= 25:
        return []
    span = np.flatnonzero(np.mean([mask for _, mask in vertical], axis=0) >= .6)
    if not span.size:
        return []
    horizontal = [(y, mask) for y, mask in _lines(edges.T, .58)
                  if span[0] - .01 * h <= y <= span[-1] + .01 * h]
    if not 3 <= len(horizontal) <= 25:
        return []
    xs, ys = [x for x, _ in vertical], [y for y, _ in horizontal]
    if xs[-1] - xs[0] < .6 * w or ys[-1] - ys[0] < .48 * h:
        return []
    for lines, crossings, length in [(vertical, ys, h), (horizontal, xs, w)]:
        gaps = np.diff(crossings)
        if min(gaps) < .03 * length or max(gaps) > min(gaps) * 1.2:
            return []
        for _, mask in lines:
            for lo, hi in zip(crossings, crossings[1:]):
                if mask[int(lo):int(hi)].mean() < .77:
                    return []
    if ink is not None:
        # Blurred symbols can thicken one side of a gradient. Prefer the
        # centre of a solid stroke where it corroborates the same divider.
        for positions, mask, fraction in [(xs, ink, .48), (ys, ink.T, .58)]:
            for center, _ in _lines(mask, fraction):
                nearest = min(range(len(positions)), key=lambda i: abs(positions[i] - center))
                if abs(positions[nearest] - center) < .01 * mask.shape[1]:
                    positions[nearest] = center
    return [(x / w, y / h, (right - x) / w, (bottom - y) / h)
            for y, bottom in zip(ys, ys[1:]) for x, right in zip(xs, xs[1:])]


def _is_dashed(gray: np.ndarray, box: Box) -> bool:
    """Verify alternating strokes on four sides, independent of cell content."""
    height, width = gray.shape
    x, y, w, h = box
    pad = max(3, round(.003 * width))
    block = gray[max(0, round(y * height) - pad):round((y + h) * height) + pad,
                 max(0, round(x * width) - pad):round((x + w) * width) + pad]
    if min(block.shape) <= 4 * pad:
        return False
    s = 2 * pad + 1
    sides = (block[:s].min(0), block[-s:].min(0), block[:, :s].min(1), block[:, -s:].min(1))
    for side in sides:
        ink = side < 210
        if not .2 < ink.mean() < .95 or np.count_nonzero(np.diff(ink)) < 5:
            return False
    return True


def _dashed_cells(gray: np.ndarray, grid: list[Box]) -> list[Box]:
    """Check each column separately. A blank space never produces a new hole."""
    bottom = max(y + h for x, y, w, h in grid)
    cells = []
    for x, y, w, h in grid:
        if abs(y + h - bottom) > .01 or bottom + h > 1.01:
            continue
        previous = [v for u, v, a, b in grid if abs(u - x) < .1 * w and abs(a - w) < .1 * w
                    and abs(h - b) < .1 * h and .95 * h < y - v < 1.35 * h]
        if previous:
            target = (x, 2 * y - max(previous), w, h)
            if target[1] + h <= 1 and _is_dashed(gray, target):
                cells.append(target)
    return cells


def _toolbar(edges: np.ndarray, ink: np.ndarray, grid: list[Box]) -> list[dict]:
    """Search only above the grid. A single enclosing frame stays one long opening."""
    height, width = edges.shape
    limit = round(min(.32, min(y for x, y, w, h in grid)) * height)
    if limit < max(4, .05 * height):
        return []
    header = edges[:limit].copy()
    # Keep the top border of the board itself out of the header.
    pad = max(3, round(.007 * height))
    header[-pad:] = 0
    # Status text can touch the toolbar and enlarge its outer contour. The
    # uninterrupted rails delimit the actual controls, even in downscaled PNGs.
    rails = _lines(ink[:limit-pad].T, .89) if limit > pad else []
    if len(rails) != 2:
        rails = _lines(header.T, .89)
    if len(rails) == 2:
        (y0, m0), (y1, m1) = rails
        common = np.flatnonzero(m0 & m1)
        if .05 * height < y1 - y0 < .22 * height and common.size > .89 * width:
            left = max(.018, common[0] / width)
            right = min(.982, (common[-1] + 1) / width)
            inset = min(.006, .04 * (y1 - y0) / height)
            return [dict(x=float(left), y=y0 / height + inset,
                         w=float(right - left), h=(y1 - y0) / height - 2 * inset)]
    contours, _ = cv2.findContours(header, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if (y < .16 * height and .045 * height < h < .22 * height and w > .08 * width
                and cv2.contourArea(c) > .8 * w * h):
            candidates.append((x / width, y / height, w / width, h / height))
    selected = []
    for box in sorted(candidates, key=lambda b: -b[2] * b[3]):
        x, y, w, h = box
        if any(l <= x + w / 2 <= l + a and t <= y + h / 2 <= t + b for l, t, a, b in selected):
            continue
        selected.append(box)
    if not selected:
        return []
    # Accept a row of keys or the familiar long sentence field / right speech key.
    tallest = selected[0]
    aligned = [b for b in selected if abs(b[1] - tallest[1]) < .02 and abs(b[3] - tallest[3]) < .03]
    if sum(b[2] for b in aligned) < .56:
        aligned = [b for b in aligned if b[2] > .45 or b[0] > .72]
    slots = []
    for box in sorted(aligned):
        rect = _inset_rect(*box, factor=.035)
        left, top = max(.018, rect["x"]), max(.018 * width / height, rect["y"])
        right, bottom = min(.982, rect["x"] + rect["w"]), rect["y"] + rect["h"]
        if right - left > .01 and bottom - top > .01:
            slots.append(dict(x=left, y=top, w=right-left, h=bottom-top))
    return slots


def detect_aac_holes(image: np.ndarray) -> tuple[list[dict], dict]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    contrast = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    edges = cv2.compare(contrast, 28, cv2.CMP_GE)
    # Thick crossings can interrupt the gradient, while downsampling can
    # lighten a thin stroke. Test both sources of evidence before using contours.
    ink = cv2.inRange(image, (0, 0, 0), (175, 175, 175))
    shared = _shared_grid(ink) or _shared_grid(edges, ink)
    if not shared and max(gray.shape) < 600:
        # On thumbnails the two rails above the first row may blur together.
        shared = _shared_grid(cv2.compare(contrast, 55, cv2.CMP_GE), ink)
    grid = shared or find_buttons(image)
    if len(grid) >= 4:
        # A lone speech key may be close enough to join the main button group.
        x, y, w, h = grid[0]
        if y < .16 and x > .72 and grid[1][1] >= y + h and w < .7 * grid[1][2]:
            grid = grid[1:]
    toolbar = _toolbar(edges, ink, grid) if grid else []
    dashed = _dashed_cells(gray, grid) if grid else []
    observed = [box for box in grid if _is_dashed(gray, box)]
    if observed:
        grid = [box for box in grid if box not in observed]
        dashed = observed + dashed
    if shared:
        # With no gutter between keys, allow a separator of about 3 mm on
        # a full-size iPad. Use the same pixel inset on both axes, capped for
        # dense layouts, and preserve every measured centre.
        height, width = gray.shape
        gap = .01 * min(height, width)
        main = []
        for x, y, w, h in grid + dashed:
            dx, dy = min(.04 * w, gap / width), min(.04 * h, gap / height)
            main.append(dict(x=x+dx, y=y+dy, w=w-2*dx, h=h-2*dy))
    else:
        main = [_inset_rect(*box) for box in grid + dashed]
    holes = toolbar + main
    return holes, {
        "grid_holes": len(grid) + len(dashed),
        "toolbar_holes": len(toolbar),
        "total_holes": len(holes),
        "dashed_holes": len(dashed),
        "dashed_placeholders_included": bool(dashed),
        "message": "請對照原圖確認孔位。" if grid else "找不到按鈕，請框選格線範圍或手動新增。",
    }
