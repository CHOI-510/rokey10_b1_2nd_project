from types import SimpleNamespace

import cv2
import numpy as np
import pytest

pytest.importorskip('rclpy')
from std_msgs.msg import Header
from sensor_msgs.msg import CompressedImage
from work_common.config import Config
from work_common.errors import ErrorCode
from work_common import geometry
from work_interfaces.srv import CaptureHandFrame, MeasureHandFrame, LocateHandDepth
from work_vision.cameras import Frame
from work_vision.hand_depth import palm_xyz, wrist_transform
from work_vision.hand_frames import HandFrames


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


def capture_sample(sample):
    clock = SimpleNamespace(nanoseconds=1_000_000_000)
    def wait(view, after, timeout, depth):
        assert view == 'robot_view' and depth
        clock.nanoseconds = 1_200_000_000
        return sample
    cfg = Config()
    cfg.cameras['top_view']['table_z_mm'] = TABLE
    vision = SimpleNamespace(
        cfg=cfg, geometry={'robot_view': SimpleNamespace(T_tcp_cam=HAND_EYE)},
        settle_s=.05, frame_timeout_s=1.,
        get_clock=lambda: SimpleNamespace(now=lambda: clock),
        hub=SimpleNamespace(wait=wait),
        tool_det=SimpleNamespace(ready=True, run=lambda image: []),
    )
    service = HandFrames(vision)
    result = service.capture(CaptureHandFrame.Request(view_id='robot_view', job_id='handoff'),
                             CaptureHandFrame.Response())
    assert result.success
    return service, result, clock


def measure_request(picture, masks):
    return MeasureHandFrame.Request(view_id='robot_view', job_id='handoff',
                                    frame_token=picture.frame_token, stamp=picture.image.header.stamp,
                                    xy_mm=POSE[:2], capture_posx=POSE, palm_status=int(bool(masks)),
                                    center_uv=[100., 100.], palm_masks=masks)


def mask_message(picture, mask):
    ok, png = cv2.imencode('.png', mask.astype(np.uint8)*255)
    assert ok
    return CompressedImage(header=picture.image.header, format='png', data=png.tobytes())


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


def test_rgb_palm_skips_held_tool_layer_above_the_hand():
    # 손 위(카메라 쪽)에 공구가 있다: 가장 높은 면과 그 아래 15 mm 는 건너뛰고 손바닥 면을 잰다.
    sample = frame([(np.s_[50:150, 50:150], 320),
                    (np.s_[92:108, 92:108], 225)])
    point = palm_xyz(sample, POSE[:2], TRANSFORM, TABLE+80, 236,
                     palm_masks=[palm_mask(np.s_[50:150, 50:150])])
    assert point[2] == pytest.approx(180.)                       # 공구(z 275)가 아니라 손바닥 높이
    assert np.hypot(point[0] - POSE[0], point[1] - POSE[1]) < 30.   # 공구에 가려진 곳 바로 옆 손바닥 점


def test_rgb_palm_keeps_top_surface_when_no_second_layer():
    # 면이 하나뿐이면 (공구가 안 보임) 손바닥 윗부분을 잘라 내지 않는다.
    sample = frame([(np.s_[60:140, 60:140], 320)])
    point = palm_xyz(sample, POSE[:2], TRANSFORM, TABLE+80, 236,
                     palm_masks=[palm_mask(np.s_[60:140, 60:140])])
    np.testing.assert_allclose(point, [450., -180., 180.])


def test_rgb_palm_tool_only_still_fails():
    # 공구 아래에 손바닥 면이 없으면 공구 깊이를 손으로 쓰지 않는다.
    sample = frame([(np.s_[60:140, 60:140], 225)])
    with pytest.raises(ValueError):
        palm_xyz(sample, POSE[:2], TRANSFORM, TABLE+80, 236,
                 palm_masks=[palm_mask(np.s_[60:140, 60:140])])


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


def test_cached_rgb_depth_and_mask_use_same_frame_and_stamp():
    sample = frame([(np.s_[60:140, 50:128], 320), (np.s_[90:110, 132:145], 225)])
    service, picture, _ = capture_sample(sample)
    decoded = cv2.imdecode(np.frombuffer(bytes(picture.image.data), np.uint8), cv2.IMREAD_COLOR)
    np.testing.assert_array_equal(decoded, sample.color)
    mask = mask_message(picture, palm_mask(np.s_[60:140, 50:128]))
    req = measure_request(picture, [mask])
    result = service.measure(req, MeasureHandFrame.Response())
    assert result.success and result.valid and result.origin == 'REAL'
    assert result.stamp == picture.image.header.stamp
    np.testing.assert_allclose(result.point_mm, [450., -180., 180.])
    replay = service.measure(req, MeasureHandFrame.Response())
    assert not replay.success and replay.error_code == ErrorCode.STALE_FRAME


@pytest.mark.parametrize('failure', ['wrong_job', 'wrong_token', 'wrong_stamp', 'expired'])
def test_cached_frame_rejects_mismatch_or_expiry(failure):
    service, picture, clock = capture_sample(frame())
    req = measure_request(picture, [])
    if failure == 'wrong_job':
        req.job_id = 'other'
    elif failure == 'wrong_token':
        req.frame_token = 'other'
    elif failure == 'wrong_stamp':
        req.stamp.sec += 1
    else:
        clock.nanoseconds += 2_000_000_000
    result = service.measure(req, MeasureHandFrame.Response())
    assert not result.success and result.error_code == ErrorCode.STALE_FRAME


def test_empty_masks_do_not_fall_back_to_depth_only():
    service, picture, _ = capture_sample(frame([(np.s_[65:135, 65:135], 320)]))
    result = service.measure(measure_request(picture, []), MeasureHandFrame.Response())
    assert result.success and not result.valid
    assert 'PALM_NOT_DETECTED' in result.reason
    final = service.locate(LocateHandDepth.Request(view_id='robot_view', job_id='handoff',
                           xy_mm=POSE[:2], capture_posx=POSE), LocateHandDepth.Response())
    assert not final.success and final.error_code == ErrorCode.NO_DEPTH
    assert 'PALM_NOT_DETECTED' in final.reason


def test_bad_mask_shape_is_protocol_error():
    service, picture, _ = capture_sample(frame())
    mask = mask_message(picture, np.ones((20, 20), dtype=bool))
    result = service.measure(measure_request(picture, [mask]), MeasureHandFrame.Response())
    assert not result.success and result.error_code == ErrorCode.INVALID_REQUEST
