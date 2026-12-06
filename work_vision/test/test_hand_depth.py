from types import SimpleNamespace
from unittest.mock import Mock, patch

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


def locate_from(frames, detector='synthetic'):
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
    if detector == 'synthetic':
        detector = SimpleNamespace(detect=lambda image: [np.ones(image.shape[:2], dtype=bool)])
    return HandDepth(vision, palm_detector=detector).locate(request, LocateHandDepth.Response())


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


def palm_mask(region):
    mask = np.zeros((200, 200), dtype=bool)
    mask[region] = True
    return mask


def test_rgb_palm_ignores_nearby_foreground_outside_hand():
    sample = frame([(np.s_[60:140, 50:128], 320),
                    (np.s_[90:110, 132:145], 225)])
    # 이전 전역 검사는 손 영역 밖의 공구도 목표 중심 25mm 안에 들어오면 거부했다.
    with pytest.raises(ValueError, match='obscured'):
        palm_xyz(sample, POSE[:2], TRANSFORM, TABLE+80, 236)
    point = palm_xyz(sample, POSE[:2], TRANSFORM, TABLE+80, 236,
                     palm_masks=[palm_mask(np.s_[60:140, 50:128])])
    np.testing.assert_allclose(point, [450., -180., 180.])


def test_rgb_palm_excludes_other_palm_sized_depth_object():
    sample = frame([(np.s_[68:132, 31:88], 320), (np.s_[68:132, 112:169], 300)])
    point = palm_xyz(sample, POSE[:2], TRANSFORM, TABLE+80, 236,
                     palm_masks=[palm_mask(np.s_[68:132, 31:88])])
    assert point[2] == pytest.approx(180.)
    assert point[0] > POSE[0]


def test_rgb_palm_keeps_foreground_check_inside_hand():
    sample = frame([(np.s_[65:135, 65:135], 320),
                    (np.s_[95:105, 95:105], 225)])
    with pytest.raises(ValueError, match='obscured'):
        palm_xyz(sample, POSE[:2], TRANSFORM, TABLE+80, 236,
                 palm_masks=[palm_mask(np.s_[65:135, 65:135])])


@pytest.mark.parametrize('foreground', ['single_pixel', 'thin_ring'])
def test_rgb_palm_accepts_supported_palm_behind_sparse_foreground(foreground):
    sample = frame([(np.s_[50:150, 50:150], 320)])
    if foreground == 'single_pixel':
        sample.depth[100, 100] = 225
    else:
        y, x = np.indices(sample.depth.shape)
        radius_sq = (x - 103)**2 + (y - 100)**2
        rim = (radius_sq >= 13**2) & (radius_sq <= 16**2)
        sample.depth[rim] = 225

    point = palm_xyz(sample, POSE[:2], TRANSFORM, TABLE + 80, 236,
                     palm_masks=[palm_mask(np.s_[50:150, 50:150])])
    assert point[2] == pytest.approx(180.)


def test_rgb_palm_rejects_ring_without_supported_palm_depth():
    sample = frame()
    y, x = np.indices(sample.depth.shape)
    radius_sq = (x - 103)**2 + (y - 100)**2
    sample.depth[(radius_sq >= 13**2) & (radius_sq <= 16**2)] = 225
    with pytest.raises(ValueError, match='no palm-sized'):
        palm_xyz(sample, POSE[:2], TRANSFORM, TABLE + 80, 236,
                 palm_masks=[palm_mask(np.s_[65:135, 65:135])])


def test_rgb_palm_missing_never_falls_back_to_depth_only():
    sample = frame([(np.s_[65:135, 65:135], 320)])
    with pytest.raises(ValueError, match='no RGB palm'):
        palm_xyz(sample, POSE[:2], TRANSFORM, TABLE+80, 236, palm_masks=[])


def test_rgb_palm_without_depth_does_not_choose_background():
    sample = frame([(np.s_[65:135, 65:135], 320)])
    sample.depth[65:135, 65:135] = 0
    with pytest.raises(ValueError, match='no RGB palm'):
        palm_xyz(sample, POSE[:2], TRANSFORM, TABLE+80, 236,
                 palm_masks=[palm_mask(np.s_[65:135, 65:135])])


def test_two_rgb_palms_near_target_are_ambiguous():
    sample = frame([(np.s_[68:132, 31:88], 320), (np.s_[68:132, 112:169], 320)])
    with pytest.raises(ValueError, match='multiple RGB palm'):
        palm_xyz(sample, POSE[:2], TRANSFORM, TABLE+80, 236,
                 palm_masks=[palm_mask(np.s_[68:132, 31:88]), palm_mask(np.s_[68:132, 112:169])])


@pytest.mark.parametrize('mask', [np.ones((20, 20), dtype=bool), np.ones((200, 200), dtype=np.uint8)])
def test_rgb_mask_requires_alignment_and_boolean_values(mask):
    with pytest.raises(ValueError, match='aligned RGB palm mask'):
        palm_xyz(frame(), POSE[:2], TRANSFORM, TABLE+80, 236, palm_masks=[mask])


def test_rgb_depth_service_samples_same_frame_and_preserves_stamp():
    images = []
    mask = palm_mask(np.s_[60:140, 50:128])
    def detect(image):
        images.append(image)
        return [mask]
    samples = [frame([(np.s_[60:140, 50:128], 320), (np.s_[90:110, 132:145], 225)], stamp)
               for stamp in (1_100_000_000, 1_350_000_000, 1_600_000_000)]
    result = locate_from(iter(samples), SimpleNamespace(detect=detect))
    assert result.success
    assert all(image is sample.color for image, sample in zip(images, samples))
    assert len(images) == 3
    assert (result.stamp.sec, result.stamp.nanosec) == (1, 600_000_000)
    np.testing.assert_allclose(result.point_mm, [450., -180., 180.])


def test_rgb_initialization_failure_is_reported_without_depth_fallback():
    with patch('work_vision.hand_depth.RgbPalmDetector', side_effect=ImportError('mediapipe 없음')):
        result = locate_from(iter(()), None)
    assert not result.success
    assert result.error_code == ErrorCode.NOT_IMPLEMENTED
    assert 'mediapipe' in result.reason


def test_rgb_inference_failure_is_not_no_hand():
    detector = Mock()
    detector.detect.side_effect = RuntimeError('추론 오류')
    result = locate_from(iter([frame()]), detector)
    assert not result.success
    assert result.error_code == ErrorCode.INTERNAL


def test_rgb_service_no_hand_returns_no_depth():
    result = locate_from(iter([frame()]), SimpleNamespace(detect=lambda image: []))
    assert not result.success
    assert result.error_code == ErrorCode.NO_DEPTH

