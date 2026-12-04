from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip('rclpy')
from std_msgs.msg import Header
from work_common.config import Config
from work_common.errors import ErrorCode
from work_common import geometry
from work_interfaces.srv import LocateHandDepth
from work_vision.cameras import Frame, FrameError
from work_vision.hand_depth import HandDepth, palm_xyz, wrist_transform


TABLE = 27.2
POSE = [450., -180., 320., 0., 180., 0.]
HAND_EYE = np.eye(4)
HAND_EYE[2, 3] = -180.
TRANSFORM = wrist_transform(POSE, HAND_EYE)
K = [400., 0., 100., 0., 400., 100., 0., 0., 1.]


def frame(zones=(), stamp_ns=1_100_000_000):
    height, width = 200, 200
    header = Header(frame_id='robot_view')
    header.stamp.sec, header.stamp.nanosec = divmod(stamp_ns, 10**9)
    depth = np.full((height, width), round(TRANSFORM[2, 3] - TABLE), dtype=np.uint16)
    for region, depth_mm in zones:
        depth[region] = depth_mm
    return Frame(np.zeros((height, width, 3), dtype=np.uint8), depth=depth, K=K, header=header)


def test_palm_xyz_uses_aligned_depth_near_top_view_xy():
    depth = 320
    uv = [90, 112]
    point = geometry.transform(TRANSFORM, geometry.deproject(*uv, depth, K))
    sample = frame([(np.s_[78:146, 54:126], depth)])
    np.testing.assert_allclose(palm_xyz(sample, point[:2], TRANSFORM, TABLE + 80, 236), point)


@pytest.mark.parametrize(('zones', 'reason'), [
    ([], 'no palm-sized'),
    ([(np.s_[70:132, 70:132], 430)], 'no palm-sized'),  # table tool below the hand band
    ([(np.s_[70:132, 96:105], 320)], 'no palm-sized'),  # thin feature
    ([(np.s_[68:132, 31:88], 320), (np.s_[68:132, 112:169], 320)], 'multiple depth candidates'),
    ([(np.s_[68:132, 65:135], 320), (np.s_[94:107, 94:107], 225)], 'obscured'),
])
def test_palm_xyz_rejects_ambiguous_and_unusable_depth(zones, reason):
    with pytest.raises(ValueError, match=reason):
        palm_xyz(frame(zones), POSE[:2], TRANSFORM, TABLE + 80, 236)


def test_wrist_transform_rejects_horizontal_camera():
    with pytest.raises(ValueError, match='must face down'):
        wrist_transform([*POSE[:3], 0., 90., 0.], HAND_EYE)


def locate_from(frames):
    def wait(view, after, timeout, depth):
        assert view == 'robot_view' and depth
        try:
            return next(frames)
        except StopIteration:
            raise FrameError(ErrorCode.NO_DEPTH, 'no more test frames') from None

    cfg = Config()
    cfg.cameras['top_view']['table_z_mm'] = TABLE
    vision = SimpleNamespace(
        cfg=cfg, geometry={'robot_view': SimpleNamespace(T_tcp_cam=HAND_EYE)},
        settle_s=.05, frame_timeout_s=1.,
        get_clock=lambda: SimpleNamespace(now=lambda: SimpleNamespace(nanoseconds=10**9)),
        hub=SimpleNamespace(wait=wait),
    )
    request = LocateHandDepth.Request(view_id='robot_view', job_id='handoff', xy_mm=POSE[:2], capture_posx=POSE)
    return HandDepth(vision).locate(request, LocateHandDepth.Response())


def test_depth_service_returns_latest_stable_point_and_stamp():
    frames = (frame([(np.s_[68:132, 68:132], 320)], stamp)
              for stamp in (1_100_000_000, 1_350_000_000, 1_600_000_000))
    result = locate_from(frames)

    assert result.success and result.origin == 'REAL'
    assert (result.stamp.sec, result.stamp.nanosec) == (1, 600_000_000)
    np.testing.assert_allclose(result.point_mm, [450., -180., 180.])


def test_depth_service_does_not_return_a_point_for_moving_hand():
    frames = (frame([(np.s_[68:132, 68:132], depth)], stamp)
              for stamp, depth in ((1_100_000_000, 320), (1_350_000_000, 300), (1_600_000_000, 320)))
    result = locate_from(frames)

    assert not result.success and result.error_code == ErrorCode.NO_DEPTH
    assert result.stamp.sec == result.stamp.nanosec == 0

# Near-depth handoff regression tests.
def test_near_depth_ignores_cutoff_pixels_outside_obstacle_radius():
    sample = frame([(np.s_[65:135, 65:135], 320),
                    (np.s_[90:110, 10:35], 250)])
    np.testing.assert_allclose(
        palm_xyz(sample, POSE[:2], TRANSFORM, TABLE + 80, 236),
        [450., -180., 180.])


def test_near_depth_prefers_supported_closer_surface():
    sample = frame([(np.s_[55:145, 45:155], 340),
                    (np.s_[60:140, 48:96], 300)])
    point = palm_xyz(sample, POSE[:2], TRANSFORM, TABLE + 80, 236)
    assert point[2] == pytest.approx(200.)


def test_near_depth_cutoff_is_not_an_obstacle_bypass():
    sample = frame([(np.s_[65:135, 65:135], 320),
                    (np.s_[95:105, 95:105], 250)])
    with pytest.raises(ValueError, match='obscured'):
        palm_xyz(sample, POSE[:2], TRANSFORM, TABLE + 80, 236)


def test_near_depth_rejects_cutoff_even_with_permissive_height_band():
    sample = frame([(np.s_[65:135, 65:135], 250)])
    with pytest.raises(ValueError, match='no palm-sized'):
        palm_xyz(sample, POSE[:2], TRANSFORM, TABLE + 80, 260)

