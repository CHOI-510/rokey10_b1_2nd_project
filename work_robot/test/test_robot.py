import threading
import time
from types import SimpleNamespace as NS

import pytest

pytest.importorskip('rclpy')
from rclpy.action import GoalResponse  # noqa: E402
from work_common.config import Config  # noqa: E402
from work_common.control_watch import ControlWatch  # noqa: E402
from work_common.errors import ErrorCode  # noqa: E402
from work_interfaces.action import MoveTo, PickPlace  # noqa: E402
from work_interfaces.msg import GraspTarget  # noqa: E402
from work_robot.motion import Motion  # noqa: E402
from work_robot.robot_node import DsrMotion, RobotNode  # noqa: E402

POSE = [400.0, 0.0, 200.0, 0.0, 180.0, 0.0]


class FakeMotion(Motion):
    def __init__(self, width=25.0):
        super().__init__()
        self.calls, self.width, self.on_call = [], width, lambda name: None

    def __getattribute__(self, name):
        if name in ('move_to', 'grip', 'approach_hook', 'leave_hook', 'approach_table', 'lift',
                    'place_tray', 'hang', 'release', 'retreat', 'stop'):
            def call(*args):
                self.calls.append(name)
                self.on_call(name)
                if name != 'stop':
                    self.check_abort()
            return call
        return super().__getattribute__(name)

    def state(self):
        return 'STOPPED', 'EMPTY', time.monotonic()

    def grip_width(self):
        return self.width

    def current_posx(self):
        return POSE


class Handle:
    def __init__(self, goal):
        self.request, self.is_cancel_requested, self.status = goal, False, ''

    def publish_feedback(self, fb):
        pass

    def succeed(self):
        self.status = 'succeeded'

    def canceled(self):
        self.status = 'canceled'


@pytest.fixture
def node():
    n = RobotNode.__new__(RobotNode)                   # ROS 통신 없이 로직만
    n.cfg, n.motion, n.lock, n.busy = Config(), FakeMotion(), threading.Lock(), False
    n.cfg.tools['hammer'].update(grip_width_mm=25.0, grip_command_mm=20.0)
    n.cfg.hooks['H01']['default_grasp_posx'] = POSE
    n.cfg.poses['tray'] = POSE
    n.workspace, n.grip_tol, n.max_width = {'x': [200, 700], 'y': [-400, 400], 'z': [20, 700]}, 6, 110
    n.watch, n.lost, n.stop_at, n.goal_seq = ControlWatch(1.0), '', 0.0, 0
    n.watch.beat('control')
    n.watch.start()
    n.event, n.publish_state = (lambda *a, **k: None), (lambda: None)
    return n


def pick(**kw):
    args = dict(tool_id='hammer', pick_from='HOOK', pick_hook_id='H01', place_to='TRAY', place_id='tray')
    return Handle(PickPlace.Goal(**{**args, **kw}))


def target(x=400.0, yaw=0.0):
    return dict(pick_from='TABLE', has_target=True,
                target=GraspTarget(point_mm=[x, 0.0, 50.0], yaw_deg=yaw, heading_known=True))


def test_full_sequences(node):
    assert node.do_pick_place(pick()).success
    assert node.motion.calls == ['approach_hook', 'grip', 'leave_hook', 'place_tray', 'release', 'retreat']
    node.motion.calls.clear()
    assert node.do_pick_place(pick(place_to='HOOK', place_id='H01', **target())).success
    assert node.motion.calls == ['approach_table', 'grip', 'lift', 'hang', 'release', 'retreat']


@pytest.mark.parametrize('goal', [
    target(float('nan')), target(9999.0), target(yaw=float('nan')), dict(pick_from='TABLE'),
    dict(tool_id='cutter'), dict(tool_id='없음'), dict(pick_hook_id='H02'), dict(place_id='tray_2'),
    dict(place_to='HOOK', place_id='H01')])
def test_bad_goal_never_moves(node, goal):
    res = node.do_pick_place(pick(**goal))
    assert not res.success and res.failed_stage == 'CHECK' and node.motion.calls == []


def test_no_workspace_or_pose_never_moves(node):
    assert node.do_move_to(Handle(MoveTo.Goal(pose_name='home'))).error_code == ErrorCode.UNKNOWN_POSE
    assert node.do_move_to(Handle(MoveTo.Goal(pose_name='tray'))).success
    node.motion.calls.clear()
    node.workspace = None
    assert not node.do_move_to(Handle(MoveTo.Goal(pose_name='tray'))).success and node.motion.calls == []


@pytest.mark.parametrize('width, ok', [(25.0, True), (31.0, True), (32.0, False), (0.0, False),
                                       (float('nan'), False)])
def test_grip_tolerance(node, width, ok):
    node.motion.width = width
    res = node.do_pick_place(pick())
    assert res.success is ok
    if not ok:
        assert res.error_code == ErrorCode.GRASP_FAILED and 'release' not in node.motion.calls


def test_only_one_goal_is_reserved_and_released(node):
    assert node.on_goal(None) == GoalResponse.ACCEPT
    assert node.on_goal(None) == GoalResponse.REJECT
    node.do_pick_place(pick(tool_id='없음'))            # 실패해도 예약은 풀린다
    assert node.on_goal(None) == GoalResponse.ACCEPT


def test_cancel_during_motion_stops_immediately(node):
    handle = pick()

    def on_call(name):
        if name == 'leave_hook':                       # 동작 중에 취소가 들어옴
            handle.is_cancel_requested = True
            node.on_cancel(handle)
    node.motion.on_call = on_call
    res = node.do_pick_place(handle)
    assert handle.status == 'canceled' and res.error_code == ErrorCode.CANCELLED and res.failed_stage == 'LIFT'
    assert 'stop' in node.motion.calls and 'place_tray' not in node.motion.calls


def test_unconnected_motion_reports_not_implemented(node):
    node.motion = Motion()
    res = node.do_pick_place(pick())
    assert res.error_code == ErrorCode.NOT_IMPLEMENTED and 'approach_hook' in res.message


@pytest.mark.parametrize('pose', [
    [400.0, 0.0], [400.0, 0.0, 200.0], POSE + [0.0], [400.0, 0.0, 200.0, 0.0, float('nan'), 0.0],
    [400.0, 0.0, 200.0, 0.0, None, 0.0], 'abcdef', 5])
def test_pose_must_be_six_numbers(node, pose):
    node.cfg.poses['home'] = pose
    res = node.do_move_to(Handle(MoveTo.Goal(pose_name='home')))
    assert not res.success and res.error_code == ErrorCode.INVALID_REQUEST and node.motion.calls == []


@pytest.mark.parametrize('values', [
    {'grip_command_mm': None}, {'grip_width_mm': None}, {'grip_width_mm': float('nan')},
    {'grip_command_mm': 500}, {'grip_command_mm': -1}, {'grip_force_n': 0}])
def test_bad_gripper_config_never_moves(node, values):
    node.cfg.tools['hammer'].update(values)
    assert not node.do_pick_place(pick()).success and node.motion.calls == []


def test_gripper_gets_command_width_not_expected_width(node):
    sent = []
    node.motion = NS(abort=threading.Event(), state=lambda: ('STOPPED', 'EMPTY', time.monotonic()),
                     grip=lambda *a: sent.append(a), grip_width=lambda: 25.0,
                     **{k: (lambda *a: None) for k in ('approach_hook', 'leave_hook', 'place_tray',
                                                       'release', 'retreat')})
    assert node.do_pick_place(pick()).success and sent == [(20.0, 30.0)]


def test_bad_reached_pose_is_failure(node):
    node.motion.current_posx = lambda: [1.0, 2.0]
    assert not node.do_move_to(Handle(MoveTo.Goal(pose_name='tray'))).success


@pytest.mark.parametrize('measured_at', [float('nan'), time.monotonic() + 1e6, None])
def test_bad_measure_time_is_unknown(node, measured_at):
    node.motion = NS(state=lambda: ('STOPPED', 'EMPTY', measured_at))
    assert node._state()[0] == 'UNKNOWN'


def test_measure_age_is_kept(node):
    measured_at = time.monotonic() - 3.0
    node.motion = NS(state=lambda: ('STOPPED', 'EMPTY', measured_at))
    assert node._state()[2] == measured_at


def test_wait_stopped_ignores_state_measured_before_stop(node, monkeypatch):
    monkeypatch.setattr('work_robot.robot_node.STOP_WAIT_S', 0.1)
    errors = []
    node.event = lambda msg, *a, **k: errors.append(msg)
    old = time.monotonic()
    node.motion = NS(state=lambda: ('STOPPED', 'EMPTY', old))
    node._wait_stopped()
    assert errors
    errors.clear()
    node.motion = NS(state=lambda: ('STOPPED', 'EMPTY', time.monotonic()))
    node._wait_stopped()
    assert not errors


def test_connected_motion_follows_contract():
    """robot_node 에 연결된 DsrMotion (template 또는 팀원 코드)"""
    assert issubclass(DsrMotion, Motion)
    if not DsrMotion.__module__.endswith('_template'):
        required = [k for k in vars(Motion) if not k.startswith('_') and k != 'check_abort']
        assert [k for k in required if getattr(DsrMotion, k) is getattr(Motion, k)] == []


# ---------------- 관제 연결 감시
def test_goal_without_control_is_rejected(node):
    node.watch = ControlWatch(1.0)
    assert node.on_goal(None) == GoalResponse.REJECT and not node.busy
    node.watch.beat('control')
    assert node.on_goal(None) == GoalResponse.ACCEPT


@pytest.mark.parametrize('when', ['leave_hook', 'retreat'])
def test_losing_control_during_motion_stops_and_fails(node, when):
    def on_call(name):
        if name == when:
            node.watch.beat('restarted')               # 동작 중 관제가 다시 시작됨 (마지막 동작 포함)
            node._watch_once()
    node.motion.on_call = on_call
    assert node.on_goal(None) == GoalResponse.ACCEPT
    res = node.do_pick_place(pick())
    assert not res.success and res.error_code == ErrorCode.CONTROL_LOST and 'stop' in node.motion.calls
    if when == 'leave_hook':
        assert 'place_tray' not in node.motion.calls
    node.motion.on_call = lambda name: None
    assert node.on_goal(None) == GoalResponse.ACCEPT and node.lost == ''      # 새 관제와 다시 시작 가능
    assert node.do_pick_place(pick()).success


def test_lost_control_is_found_even_if_watch_thread_is_late(node):
    node.motion.on_call = lambda name: node.watch.beat('restarted') if name == 'retreat' else None
    node.on_goal(None)
    assert node.do_pick_place(pick()).error_code == ErrorCode.CONTROL_LOST


def test_failed_stop_is_retried_until_it_works(node, monkeypatch):
    monkeypatch.setattr('work_robot.robot_node.STOP_RETRY_S', 0.0)
    tries = []

    def stop():
        tries.append(1)
        if len(tries) < 3:
            raise RuntimeError('no response')
    node.on_goal(None)
    node.motion = NS(abort=threading.Event(), stop=stop)
    node.watch.beat('restarted')
    for _ in range(6):
        node._watch_once()
    assert len(tries) == 3 and node.motion.abort.is_set()


def test_late_stop_does_not_disable_watch_of_next_goal(node):
    node.on_goal(None)
    node.watch.beat('second')

    def slow_stop():                                   # 정지 처리 중에 goal 이 끝나고 다음 goal 이 시작됨
        node.busy = False
        assert node.on_goal(None) == GoalResponse.ACCEPT
    node.motion = NS(abort=threading.Event(), stop=slow_stop)
    node._watch_once()
    stops = []
    node.motion = NS(abort=threading.Event(), stop=lambda: stops.append(1))
    node.watch.beat('third')
    node._watch_once()
    assert stops == [1]


def test_idle_robot_is_not_stopped(node):
    node.watch.beat('restarted')
    node._watch_once()
    assert node.motion.calls == []


def test_shutdown_during_motion_tries_to_stop(node):
    node.closing, node._watcher = threading.Event(), NS(join=lambda timeout: None)
    node.on_shutdown()
    assert node.motion.calls == []
    node.on_goal(None)
    node.on_shutdown()
    assert node.motion.calls == ['stop'] and node.motion.abort.is_set() and node.closing.is_set()
