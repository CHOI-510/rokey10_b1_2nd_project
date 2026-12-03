import unittest
from types import SimpleNamespace as NS
import numpy as np
from work_vision.coarse_detection import coarse_center, coarse_point


class CoarseTests(unittest.TestCase):
    def test_fragmented_mask(self):
        mask = np.zeros((100, 120), bool)
        mask[20:30, 20:40] = True
        mask[60:70, 20:40] = True
        np.testing.assert_allclose(coarse_center(mask, mask.shape), [29.5, 44.5])

    def test_no_pca_for_square(self):
        mask = np.zeros((100, 100), bool)
        mask[20:40, 20:40] = True
        np.testing.assert_allclose(coarse_center(mask, mask.shape), [29.5, 29.5])

    def test_project(self):
        mask = np.zeros((100, 100), bool)
        mask[20:40, 30:50] = True
        det = NS(mask=mask, confidence=.9)
        frame = NS(color=np.zeros((100, 100, 3)))
        geo = NS(needs_depth=False, plane_projector=lambda d,f: lambda uv: [2*uv[0], -uv[1], 27.2])
        self.assertEqual(coarse_point(det, frame, geo), [79., -29.5, 27.2])

    def test_small_empty(self):
        with self.assertRaises(ValueError):
            coarse_center(np.zeros((100, 100), bool), (100, 100))

    def test_border(self):
        mask = np.zeros((100, 100), bool)
        mask[:10, 20:40] = True
        with self.assertRaises(ValueError):
            coarse_center(mask, mask.shape)

    def test_invalid_shape(self):
        with self.assertRaises(ValueError):
            coarse_center(np.ones((10, 10), bool), (20, 20))

    def test_nonfinite_projection(self):
        mask = np.zeros((100,100), bool); mask[20:40,20:40] = True
        geo = NS(needs_depth=False, plane_projector=lambda d,f: lambda uv: [float('nan'), 0, 27.2])
        with self.assertRaises(ValueError):
            coarse_point(NS(mask=mask,confidence=.9), NS(color=np.zeros((100,100,3))),geo)
