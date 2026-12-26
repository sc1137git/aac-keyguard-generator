import cv2
import numpy as np
import pytest

from app.buttons import find_buttons


def rectangles(image):
    h, w = image.shape[:2]
    return [(round(x*w), round(y*h), round(dx*w), round(dy*h))
            for x, y, dx, dy in find_buttons(image)]


def tile(image, x, y, w, h, colour):
    # Rounded tile with a dark, off-centre rectangular pictogram and a label.
    r = 15
    cv2.rectangle(image, (x+r, y), (x+w-r-1, y+h-1), colour, -1)
    cv2.rectangle(image, (x, y+r), (x+w-1, y+h-r-1), colour, -1)
    for cx in [x+r, x+w-r-1]:
        for cy in [y+r, y+h-r-1]:
            cv2.circle(image, (cx, cy), r, colour, -1)
    cv2.rectangle(image, (x+24, y+10), (x+w-25, y+h-65), (55, 45, 55), -1)
    cv2.putText(image, "AAC", (x+25, y+h-14), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)


@pytest.mark.parametrize("background", [255, 15])
def test_pastel_tiles_merged_and_missing_keys(background):
    image = np.full((820, 1120, 3), background, np.uint8)
    cv2.rectangle(image, (20, 8), (810, 78), (180,) * 3, -1)
    cv2.rectangle(image, (850, 8), (1080, 78), (50, 90, 180), -1)
    expected = []
    for row, spans in enumerate([[1, 1, 2, 1], [1, 1, 1, 1, 1], [2, 1, 1, 1]]):
        x = 14
        for col, span in enumerate(spans):
            if (row, col) != (1, 1):
                box = (x, 112 + 235 * row, 218 * span - 10, 220)
                tile(image, *box, [(244, 247, 246), (226, 249, 216)][col % 2])
                expected.append(box)
            x += span * 218
    assert rectangles(image) == expected


@pytest.mark.parametrize("line", [1, 5])
def test_shared_black_lines_and_symbols(line):
    image = np.full((600, 900, 3), 255, np.uint8)
    for y in range(100, 581, 160):
        cv2.line(image, (30, y), (870, y), (0,) * 3, line)
    for x in range(30, 871, 140):
        cv2.line(image, (x, 100), (x, 580), (0,) * 3, line)
    expected = []
    pad = (line + 1) // 2 if line == 1 else (line + 1) // 2 + 1
    for y in range(100, 580, 160):
        for x in range(30, 870, 140):
            cv2.circle(image, (x+80, y+70), 35, (40, 80, 200), -1)
            expected.append((x+pad, y+pad, 141-2*pad, 161-2*pad))
    assert rectangles(image) == expected


def test_one_pixel_outlines_with_no_toolbar_or_icon_duplicates():
    image = np.full((700, 900, 3), 255, np.uint8)
    expected = []
    for y in (120, 305, 493):
        for x in (40, 250, 460, 670):
            cv2.rectangle(image, (x, y), (x + 189, y + 169), (0,) * 3)
            cv2.rectangle(image, (x+38, y+20), (x+148, y+105), (0,) * 3, -1)
            expected.append((x, y, 190, 170))
    assert rectangles(image) == expected


def test_isolated_toolbar_is_not_a_grid():
    image = np.full((600, 900, 3), 255, np.uint8)
    for x in range(15, 890, 110):
        cv2.rectangle(image, (x, 10), (x + 92, 80), (10,) * 3)
    assert find_buttons(image) == []


@pytest.mark.parametrize("columns, rows", [(2, 1), (1, 5)])
def test_single_axis_boards(columns, rows):
    image = np.full((700, 900, 3), 255, np.uint8)
    expected = []
    dx, dy = 900 // columns, 700 // rows
    for i in range(rows):
        for j in range(columns):
            x, y = j * dx + 10, i * dy + 10
            cv2.rectangle(image, (x, y), (x + dx - 21, y + dy - 21), (80, 210, 155), -1)
            expected.append((x, y, dx - 20, dy - 20))
    assert rectangles(image) == expected


def test_faint_dark_tiles_without_rectangular_frames():
    image = np.full((480, 360, 3), 24, np.uint8)
    for row in range(4):
        for col in range(3):
            if row == 3 and col > 0:
                continue
            x, y = 5 + col * 118, 54 + row * 60
            cv2.rectangle(image, (x, y), (x+108, y+50), (31, 30, 31), -1)
            cv2.putText(image, "Talk", (x+27, y+28), cv2.FONT_HERSHEY_SIMPLEX, .6, (235,) * 3)
    measured = rectangles(image)
    assert len(measured) == 10
    for index, (x, y, w, h) in enumerate(measured):
        row, col = divmod(index, 3)
        assert x + w/2 == pytest.approx(59.5 + col * 118, abs=1)
        assert y + h/2 == pytest.approx(79.5 + row * 60, abs=1)


def test_pill_shaped_buttons():
    image = np.full((530, 640, 3), 255, np.uint8)
    expected = []
    for y in (90, 260, 430):
        for x in (110, 320, 530):
            cv2.line(image, (x - 16, y), (x + 16, y), (74, 188, 211), 140)
            expected.append((x - 86, y - 70, 173, 141))
    assert rectangles(image) == expected
