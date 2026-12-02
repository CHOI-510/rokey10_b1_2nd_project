import threading

import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time  # noqa: E402
from rclpy.serialization import deserialize_message, serialize_message  # noqa: E402
from work_common.config import Config  # noqa: E402
from work_common.types import RobotSafety  # noqa: E402
from work_fake.fake_world import FakeWorld  # noqa: E402
from work_interfaces.srv import CaptureImage, InspectBoard, JudgeAssembly, LocateHand, LocateTools  # noqa: E402


@pytest.fixture
def world():
    w = FakeWorld.__new__(FakeWorld)                   # ROS 통신 없이 로직만
    w.cfg, w.lock, w.scenario = Config(), threading.RLock(), 'normal'
    w.hooks, w.table, w.tray, w.pose = {'H01': 'hammer'}, {'cutter': (1.0, 2.0)}, {'tray': '', 'tray_2': ''}, ''
    w.look_point = None
    w.capture_count, w.no_frame_once, w.judge_once = 0, False, True
    w.safety, w.busy = RobotSafety.NORMAL, False
    w.event, w.now_msg = (lambda *a, **k: None), Time
    return w


def ask(callback, srv, **kw):
    res = callback(srv.Request(**kw), srv.Response())
    return deserialize_message(serialize_message(res), srv.Response)      # 실제로 보낼 수 있는 응답인지


@pytest.mark.parametrize('view', ['top_view', 'side_view', 'robot_view'])
def test_every_service_supports_every_camera(world, view):
    assert ask(world.inspect_board, InspectBoard, view_id=view).hooks
    assert ask(world.locate, LocateTools, view_id=view, has_capture_posx=True).targets[0].class_id == 'cutter'
    assert bytes(ask(world.capture_image, CaptureImage, view_id=view).image.data[:2]) == b'\xff\xd8'
    assert not ask(world.capture_image, CaptureImage, view_id='no_view').success


def test_wrist_camera_needs_capture_pose(world):
    assert not ask(world.locate, LocateTools, view_id='robot_view').success     # 촬영 자세 필요


def test_wrist_at_board_sees_that_tool_with_depth(world):
    world.hooks = {'H01': 'hammer', 'H02': 'wrench'}
    world.pose, world.look_point = 'board', world._hook_point('H02')
    r = ask(world.locate, LocateTools, view_id='robot_view', has_capture_posx=True, class_filter=['wrench'])
    assert [t.class_id for t in r.targets] == ['wrench'] and r.targets[0].point_mm[0] < 818.0


def test_board_gives_side_view_points(world):
    world.hooks = {'H01': 'hammer', 'H02': ''}
    hooks = ask(world.inspect_board, InspectBoard, view_id='side_view').hooks
    assert [(h.hook_id, h.occupied, h.has_point) for h in hooks] == [('H01', True, True), ('H02', False, True)]
    assert hooks[0].point_mm[0] == hooks[1].point_mm[0] and hooks[0].point_mm[1] != hooks[1].point_mm[1]


def test_initial_world_puts_one_tool_per_hook():
    w = FakeWorld.__new__(FakeWorld)
    w.cfg = Config()
    hooks = {h: '' for h in w.cfg.hooks}
    for i, tool in enumerate(w.cfg.tools):
        if i < len(hooks):
            hooks[w.cfg.hooks[i]] = tool
    assert all(hooks.values()) and len(w.cfg.hooks) <= len(w.cfg.tools)      # 후크보다 많은 공구는 작업대


@pytest.mark.parametrize('scenario, step, expected', [
    ('normal', 'start', (True, 'PASS')), ('judge_unsure', 'step1', (True, 'UNSURE')),
    ('judge_fail', 'step2', (True, 'FAIL')), ('judge_error', 'step1', (False, ''))])
def test_judge_scenarios(world, scenario, step, expected):
    world.scenario = scenario
    r = ask(world.judge, JudgeAssembly, step_id=step)
    assert (r.success, r.verdict) == expected and r.origin == 'FAKE'


@pytest.mark.parametrize('scenario, expected', [
    ('normal', (True, True, True)), ('no_hand', (True, False, False)), ('fist', (True, True, False))])
def test_hand_scenarios(world, scenario, expected):
    world.scenario = scenario
    photo = ask(world.capture_image, CaptureImage, view_id='top_view').image
    r = ask(world.locate_hand, LocateHand, view_id='top_view', image=photo)
    assert (r.success, r.found, r.palm_open) == expected and r.origin == 'FAKE'
    assert r.has_point is r.found


def test_hand_needs_photo_and_known_camera(world):
    photo = ask(world.capture_image, CaptureImage, view_id='top_view').image
    assert not ask(world.locate_hand, LocateHand, view_id='top_view').success
    assert not ask(world.locate_hand, LocateHand, view_id='no_view', image=photo).success
    r = ask(world.locate_hand, LocateHand, view_id='robot_view', image=photo)
    assert r.found and not r.has_point                                # 손목 카메라는 좌표 없이


# ---------------- 시작 점검 · 트레이 시나리오
def test_check_scenarios(world):
    from work_interfaces.srv import CheckVision, SelfCheck
    ok = ask(world.check_vision, CheckVision)
    assert all(v.frame_ok for v in ok.views) and ask(world.check_judge, SelfCheck).success
    world.scenario = 'camera_down'
    assert [v.view_id for v in ask(world.check_vision, CheckVision).views if not v.frame_ok] == ['side_view']
    world.scenario = 'no_judge_key'
    assert not ask(world.check_judge, SelfCheck).success and ask(world.check_robot, SelfCheck).success


def test_tray_slots_are_reported_and_cleared_by_worker(world):
    world.tray['tray'] = 'wrench'
    r = ask(world.locate, LocateTools, view_id='top_view', class_filter=['cutter'])
    assert list(r.tray_occupied) == ['tray']                    # 공구 하나만 찾을 때는 그대로
    r = ask(world.locate, LocateTools, view_id='top_view')      # 전체 스캔 = 작업자가 다 쓴 공구를 내려놓음
    assert list(r.tray_occupied) == [] and 'wrench' in [t.class_id for t in r.targets]


def test_person_fixes_camera_at_runtime(world):
    from types import SimpleNamespace as NS
    from work_interfaces.srv import CheckVision
    world.scenario = 'camera_down'
    assert not all(v.frame_ok for v in ask(world.check_vision, CheckVision).views)
    assert world._on_params([NS(name='scenario', value='normal')]).successful
    assert all(v.frame_ok for v in ask(world.check_vision, CheckVision).views)


def test_pendant_param_and_servo_recovery(world):
    from types import SimpleNamespace as NS
    from work_interfaces.srv import RecoverRobot
    assert world._on_params([NS(name='robot_safety', value='EMERGENCY_STOP')]).successful
    assert not world._on_params([NS(name='robot_safety', value='BROKEN')]).successful
    from work_common.control_watch import ControlWatch
    world.watch = ControlWatch(1.0)
    world.watch.beat('C1')
    world.watch.start()
    assert world._halted() == (26, '로봇 EMERGENCY_STOP')            # 동작 중이면 ROBOT_SAFETY_STOP 으로 끝남
    r = ask(world.recover_robot, RecoverRobot)
    assert not r.success and r.safety == 'EMERGENCY_STOP'             # 눌려 있으면 서보를 켜지 않음
    world._release_estop()
    r = ask(world.recover_robot, RecoverRobot)
    assert r.success and r.safety == 'NORMAL'
