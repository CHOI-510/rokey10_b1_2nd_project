import threading
import time
from types import SimpleNamespace as NS

import numpy as np
import pytest

pytest.importorskip('rclpy')
from rclpy.serialization import deserialize_message, serialize_message  # noqa: E402
from sensor_msgs.msg import Image  # noqa: E402
from work_common.errors import ErrorCode  # noqa: E402
from work_interfaces.msg import HookState  # noqa: E402
from work_vision.board import hook_state  # noqa: E402
from work_vision.cameras import CameraHub, FrameError  # noqa: E402
from work_vision.data import AxisResult, Detection  # noqa: E402
from work_vision.geometry import DepthGeometry, HomographyGeometry, to_target  # noqa: E402
from work_vision.vision_node import Detector, VisionNode, analyze  # noqa: E402
from work_interfaces.srv import CaptureImage, InspectBoard, LocateHang, LocateTools  # noqa: E402
from work_common.config import Config  # noqa: E402

ROI = [100, 100, 200, 200]
HOOK_POS = [790.0, -150.0, 420.0]


def det(name, y0, y1, x0, x1):
    m = np.zeros((480, 640), bool)
    m[y0:y1, x0:x1] = True
    return Detection(name, 0.9, m)


# ---------------- 후크
SMALL, BIG = det('cutter', 110, 150, 110, 130), det('hammer', 100, 300, 180, 260)


@pytest.mark.parametrize('dets, expected', [
    ([], (False, '')),
    ([SMALL], (True, 'cutter')),
    ([SMALL, BIG], (True, 'cutter')),                                  # 옆 공구가 더 많이 겹쳐도
    ([BIG], (True, '')),                                               # 옆 공구가 가리면 빈 후크가 아님
    ([SMALL, det('wrench', 150, 190, 110, 130)], (True, '')),          # 두 종류면 모름
    ([det('loop', 110, 120, 110, 120)], (True, ''))])                  # 고리만 보여도 빈 후크가 아님
def test_hook_state_and_serialization(dets, expected):
    occupied, class_id, conf = hook_state(ROI, dets, 'loop')
    assert (occupied, class_id) == expected
    msg = HookState(hook_id='H01', occupied=occupied, class_id=class_id, confidence=conf)
    assert deserialize_message(serialize_message(msg), HookState).occupied == occupied


def test_board_point_is_fixed_hook_position(vision):
    """후크 위치는 board.yaml 고정값. side_view 는 점유·종류만 본다."""
    vision.dets = []
    empty = vision.inspect_board(InspectBoard.Request(view_id='side_view'), InspectBoard.Response()).hooks[0]
    assert not empty.occupied and empty.has_point and list(empty.point_mm) == HOOK_POS
    vision.dets = [det('hammer', 100, 300, 180, 260)]                         # 옆 공구가 가림 -> 종류 모름
    blocked = vision.inspect_board(InspectBoard.Request(view_id='side_view'), InspectBoard.Response()).hooks[0]
    assert blocked.occupied and blocked.class_id == '' and not blocked.has_point
    vision.cfg.load('board')['hooks']['H01'] = None                          # 위치를 아직 안 잼
    vision.dets = []
    unset = vision.inspect_board(InspectBoard.Request(view_id='side_view'), InspectBoard.Response()).hooks[0]
    assert not unset.has_point


# ---------------- 좌표
# 기존 테스트 보존: class_id 전달 및 망치 형상 반영
# def _tool():
#     d = det('hammer', 200, 220, 200, 400)
#     d.mask[190:230, 200:250] = True
#     return d, analyze(d.mask, 'wide', None)

def _hammer(x=110, y=120, scale=1):
    """손잡이가 왼쪽인 합성 망치; 기본값은 기존 후크 ROI 내부."""
    m = np.zeros((480, 640), bool)
    m[y-6*scale:y+6*scale, x:x+80*scale] = True
    m[y-14*scale:y+14*scale, x+65*scale:x+80*scale] = True
    return Detection('hammer', 0.9, m)


def _tool():
    d = _hammer(x=200, y=210, scale=2)
    return d, analyze(d.mask, 'narrow', None, class_id=d.class_id)


def _locate(geo, d, ax, frame, tool):
    return to_target(d, ax, geo.projector(d, frame, tool), tool.get('grasp_offset_mm'))


def _frame(depth):
    return NS(capture_posx=[400, 0, 500, 0, 180, 0], K=[600, 0, 320, 0, 600, 240, 0, 0, 1],
              depth=np.full((480, 640), depth, np.uint16), depth_scale_m=0.001)


def _table_depth(cfg, mask, tool_mm=20.0, cam_z_mm=500.0):
    """아래를 보는 손목 촬영(카메라 z = cam_z_mm, _frame 자세)의 합성 depth:
    작업대 면(cameras.yaml top_view.table_z_mm) + 마스크 자리만 tool_mm 솟은 공구.
    화면 전체 500 이면 높이 0 = 작업대 아래라 V3 가드(table_overlap)가 depth 를 전부 버린다."""
    table_z = float(cfg.cameras['top_view']['table_z_mm'])
    depth = np.full((480, 640), round(cam_z_mm - table_z), np.uint16)
    depth[mask] = round(cam_z_mm - table_z - tool_mm)
    return depth


def test_no_depth_is_error_not_nan():
    d, ax = _tool()
    with pytest.raises(ValueError):
        _locate(DepthGeometry(np.eye(4)), d, ax, _frame(0), {})
    assert np.all(np.isfinite(_locate(DepthGeometry(np.eye(4)), d, ax, _frame(500), {}).point_mm))


def test_grasp_offset_from_handle_end():
    d, ax = _tool()
    geo = HomographyGeometry(np.eye(3), 10.0)                          # 1px = 1mm
    t = _locate(geo, d, ax, None, {'grasp_offset_mm': 30})
    assert abs(np.linalg.norm(np.array(t.point_mm[:2]) - ax.handle_end) - 30) < 1e-6
    assert t.point_mm[2] == 10.0                                       # z 는 작업대 윗면 (잡는 높이는 로봇)
    with pytest.raises(ValueError):
        _locate(geo, d, ax, None, {'grasp_offset_mm': 9999})



def test_null_grasp_offset_preserves_pca_grasp():
    d, ax = _tool()
    geo = HomographyGeometry(np.eye(3), 10.0)
    t = _locate(geo, d, ax, None, {'grasp_offset_mm': None})
    np.testing.assert_allclose(t.point_mm[:2], ax.grasp)
    assert t.point_mm[2] == 10.0


# ---------------- 프레임
def image(ns, depth=False, frame_id='cam'):
    msg = Image(height=2, width=2, encoding='16UC1' if depth else 'bgr8', data=bytes(8 if depth else 12))
    msg.header.frame_id, msg.header.stamp.nanosec = frame_id, ns
    return msg


@pytest.fixture
def hub():
    cbs = {}
    node = NS(create_subscription=lambda typ, topic, cb, qos: cbs.__setitem__(topic, cb))
    h = CameraHub(node, {'v': {'color': 'c', 'depth': 'd', 'camera_info': 'k'}})
    h.put = lambda topic, msg: cbs[topic](msg)
    h.put('k', NS(k=[1.0] * 9))
    return h


def error(h, after, depth=True):
    with pytest.raises(FrameError) as e:
        h.wait('v', after, 0.02, depth)
    return e.value.code


def test_frame_must_be_new_and_paired(hub):
    assert error(hub, 0) == ErrorCode.NO_FRAME
    hub.put('c', image(10))
    hub.put('d', image(10, True))
    assert error(hub, 20) == ErrorCode.STALE_FRAME
    hub.put('c', image(30))
    assert error(hub, 20) == ErrorCode.NO_DEPTH                        # 시각이 다른 depth 는 쓰지 않음
    assert hub.wait('v', 20, 0.02).depth is None
    hub.put('d', image(30, True))
    assert hub.wait('v', 20, 0.02, True).depth is not None
    hub.put('c', image(40))
    hub.put('d', image(40, True, 'depth_cam'))                         # align_depth: false
    assert error(hub, 35) == ErrorCode.NO_DEPTH


def test_wait_returns_when_frame_arrives(hub):
    threading.Timer(0.05, lambda: hub.put('c', image(50))).start()
    t0 = time.monotonic()
    assert hub.wait('v', 40, 2.0).color.shape == (2, 2, 3) and time.monotonic() - t0 < 1.0


# ---------------- 서비스: 카메라 3대 모두
@pytest.fixture
def vision():
    n = VisionNode.__new__(VisionNode)                                 # ROS 통신 없이 로직만
    n.cfg = Config()

    # Synthetic area reference for the 500 mm test camera pose, never production values.
    area = int(_hammer().mask.sum())
    n.cfg.load('cameras')['table_overlap'] = dict(mode='guard', settings=dict(
        capture_height_mm=500.0-float(n.cfg.cameras['top_view']['table_z_mm']),
        reference_k=[600.,600.,320.,240.],
        reference_areas={key: dict(median_px=area, low_px=area*.95, high_px=area*1.05) for key in n.cfg.tools}))

    # Synthetic calibration for Hang V4 tests only.
    n.cfg.load('cameras')['hang'] = dict(
        validated=True,
        rectified_rgb=True,
        image_size_wh=[640, 480],
        ring_plane_tcp=dict(
            point_mm=[0.0, 0.0, 100.0],
            normal=[0.0, 0.0, 1.0],
        ),
        pin=dict(protrusion_mm=100.0),
        board=dict(normal_base=[0.0, 0.0, -1.0]),
    )
    n.cfg.control['tidy']['pin_match_mm'] = 60.0
    for v in n.cfg.cameras.values():
        v['hook_rois'] = {'H01': ROI}
    # n.dets = [det('hammer', 110, 130, 110, 190)]  # 기존 대칭 직사각형
    n.dets = [_hammer()]
    n.tool_det = NS(ready=True, run=lambda bgr: [Detection(d.class_id, d.confidence, d.mask.copy()) for d in n.dets])
    yy, xx = np.indices((480, 640))
    ring = Detection(
        'ring', 0.9,
        (xx - 315)**2 + (yy - 315)**2 <= 12**2
    )
    n.hang_dets = [
        ring,
        det('pin', 200, 215, 315, 326),
        det('pin', 200, 215, 40, 51),
    ]
    n.hang_det = NS(ready=True, run=lambda bgr: [Detection(d.class_id, d.confidence, d.mask.copy())
                                                 for d in n.hang_dets])
    flat = HomographyGeometry(np.eye(3), 10.0)
    n.geometry = {'top_view': flat, 'side_view': flat, 'robot_view': DepthGeometry(np.eye(4))}
    n.cfg.load('board')['hooks']['H01'] = list(HOOK_POS)                 # board.yaml 고정 위치
    n.depth_asked = []
    n.depth_image = None                                               # 테스트가 정하면 그 depth 를 씀

    def frame(view, depth=False):
        n.depth_asked.append(depth)
        f = _frame(500)
        if n.depth_image is not None:
            f.depth = n.depth_image.copy()
        f.color, f.header = np.zeros((480, 640, 3), np.uint8), image(7).header
        return f
    n._frame, n.event, n.now_msg = frame, (lambda *a, **k: None), (lambda: image(1).header.stamp)
    # Side Board V2 synthetic camera
    n.settle_s = 0.0
    n.frame_timeout_s = 1.5
    n.get_clock = lambda: NS(
        now=lambda: NS(nanoseconds=0)
    )

    def wait(view, after, timeout, depth=False):
        f = frame(view, depth)
        stamp = max(1, int(after))
        f.header.stamp.sec = stamp // 10**9
        f.header.stamp.nanosec = stamp % 10**9
        return f

    n.hub = NS(wait=wait)

    return n


def find(n, view='top_view', **kw):
    return n.locate(LocateTools.Request(view_id=view, **kw), LocateTools.Response())


def test_table_guard_preview_highlights_accepted_mask_and_grasp(vision):
    vision.depth_image = _table_depth(vision.cfg, vision.dets[0].mask)
    previews = []
    vision.publish_preview = lambda *args, **kwargs: previews.append((args, kwargs))

    result = find(vision, 'robot_view', has_capture_posx=True,
                  capture_posx=[400.0, 0.0, 500.0, 0.0, 180.0, 0.0])

    assert result.success and [target.class_id for target in result.targets] == ['hammer']
    [((view, _, detections, selected, operation, _), options)] = previews
    assert view == 'robot_view' and operation == 'RGB-D GUARD'
    assert len(detections) == 1 and selected == {id(detections[0])}
    [(pixel, label, axis, _heading)] = options['marks']
    assert len(pixel) == len(axis) == 2
    assert label == 'hammer grasp'


@pytest.mark.parametrize('view', ['top_view', 'side_view', 'robot_view'])
def test_all_services_work_with_every_camera(vision, view):
    wrist = view == 'robot_view'
    if wrist:                                       # 아래를 보는 손목 촬영 -> V3 가드: 작업대 위에 솟은 공구 depth 가 있어야 함
        vision.depth_image = _table_depth(vision.cfg, vision.dets[0].mask)
    r = find(vision, view, has_capture_posx=wrist, capture_posx=[400.0, 0.0, 500.0, 0.0, 180.0, 0.0])
    assert r.success and [t.class_id for t in r.targets] == ['hammer'] and vision.depth_asked == [wrist]
    board = vision.inspect_board(InspectBoard.Request(view_id=view), InspectBoard.Response())
    assert [(h.hook_id, h.class_id) for h in board.hooks] == [('H01', 'hammer')]
    assert board.hooks[0].has_point and list(board.hooks[0].point_mm) == HOOK_POS   # 어느 카메라든 고정 위치
    photo = vision.capture_image(CaptureImage.Request(view_id=view), CaptureImage.Response())
    assert photo.success and bytes(photo.image.data[:2]) == b'\xff\xd8' and photo.image.header.stamp.nanosec == 7
    deserialize_message(serialize_message(photo), CaptureImage.Response)


def test_missing_calibration_or_pose_is_reported(vision):
    assert find(vision, 'robot_view').error_code == ErrorCode.INVALID_REQUEST      # 촬영 자세 없음
    assert find(vision, 'no_view').error_code == ErrorCode.VIEW_NOT_SUPPORTED
    del vision.geometry['side_view']
    assert find(vision, 'side_view').error_code == ErrorCode.NO_CALIBRATION
    vision.cfg.cameras['top_view']['hook_rois'] = {}
    r = vision.inspect_board(InspectBoard.Request(view_id='top_view'), InspectBoard.Response())
    assert r.error_code == ErrorCode.NO_CALIBRATION


def hang(n, view='robot_view', hook='H01'):
    return n.locate_hang(LocateHang.Request(hook_id=hook, view_id=view, capture_posx=[400.0, 0.0, 500.0, 0.0, 180.0, 0.0]),
                         LocateHang.Response())


def test_locate_hang_returns_ring_and_center_pin_from_one_frame(vision):
    # Synthetic camera looks toward BASE -Z.
    vision.cfg.load('board')['hooks']['H01'] = [
        400.0, -26.6666667, 100.0
    ]

    # Other synthetic pin differs only in BASE X; the YZ matcher correctly rejects the tie.
    # Keep one candidate in the success fixture and test the original tie separately.
    vision.hang_dets = vision.hang_dets[:2]
    r = hang(vision)

    assert r.success, r.reason
    assert vision.depth_asked == [True]
    assert np.all(np.isfinite([*r.ring_mm, *r.pin_mm]))
    assert r.confidence == pytest.approx(0.9)

    np.testing.assert_allclose(
        r.ring_mm,
        [400.8333333, 12.5, 400.0],
        atol=0.01,
    )
    np.testing.assert_allclose(
        r.pin_mm,
        [400.0, -26.6666667, 100.0],
        atol=0.01,
    )


@pytest.mark.parametrize('key', ['validated', 'rectified_rgb'])
def test_locate_hang_rejects_incomplete_calibration(vision, key):
    vision.cfg.load('cameras')['hang'][key] = False

    r = hang(vision)

    assert not r.success
    assert r.error_code == ErrorCode.NO_CALIBRATION
    assert vision.depth_asked == []


@pytest.mark.parametrize('change, code', [
    (lambda n: setattr(n, 'hang_dets', n.hang_dets[1:]), ErrorCode.HANG_NOT_SEEN),          # ring 없음
    (lambda n: setattr(n, 'hang_dets', n.hang_dets[:1]), ErrorCode.HANG_NOT_SEEN),          # pin 없음
    (lambda n: setattr(n, 'hang_det', NS(ready=False)), ErrorCode.NOT_IMPLEMENTED),
    (lambda n: n.geometry.pop('robot_view'), ErrorCode.NO_CALIBRATION)])
def test_locate_hang_failures(vision, change, code):
    change(vision)
    assert hang(vision).error_code == code


def test_locate_hang_needs_wrist_camera_and_known_hook(vision):
    assert hang(vision, 'top_view').error_code == ErrorCode.VIEW_NOT_SUPPORTED
    assert hang(vision, hook='H99').error_code == ErrorCode.INVALID_REQUEST


def test_tools_at_drop_spot_are_found_like_any_other(vision):
    """트레이 칸 규칙 없음: 놓는 자리(예전 트레이)에 있는 공구도 찾는다 (정리할 때 집어야 하므로). tray_occupied 는 항상 빈 값"""
    r = find(vision)
    assert r.success and r.targets and list(r.tray_occupied) == []


# ---------------- 연결된 detector / pca (template 또는 팀원 코드)
def test_connected_code_follows_contract():
    d = Detector('none', 0.5)
    assert d.ready is False and list(d.run(np.zeros((480, 640, 3), np.uint8))) == []
    # ax = analyze(_tool()[0].mask, 'wide', None)  # 기존 class_id 미전달
    tool, _ = _tool()
    ax = analyze(tool.mask, 'narrow', None, class_id=tool.class_id)
    assert isinstance(ax, AxisResult) and np.shape(ax.grasp) == np.shape(ax.handle_end) == np.shape(ax.head_point) == (2,)


# ---------------- 압축 토픽 · UDP
def packed(ns, img, depth=False, fmt=None, data=None):
    import cv2
    from sensor_msgs.msg import CompressedImage
    raw = cv2.imencode('.png', img)[1].tobytes()
    msg = CompressedImage(format=fmt or ('16UC1; compressedDepth png' if depth else 'bgr8; jpeg compressed bgr8'))
    msg.header.frame_id, msg.header.stamp.nanosec = 'cam', ns
    msg.data = data if data is not None else (b'\0' * 12 + raw if depth else raw)
    return msg


@pytest.fixture
def packed_hub():
    cbs = {}
    node = NS(create_subscription=lambda typ, topic, cb, qos: cbs.__setitem__(topic, (typ.__name__, cb)))
    h = CameraHub(node, {'v': {'color': 'c', 'depth': 'd', 'camera_info': 'k', 'transport': 'compressed'}})
    assert cbs['c'][0] == cbs['d'][0] == 'CompressedImage'
    h.put = lambda topic, msg: cbs[topic][1](msg)
    h.put('k', NS(k=[1.0] * 9))
    return h


def test_compressed_color_and_depth_are_paired(packed_hub):
    depth = np.array([[0, 500], [1234, 65535]], np.uint16)
    packed_hub.put('c', packed(10, np.full((2, 2, 3), 200, np.uint8)))
    packed_hub.put('d', packed(10, depth, True))
    f = packed_hub.wait('v', 5, 0.02, True)
    assert f.color.shape == (2, 2, 3) and np.array_equal(f.depth, depth)         # 거리값이 그대로


@pytest.mark.parametrize('kw', [
    {'data': b'broken'}, {'data': b''}, {'fmt': '32FC1; compressedDepth png'}, {'fmt': '16UC1; compressedDepth rvl'}])
def test_bad_compressed_depth_is_an_error(packed_hub, kw):
    packed_hub.put('c', packed(10, np.full((2, 2, 3), 200, np.uint8)))
    packed_hub.put('d', packed(10, np.ones((2, 2), np.uint16), True, **kw))
    assert error(packed_hub, 5) == ErrorCode.NO_FRAME


def test_udp_depth_request_fails_at_once():
    h = CameraHub(NS(create_subscription=lambda *a: None), {'v': {'color': 'c', 'depth': None}})
    t0 = time.monotonic()
    with pytest.raises(FrameError) as e:
        h.wait('v', 0, 5.0, True)
    assert e.value.code == ErrorCode.NO_DEPTH and time.monotonic() - t0 < 1.0


def test_no_signal_screen_is_dropped():
    import cv2
    from work_vision.udp_camera import is_no_signal
    for text in ('robot_view / NO SIGNAL', 'side_view / NO SIGNAL'):
        tile = np.zeros((480, 640, 3), np.uint8)                       # cobot_camera 와 같은 방법으로 그림
        cv2.putText(tile, text, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
        assert is_no_signal(tile)
    assert not is_no_signal(np.full((480, 640, 3), 90, np.uint8))


# ---------------- 두께 보정 · 시작 점검
def test_top_view_z_is_table_surface(vision):
    r = find(vision)                                                   # 공구 높이 설정 없이도 좌표를 준다
    assert r.success and r.targets[0].point_mm[2] == 10.0


def test_check_reports_each_camera_without_detecting(vision):
    from work_interfaces.srv import CheckVision
    vision.settle_s, vision.frame_timeout_s = 0.0, 0.0
    vision.get_clock = lambda: NS(now=lambda: NS(nanoseconds=10**12))
    vision.tool_det = NS(ready=True, run=lambda bgr: pytest.fail('점검은 검출을 돌리지 않는다'))

    def wait(view, after, timeout, depth=False):
        if view == 'side_view' or (depth and view == 'robot_view'):
            raise FrameError(ErrorCode.NO_FRAME if view == 'side_view' else ErrorCode.NO_DEPTH, '영상 없음')
    vision.hub = NS(wait=wait)
    del vision.geometry['top_view']
    r = vision.check(CheckVision.Request(view_ids=['robot_view', 'side_view', 'top_view', 'nope']),
                     CheckVision.Response())
    v = {c.view_id: c for c in r.views}
    assert r.success and r.model_ready and r.tray_areas_set
    assert v['robot_view'].frame_ok and not v['robot_view'].depth_ok
    assert not v['side_view'].frame_ok and v['side_view'].depth_ok and v['side_view'].hook_rois == 1
    assert v['top_view'].frame_ok and not v['top_view'].calibrated
    assert not v['nope'].frame_ok and 'cameras.yaml' in v['nope'].detail


def test_locate_hang_rejects_equal_yz_pin_candidates(vision):
    vision.cfg.load('board')['hooks']['H01'] = [400.0, -26.6666667, 100.0]
    r = hang(vision)
    assert not r.success and r.error_code == ErrorCode.HANG_NOT_SEEN
    assert 'ambiguous requested hook candidates' in r.reason
