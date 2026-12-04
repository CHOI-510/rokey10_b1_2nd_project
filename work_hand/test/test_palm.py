import unittest
import numpy as np
from work_hand.palm import palm_center, fingers_extended, classify_gesture


class PalmTests(unittest.TestCase):
    def test_five_landmarks(self):
        p = np.zeros((21, 2))
        p[[0, 5, 9, 13, 17]] = [[100, 100], [110, 100], [120, 100], [130, 100], [140, 100]]
        self.assertEqual(palm_center(p, 640, 480), (120., 100.))

    def test_invalid_shape(self):
        self.assertIsNone(palm_center(np.zeros((20, 2)), 640, 480))

    def test_nonfinite(self):
        p = np.ones((21, 2)); p[0, 0] = np.nan
        self.assertIsNone(palm_center(p, 640, 480))

    def test_outside(self):
        self.assertIsNone(palm_center(np.full((21, 2), 800.), 640, 480))

    def test_degenerate_fingers(self):
        self.assertFalse(fingers_extended(np.zeros((21, 2))))

    def test_gestures(self):
        points = np.zeros((21, 2))
        points[0] = [0, 0]
        for mcp, pip, tip in ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20)):
            points[mcp], points[pip], points[tip] = [0, 10], [0, 15], [0, 25]
        self.assertEqual(classify_gesture(points), 'open')
        points[8] = [0, 12]
        self.assertEqual(classify_gesture(points), 'unknown')
        for tip in (8, 12, 16, 20):
            points[tip] = [0, 8]
        self.assertEqual(classify_gesture(points), 'closed')

    def test_invalid_gesture_is_unknown(self):
        for points in (np.zeros((21, 2)), np.zeros((20, 2)), np.full((21, 2), np.nan)):
            self.assertEqual(classify_gesture(points), 'unknown')
