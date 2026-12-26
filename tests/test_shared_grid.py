"""Regression cases for shared borders with embedded artwork, not user images."""
import cv2
import numpy as np
import pytest

from app.recognition import detect_aac_holes


def board(columns):
    image = np.full((1200, 1600, 3), 255, np.uint8)
    # A thin sentence strip with status text touching its top rail, and
    # several controls inside the strip. It should form just one opening.
    ink = (0, 0, 0)
    cv2.putText(image, '20:45', (16, 33), cv2.FONT_HERSHEY_SIMPLEX, 1, ink, 2)
    cv2.rectangle(image, (3, 34), (1596, 180), ink, 3)
    for x in (105, 1320, 1410, 1500):
        cv2.line(image, (x, 35), (x, 180), ink, 1)
    cv2.line(image, (1320, 107), (1410, 107), ink, 1)
    cv2.rectangle(image, (20, 204), (1580, 692), (80, 210, 253), -1)
    for y in (204, 692, 1180):
        cv2.line(image, (20, y), (1580, y), ink, 5)
    for x in range(20, 1581, 1560 // columns):
        cv2.line(image, (x, 204), (x, 1180), ink, 4 if x in (20, 1580) else 1)
    for row in (0, 1):
        for col in range(columns):
            x = round(20 + (col + .5) * 1560 / columns)
            y = 513 + 488 * row
            cv2.circle(image, (x, y), 177, ink, 12)
            cv2.rectangle(image, (x-50, y-75), (x+50, y+60), ink, -1)
    cv2.circle(image, (1600, 1200), 80, (20, 30, 210), -1)
    return image


@pytest.mark.parametrize("columns", [2, 3])
@pytest.mark.parametrize("width,quality", [(1600, None), (800, 75), (552, 65)])
def test_full_toolbar_and_connected_cells_after_resizing(columns, width, quality):
    image = cv2.resize(board(columns), (width, width * 3 // 4), interpolation=cv2.INTER_AREA)
    if quality:
        encoded = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, quality])[1]
        image = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    holes, info = detect_aac_holes(image)
    assert info["grid_holes"] == columns * 2
    assert info["toolbar_holes"] == 1
    assert info["dashed_holes"] == 0
    toolbar = holes[0]
    assert toolbar["w"] > .94
    assert toolbar["y"] > 34 / 1200
    assert toolbar["y"] + toolbar["h"] < 182 / 1200
    for i, h in enumerate(holes[1:]):
        row, col = divmod(i, columns)
        assert h["x"] + h["w"]/2 == pytest.approx((20 + (col+.5)*1560/columns)/1600, abs=2/width)
        assert h["y"] + h["h"]/2 == pytest.approx((204 + (row+.5)*488)/1200, abs=2/width)
        assert h["w"] > .86/columns
        assert h["h"] > .36
    assert (holes[2]["x"] - holes[1]["x"] - holes[1]["w"]) * 207.82 >= 3
    assert (holes[1+columns]["y"] - holes[1]["y"] - holes[1]["h"]) * 155.86 >= 3


def test_toolbar_by_itself_is_not_a_board():
    image = board(3)
    image[190:] = 255
    assert detect_aac_holes(image)[0] == []
