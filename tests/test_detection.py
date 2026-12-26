import unittest

import cv2
import numpy as np

from app.main import detect_aac_holes


def grid(width, height, columns, rows, *, top=0, bottom=0, dashed_last=False):
    """Synthetic screenshot with a known cell center at every grid position."""
    image = np.full((height, width, 3), 255, np.uint8)
    dx, dy = width / columns, (height - top - bottom) / rows
    for row in range(rows):
        for col in range(columns):
            x0, x1 = round(dx * col) + 6, round(dx * (col + 1)) - 6
            y0, y1 = top + round(dy * row) + 6, top + round(dy * (row + 1)) - 6
            if dashed_last and row == rows - 1:
                for x in range(x0, x1, 16):
                    for y in (y0, y1):
                        cv2.line(image, (x, y), (min(x + 8, x1), y), (160,) * 3, 3)
                for y in range(y0, y1, 16):
                    for x in (x0, x1):
                        cv2.line(image, (x, y), (x, min(y + 8, y1)), (160,) * 3, 3)
            else:
                cv2.rectangle(image, (x0, y0), (x1, y1), (15,) * 3, 3)
    return image


class DetectionTests(unittest.TestCase):
    def test_large_buttons_and_dense_grids(self):
        for width, height, columns, rows in [
            (1200, 900, 2, 2),
            (1200, 900, 3, 2),
            (540, 1200, 2, 2),  # portrait phone
            (800, 1280, 4, 7),  # top-right cell also looks like a toolbar item
            (1280, 800, 12, 8),
            (800, 1280, 8, 16),
        ]:
            with self.subTest(size=(width, height), layout=(columns, rows)):
                holes, info = detect_aac_holes(grid(width, height, columns, rows))
                self.assertEqual(info["grid_holes"], columns * rows)
                self.assertEqual(len(holes), columns * rows)
                for index, hole in enumerate(holes):
                    row, col = divmod(index, columns)
                    self.assertAlmostEqual(hole["x"] + hole["w"] / 2, (col + 0.5) / columns, delta=1 / width)
                    self.assertAlmostEqual(hole["y"] + hole["h"] / 2, (row + 0.5) / rows, delta=1 / height)
                    self.assertGreater(hole["x"], col / columns)
                    self.assertLess(hole["x"] + hole["w"], (col + 1) / columns)
                    self.assertGreater(hole["y"], row / rows)
                    self.assertLess(hole["y"] + hole["h"], (row + 1) / rows)

    def test_first_row_does_not_replace_smaller_toolbar_button(self):
        image = grid(480, 960, 4, 8, top=110)
        cv2.rectangle(image, (384, 8), (436, 90), (0,) * 3, 3)
        holes, info = detect_aac_holes(image)
        self.assertEqual(info["grid_holes"], 32)
        self.assertEqual(len(holes), 33)
        self.assertLess(holes[0]["y"] + holes[0]["h"], 110 / 960)

    def test_toolbar_and_dashed_placeholders(self):
        image = grid(1200, 900, 4, 4, top=180, bottom=160, dashed_last=True)
        cv2.rectangle(image, (5, 5), (820, 125), (0,) * 3, 3)
        cv2.rectangle(image, (950, 5), (1195, 125), (0,) * 3, 3)
        holes, info = detect_aac_holes(image)
        self.assertTrue(info["dashed_placeholders_included"])
        self.assertEqual(info["grid_holes"], 16)
        self.assertEqual(len(holes), 18)
        for hole in holes[:2]:
            self.assertGreaterEqual(hole["y"] * 900, 0.018 * 1200)
            self.assertLess(hole["y"] + hole["h"], 0.2)
