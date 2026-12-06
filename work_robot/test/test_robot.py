import threading
import time
from types import SimpleNamespace as NS

import pytest

pytest.importorskip('rclpy')
from rclpy.action import GoalResponse  # noqa: E402
from work_common.config import Config  # noqa: E402
from work_common.control_watch import ControlWatch  # noqa: E402
from work_common.errors import ErrorCode  # noqa: E402
from work_common.types import RobotSafety  # noqa: E402
from work_interfaces.action import MoveTo, PickPlace  # noqa: E402
from work_interfaces.msg import GraspTarget  # noqa: E402
from work_robot.motion import Motion, dsr_safety  # noqa: E402
from work_robot.robot_node import DsrMotion, RobotNode  # noqa: E402

POSE = [400.0, 0.0, 200.0, 0.0, 180.0, 0.0]
BOARD = [620.0, 0.0, 300.0]          # side_view 로 잰 공구 중앙 (판 앞면 x, 시험용 작업영역 기준)
HOOK = [650.0, 0.0, 200.0]           # 후크 자리. + hang_view.offset_mm -> POSE


class FakeMotion(Motion):
    def __init__(self, width=25.0):
        super().__init__()
        self.calls, self.args, self.width, self.on_call = [], [], width, lambda name: None
        self.dsr_state, self.recovered = 1, 0             # 두산 상태 번호 (1 STANDBY)

    def __getattribute__(self, name):
        if name in ('move_to', 'move_joints', 'grip', 'approach_board', 'leave_board', 'approach_table', 'lift',
                    'place_tray', 'to_hang_view', 'hang', 'release', 'retreat', 'stop'):
            def call(*args):
                self.calls.append(name)
                self.args.append((name, args))
                self.on_call(name)
                if name != 'stop':
                    self.check_abort()
            return call
        return super().__getattribute__(name)

    def state(self):
        return 'STOPPED', 'EMPTY', time.monotonic()

    def grip_width(self):
        return self.width

    def self_check(self):
        return [], []

    def safety(self):
        return dsr_safety(self.dsr_state)

    def recover_safe_off(self):
        self.recovered += 1
        self.dsr_state = 1

    def ensure_tool(self):                              # 움직이지 않으므로 calls 와 따로 센다
        self.tool_checks = getattr(self, 'tool_checks', 0) + 1
        self.tool_checked_before = list(self.calls)
        return self.tool_note() if callable(getattr(self, 'tool_note', None)) else ''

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
    n.releasing = False                                # 그리퍼 열기 중 (PR #78)
    n.cfg.load('robot')['grip']['hammer'].update(width_mm=25.0, command_mm=20.0)
    n.cfg.load('robot')['hang_view'] = {'offset_mm': [-250.0, 0.0, 0.0], 'abc_deg': POSE[3:]}
    n.cfg.poses['tray'] = POSE
    n.cfg.control['fetch']['trays'] = ['tray']  # explicit compatibility fixture
    n.workspace, n.grip_tol, n.max_width = {'x': [200, 700], 'y': [-400, 400], 'z': [20, 700]}, 6, 110
    n.watch, n.lost, n.stop_at, n.goal_seq = ControlWatch(1.0), '', 0.0, 0
    n.lost_code, n.safety, n.safety_detail = ErrorCode.CONTROL_LOST, RobotSafety.NORMAL, 'STANDBY'
    n.watch.beat('control')
    n.watch.start()
    n.event, n.publish_state = (lambda *a, **k: None), (lambda: None)
    return n


def pick(**kw):
    args = dict(tool_id='hammer', pick_from='HOOK', pick_hook_id='H01', place_to='TRAY', place_id='tray',
                has_target=True, target=GraspTarget(class_id='hammer', point_mm=BOARD))
    return Handle(PickPlace.Goal(**{**args, **kw}))


RING, PIN = [400.0, 0.0, 300.0], [402.0, 2.0, 305.0]


def hang_goal(**kw):
    return dict(dict(pick_from='HAND', pick_hook_id='', place_to='HOOK', place_id='H01',
                     has_hang=True, ring_mm=RING, pin_mm=PIN), **kw)


def target(x=400.0, yaw=0.0):
    return dict(pick_from='TABLE', has_target=True,
                target=GraspTarget(point_mm=[x, 0.0, 50.0], yaw_deg=yaw, heading_known=True))


def test_full_sequences(node):
    assert node.do_pick_place(pick()).success
    assert node.motion.calls == ['approach_board', 'grip', 'leave_board', 'place_tray', 'release', 'retreat']
    place = [a for n, a in node.motion.args if n == 'place_tray'][-1]
    assert place[0] == POSE                                        # 놓는 자리 = TCP 6개 (('posx', ...) 가 아니라)
    node.motion.calls.clear()
    view = node.do_pick_place(pick(place_to='HANG_VIEW', place_id='H01', hook_mm=HOOK, **target()))
    assert view.success and list(view.reached_posx) == POSE
    assert node.motion.calls == ['approach_table', 'grip', 'lift', 'to_hang_view']
    node.motion.calls.clear()
    assert node.do_pick_place(pick(**hang_goal())).success
    assert node.motion.calls == ['hang', 'release', 'retreat']


@pytest.mark.parametrize('goal', [
    target(float('nan')), target(9999.0), target(yaw=float('nan')), dict(pick_from='TABLE', has_target=False),
    dict(tool_id='없음'), dict(pick_hook_id='H09'), dict(place_id='tray_2'),
    dict(has_target=False), dict(target=GraspTarget(point_mm=[818.0, 9999.0, 300.0])),  # 꺼내기: 좌표 없음 / y 범위 밖
    dict(place_to='HOOK', place_id='H01'), dict(place_to='HOOK', place_id='H01', **target()),
    dict(place_to='HANG_VIEW', place_id='H01'), dict(place_to='HANG_VIEW', place_id='H01', **target()),  # hook_mm 없음
    dict(place_to='HANG_VIEW', place_id='H01', hook_mm=[float('nan')] * 3, **target()),
    hang_goal(has_hang=False), hang_goal(ring_mm=[float('nan')] * 3),
    hang_goal(pin_mm=[400.0, 9999.0, 0.0]), hang_goal(place_to='TRAY', place_id='tray')])
def test_bad_goal_never_moves(node, goal):
    res = node.do_pick_place(pick(**goal))
    assert not res.success and res.failed_stage == 'CHECK' and node.motion.calls == []


def test_measured_pin_x_is_not_a_tcp_target(node):
    """비전이 잰 걸쇠는 판 근처(x 810)일 수 있다. 공구를 쥔 뒤 그 이유로 거절하지 않는다 (걸기 TCP 자세는 Motion 이 check_pose 로)"""
    assert node.do_pick_place(pick(**hang_goal(pin_mm=[810.0, 0.0, 400.0], ring_mm=[808.0, 0.0, 395.0]))).success


def test_motion_can_check_computed_pose(node):
    node.motion.check_pose = lambda name, posx: node._check_point(name, posx, 6)   # robot_node.__init__ 와 같게
    assert node.motion.check_pose('hang', POSE) == POSE
    with pytest.raises(Exception):
        node.motion.check_pose('hang', [900.0, 0.0, 200.0, 0.0, 90.0, 0.0])
    assert Motion().check_pose('x', POSE) == POSE                    # 연결 전 기본값


def test_board_target_is_a_tcp_target(node):
    """타공판 target 은 비전이 손목 depth 로 잰 잡을 점 -> TCP 가 가는 곳이라 작업영역 전체를 검사한다"""
    assert not node.do_pick_place(pick(target=GraspTarget(point_mm=[818.0, 0.0, 300.0]))).success
    assert node.motion.calls == []


def test_move_to_board_front_is_computed(node):
    """MoveTo('board'): 후크 위치의 y, z + x = board.view_x_mm (depth 측정 위치), 방향 board.abc_deg"""
    node.cfg.load('robot')['board'].update(abc_deg=POSE[3:], view_x_mm=400.0, view_z_mm=None)
    r = node.do_move_to(Handle(MoveTo.Goal(pose_name='board', has_point=True, point_mm=[500.0, 0.0, 200.0])))
    assert r.success and node.motion.args[-1] == ('move_to', ([400.0, 0.0, 200.0] + POSE[3:],))
    node.cfg.load('robot')['board']['view_z_mm'] = 300.0                                   # 측정 높이 고정: y 만 후크를 따름
    r = node.do_move_to(Handle(MoveTo.Goal(pose_name='board', has_point=True, point_mm=[500.0, 50.0, 200.0])))
    assert r.success and node.motion.args[-1] == ('move_to', ([400.0, 50.0, 300.0] + POSE[3:],))
    node.motion.calls.clear()
    assert not node.do_move_to(Handle(MoveTo.Goal(pose_name='board'))).success                     # 좌표 없음
    assert not node.do_move_to(Handle(MoveTo.Goal(pose_name='board', has_point=True,
                                                  point_mm=[500.0, 9999.0, 200.0]))).success    # 작업영역 밖
    assert node.motion.calls == []


def test_move_to_table_view_puts_wrist_camera_over_tool(node):
    """MoveTo('table'): 손목 카메라가 top_view 공구 좌표 바로 위(view_height_mm)에서 아래를 보게 TCP 를 역산한다.
    abc [0, 180, 90] 이면 툴 +Y(카메라) = base +x, 툴 +X = base +y, 툴 -z = base +z"""
    node.cfg.load('robot')['table'].update(view_abc_deg=[0.0, 180.0, 90.0], view_height_mm=400.0,
                                           view_cam_in_tool_mm=[34.0, 78.0, -179.0])
    r = node.do_move_to(Handle(MoveTo.Goal(pose_name='table', has_point=True, point_mm=[500.0, 50.0, 27.0])))
    name, (pose,) = node.motion.args[-1]
    assert r.success and name == 'move_to'
    assert pose[:3] == pytest.approx([500.0 - 78.0, 50.0 - 34.0, 27.0 + 400.0 - 179.0], abs=1e-6)
    assert pose[3:] == [0.0, 180.0, 90.0]
    node.motion.calls.clear()
    assert not node.do_move_to(Handle(MoveTo.Goal(pose_name='table'))).success                     # 좌표 없음
    assert not node.do_move_to(Handle(MoveTo.Goal(pose_name='table', has_point=True,
                                                  point_mm=[500.0, 9999.0, 27.0]))).success     # 작업영역 밖
    del node.cfg.load('robot')['table']['view_height_mm']
    assert not node.do_move_to(Handle(MoveTo.Goal(pose_name='table', has_point=True,
                                                  point_mm=[500.0, 50.0, 27.0]))).success       # 설정 없음
    assert node.motion.calls == []


@pytest.mark.parametrize('change, goal', [
    (lambda c: c.load('robot').update(hang_view={'offset_mm': None, 'abc_deg': POSE[3:]}),
     dict(place_to='HANG_VIEW', place_id='H01', hook_mm=HOOK, **target()))])   # 걸기 촬영 자세를 모름
def test_missing_robot_config_never_moves(node, change, goal):
    change(node.cfg)
    res = node.do_pick_place(pick(**goal))
    assert not res.success and res.failed_stage == 'CHECK' and node.motion.calls == []


def test_no_workspace_or_pose_never_moves(node):
    node.cfg.poses['view_assembly'] = None                            # 비어 있는(티칭 전) 자세 - 실제 설정값과 무관하게
    assert node.do_move_to(Handle(MoveTo.Goal(pose_name='view_assembly'))).error_code == ErrorCode.UNKNOWN_POSE   # null 자세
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
        if name == 'leave_board':                      # 동작 중에 취소가 들어옴
            handle.is_cancel_requested = True
            node.on_cancel(handle)
    node.motion.on_call = on_call
    res = node.do_pick_place(handle)
    assert handle.status == 'canceled' and res.error_code == ErrorCode.CANCELLED and res.failed_stage == 'LIFT'
    assert 'stop' in node.motion.calls and 'place_tray' not in node.motion.calls


def test_unconnected_motion_reports_not_implemented(node):
    node.motion = Motion()
    res = node.do_pick_place(pick())
    assert res.error_code == ErrorCode.NOT_IMPLEMENTED and 'approach_board' in res.message


@pytest.mark.parametrize('pose', [
    [400.0, 0.0], [400.0, 0.0, 200.0], POSE + [0.0], [400.0, 0.0, 200.0, 0.0, float('nan'), 0.0],
    [400.0, 0.0, 200.0, 0.0, None, 0.0], 'abcdef', 5])
def test_pose_must_be_six_numbers(node, pose):
    node.cfg.poses['home'] = pose
    res = node.do_move_to(Handle(MoveTo.Goal(pose_name='home')))
    assert not res.success and res.error_code == ErrorCode.INVALID_REQUEST and node.motion.calls == []


@pytest.mark.parametrize('values', [
    {'command_mm': None}, {'width_mm': None}, {'width_mm': float('nan')},
    {'command_mm': 500}, {'command_mm': -1}, {'force_n': 0},
    {'open_mm': None}, {'open_mm': 20.0}, {'open_mm': 200.0}])                # 공구보다 좁게 / 그리퍼보다 넓게 벌림
def test_bad_gripper_config_never_moves(node, values):
    node.cfg.load('robot')['grip']['hammer'].update(values)
    assert not node.do_pick_place(pick()).success and node.motion.calls == []


def test_gripper_gets_command_width_not_expected_width(node):
    sent = []
    node.motion = NS(abort=threading.Event(), state=lambda: ('STOPPED', 'EMPTY', time.monotonic()),
                     grip=lambda *a: sent.append(a), grip_width=lambda: 25.0,
                     **{k: (lambda *a: None) for k in ('approach_board', 'leave_board', 'place_tray',
                                                       'release', 'retreat')})
    assert node.do_pick_place(pick()).success and sent == [(20.0, 40.0)]   # robot.yaml 폭 · 힘 (해머 40 N)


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


@pytest.mark.parametrize('when', ['leave_board', 'retreat'])
def test_losing_control_during_motion_stops_and_fails(node, when):
    def on_call(name):
        if name == when:
            node.watch.beat('restarted')               # 동작 중 관제가 다시 시작됨 (마지막 동작 포함)
            node._watch_once()
    node.motion.on_call = on_call
    assert node.on_goal(None) == GoalResponse.ACCEPT
    res = node.do_pick_place(pick())
    assert not res.success and res.error_code == ErrorCode.CONTROL_LOST and 'stop' in node.motion.calls
    if when == 'leave_board':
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


# ---------------- 움직이기 전 실패 · 공구 전달 · 점검
def test_tray_given_as_joints_is_refused_before_moving(node):
    node.cfg.poses['tray'] = {'joints': [0, -55, 116, 0, 85, 90]}
    r = node.do_pick_place(pick())
    assert not r.success and r.failed_stage == 'CHECK' and node.motion.calls == []


def test_joint_pose_in_poses_yaml_goes_by_joints(node):
    """poses.yaml 한 곳: {joints: [...]} 면 move_joints (작업영역 검사 대신 관절값), 리스트면 move_to."""
    node.cfg.poses['home'] = {'joints': [0, -55, 116, 0, 85, 90]}
    assert node.do_move_to(Handle(MoveTo.Goal(pose_name='home'))).success
    assert node.motion.args[-1] == ('move_joints', ('home', [0.0, -55.0, 116.0, 0.0, 85.0, 90.0]))
    for bad in ({'joints': [0, 1]}, {'posx': POSE}, {'joints': POSE, 'posx': POSE}):
        node.motion.calls.clear()
        node.cfg.poses['home'] = bad
        r = node.do_move_to(Handle(MoveTo.Goal(pose_name='home')))
        assert not r.success and r.error_code == ErrorCode.INVALID_REQUEST and node.motion.calls == []


def test_motion_started_tells_control_if_robot_moved(node):
    bad = node.do_pick_place(pick(place_id='tray_2'))              # 자세 없음 -> 검사에서 실패
    assert not bad.success and bad.failed_stage == 'CHECK' and bad.motion_started is False
    assert node.do_pick_place(pick()).motion_started is True
    node.cfg.poses['home'] = POSE
    node.motion.current_posx = lambda: [float('nan')] * 6           # 이동 뒤 도착 자세 오류 -> 움직인 것
    r = node.do_move_to(Handle(MoveTo.Goal(pose_name='home')))
    assert not r.success and r.motion_started is True


def test_tool_is_given_to_motion(node):
    assert node.do_pick_place(pick()).success
    assert node.do_pick_place(pick(place_to='HANG_VIEW', place_id='H01', hook_mm=HOOK, **target())).success
    assert node.do_pick_place(pick(**hang_goal())).success
    args = dict(node.motion.args)                                   # 동작 이름 -> 받은 인자
    board, tool = args['approach_board']
    assert list(board.point_mm) == BOARD and tool['id'] == 'hammer'
    assert tool['grip']['width_mm'] == 25.0                         # 그리퍼 값은 robot.yaml grip
    assert args['leave_board'][1]['id'] == args['place_tray'][1]['id'] == args['approach_table'][1]['id'] == 'hammer'
    assert args['to_hang_view'][0]['id'] == 'hammer' and args['to_hang_view'][1] == POSE   # 후크 자리 + offset
    assert args['hang'][0]['id'] == 'hammer' and args['hang'][1:] == (RING, PIN)


def test_state_echoes_heard_control_id(node):
    sent = []
    node.state_pub = NS(publish=sent.append)
    node.get_clock = lambda: NS(now=lambda: __import__('rclpy.time', fromlist=['Time']).Time(nanoseconds=10**18))
    RobotNode.publish_state(node)
    assert sent[-1].control_id == 'control'
    node.watch = ControlWatch(1.0)                                  # 신호를 못 들음
    RobotNode.publish_state(node)
    assert sent[-1].control_id == ''


def test_self_check_reports_without_moving(node):
    from work_interfaces.srv import SelfCheck
    r = node.on_check(SelfCheck.Request(), SelfCheck.Response())
    assert r.success and not any('grip 값' in w for w in r.warnings) and node.motion.calls == []   # 4종 모두 채움
    node.cfg.load('robot')['grip']['cutter']['width_mm'] = None
    r = node.on_check(SelfCheck.Request(), SelfCheck.Response())
    assert any('grip 값' in w and 'cutter' in w for w in r.warnings)
    assert not any('hang_view' in w for w in r.warnings)                           # 걸기 자세 채움
    node.workspace, node.watch = None, ControlWatch(1.0)
    r = node.on_check(SelfCheck.Request(), SelfCheck.Response())
    assert not r.success and len(r.problems) == 2
    plain = RobotNode.__new__(RobotNode)                            # 연결 전 템플릿
    plain.cfg, plain.motion, plain.workspace, plain.watch = Config(), Motion(), {'x': [0, 1]}, node.watch
    assert any('DsrMotion' in p for p in plain.on_check(SelfCheck.Request(), SelfCheck.Response()).problems)


# ---------------- 펜던트 비상정지 · 안전 상태
@pytest.mark.parametrize('state, code', [(1, 'NORMAL'), (2, 'NORMAL'), (6, 'EMERGENCY_STOP'), (3, 'SAFE_OFF'),
                                         (5, 'SAFETY_STOP'), (9, 'SAFETY_STOP'), (4, 'NOT_READY'), (99, 'UNKNOWN')])
def test_doosan_state_map(state, code):
    assert dsr_safety(state)[0].value == code


def test_state_reports_safety(node):
    sent = []
    node.state_pub = NS(publish=sent.append)
    node.get_clock = lambda: NS(now=lambda: __import__('rclpy.time', fromlist=['Time']).Time(nanoseconds=10**18))
    node.motion.dsr_state = 6
    RobotNode.publish_state(node)
    assert (sent[-1].safety, sent[-1].safety_detail) == ('EMERGENCY_STOP', 'EMERGENCY_STOP')


def test_pendant_estop_stops_motion_and_blocks_goals(node):
    def on_call(name):
        if name == 'leave_board':                      # 동작 중 펜던트 비상정지
            node.motion.dsr_state, node.safety = 6, RobotSafety.EMERGENCY_STOP
            node._watch_once()
    node.motion.on_call = on_call
    r = node.do_pick_place(pick())
    assert not r.success and r.error_code == ErrorCode.ROBOT_SAFETY_STOP and r.motion_started
    assert 'stop' in node.motion.calls and node.motion.abort.is_set()
    assert node.on_goal(None) == GoalResponse.REJECT                   # 눌려 있는 동안 새 goal 거절
    node.motion.dsr_state, node.safety = 1, RobotSafety.NORMAL         # 펜던트에서 해제
    assert node.on_goal(None) == GoalResponse.ACCEPT


def test_recover_only_from_safe_off(node):
    from work_interfaces.srv import RecoverRobot
    node.motion.dsr_state = 6                                           # 버튼이 눌려 있음
    r = node.on_recover(RecoverRobot.Request(), RecoverRobot.Response())
    assert not r.success and r.safety == 'EMERGENCY_STOP' and node.motion.recovered == 0
    node.motion.dsr_state = 3                                           # 버튼을 풀어 서보만 꺼짐
    r = node.on_recover(RecoverRobot.Request(), RecoverRobot.Response())
    assert r.success and r.safety == 'NORMAL' and node.motion.recovered == 1 and node.motion.calls == []


def test_self_check_reports_unreadable_safety(node):
    from work_interfaces.srv import SelfCheck
    node.motion.safety = lambda: (RobotSafety.UNKNOWN, 'Motion.safety 미구현')
    r = node.on_check(SelfCheck.Request(), SelfCheck.Response())
    assert r.success and any('펜던트 비상정지' in w for w in r.warnings)


def test_tool_is_checked_before_every_goal_and_after_recover(node):
    from work_interfaces.srv import RecoverRobot
    node.cfg.poses['home'] = POSE
    assert node.do_move_to(Handle(MoveTo.Goal(pose_name='home'))).success
    assert node.motion.tool_checks == 1 and node.motion.tool_checked_before == []   # 움직이기 전에
    node.motion.calls.clear()
    assert node.do_pick_place(pick()).success
    assert node.motion.tool_checks == 2 and node.motion.tool_checked_before == []
    node.motion.dsr_state = 3
    assert node.on_recover(RecoverRobot.Request(), RecoverRobot.Response()).success
    assert node.motion.tool_checks == 3


def test_tool_setup_failure_never_moves(node):
    from work_robot.motion import MotionError
    def fail():
        raise MotionError('SETUP', 'TCP · 툴 적용 실패', ErrorCode.ROBOT_SETUP_FAILED)
    node.motion.tool_note = fail
    node.cfg.poses['home'] = POSE
    r = node.do_move_to(Handle(MoveTo.Goal(pose_name='home')))
    assert not r.success and r.error_code == ErrorCode.ROBOT_SETUP_FAILED and r.motion_started is False
    assert node.motion.calls == []                                                  # 움직이지 않음


def test_hang_correction_uses_plan_and_clips_yz(node):
    from work_robot.correction import HangCorrection
    node.hang_corr = HangCorrection('direct', limit_mm=6.0)
    # 처음 잰 d = (2, 5), 최근 d = (22, -15) -> 처음 ± 6 로 제한 = (8, -1)
    plan_ring, plan_pin = [400.0, 0.0, 300.0], [402.0, 2.0, 305.0]
    ring, pin = [400.0, 0.0, 300.0], [402.0, 22.0, 285.0]
    assert node.do_pick_place(pick(**hang_goal(ring_mm=ring, pin_mm=pin, plan_ring_mm=plan_ring, plan_pin_mm=plan_pin))).success
    used_ring, used_pin = [a for n, a in node.motion.args if n == 'hang'][-1][1:3]
    assert [round(used_pin[1] - used_ring[1], 6), round(used_pin[2] - used_ring[2], 6)] == [8.0, -1.0]


def test_hang_correction_off_by_default(node):
    node.do_pick_place(pick(**hang_goal(plan_ring_mm=RING, plan_pin_mm=[402.0, 40.0, 305.0])))
    used_ring, used_pin = [a for n, a in node.motion.args if n == 'hang'][-1][1:3]
    assert list(used_pin) == PIN and list(used_ring) == RING


def test_unconfigured_legacy_delivery_is_rejected_before_motion(node):
    node.cfg.control['fetch'].pop('trays')
    res = node.do_pick_place(pick())
    assert not res.success and res.failed_stage == 'CHECK' and not node.motion.calls
