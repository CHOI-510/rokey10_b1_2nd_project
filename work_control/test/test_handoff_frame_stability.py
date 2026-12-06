import pytest

pytest.importorskip('rclpy')
from work_control.tasks.hand_frames import append_sample


def test_requires_three_samples_over_half_second():
    samples = []
    assert not append_sample(samples, 1_000_000_000, [0., 0., 0.])
    assert not append_sample(samples, 1_250_000_000, [2., 0., 0.])
    assert append_sample(samples, 1_500_000_000, [3., 0., 0.])


@pytest.mark.parametrize('stamp,point', [(1_100_000_000, [0., 0., 0.]),
                                         (2_500_000_001, [0., 0., 0.]),
                                         (1_400_000_000, [11., 0., 0.])])
def test_motion_gap_or_duplicate_resets(stamp, point):
    samples = [(1_000_000_000, (0., 0., 0.)), (1_100_000_000, (0., 0., 0.))]
    assert not append_sample(samples, stamp, point)
    assert len(samples) == 1
