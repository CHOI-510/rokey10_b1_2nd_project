import threading

import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time  # noqa: E402
from rclpy.serialization import deserialize_message, serialize_message  # noqa: E402
from work_common.config import Config  # noqa: E402
from work_common.types import RobotSafety  # noqa: E402
from work_fake.fake_world import FakeWorld  # noqa: E402
from work_interfaces.srv import CaptureImage, InspectBoard, JudgeAssembly, LocateTools  # noqa: E402


@pytest.fixture
def world():
    w = FakeWorld.__new__(FakeWorld)                   # ROS 통신 없이 로직만
    w.cfg, w.lock, w.scenario = Config(), threading.RLock(), 'normal'
    w.hooks, w.table, w.tray, w.pose = {'H01': 'hammer'}, {'cutter': (1.0, 2.0)}, {'tray': '', 'tray_2': ''}, ''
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


def test_wrist_camera_sees_where_the_robot_is(world):
    assert not ask(world.locate, LocateTools, view_id='robot_view').success     # 촬영 자세 필요
    world.pose = 'board_H01'
    r = ask(world.locate, LocateTools, view_id='robot_view', has_capture_posx=True)
    assert [t.class_id for t in r.targets] == ['hammer']


@pytest.mark.parametrize('scenario, step, expected', [
    ('normal', 'start', (True, 'PASS')), ('judge_unsure', 'step1', (True, 'UNSURE')),
    ('judge_fail', 'step2', (True, 'FAIL')), ('judge_error', 'step1', (False, ''))])
def test_judge_scenarios(world, scenario, step, expected):
    world.scenario = scenario
    r = ask(world.judge, JudgeAssembly, step_id=step)
    assert (r.success, r.verdict) == expected and r.origin == 'FAKE'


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
    world.tray['tray'] = 'spanner'
    r = ask(world.locate, LocateTools, view_id='top_view', class_filter=['cutter'])
    assert list(r.tray_occupied) == ['tray']                    # 공구 하나만 찾을 때는 그대로
    r = ask(world.locate, LocateTools, view_id='top_view')      # 전체 스캔 = 작업자가 다 쓴 공구를 내려놓음
    assert list(r.tray_occupied) == [] and 'spanner' in [t.class_id for t in r.targets]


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
