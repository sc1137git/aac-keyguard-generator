"""An optional software keyboard is separate from AAC message and vocabulary keys."""
import numpy as np

from app.recognition import _keyboard_board


def keyboard_layout():
    image = np.full((600, 800, 3), 255, np.uint8)
    image[32:232, 100::100] = 20
    image[32:232:50] = 20
    field = (.3, .39, .4, .14)
    space = (.23, .9, .55, .08)
    letters = [(.01 + x*.1, .56 + y*.11, .08, .08) for y in range(3) for x in range(10)]
    return image, [field, *letters, space]


def test_message_strip_is_below_grid_and_keys_are_separate():
    image, boxes = keyboard_layout()
    holes, info = _keyboard_board(image, boxes)
    assert info['grid_holes'] == 32
    assert info['toolbar_holes'] == 1
    assert info['keyboard_holes'] == 31
    assert len(holes) == 64
    strip = holes[0]
    assert strip['y'] > max(b['y'] + b['h'] for b in holes[1:33])
    assert strip['y'] + strip['h'] < min(b['y'] for b in holes[33:])
    assert strip['x'] < .05 and strip['w'] > .9


def test_spacebar_or_dense_grid_alone_are_not_keyboard_evidence():
    image, boxes = keyboard_layout()
    assert _keyboard_board(image, boxes[:-1]) is None
    assert _keyboard_board(image, boxes[1:]) is None
    assert _keyboard_board(image, boxes[-6:]) is None
    assert _keyboard_board(np.zeros_like(image), boxes) is None
