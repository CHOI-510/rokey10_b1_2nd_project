import unittest
import numpy as np
from work_hand.palm import palm_center, fingers_extended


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
