"""Observe AAC button outlines in a full-screen BGR screenshot."""

import cv2
import numpy as np


def _rectangles(edges):
    height, width = edges.shape
    contours, hierarchy = cv2.findContours(edges, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    boxes = set()
    for index, contour in enumerate(contours):
        x, y, w, h = cv2.boundingRect(contour)
        if not (max(3, .028 * width) < w < .99 * width and max(3, .03 * height) < h < .99 * height):
            continue
        if w > 0.56 * width and h > 0.56 * height:
            continue  # a frame around the whole app
        area = cv2.contourArea(contour, oriented=True)
        if abs(area) < 0.82 * (w - 1) * (h - 1):
            continue
        # Close neighbours can share a single edge component. Do not treat
        # the frame around several cell interiors as a single merged key.
        child = hierarchy[0, index, 2]
        interiors = 0
        while child != -1:
            _, _, cw, ch = cv2.boundingRect(contours[child])
            if ((cw >= .8 * w or ch >= .8 * h)
                    and cv2.contourArea(contours[child]) >= max(.1 * w * h, .8 * cw * ch)):
                interiors += 1
            child = hierarchy[0, child, 0]
        if interiors >= 2 and max(w, h) > min(w, h) * 1.6:
            continue
        # Outer contours extend a pixel past the colour transition. Inner
        # contours of a shared grid already follow the visible cell interior.
        pad = 1 if area < 0 else 0
        boxes.add((x + pad, y + pad, x + w - pad, y + h - pad))

    # Prefer complete outlines over their inner edges, labels and artwork.
    occupied = np.zeros((height, width), np.uint8)
    selected = []
    for x0, y0, x1, y1 in sorted(boxes, key=lambda b: (-(b[2] - b[0]) * (b[3] - b[1]), b)):
        if occupied[(y0 + y1) // 2, (x0 + x1) // 2]:
            continue
        occupied[y0:y1, x0:x1] = 1
        selected.append((x0, y0, x1, y1))
    return selected


def _grid(edges):
    height, width = edges.shape
    boxes = _rectangles(edges)
    if not boxes:
        return []
    x, y, right, bottom = np.array(boxes).T
    w, h = right - x, bottom - y

    # Require nearby neighbours along two axes somewhere in each group.
    # A merged key may only have one neighbour, or share part of a column.
    rows, cols = [], []
    for i in range(len(boxes)):
        dx = np.maximum(x - right[i], x[i] - right)
        dy = np.maximum(y - bottom[i], y[i] - bottom)
        same_row = np.maximum(abs(y - y[i]), abs(bottom - bottom[i])) <= np.maximum(3, .1 * h[i])
        horizontal = same_row & (dx >= 0) & (dx <= np.maximum(.03 * width, .25 * np.minimum(w, w[i])))
        vertical = ((dy >= 0) & (dy <= np.maximum(.025 * height, .3 * np.minimum(h, h[i])))
                    & (-dx > .6 * np.minimum(w, w[i]))
                    & (np.minimum(h, h[i]) >= .62 * np.maximum(h, h[i])))
        rows.append(np.flatnonzero(horizontal))
        cols.append(np.flatnonzero(vertical))

    keep = set()
    pending = [i for i in range(len(boxes)) if rows[i].size and cols[i].size]
    if not pending:
        # A yes/no board or single column may occupy just one axis.
        pending = [i for i in range(len(boxes)) if (rows[i].size and h[i] >= .5 * height)
                   or (cols[i].size and w[i] >= .7 * width and h[i] >= .1 * height)]
    while pending:
        i = pending.pop()
        if i in keep:
            continue
        keep.add(i)
        pending.extend(rows[i])
        pending.extend(cols[i])

    result = []
    for i in keep:
        x0, y0, x1, y1 = boxes[i]
        result.append((x0 / width, y0 / height, (x1 - x0) / width, (y1 - y0) / height))
    return sorted(result, key=lambda b: (b[1], b[0]))


def _coverage(boxes):
    return sum(w * h for x, y, w, h in boxes)


def find_buttons(image: np.ndarray) -> list[tuple[float, float, float, float]]:
    """Return measured (x, y, width, height) fractions, without a cutting inset."""
    # Even where two colours have the same luminance, at least one channel
    # changes at their boundary. A local range also retains one-pixel strokes.
    kernel = np.ones((3, 3), np.uint8)
    gradient = cv2.morphologyEx(image, cv2.MORPH_GRADIENT, kernel)
    b, g, r = cv2.split(gradient)
    contrast = cv2.max(cv2.max(b, g), r)
    # A stronger threshold separates outlines bridged by JPEG noise. Compare
    # complete groups by area, so many tiny symbols cannot outvote actual keys.
    groups = [_grid(cv2.compare(contrast, t, cv2.CMP_GE)) for t in (60, 23, 10)]
    if max(map(_coverage, groups)) < .45:
        # Faint shadows on dark or white themes may differ by just a few levels.
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        smooth = cv2.GaussianBlur(gray, (5, 5), 0)
        faint = cv2.morphologyEx(smooth, cv2.MORPH_GRADIENT, kernel)
        groups.append(_grid(cv2.compare(faint, 2, cv2.CMP_GE)))
    # A low threshold can fuse adjacent keys through their shadows. Where
    # the footprints nearly agree, prefer the more finely resolved group.
    largest = max(map(_coverage, groups))
    return max((g for g in groups if _coverage(g) >= .92 * largest), key=len)
