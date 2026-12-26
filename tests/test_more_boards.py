"""Synthetic AAC layouts. No user data, logos, or third-party images."""
from itertools import combinations

import cv2
import numpy as np
import pytest

from app.recognition import detect_aac_holes


def detect(image, *, keys, top=0, bottom=0, side=0):
    holes, info = detect_aac_holes(image)
    assert info["grid_holes"] == keys
    assert info["toolbar_holes"] == top
    assert info["bottom_holes"] == bottom
    assert info["side_holes"] == side
    assert len(holes) == keys + top + bottom + side
    h, w = image.shape[:2]
    boxes = [(b["x"]*w, b["y"]*h, (b["x"]+b["w"])*w, (b["y"]+b["h"])*h) for b in holes]
    for x, y, r, b in boxes:
        assert 0 < x < r < w and 0 < y < b < h
    for a, b in combinations(boxes, 2):
        assert a[0] > b[2] or a[2] < b[0] or a[1] > b[3] or a[3] < b[1]
    return boxes


def inside(box, x, y):
    return box[0] < x < box[2] and box[1] < y < box[3]


@pytest.mark.parametrize("paper,stroke,columns", [(250, 15, 8), (40, 36, 10)])
def test_shared_grid_without_outer_frame(paper, stroke, columns):
    image = np.full((600, 800, 3), paper, np.uint8)
    # Four rows of symbols with shared, low-contrast dividers only on the inside.
    pitch = 800 // columns
    image[60:, pitch::pitch] = stroke
    image[195::135] = stroke
    for x in range(pitch // 2, 800, pitch):
        for y in range(127, 600, 135):
            cv2.circle(image, (x, y), 15, (120, 160, 200), -1)
    for x in (20, 170, 260, 565, 710):
        cv2.rectangle(image, (x, 14), (x+63, 46), (105,)*3, -1)
    boxes = detect(image, keys=4*columns, top=1)
    assert inside(boxes[0], 50, 30) and inside(boxes[0], 735, 30)
    for i, (x, y, r, b) in enumerate(boxes[1:]):
        row, col = divmod(i, columns)
        assert (x+r)/2 == pytest.approx((col+.5)*pitch, abs=1)
        assert (y+b)/2 == pytest.approx(60 + (row+.5)*135, abs=1)


def cards(rows=3, missing=0):
    image = np.full((800, 600, 3), 250, np.uint8)
    for i in range(3 * rows - missing):
        row, col = divmod(i, 3)
        x, y = 15 + col*192, 95 + row*185
        cv2.rectangle(image, (x, y), (x+180, y+170), (80,)*3, 2)
    return image


def test_detached_bottom_button_and_short_volume_hint():
    image = cards(rows=2, missing=1)
    cv2.rectangle(image, (9, 48), (590, 81), (30, 152, 240), -1)
    cv2.rectangle(image, (9, 715), (590, 771), (10, 10, 215), -1)
    cv2.putText(image, "CALL", (255, 755), cv2.FONT_HERSHEY_SIMPLEX, 1, (255,)*3, 2)
    cv2.line(image, (200, 790), (400, 790), (0,)*3, 2)
    boxes = detect(image, keys=5, bottom=1)
    assert inside(boxes[-1], 300, 750)
    assert not any(inside(b, 300, 790) or inside(b, 300, 65) for b in boxes)
    assert not any(inside(b, 490, 370) for b in boxes)


def test_distinct_page_tabs_remain_separate():
    image = cards()
    for x in (15, 207, 399):
        for y in (22, 720):
            cv2.rectangle(image, (x, y), (x+180, y+42), (165,)*3, 2)
    boxes = detect(image, keys=9, top=3, bottom=3)
    for col in range(3):
        assert inside(boxes[col], 105+192*col, 45)
        assert inside(boxes[-3+col], 105+192*col, 740)


def test_sentence_controls_and_footer_navigation():
    image = cards(missing=1)
    # Faint separated row with a long sentence field and three commands.
    for left, right in ((6, 362), (369, 440), (446, 516), (522, 594)):
        cv2.rectangle(image, (left, 30), (right, 68), (227,)*3, 2)
    for x in (12, 103, 510):
        cv2.rectangle(image, (x, 662), (x+72, 699), (186,)*3, 1)
    cv2.rectangle(image, (7, 713), (592, 778), (130,)*3, 2)
    cv2.putText(image, "ABC", (25, 758), cv2.FONT_HERSHEY_SIMPLEX, 1, (35,)*3, 2)
    boxes = detect(image, keys=8, top=1, bottom=4)
    assert all(inside(boxes[0], x, 45) for x in (80, 400, 480, 550))
    assert all(any(inside(b, x, y) for b in boxes[-4:]) for x, y in
               [(48, 680), (139, 680), (546, 680), (65, 750)])


@pytest.mark.parametrize("mirror", [False, True])
def test_sentence_strip_reaches_stacked_commands_but_not_side_icons(mirror):
    image = np.full((600, 800, 3), 255, np.uint8)
    for y in (190, 325, 460):
        for x in (12, 184, 356, 528):
            cv2.rectangle(image, (x, y), (x+157, y+121), (0,)*3, 2)
    for x in (10, 135, 260, 385):
        cv2.rectangle(image, (x, 68), (x+115, 155), (0,)*3, 2)
    for y in (60, 164):
        cv2.line(image, (0, y), (710, y), (233,)*3, 1)
    for y in (87, 132):
        cv2.circle(image, (673, y), 12, (0, 0, 220), 2)
    for y in range(50, 600, 100):
        cv2.circle(image, (755, y), 19, (0, 0, 220), 2)
    if mirror:
        image = cv2.flip(image, 1)
    boxes = detect(image, keys=12, top=1, side=6)
    assert all(inside(boxes[0], 126 if mirror else 673, y) for y in (87, 132))
    for box, y in zip(boxes[-6:], range(50, 600, 100)):
        assert inside(box, 44 if mirror else 755, y)
