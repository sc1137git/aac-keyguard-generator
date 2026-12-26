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


def _extend_axis(positions, perpendicular):
    """Recover an unframed edge only where the dividers span one more cell."""
    span = np.flatnonzero(np.mean([mask for _, mask in perpendicular], axis=0) >= .8)
    if span.size:
        pitch = float(np.median(np.diff(positions)))
        if abs(positions[0] - span[0] - pitch) < .08 * pitch:
            positions.insert(0, float(span[0]))
        if abs(span[-1] + 1 - positions[-1] - pitch) < .08 * pitch:
            positions.append(float(span[-1] + 1))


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
    _extend_axis(xs, horizontal)
    _extend_axis(ys, vertical)
    if max(len(xs), len(ys)) > 25:
        return []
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


def _controls(band: np.ndarray, height: int, *, small: bool = False) -> list[Box]:
    """Find rectangular controls in pixel units, ignoring nested outlines or labels."""
    width = band.shape[1]
    contours, _ = cv2.findContours(band, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if small:
            eligible = .06 * width < w < .8 * width and .035 * height < h < .19 * height
        else:
            eligible = y < .16 * height and .045 * height < h < .22 * height and w > .08 * width
        if eligible and cv2.contourArea(c) > (.78 if small else .8) * w * h:
            candidates.append((x, y, w, h))
    selected = []
    for x, y, w, h in sorted(candidates, key=lambda b: -b[2] * b[3]):
        if not any(l <= x + w / 2 <= l + a and t <= y + h / 2 <= t + b for l, t, a, b in selected):
            selected.append((x, y, w, h))
    return selected


def _aligned_controls(band: np.ndarray, height: int) -> list[Box]:
    """Require several similarly sized controls spread across the row."""
    selected = _controls(band, height, small=True)
    if len(selected) < 3:
        return []
    _, top, _, size = selected[0]
    row = sorted((x, y, w, h) for x, y, w, h in selected
                 if abs(y - top) < .24 * size and abs(h - size) < .3 * size)
    return row if len(row) >= 3 and row[-1][0] + row[-1][2] - row[0][0] > .55 * band.shape[1] else []


def _distinct_controls(row: list[Box], width: int, height: int, start: int = 0) -> list[dict]:
    """Evenly spaced and similarly sized tabs should remain individually selectable."""
    widths = [w for _, _, w, _ in row]
    if not row or min(widths) < .8 * max(widths) or sum(widths) < .65 * width:
        return []
    if any(not 0 <= b[0] - a[0] - a[2] <= .3 * a[2] for a, b in zip(row, row[1:])):
        return []
    return [_inset_rect(x / width, (start + y) / height, w / width, h / height)
            for x, y, w, h in row]


def _control_row(contrast: np.ndarray, height: int) -> tuple[list[Box], np.ndarray | None]:
    # Resampling can smear fine outlines. Require the same row geometry
    # even on the faintest pass and prefer the row covering more controls.
    best = []
    band = None
    for threshold in (12, 6, 4):
        edges = cv2.compare(contrast, threshold, cv2.CMP_GE)
        row = _aligned_controls(edges, height)
        if len(row) > len(best):
            best, band = row, edges
            if row[-1][0] + row[-1][2] - row[0][0] > .75 * contrast.shape[1]:
                break
    return best, band


def _toolbar(edges: np.ndarray, ink: np.ndarray, contrast: np.ndarray, grid: list[Box]) -> list[dict]:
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
    # A sentence field, word chips and pale buttons may all be separate
    # contours. Use a single slot including commands between the same rails.
    row, weak = _control_row(contrast[:limit], height)
    if row:
        left, right = row[0][0], row[-1][0] + row[-1][2]
        top, bottom = min(y for _, y, _, _ in row), max(y + h for _, y, _, h in row)
        for y, mask in _lines(weak.T, .6):
            if min(abs(y - top), abs(y - bottom)) <= .18 * (bottom - top):
                ends = np.flatnonzero(mask)
                left, right = min(left, int(ends[0])), max(right, int(ends[-1])+1)
        if row[0][0] - left < .03 * width and right - row[-1][0] - row[-1][2] < .03 * width:
            tabs = _distinct_controls(row, width, height)
            if tabs:
                return tabs
        left, right = max(.018, left / width), min(.982, right / width)
        return [_inset_rect(left, top / height, right - left, (bottom - top) / height)]
    selected = [(x / width, y / height, w / width, h / height)
                for x, y, w, h in _controls(header, height)]
    if not selected:
        return []
    # A short isolated banner without controls is often a volume or status hint.
    if len(selected) == 1 and selected[0][2] > .8 and selected[0][3] < .05:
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


def _bottom_controls(contrast: np.ndarray, grid: list[Box]) -> list[dict]:
    """Separate wide action key or tab bar below the last (possibly partial) row."""
    height, width = contrast.shape
    start = round(max(.65, max(y+h for _, y, _, h in grid)) * height)
    if height - start < .035 * height:
        return []
    row = _aligned_controls(cv2.compare(contrast[start:], 16, cv2.CMP_GE), height)
    tabs = _distinct_controls(row, width, height, start)
    if tabs:
        return tabs
    for threshold in (12, 6, 20):
        band = cv2.compare(contrast[start:], threshold, cv2.CMP_GE)
        rails = _lines(band.T, .8)
        if not rails:
            continue
        bottom, last = rails[-1]
        # A thick stroke can give two edges. Skip its inner edge.
        above = [(y, mask) for y, mask in rails if y < bottom - .05 * height]
        if above:
            top, first = above[-1]
            break
    else:
        return []
    ends = np.flatnonzero(first & last)
    if bottom - top >= .16 * height or ends.size < .8 * width:
        return []
    # Plain rails with no text or icons between them need no opening.
    inset = round(.2 * (bottom - top))
    interior = band[round(top)+inset:round(bottom)-inset, ends]
    if np.count_nonzero(interior.any(axis=0)) < .05 * width:
        return []
    left, right = max(.018, int(ends[0])/width), min(.982, (int(ends[-1])+1)/width)
    slots = [_inset_rect(left, (start + top)/height, right - left, (bottom - top)/height)]
    # Some apps place Back, Home and Edit in their own row above the tab bar.
    if top > .035 * height:
        row, _ = _control_row(contrast[start:start + int(top)], height)
        for x, y, w, h in row:
            left, right = max(.012, (x + .03 * w) / width), min(.988, (x + .97 * w) / width)
            slots.append(dict(x=left, y=(start + y + .03 * h) / height,
                              w=right - left, h=.94 * h / height))
    return slots


def _side_controls(edges: np.ndarray, grid: list[Box]) -> list[dict]:
    """Look for a regular column of unframed icons next to the main board."""
    height, width = edges.shape
    left, right = min(x for x, *_ in grid), max(x+w for x, _, w, _ in grid)
    margin = max(left, 1-right)
    if right - left < .6 or not .08 < margin < .24:
        return []
    # Mirror just the search strip when the controls are on the left.
    strip = edges if margin == left else edges[:, ::-1]
    offset = max(2, round(.006 * width))
    strip = strip[:, offset:round(margin * width)-offset]
    runs = np.flatnonzero(np.count_nonzero(strip, axis=1) >= 3)
    icons = []
    for run in np.split(runs, np.flatnonzero(np.diff(runs) > max(2, .012 * height)) + 1):
        if not run.size or not .035 * height < run[-1]-run[0] < .16 * height:
            continue
        columns = np.flatnonzero(np.count_nonzero(strip[run], axis=0) > 3)
        if columns.size and columns[-1] - columns[0] > .025 * width:
            icons.append((offset + (columns[0]+columns[-1]+1)/2, (run[0]+run[-1]+1)/2,
                          max(columns[-1]-columns[0], run[-1]-run[0])))
    if len(icons) < 4:
        return []
    x, y, size = np.array(icons).T
    steps = np.diff(y)
    if np.ptp(x) > .02 * width or max(steps) > 1.2 * min(steps) or np.ptp(y) < .55 * height:
        return []
    cx = float(np.median(x))
    radius = min(.6 * float(np.median(size)), .4 * float(min(steps)), cx - offset,
                 margin * width - cx - offset, float(y[0]) - offset, height - float(y[-1]) - offset)
    if radius < .018 * width:
        return []
    if margin != left:
        cx = width - cx
    return [dict(x=(cx-radius)/width, y=(float(cy)-radius)/height,
                 w=2*radius/width, h=2*radius/height) for cy in y]


def _keyboard_board(image: np.ndarray, boxes: list[Box]):
    """Recognise a separate vocabulary grid above an on-screen keyboard.

    Require a wide space bar, dense key rows, a message field and a verified
    grid. Only the measured upper region is rescaled, never the screenshot.
    """
    spaces = [b for b in boxes if b[1] > .78 and .4 < b[2] < .8 and b[1]+b[3] > .93]
    if len(spaces) != 1:
        return None
    _, sy, _, key_height = spaces[0]
    letters = [b for b in boxes if .36 < b[1] < sy and .04 < b[2] < .12
               and .7 < b[3]/key_height < 1.35]
    if len(letters) < 20:
        return None
    key_top = min(b[1] for b in letters)
    fields = [b for b in boxes if .3 < b[2] < .75 and b[0] < .5 < b[0]+b[2]
              and 0 <= key_top-b[1]-b[3] < .06 and .06 < b[3] < .22]
    if len(fields) != 1:
        return None
    height = image.shape[0]
    _, top, _, h = fields[0]
    stop = round(top*height)
    if stop < .23*height:
        return None
    gradient = cv2.morphologyEx(image[:stop], cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    contrast = gradient.max(axis=2)
    # Exclude the top border of the message field from the grid.
    end = stop - max(1, round(.004*height))
    for threshold in (15, 28, 50):
        board = _shared_grid(cv2.compare(contrast[:end], threshold, cv2.CMP_GE))
        if board and board[-1][1]+board[-1][3] > .98 and board[-1][0]+board[-1][2] > .9:
            break
    else:
        return None
    main = [_inset_rect(x, y*end/height, w, h*end/height, .04) for x, y, w, h in board]
    keys = [_inset_rect(*box) for box in boxes if box[1] >= key_top-.01]
    # The sentence strip includes actions on both sides of the text field.
    sentence = _inset_rect(.012, top, .976, h)
    holes = [sentence, *main, *keys]
    return holes, {
        "toolbar_holes": 1, "grid_holes": len(main), "keyboard_holes": len(keys),
        "bottom_holes": 0, "side_holes": 0, "dashed_holes": 0,
        "total_holes": len(holes), "dashed_placeholders_included": False,
        "message": "偵測到螢幕鍵盤，請核對顯示與收起鍵盤時的孔位。",
    }


def _contour_grid(image: np.ndarray) -> list[Box]:
    """Recheck sparse, blurred outlines at a smaller scale, never invent cells."""
    grid = find_buttons(image)
    height, width = image.shape[:2]
    coverage = sum(w * h for _, _, w, h in grid)
    if not (4 <= len(grid) < 24 and coverage < .7 and max(width, height) >= 900):
        return grid
    scale = 720 / max(width, height)
    thumb = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))),
                       interpolation=cv2.INTER_AREA)
    alternate = find_buttons(thumb)
    # Require a regular grid that explains both more area and most of the
    # original centres. Avoid replacing merged cells with a row of small icons.
    if sum(w * h for _, _, w, h in alternate) < coverage + .035:
        return grid
    for sizes in zip(*[box[2:] for box in alternate]):
        if min(sizes) < .75 * max(sizes):
            return grid
    retained = sum(any(x <= a + c / 2 <= x + w and y <= b + d / 2 <= y + h
                       for x, y, w, h in alternate) for a, b, c, d in grid)
    return alternate if retained >= .75 * len(grid) else grid


def detect_aac_holes(image: np.ndarray) -> tuple[list[dict], dict]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    contrast = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    edges = cv2.compare(contrast, 28, cv2.CMP_GE)
    # Thick crossings can interrupt the gradient, while downsampling can
    # lighten a thin stroke. Test both sources of evidence before using contours.
    ink = cv2.inRange(image, (0, 0, 0), (175, 175, 175))
    shared = _shared_grid(ink) or _shared_grid(edges, ink)
    if not shared:
        # Flat dark themes can have strokes only a few levels away from the
        # background. Require the same uninterrupted two-axis evidence.
        histogram = cv2.calcHist([gray], [0], None, [256], [0, 256])
        background = int(histogram.argmax())
        if background < 120 and histogram[background, 0] > .35 * gray.size:
            shared = _shared_grid(cv2.compare(gray, background, cv2.CMP_NE))
    if not shared and max(gray.shape) < 600:
        # On thumbnails the two rails above the first row may blur together.
        shared = _shared_grid(cv2.compare(contrast, 55, cv2.CMP_GE), ink)
    grid = shared or _contour_grid(image)
    if not shared and len(grid) >= 24:
        keyboard = _keyboard_board(image, grid)
        if keyboard:
            return keyboard
    if len(grid) >= 4:
        # A lone speech key may be close enough to join the main button group.
        x, y, w, h = grid[0]
        if y < .16 and x > .72 and grid[1][1] >= y + h and w < .7 * grid[1][2]:
            grid = grid[1:]
    toolbar = _toolbar(edges, ink, contrast, grid) if grid else []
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
    bottom = _bottom_controls(contrast, grid + dashed) if grid else []
    side = _side_controls(edges, grid + dashed) if grid else []
    # A full-width toolbar can already include the first or last side icon.
    side = [b for b in side if not any(
        a["x"] < b["x"]+b["w"] and b["x"] < a["x"]+a["w"]
        and a["y"] < b["y"]+b["h"] and b["y"] < a["y"]+a["h"] for a in toolbar+bottom)]
    holes = toolbar + main[:len(grid)] + bottom + side + main[len(grid):]
    return holes, {
        "grid_holes": len(grid) + len(dashed),
        "toolbar_holes": len(toolbar),
        "bottom_holes": len(bottom),
        "side_holes": len(side),
        "keyboard_holes": 0,
        "total_holes": len(holes),
        "dashed_holes": len(dashed),
        "dashed_placeholders_included": bool(dashed),
        "message": "請對照原圖確認孔位。" if grid else "找不到按鈕，請框選格線範圍或手動新增。",
    }
