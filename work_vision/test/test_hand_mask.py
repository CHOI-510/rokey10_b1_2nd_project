import numpy as np
import pytest

from work_vision.hand_mask import palm_polygon


def landmarks():
    points = np.zeros((21, 2))
    points[[0, 5, 9, 13, 17]] = [[100, 140], [60, 70], [85, 60], [115, 60], [140, 75]]
    return points


def test_polygon_contains_palm_and_excludes_fingers_and_background():
    mask = palm_polygon(landmarks(), (200, 200))
    assert mask.dtype == np.bool_
    assert mask[100, 100]
    assert not mask[20, 100]
    assert not mask[100, 190]


@pytest.mark.parametrize('points', [np.zeros((20, 2)), np.full((21, 2), np.nan), np.ones((21, 2))])
def test_invalid_or_degenerate_landmarks_are_rejected(points):
    with pytest.raises(ValueError):
        palm_polygon(points, (200, 200))


def test_clipped_palm_is_not_silently_used():
    points = landmarks()
    points[5] = [-1, 70]
    with pytest.raises(ValueError, match='경계'):
        palm_polygon(points, (200, 200))
