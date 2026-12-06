import queue
import threading
from types import SimpleNamespace as NS

import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time  # noqa: E402
from work_common import names
from work_common.config import Config
from work_common.recipe import step_ids  # noqa: E402
from work_common.errors import ErrorCode  # noqa: E402
from work_common.types import JobKind, Outcome, ToolLocation  # noqa: E402
from work_control import control_node as cn  # noqa: E402
from work_control.clients import CallError  # noqa: E402
from work_control.scheduler import Job, Scheduler  # noqa: E402
from work_control.tasks import assembly, fetch, handoff, tidy  # noqa: E402
from work_control.tasks.base import TaskContext, TaskEnd, hold  # noqa: E402
from work_control.world import World  # noqa: E402
from work_interfaces.msg import GraspTarget, HookState  # noqa: E402
from work_interfaces.msg import RobotState  # noqa: E402
from work_interfaces.srv import (CaptureImage, InspectBoard, JobCommand, JudgeAssembly,  # noqa: E402
                                 LocateHang, LocateTools, ParseCommand, ReleaseGripper)
from work_control.startup import PROCESSES, config_problems  # noqa: E402
from work_control.robot_monitor import RobotMonitor  # noqa: E402


class Io:
    def __init__(self):
        self.goals, self.cancels, self.responses = [], 0, []
        self.sent, self.settled_at, self.requests, self.poses, self.picks, self.moves = 0, 0, [], [], [], []

    def pending(self):
        return self.goals

    def cancel_pending(self):
        self.cancels += 1

    def call(self, name, req, timeout, abort=None):
        self.requests.append(req)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def run(self, name, goal, timeout, feedback=None, abort=None):
        self.sent += 1
        self.poses.append(getattr(goal, 'pose_name', ''))
        if hasattr(goal, 'pose_name'):
            self.moves.append(goal)
        if hasattr(goal, 'tool_id'):
            self.picks.append(goal)
        return NS(success=True, reached_posx=[0.0] * 6, motion_started=True)

    def ready(self, name):
        return True

    def missing(self):
        return []


class Robot:
    def __init__(self):
        self.origin, self.reason, self.is_unsafe, self.moved_at = 'FAKE', '', False, 0
        self.holding_checks = []

    def summary(self):
        return self.origin, 'STOPPED', 'EMPTY'

    def problem(self, after=0.0, holding=False):
        self.holding_checks.append(holding)
        return self.reason

    def unsafe(self):
        return self.is_unsafe


@pytest.fixture
def node():
    n = cn.ControlNode.__new__(cn.ControlNode)     # ROS 통신 없이 로직만
    n.cfg, n.sched, n.io = Config(), Scheduler(), Io()
    # Legacy delivery fixtures are explicit; production config has no tray.
    n.cfg.control['fetch'].update(trays=['tray'], handed_radius_mm=150)
    n.cfg.poses['tray'] = [487.06, 7.69, 52.67, -90.965, 180.0, 0.0]
    n.world = World(n.cfg.tools.keys(), n.cfg.hooks)
    n.session, n.lock = assembly.AssemblySession(), threading.RLock()
    n.stopped, n.stop_seq, n.last_reason = False, 0, ''
    n.hold_reason, n.pending, n.robot, n.mode = '', None, Robot(), 'fake'
    n.handoff_enabled = False
    n.texts = queue.Queue(maxsize=5)
    n.at_pose, n.checking, n.blocked_by_preflight, n._preflight_request = None, False, False, None
    n.preflight_items, n.preflight_state, n.control_id, n.closing = [], '', 'C1', threading.Event()
    n.robot_safety, n.safety_blocked = 'NORMAL', False
    n.releasing, n._spawn = False, lambda fn: fn()      # 그리퍼 열기는 스레드 없이 바로
    n.said, n.results, n.text_results, n.text_seq = [], [], [], 0
    n.text_pub = NS(publish=n.text_results.append)
    n.announce = lambda text, job_id='': n.said.append(text)
    n.event = lambda *a, **k: None
    n.publish_status = lambda: None
    n.now_msg = Time
    n.result_pub = NS(publish=n.results.append)
    n.get_logger = lambda: NS(error=lambda *_: None)
    return n


def cmd(n, command, item=''):
    return n.on_command(JobCommand.Request(command=command, item_id=item, source='test'), JobCommand.Response())


def test_home_text_always_asks_then_moves_home(node):
    node.io.responses = [ParseCommand.Response(success=True, command='HOME', confidence=1.0)]
    node._interpret('홈으로 가', 'admin', node.stop_seq)
    assert node.pending is not None and node.io.sent == 0          # 확신 1.0 이어도 되묻는다
    assert cmd(node, 'YES').accepted
    node._worker_step()
    assert [g.pose_name for g in node.io.moves] == ['home']
    assert node.results[-1].reason == 'home_reached'


def test_home_refused_while_work_waits_or_gripper_not_empty(node):
    node.sched.submit(Job(JobKind.FETCH, 'hammer'))
    assert not cmd(node, 'HOME').accepted and len(node.sched.snapshot()[1]) == 1
    assert 'HOME' not in node.allowed(cn.ControlState.READY)
    node.sched.cancel()
    node.robot.reason = '그리퍼가 빈 상태가 아니에요 (HOLDING)'
    assert not cmd(node, 'HOME').accepted and not node.sched.snapshot()[1]


def test_release_gripper_works_while_stopped(node):
    """멈춘 채 공구를 쥐고 있으면 재개가 안 된다 -> 멈춘 상태에서도 그리퍼를 열 수 있어야 한다"""
    node.stopped, node.hold_reason = True, 'STOP'
    assert 'RELEASE_GRIPPER' in node.allowed(cn.ControlState.STOPPED)
    node.io.responses = [ReleaseGripper.Response(success=True, message='열림', grip='EMPTY')]
    r = cmd(node, 'RELEASE_GRIPPER')
    assert r.accepted and isinstance(node.io.requests[-1], ReleaseGripper.Request)
    assert node.said[-1] == '그리퍼를 열었어요.' and not node.releasing
    assert node.stopped                                              # 여는 것만. 재개는 사람이 따로


def test_release_gripper_refused_during_work_or_pendant_stop(node):
    node.sched.submit(Job(JobKind.FETCH, 'hammer'))
    node.sched.next()                                                # 지금 하는 작업이 있는 상태
    assert not cmd(node, 'RELEASE_GRIPPER').accepted and not node.io.requests
    node.sched.finish()
    node.robot_safety = 'EMERGENCY_STOP'
    assert not cmd(node, 'RELEASE_GRIPPER').accepted and not node.io.requests


def test_release_gripper_failure_is_reported(node):
    node.io.responses = [CallError(ErrorCode.TIMEOUT, names.RELEASE_GRIPPER)]
    assert cmd(node, 'RELEASE_GRIPPER').accepted
    assert node.said[-1].startswith('그리퍼를 열지 못했어요') and not node.releasing


def test_release_gripper_text_always_asks(node):
    node.io.responses = [ParseCommand.Response(success=True, command='RELEASE_GRIPPER', confidence=1.0)]
    node._interpret('그리퍼 열어', 'voice', node.stop_seq)
    assert node.pending is not None and not any(isinstance(q, ReleaseGripper.Request) for q in node.io.requests)


def started(n):
    n.session.active = n.session.started = n.session.waiting = True
    return n.session


def run_job(n, monkeypatch, kind, body):
    monkeypatch.setitem(cn.RUNNERS, kind, body)
    n._worker_step()


# ---------------- 세션
@pytest.mark.parametrize('reason', ['NO_FRAME', 'stop'])
def test_failed_inspect_can_be_retried(node, monkeypatch, reason):
    s = started(node)
    assert cmd(node, 'DONE').accepted and not s.waiting

    def body(ctx):
        if reason == 'stop':
            cmd(node, 'STOP')
            ctx.check_stop()
        hold(reason)
    run_job(node, monkeypatch, JobKind.INSPECT, body)
    assert s.waiting and s.step == 0
    if reason == 'stop':
        assert cmd(node, 'RESUME').accepted
    assert cmd(node, 'DONE').accepted


def test_start_during_inspection_keeps_session(node):
    assert cmd(node, 'START_ASSEMBLY').accepted
    s = node.session
    assert node.sched.next().payload['session'] is s
    r = cmd(node, 'START_ASSEMBLY')
    assert not r.accepted and node.session is s


def test_restart_drops_old_session_jobs_only(node):
    s = started(node)
    node.sched.submit(Job(JobKind.FETCH, 'wrench', 'system', {'session': s}))
    node.sched.submit(Job(JobKind.FETCH, 'cutter', 'voice'))
    assert cmd(node, 'START_ASSEMBLY').accepted and node.session is not s
    _, q = node.sched.snapshot()
    assert [(j.kind, j.item) for j in q] == [(JobKind.FETCH, 'cutter'), (JobKind.INSPECT, 'start')]


# ---------------- 취소
def test_cancel(node):
    s = started(node)
    node.sched.submit(Job(JobKind.FETCH, 'hammer'))
    cmd(node, 'DONE')
    r = cmd(node, 'CANCEL', '볼펜')
    assert not r.accepted and len(node.sched.snapshot()[1]) == 2
    assert cmd(node, 'CANCEL', '망치').reason == 'cancelled 1' and not s.waiting
    assert cmd(node, 'CANCEL').reason == 'cancelled 1' and s.waiting
    assert cmd(node, 'DONE').accepted


# ---------------- 정지 · 복구
def test_resume_needs_finished_goals(node):
    assert not cmd(node, 'RESUME').accepted            # 멈춘 상태가 아님
    cmd(node, 'STOP')
    node.io.goals = ['/work/robot/pick_place']
    assert node.io.cancels == 1 and not cmd(node, 'RESUME').accepted and node.stopped
    node.io.goals = []
    node.robot.reason = '그리퍼가 빈 상태가 아니에요 (HOLDING)'
    assert not cmd(node, 'RESUME').accepted and node.stopped
    node.robot.reason = ''
    assert cmd(node, 'RESUME').accepted and not node.stopped


def test_stop_then_quick_resume_still_aborts_old_job(node, monkeypatch):
    seen = []

    def body(ctx):
        node._block('STOP')
        node.stopped = False                           # 바로 재개된 상황
        seen.append(ctx.aborted())
        ctx.check_stop()
    node.sched.submit(Job(JobKind.FETCH, 'hammer'))
    run_job(node, monkeypatch, JobKind.FETCH, body)
    assert seen == [True] and node.results[0].outcome == 'HOLD'


@pytest.mark.parametrize('error, blocked', [
    (TaskEnd(Outcome.HOLD, 'grasp', pause=True), True),
    (CallError(ErrorCode.TIMEOUT, 'move', motion=True), True),
    (RuntimeError('bug'), True),
    (TaskEnd(Outcome.HOLD, 'vision'), False)])
def test_robot_failure_blocks_queue_and_tells_worker(node, monkeypatch, error, blocked):
    def body(ctx):
        raise error
    node.sched.submit(Job(JobKind.FETCH, 'hammer'))
    node.sched.submit(Job(JobKind.FETCH, 'cutter'))
    run_job(node, monkeypatch, JobKind.FETCH, body)
    assert node.stopped is blocked and len(node.said) == 1
    if blocked:
        node._worker_step()
        assert [j.item for j in node.sched.snapshot()[1]] == ['cutter']


def test_stop_after_llm_reply_does_not_commit(node):
    s = started(node)
    ctx = TaskContext(node, Job(JobKind.INSPECT, 'step1', payload={'session': s}), aborted=lambda: True)
    with pytest.raises(CallError):
        with ctx.commit():
            s.step += 1
    assert s.step == 0


# ---------------- 작업 검증
def _point(hook):
    return [818.0, 100.0 * int(hook[1:]), 400.0]


def _board(no_point=(), **hooks):
    """side_view 결과. 모든 후크에 좌표가 있고, no_point 에 든 후크만 좌표를 못 구한 것으로."""
    return InspectBoard.Response(success=True, origin='FAKE', hooks=[
        HookState(hook_id=h, occupied=bool(c), class_id=c, has_point=h not in no_point, point_mm=_point(h))
        for h, c in hooks.items()])


def _targets(*targets, origin='FAKE'):
    return LocateTools.Response(success=True, origin=origin, targets=list(targets))


def _hang(ok=True, origin='FAKE', confidence=0.9, hook='H01', off=(0.0, 0.0)):
    """손목으로 잰 고리·걸쇠. 걸쇠는 그 후크의 side_view 자리(_point)에서 off(y, z)만큼 떨어진 곳."""
    if not ok:
        return LocateHang.Response(success=False, error_code=int(ErrorCode.HANG_NOT_SEEN), origin=origin)
    _, y, z = _point(hook)
    pin = [790.0, y + off[0], z + off[1]]                   # 걸쇠 끝은 판보다 로봇 쪽 (x < 818)
    return LocateHang.Response(success=True, origin=origin, ring_mm=[pin[0] - 2, pin[1] - 2, pin[2] - 5],
                               pin_mm=pin, confidence=confidence)


def _near(tool='hammer', hook='H02'):
    """hook_refine: 공구 앞에서 손목 depth 로 잰 잡을 점 (판 앞면보다 로봇 쪽 x)"""
    _, y, z = _point(hook)
    return _targets(GraspTarget(class_id=tool, point_mm=[795.0, y, z], heading_known=False, confidence=0.9))


def _hammer(x=400.0):
    """table_scan(top_view): 마스크 중심 XY 만 (촬영 위치 전용). yaw 0, 방향 모름"""
    return GraspTarget(class_id='hammer', point_mm=[x, 0.0, 15.0], yaw_deg=0.0, heading_known=False, confidence=0.9)


def _above(x=400.0, yaw=0.0, heading=True, tool='hammer'):
    """table_refine: 작업대 공구 위에서 손목 depth 로 잰 잡을 점 (top_view 와 수 mm 차이)"""
    return _targets(GraspTarget(class_id=tool, point_mm=[x + 3.0, -2.0, 40.0], yaw_deg=yaw, heading_known=heading,
                                confidence=0.9))


def test_stow_does_not_use_old_coordinates(node):
    node.io.responses = [_board(H01=''), _targets()]
    with pytest.raises(TaskEnd) as e:
        tidy.run_stow(TaskContext(node, Job(JobKind.STOW, 'hammer', payload={'target': _hammer()})))
    assert e.value.reason == 'tool_moved_before_stow' and node.io.picks == []


@pytest.mark.parametrize('hung, ok', [('hammer', True), ('wrench', False), ('', False)])
def test_stow_checks_tool_class(node, hung, ok):
    node.io.responses = [_board(H01=''), _targets(_hammer()), _above(), _hang(), _board(H01=hung)]
    ctx = TaskContext(node, Job(JobKind.STOW, 'hammer'))
    if ok:
        assert tidy.run_stow(ctx)[0] == Outcome.PASS
    else:
        with pytest.raises(TaskEnd) as e:
            tidy.run_stow(ctx)
        assert e.value.pause and node.world.location('hammer') == ToolLocation.UNKNOWN


def test_stow_does_not_pick_unknown_heading(node):
    """손목도 손잡이 쪽을 모르면 집기 전에 멈춘다 (top_view 는 원래 방향을 주지 않는다)"""
    node.io.responses = [_board(H01=''), _targets(_hammer()), _above(heading=False)]
    with pytest.raises(TaskEnd) as e:
        tidy.run_stow(TaskContext(node, Job(JobKind.STOW, 'hammer')))
    assert e.value.reason == 'heading_unknown_near_table:hammer' and not e.value.pause
    assert node.io.picks == [] and len(node.io.requests) == 3 and '방향' in node.said[-1]


def test_stow_hangs_in_two_steps_with_ring_and_pin(node):
    node.io.responses = [_board(H01=''), _targets(_hammer()), _above(), _hang(), _board(H01='hammer')]
    assert tidy.run_stow(TaskContext(node, Job(JobKind.STOW, 'hammer')))[0] == Outcome.PASS
    first, second = node.io.picks
    assert (first.pick_from, first.place_to, first.place_id) == ('TABLE', 'HANG_VIEW', 'H01')
    assert list(first.hook_mm) == _point('H01')                    # 촬영 자세는 로봇이 후크 좌표로 계산
    assert (second.pick_from, second.place_to, second.has_hang) == ('HAND', 'HOOK', True)
    assert list(second.pin_mm) == [790.0, 100.0, 400.0] and list(second.ring_mm) == [788.0, 98.0, 395.0]
    assert list(first.target.point_mm) == [403.0, -2.0, 40.0]       # 손목 depth 로 잰 점으로 집음
    hang_req = node.io.requests[3]
    assert hang_req.hook_id == 'H01' and hang_req.view_id == node.cfg.control['views']['hang_check']['view']
    assert node.robot.holding_checks.count(True) == 1            # 2단계만 공구를 쥔 상태를 확인


@pytest.mark.parametrize('hang', [_hang(ok=False), _hang(confidence=0.1), _hang(origin='REAL')])
def test_stow_hang_not_seen_pauses_holding_tool(node, hang):
    node.io.responses = [_board(H01=''), _targets(_hammer()), _above(), hang]
    with pytest.raises(TaskEnd) as e:
        tidy.run_stow(TaskContext(node, Job(JobKind.STOW, 'hammer')))
    assert e.value.pause and len(node.io.picks) == 1               # 걸지 않고 쥔 채 멈춤
    assert node.world.location('hammer') == ToolLocation.UNKNOWN and node.said


def test_stow_stops_holding_tool_if_pin_is_not_at_hook(node):
    node.io.responses = [_board(H01=''), _targets(_hammer()), _above(), _hang(off=(90.0, 0.0))]   # 화면 가운데 걸쇠가 옆 후크 것
    with pytest.raises(TaskEnd) as e:
        tidy.run_stow(TaskContext(node, Job(JobKind.STOW, 'hammer')))
    assert e.value.pause and e.value.reason.startswith('pin_not_at_hook:H01') and len(node.io.picks) == 1
    assert node.world.location('hammer') == ToolLocation.UNKNOWN and node.said


@pytest.mark.parametrize('kind', [JobKind.TIDY, JobKind.STOW])
def test_no_hang_check_means_no_pick(node, kind):
    from work_interfaces.msg import PreflightItem
    node.preflight_items = [PreflightItem(name='hang_check', level='WARN', detail='robot_view depth 없음')]
    runner = tidy.run_tidy if kind == JobKind.TIDY else tidy.run_stow
    with pytest.raises(TaskEnd) as e:
        runner(TaskContext(node, Job(kind, 'hammer')))
    assert e.value.reason.startswith('hang_check_not_ready') and not e.value.pause
    assert node.io.requests == [] and node.io.picks == [] and node.said    # 비전도 로봇도 부르지 않음


def test_stow_picks_any_empty_hook_with_point(node):
    node.io.responses = [_board(H01='wrench', H02='', H03='', no_point=('H02',)), _targets(_hammer()), _above(), _hang(hook='H03'),
                         _board(H03='hammer')]
    assert tidy.run_stow(TaskContext(node, Job(JobKind.STOW, 'hammer')))[1] == 'stowed:H03'
    assert node.io.picks[0].place_id == 'H03' and list(node.io.picks[0].hook_mm) == _point('H03')


def test_stow_without_empty_hook_holds(node):
    node.io.responses = [_board(H01='wrench', H02='', no_point=('H02',))]
    with pytest.raises(TaskEnd) as e:
        tidy.run_stow(TaskContext(node, Job(JobKind.STOW, 'hammer')))
    assert e.value.reason == 'no_empty_hook' and node.io.picks == [] and node.said


def test_fetch_from_board_measures_depth_with_vision(node):
    """side_view 좌표 -> 로봇이 공구 앞으로 -> 비전이 손목 depth 로 잡을 점 -> 로봇은 그 점으로"""
    node.io.responses = [_board(H02='hammer'), _near('hammer', 'H02'), _board(H02='')]
    assert fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))[0] == Outcome.PASS
    move = [m for m in node.io.moves if m.pose_name == 'board'][0]
    assert move.has_point and list(move.point_mm) == _point('H02')            # 공구 앞 자세는 로봇이 계산
    refine = node.io.requests[1]
    assert refine.view_id == 'robot_view' and refine.has_capture_posx and list(refine.class_filter) == ['hammer']
    goal = node.io.picks[0]
    assert (goal.pick_from, goal.pick_hook_id, goal.place_to, goal.has_target) == ('HOOK', 'H02', 'TRAY', True)
    assert list(goal.target.point_mm) == [795.0, 200.0, 400.0]              # 비전이 depth 로 잰 3D 점


def test_handoff_missing_depth_stops_before_pick(node):
    node.handoff_enabled = True
    node.io.ready = lambda name: name != names.LOCATE_HAND_DEPTH
    assert cmd(node, 'REQUEST_TOOL', '망치').accepted
    node._worker_step()
    assert node.results[-1].outcome == Outcome.HOLD.value and not node.stopped
    assert names.LOCATE_HAND_DEPTH in node.results[-1].reason
    assert not node.io.requests and not node.io.sent


@pytest.mark.parametrize('depth_stamp', [4, 5])
def test_handoff_rejects_depth_at_or_before_approach(node, depth_stamp):
    node.io.settled_at = 5_000_000_000
    node.io.responses = [NS(success=True, origin='FAKE', stamp=Time(sec=depth_stamp),
                            point_mm=[400.0, 20.0, 45.0])]
    with pytest.raises(TaskEnd, match='유효한 손 XYZ'):
        TaskContext(node, Job(JobKind.FETCH, 'hammer')).locate_hand_depth([400.0, 20.0], [0.0] * 6)


def test_handoff_never_sends_fake_hand_coordinates_to_real_robot(node):
    from work_interfaces.action import HandOff

    node.robot.origin = 'REAL'
    ctx = TaskContext(node, Job(JobKind.FETCH, 'hammer'))
    ctx.origins.update(('REAL', 'FAKE'))
    with pytest.raises(TaskEnd, match='origin_mismatch'):
        ctx.handoff_action(HandOff.Goal(phase=HandOff.Goal.APPROACH), holding=True)
    assert not node.io.sent


@pytest.mark.parametrize(('transfer_codes', 'expected_attempts', 'delivered'), [
    ([ErrorCode.HANDOFF_RETRY_READY, ErrorCode.OK], 2, True),
    ([ErrorCode.HANDOFF_RETRY_READY] * 3, 3, False),
    ([ErrorCode.ROBOT_SAFETY_STOP], 1, False),
])
def test_handoff_reacquires_top_and_wrist_after_retry_ready(node, transfer_codes, expected_attempts, delivered):
    from work_interfaces.action import HandOff

    phase = HandOff.Goal
    order = []
    transfer = iter(transfer_codes)
    clock = 1_000_000_000
    attempt = 0

    def call(name, request, *args):
        nonlocal clock
        clock += 250_000_000
        sec, nanosec = divmod(clock, 10**9)
        stamp = Time(sec=sec, nanosec=nanosec)
        if name == names.CAPTURE_IMAGE:
            assert request.view_id == 'top_view'
            order.append('top')
            return NS(success=True, origin='FAKE', image=NS(data=b'img', header=NS(stamp=stamp)))
        if name == names.LOCATE_HAND_XY:
            order.append('hand')
            return NS(success=True, origin='FAKE', stamp=request.image.header.stamp,
                      found=True, palm_open=True, has_point=True, point_mm=[450. + attempt, -170., 27.2])
        assert name == names.LOCATE_HAND_DEPTH
        assert list(request.xy_mm) == [450. + attempt - 1, -170.]
        assert list(request.capture_posx) == [372., -214., 320., 0., 180., 90.]
        order.append('depth')
        return NS(success=True, origin='FAKE', stamp=stamp, point_mm=[450. + attempt, -170., 177.])

    def run(name, goal, *args):
        nonlocal attempt
        assert name == names.HANDOFF
        order.append(goal.phase)
        node.io.settled_at = clock
        if goal.phase == phase.APPROACH:
            assert list(goal.xy_mm) == [450. + attempt, -170.]
            attempt += 1
        if goal.phase == phase.TRANSFER:
            assert list(goal.point_mm) == [450. + attempt, -170., 177.]
            code = next(transfer)
            return HandOff.Result(success=code == ErrorCode.OK, error_code=int(code),
                                  motion_started=True, received=code == ErrorCode.OK,
                                  reached_posx=[169., 6., 276., 0., 146., 90.], message='test transfer')
        return HandOff.Result(success=True, motion_started=True,
                              reached_posx=[372., -214., 320., 0., 180., 90.])

    node.io.call, node.io.run = call, run
    ctx = TaskContext(node, Job(JobKind.FETCH, 'hammer'))
    if delivered:
        handoff.deliver(ctx, 'hammer', 'TABLE', _hammer(), '')
        assert node.world.tools['hammer'].location == ToolLocation.HANDED
    else:
        with pytest.raises(TaskEnd) as exc:
            handoff.deliver(ctx, 'hammer', 'TABLE', _hammer(), '')
        assert exc.value.pause and exc.value.outcome == Outcome.HOLD
        assert node.world.tools['hammer'].location == ToolLocation.UNKNOWN
        if expected_attempts == 3:
            assert '3회 실패' in exc.value.reason
    assert order == [phase.PICK_HOME] + (['top', 'hand'] * 3 + [phase.APPROACH, 'depth', phase.TRANSFER]) * expected_attempts


def test_fetch_from_table_measures_depth_with_vision(node):
    """top_view 좌표 -> 로봇이 그 공구 위로(MoveTo 'table') -> 비전이 손목 depth 로 잡을 점 -> 로봇은 그 점으로"""
    node.io.responses = [_board(H01=''), _targets(_hammer()), _above(yaw=30.0)]
    assert fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))[0] == Outcome.PASS
    move = [m for m in node.io.moves if m.pose_name == 'table'][0]
    assert move.has_point and list(move.point_mm) == [400.0, 0.0, 15.0]       # 측정 자세는 로봇이 top_view 좌표로 계산
    refine = node.io.requests[2]
    assert refine.view_id == 'robot_view' and refine.has_capture_posx and list(refine.class_filter) == ['hammer']
    goal = node.io.picks[0]
    assert (goal.pick_from, goal.place_to, goal.has_target) == ('TABLE', 'TRAY', True)
    assert list(goal.target.point_mm) == [403.0, -2.0, 40.0] and goal.target.yaw_deg == 30.0


def test_fetch_from_table_not_found_near_holds_before_pick(node):
    node.io.responses = [_board(H01=''), _targets(_hammer()), _targets()]
    with pytest.raises(TaskEnd) as e:
        fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert e.value.reason == 'not_found_near_table:hammer' and not e.value.pause and node.io.picks == [] and node.said


def test_fetch_from_table_needs_wrist_depth(node):
    from work_interfaces.msg import PreflightItem
    node.preflight_items = [PreflightItem(name='table_refine', level='WARN', detail='robot_view depth 없음')]
    node.io.responses = [_board(H01=''), _targets(_hammer())]
    with pytest.raises(TaskEnd) as e:
        fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert e.value.reason.startswith('table_refine_not_ready') and node.io.picks == []
    assert not any(m.pose_name == 'table' for m in node.io.moves)              # 공구 위로 가지도 않음


@pytest.mark.parametrize('top_heading', [False, True])
def test_table_refine_never_borrows_top_heading(node, top_heading):
    """top_view 의 yaw·방향은 자리 표시일 뿐: 손목이 방향을 모르면 top_view 가 뭐라 하든 멈춘다"""
    top = GraspTarget(class_id='hammer', point_mm=[400.0, 0.0, 15.0], yaw_deg=30.0, heading_known=top_heading,
                      confidence=0.9)
    node.io.responses = [_above(yaw=200.0, heading=False)]
    with pytest.raises(TaskEnd) as e:
        TaskContext(node, Job(JobKind.FETCH, 'hammer')).refine_on_table('hammer', top)
    assert e.value.reason == 'heading_unknown_near_table:hammer' and node.io.picks == []


def test_table_refine_uses_wrist_point_and_yaw_only(node):
    """잡을 점·yaw·방향은 손목 결과 그대로 (top_view 값으로 바꾸지 않는다)"""
    node.io.responses = [_above(yaw=200.0)]
    t = TaskContext(node, Job(JobKind.FETCH, 'hammer')).refine_on_table('hammer', _hammer())
    assert list(t.point_mm) == [403.0, -2.0, 40.0] and t.yaw_deg == 200.0 and t.heading_known
    assert list(node.io.requests[-1].class_filter) == ['hammer']


def test_ranked_stow_remeasures_full_scene_without_switching_class(node):
    other = _above(tool='wrench').targets[0]
    selected = _above(yaw=200.0).targets[0]
    node.io.responses = [_targets(other, selected)]
    ctx = TaskContext(node, Job(JobKind.STOW, 'hammer'))
    t = ctx.refine_on_table('hammer', _hammer(), ranked=True)
    assert t.class_id == 'hammer' and t.yaw_deg == 200.0
    assert list(node.io.requests[-1].class_filter) == []


def test_ranked_stow_missing_selected_holds_without_pick(node):
    node.io.responses = [_above(tool='wrench')]
    ctx = TaskContext(node, Job(JobKind.STOW, 'hammer'))
    with pytest.raises(TaskEnd) as e:
        ctx.refine_on_table('hammer', _hammer(), ranked=True)
    assert e.value.reason == 'not_found_near_table:hammer' and not e.value.pause
    assert node.io.picks == []
    assert list(node.io.requests[-1].class_filter) == []


def test_fetch_from_board_not_found_near_holds_before_pick(node):
    node.io.responses = [_board(H02='hammer'), _targets()]
    with pytest.raises(TaskEnd) as e:
        fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert e.value.reason == 'not_found_near_board:H02' and not e.value.pause and node.io.picks == [] and node.said


def test_fetch_from_board_needs_wrist_depth(node):
    from work_interfaces.msg import PreflightItem
    node.preflight_items = [PreflightItem(name='hook_refine', level='WARN', detail='robot_view depth 없음')]
    node.io.responses = [_board(H02='hammer')]
    with pytest.raises(TaskEnd) as e:
        fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert e.value.reason.startswith('hook_refine_not_ready') and node.io.picks == []
    assert not any(m.pose_name == 'board' for m in node.io.moves)              # 공구 앞으로 가지도 않음


def test_fetch_from_board_without_point_holds(node):
    node.io.responses = [_board(H02='hammer', no_point=('H02',))]
    with pytest.raises(TaskEnd) as e:
        fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert e.value.reason == 'no_board_point:H02' and not e.value.pause and node.io.picks == []


def test_fetch_verify_error_blocks_but_keeps_handed(node):
    failed = InspectBoard.Response(success=False, error_code=int(ErrorCode.NO_FRAME))
    node.io.responses = [_board(H01='hammer'), _near('hammer', 'H01'), failed]
    with pytest.raises(TaskEnd) as e:
        fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert e.value.pause and node.world.location('hammer') == ToolLocation.HANDED


def test_real_robot_rejects_fake_vision(node):
    node.robot.origin = 'REAL'
    node.io.responses = [_board(H01='hammer'), _near('hammer', 'H01')]   # fake 비전 좌표로는 움직이지 않는다
    with pytest.raises(TaskEnd) as e:
        fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert 'origin_mismatch' in e.value.reason and node.io.picks == []


def test_fake_robot_pose_not_used_with_real_vision(node):
    node.io.responses = [_targets(_hammer(), origin='REAL')]
    with pytest.raises(TaskEnd) as e:
        TaskContext(node, Job(JobKind.FETCH, 'hammer')).locate('hook_refine', ['hammer'], [790.0, 0.0, 400.0])
    assert 'origin_mismatch' in e.value.reason


def test_nan_target_is_dropped(node):
    node.io.responses = [_targets(_hammer(float('nan')), _hammer())]
    found = TaskContext(node, Job(JobKind.FETCH, 'hammer')).locate('table_scan')
    assert len(found) == 1 and found[0].point_mm[0] == 400.0


def test_unknown_class_hook_is_not_empty(node):
    node.world.update_board([('H01', True, ''), ('H02', False, '')])
    assert 'H01' not in node.world.empty_hooks() and 'H02' in node.world.empty_hooks()


@pytest.mark.parametrize('unsafe', [True, False])
def test_robot_not_ready_sends_nothing(node, monkeypatch, unsafe):
    monkeypatch.setattr('work_control.tasks.base.ROBOT_WAIT_S', 0.0)
    node.robot.reason, node.robot.is_unsafe = 'not ready', unsafe
    with pytest.raises(TaskEnd) as e:
        TaskContext(node, Job(JobKind.INSPECT, 'step1')).move_to('view_assembly')
    assert e.value.pause is unsafe and node.io.sent == 0


# ---------------- 로봇 상태
def _state(stamp_s, motion='STOPPED', grip='EMPTY', origin='REAL', safety='NORMAL'):
    ns = int(stamp_s * 1e9)
    return RobotState(stamp=Time(sec=ns // 10**9, nanosec=ns % 10**9), origin=origin, motion=motion, grip=grip,
                      safety=safety)


def test_robot_monitor():
    now = [100.0]
    r = RobotMonitor(1.0, clock=lambda: int(now[0] * 1e9))
    assert r.problem() and r.summary()[0] == ''
    r.update(_state(100.0))
    assert r.problem() == '' and r.problem(after=int(100e9))       # 동작이 끝난 뒤에 측정한 상태만 믿는다
    for bad in (dict(motion='MOVING'), dict(grip='HOLDING'), dict(motion='UNKNOWN')):
        r.update(_state(100.0, **bad))
        assert r.problem()
    r.update(_state(1.0))                                          # 방금 받았지만 옛날에 측정한 상태
    assert r.problem() and r.summary()[1] == 'UNKNOWN'
    now[0] = 100.5
    r.update(_state(99.9))                                         # 99.95 에 끝난 동작보다 먼저 측정
    assert r.problem(after=int(99.95e9)) and r.problem(after=int(99.8e9)) == ''
    r.update(_state(105.0))
    assert '시계' in r.problem()
    r.update(_state(100.5))
    r.update(_state(100.5, origin='FAKE'))
    assert '같이' in r.problem()
    now[0] += 2.0
    assert r.problem()


# ---------------- 문장 명령
def say(n, command='', item='', confirm=False):
    n.io.responses = [ParseCommand.Response(success=bool(command), command=command, item_id=item,
                                            needs_confirmation=confirm)]
    n._interpret('문장', 'voice', n.stop_seq, text_id='t1')
    return n.text_results[-1]


def test_stop_words_skip_parsing(node):
    r = node.on_command(JobCommand.Request(command='TEXT', text='스탑!', source='voice'), JobCommand.Response())
    assert r.accepted and node.stopped


def test_clear_sentence_runs_and_unclear_one_asks(node):
    say(node, 'REQUEST_TOOL', 'hammer')
    assert [j.item for j in node.sched.snapshot()[1]] == ['hammer']
    say(node, 'TIDY', confirm=True)
    assert node._valid_pending() and len(node.sched.snapshot()[1]) == 1
    assert cmd(node, 'YES').accepted and len(node.sched.snapshot()[1]) == 2
    assert not cmd(node, 'YES').accepted                     # 한 번만 쓸 수 있다
    say(node)
    assert '못 알아' in node.said[-1]


def test_text_reply_carries_text_id(node):
    r = node.on_command(JobCommand.Request(command='TEXT', text='망치 줘', source='ui'), JobCommand.Response())
    r2 = node.on_command(JobCommand.Request(command='TEXT', text='정리', source='ui'), JobCommand.Response())
    assert r.accepted and r.reply == 'parsing' and r.job_id and r.job_id != r2.job_id
    assert node.texts.get()[4] == r.job_id                   # 해석 결과가 같은 text_id 로 나간다


@pytest.mark.parametrize('command, item, confirm, result, reason', [
    ('', '', False, 'UNRECOGNIZED', 'unrecognized_command'),         # 못 알아들음 -> UI 일반 대화
    ('TEXT', '', False, 'UNRECOGNIZED', 'unrecognized_command'),
    ('CONFIRM_STEP', '', False, 'UNRECOGNIZED', 'unrecognized_command'),
    ('REQUEST_TOOL', 'hammer', False, 'EXECUTED', ''),
    ('TIDY', '', True, 'CONFIRM', ''),
    ('REQUEST_TOOL', 'drill', False, 'REJECTED', 'unknown tool drill')])
def test_every_sentence_gets_one_text_result(node, command, item, confirm, result, reason):
    m = say(node, command, item, confirm)
    assert len(node.text_results) == 1 and m.text_id == 't1' and m.source == 'voice' and m.text == '문장'
    assert (m.result, m.reason) == (result, reason)
    assert m.command == command and m.item_id == item
    assert bool(m.job_id) == (result == 'EXECUTED')


def test_text_result_when_parser_fails_or_stop(node):
    node.io.responses = [CallError(ErrorCode.TIMEOUT, 'parse')]
    node._interpret('정리해', 'ui', node.stop_seq, text_id='t2')
    assert (node.text_results[-1].result, node.text_results[-1].reason) == ('PARSE_ERROR', 'parser_unavailable')
    node.io.responses = [ParseCommand.Response(success=True, command='TIDY')]
    seq = node.stop_seq
    node._block('STOP')
    node._interpret('정리해', 'ui', seq, text_id='t3')
    assert (node.text_results[-1].text_id, node.text_results[-1].result) == ('t3', 'IGNORED')


def test_cancel_all_by_sentence_asks_first(node):
    node.sched.submit(Job(JobKind.FETCH, 'hammer'))
    say(node, 'CANCEL')
    assert len(node.sched.snapshot()[1]) == 1
    assert cmd(node, 'NO').accepted and len(node.sched.snapshot()[1]) == 1


def test_restart_by_sentence_asks_and_expires_on_change(node):
    s = started(node)
    say(node, 'START_ASSEMBLY')
    assert node.session is s and node._valid_pending()
    s.step += 1                                              # 되묻는 사이에 단계가 바뀜
    assert not cmd(node, 'YES').accepted and node.session is s
    say(node, 'START_ASSEMBLY')
    node.pending.expires = 0.0
    assert not cmd(node, 'YES').accepted


def test_stop_during_parsing_drops_result(node):
    node.io.responses = [ParseCommand.Response(success=True, command='TIDY')]
    seq = node.stop_seq
    node._block('STOP')
    node._interpret('정리해', 'voice', seq)
    assert node.sched.snapshot()[1] == [] and node.pending is None


def test_sentences_run_in_spoken_order(node):
    for text in ('정리', '망치'):
        assert node.on_command(JobCommand.Request(command='TEXT', text=text), JobCommand.Response()).accepted
    assert [node.texts.get()[0] for _ in range(2)] == ['정리', '망치']
    for _ in range(5):
        node.on_command(JobCommand.Request(command='TEXT', text='망치'), JobCommand.Response())
    assert not node.on_command(JobCommand.Request(command='TEXT', text='망치'), JobCommand.Response()).accepted
    assert node.on_command(JobCommand.Request(command='TEXT', text='멈춰'), JobCommand.Response()).accepted
    assert node.stopped                                      # 밀려 있어도 정지는 바로


def test_answer_belongs_to_the_question_heard(node):
    yes = ParseCommand.Response(success=True, command='YES')
    say(node, 'TIDY', confirm=True)
    asked = node.pending
    say(node, 'REQUEST_TOOL', 'hammer', confirm=True)        # 대답하기 전에 질문이 바뀜
    node.io.responses = [yes]
    node._interpret('네', 'voice', node.stop_seq, asked)
    assert node.sched.snapshot()[1] == [] and node._valid_pending()
    node.io.responses = [yes]
    node._interpret('네', 'voice', node.stop_seq, node.pending)
    assert [j.item for j in node.sched.snapshot()[1]] == ['hammer']


# ---------------- 조립 판단
def _photo(origin='FAKE', data=b'jpg'):
    res = CaptureImage.Response(success=True, origin=origin)
    res.image.data = data
    return res


def _verdict(verdict, advice='', origin='FAKE'):
    return JudgeAssembly.Response(success=True, origin=origin, verdict=verdict, advice=advice, confidence=0.9)


def inspect(n, *responses):
    """DONE -> 검사 작업 하나 실행. 자동 공구 전달은 뺀다."""
    n.sched.take(lambda j: True)
    assert cmd(n, 'DONE').accepted
    n.io.responses = list(responses)
    n._worker_step()
    return n.results[-1]


def test_photo_goes_from_wrist_camera_to_judge_and_pass_advances(node):
    s = started(node)
    r = inspect(node, _photo(), _verdict('PASS'))
    photo, judge = node.io.requests
    assert node.io.poses == ['view_assembly'] and photo.view_id == 'robot_view'
    assert (judge.product, judge.step_id, bytes(judge.image.data)) == ('assembly_kit', 'step1', b'jpg')
    assert r.outcome == 'PASS' and s.step_id(node.cfg.recipe) == 'step2' and s.waiting and '2단계' in node.said[-1]


def test_whole_assembly_including_start_check(node):
    assert cmd(node, 'START_ASSEMBLY').accepted
    s = node.session
    node.io.responses = [_photo(), _verdict('PASS')]
    node._worker_step()
    assert s.started and s.step_id(node.cfg.recipe) == 'step1'
    for _ in node.cfg.recipe['steps']:
        inspect(node, _photo(), _verdict('PASS'))
    assert not s.active and [r.item_id for r in node.results] == step_ids(node.cfg.recipe)
    assert [j.kind for j in node.sched.snapshot()[1]] == [JobKind.TIDY]


@pytest.mark.parametrize('auto, tools, fetched', [
    (False, ['hammer'], []),                 # 기본: 조립 중 공구 자동 전달 꺼짐 (확인만)
    (True, [], []),                          # 켜도 recipe 에 공구가 없으면 없음
    (True, ['hammer'], ['hammer'])])         # 나중에 다시 켜면 그대로 동작
def test_assembly_tool_fetch_is_off_by_default(node, auto, tools, fetched):
    assert node.cfg.control['assembly']['auto_fetch_tools'] is False
    assert all(not st.get('tools') for st in node.cfg.recipe['steps'])
    node.cfg.control['assembly']['auto_fetch_tools'] = auto
    node.cfg.recipe['steps'][0]['tools'] = tools
    s = assembly.AssemblySession()
    s.active = True
    assembly.advance(node.cfg, node.sched, lambda *_: None, s)      # 시작 확인 통과 -> 1단계
    assert node.sched.pending_items(JobKind.FETCH) == fetched


@pytest.mark.parametrize('responses, outcome, verdict', [
    ([_photo(), _verdict('FAIL', '덜 끼웠어요')], 'FAIL', 'FAIL'),
    ([_photo(), _verdict('UNSURE')], 'HOLD', 'UNSURE'),
    ([_photo(), _verdict('좋음')], 'HOLD', 'UNSURE'),
    ([_photo(), JudgeAssembly.Response(success=False, verdict='PASS')], 'HOLD', 'UNSURE'),
    ([_photo(), CallError(ErrorCode.TIMEOUT, 'judge')], 'HOLD', 'UNSURE'),
    ([_photo(data=b'')], 'HOLD', 'UNSURE'),
    ([CaptureImage.Response(success=False)], 'HOLD', 'UNSURE')])
def test_anything_but_pass_stays_on_step(node, responses, outcome, verdict):
    s = started(node)
    assert inspect(node, *responses).outcome == outcome
    assert s.step == 0 and s.waiting and s.attempts == 1 and s.verdict == verdict
    assert not node.stopped and node.sched.snapshot()[1] == []
    assert inspect(node, _photo(), _verdict('PASS')).outcome == 'PASS' and s.step == 1 and s.attempts == 0


def test_stop_during_judge_drops_late_pass(node):
    s = started(node)
    photo, late = _photo(), _verdict('PASS')

    def call(name, req, timeout, abort=None):
        if isinstance(req, CaptureImage.Request):
            return photo
        cmd(node, 'STOP')
        return late                                          # STOP 뒤에 도착한 PASS
    node.io.call = call
    assert cmd(node, 'DONE').accepted
    node._worker_step()
    assert s.step == 0 and s.waiting and s.attempts == 0 and node.results[-1].outcome == 'HOLD'


@pytest.mark.parametrize('responses', [
    [_photo('FAKE')], [_photo('REAL'), _verdict('PASS', origin='FAKE')]])
def test_real_mode_rejects_fake_photo_or_judge(node, responses):
    node.mode, s = 'real', started(node)
    assert 'origin_mismatch' in inspect(node, *responses).reason and s.step == 0


def test_person_can_confirm_only_after_repeated_failures(node):
    s = started(node)

    def confirm(step='step1', source='admin'):
        return node.on_command(JobCommand.Request(command='CONFIRM_STEP', item_id=step, source=source),
                               JobCommand.Response()).accepted
    for i in range(3):
        assert not confirm() and 'CONFIRM_STEP' not in node.allowed(node.state())
        inspect(node, _photo(), _verdict('UNSURE'))
    assert '담당자' in node.said[-1] and 'CONFIRM_STEP' in node.allowed(node.state())
    assert not confirm(source='voice') and not confirm(source='ui') and not confirm(step='step2')
    say(node, 'CONFIRM_STEP')                                # 문장 해석으로도 안 된다
    assert s.step == 0
    assert confirm() and s.step == 1 and s.verdict == 'MANUAL' and s.attempts == 0
    assert node.results[-1].reason.startswith('manual_confirm') and not confirm() and not confirm('step2')


def test_stop_and_cancel_are_not_attempts(node, monkeypatch):
    s = started(node)
    cmd(node, 'DONE')
    cmd(node, 'CANCEL')
    assert s.waiting and s.attempts == 0


# ---------------- 과정별 카메라
@pytest.mark.parametrize('process', [p for p in PROCESSES if p not in ('hang_check', 'hook_refine', 'table_refine')])
@pytest.mark.parametrize('view', ['top_view', 'side_view', 'robot_view'])
def test_any_process_can_use_any_camera(node, process, view):
    wrist = view == 'robot_view'
    node.cfg.control['views'][process] = {'view': view, 'pose': 'view_assembly'} if wrist else {'view': view}
    assert config_problems(node.cfg) == []
    ctx = TaskContext(node, Job(JobKind.FETCH, 'hammer'))
    if process == 'board_check':
        node.io.responses = [_board(H01='hammer')]
        ctx.inspect_board()
    elif process == 'assembly':
        node.io.responses = [_photo()]
        ctx.capture(process)
    else:
        node.io.responses = [_targets(_hammer())]
        ctx.locate(process, ['hammer'])
        assert node.io.requests[0].has_capture_posx is wrist
    assert node.io.requests[0].view_id == view and node.io.poses == (['view_assembly'] if wrist else [])


@pytest.mark.parametrize('view', ['top_view', 'side_view'])
def test_hang_check_needs_wrist_camera(node, view):
    node.cfg.control['views']['hang_check'] = {'view': view}
    assert any('hang_check' in p for p in config_problems(node.cfg))


@pytest.mark.parametrize('view', [{'view': 'robot_view', 'pose': 'view_assembly'}, {'view': 'side_view', 'pose': 'board'}])
def test_hook_refine_is_wrist_at_board(node, view):
    assert config_problems(node.cfg) == []
    node.cfg.control['views']['hook_refine'] = view
    assert any('hook_refine' in p for p in config_problems(node.cfg))


def test_board_pose_only_for_hook_refine(node):
    node.cfg.control['views']['table_scan'] = {'view': 'robot_view', 'pose': 'board'}
    assert any("'board'" in p for p in config_problems(node.cfg))


@pytest.mark.parametrize('view', [{'view': 'robot_view', 'pose': 'view_assembly'}, {'view': 'top_view', 'pose': 'table'},
                                  {'view': 'robot_view', 'pose': 'board'}])
def test_table_refine_is_wrist_at_table(node, view):
    assert config_problems(node.cfg) == []
    node.cfg.control['views']['table_refine'] = view
    assert any('table_refine' in p for p in config_problems(node.cfg))


def test_table_pose_only_for_table_refine(node):
    node.cfg.control['views']['assembly'] = {'view': 'robot_view', 'pose': 'table'}
    assert any("'table'" in p and 'table_refine' in p for p in config_problems(node.cfg))


def test_hang_check_has_no_pose(node):
    assert config_problems(node.cfg) == []
    node.cfg.control['views']['hang_check'] = {'view': 'robot_view', 'pose': 'view_assembly'}
    assert any('hang_check' in p for p in config_problems(node.cfg))  # 자세는 로봇이 후크 좌표로 계산


def test_fixed_camera_with_pose(node):
    ctx = TaskContext(node, Job(JobKind.FETCH, 'hammer'))
    assert ctx.look('assembly')[0] == 'robot_view'
    node.cfg.control['views']['board_check'] = {'view': 'side_view', 'pose': 'home'}    # 로봇이 비켜 준다
    assert ctx.look('board_check') == ('side_view', None) and node.io.poses == ['view_assembly', 'home']
    assert ctx.look('board_check') == ('side_view', None) and node.io.poses == ['view_assembly', 'home']  # 이미 home


@pytest.mark.parametrize('views', [
    {'assembly': {'view': 'robot_view'}}, {'assembly': {'view': 'no_view'}}, {'assembly': None},
    {'assembly': {'view': 'robot_view', 'pose': 'no_pose'}}, {'assembly': {'view': 'robot_view', 'pose': 'hook'}}])
def test_bad_camera_config_is_found_at_startup(views):
    cfg = Config()
    cfg.control['views'].update(views)
    assert config_problems(cfg)


def test_bad_timeout_is_found_at_startup():
    cfg = Config()
    cfg.control['timeouts_s']['judge'] = cfg.load('llm')['judge_timeout_s']
    assert config_problems(cfg)


# ---------------- 시작 · 생존 신호
def test_control_starts_blocked_and_checks_first(node):
    node.io.clock = lambda: 123
    node._start_stopped()
    assert node.state().value == 'STOPPED' and node.io.settled_at == 123 and node._preflight_request == 'startup'
    assert not cmd(node, 'REQUEST_TOOL', '망치').accepted and not cmd(node, 'START_ASSEMBLY').accepted


def test_heartbeat_stops_when_control_cannot_work(node):
    beats = []
    node.control_id, node.heartbeat_pub = 'id1', NS(publish=lambda m: beats.append(m.data))
    node._worker = NS(is_alive=lambda: True)
    node.heartbeat()
    assert beats == ['id1']
    held, done = threading.Event(), threading.Event()

    def hold_lock():
        with node.lock:
            held.set()
            done.wait(5)
    threading.Thread(target=hold_lock, daemon=True).start()
    held.wait(5)
    node.heartbeat()                                         # lock 이 풀리지 않음
    done.set()
    node._worker = NS(is_alive=lambda: False)                # 작업 스레드가 죽음
    node.heartbeat()
    assert beats == ['id1']


# ---------------- 시작 점검 (preflight)
from work_interfaces.msg import ViewCheck  # noqa: E402
from work_interfaces.srv import CheckVision, SelfCheck  # noqa: E402
from work_control.preflight import used_poses  # noqa: E402


def _checks(node, side=True, judge_problems=(), robot_problems=(), heard='C1', motion='STOPPED', grip='EMPTY',
            safety='NORMAL', origin='FAKE', robot_crash=False, rois=4):
    """preflight 가 부르는 순서: 로봇 점검 -> 비전 점검 -> 조립 판단 점검."""
    views = [ViewCheck(view_id=v, frame_ok=side or v != 'side_view', depth_ok=True, calibrated=True, hook_rois=rois)
             for v in ('robot_view', 'side_view', 'top_view')]
    node.io.responses = [
        SelfCheck.Response(success=not robot_problems and not robot_crash, origin=origin, problems=list(robot_problems)),
        CheckVision.Response(success=True, origin='FAKE', model_ready=True, tray_areas_set=True, views=views),
        SelfCheck.Response(success=not judge_problems, origin='FAKE', problems=list(judge_problems))]
    node.robot.read = lambda after=0: (NS(motion=motion, grip=grip, control_id=heard, origin=origin,
                                          safety=safety, safety_detail=safety), '')
    node.cfg.control['startup']['wait_s'] = 0.0


def _start(node, **checks):
    node.io.clock = lambda: 0
    node._start_stopped()
    _checks(node, **checks)
    node._worker_step()                                     # worker 가 점검을 실행한다


def test_startup_check_passes_to_ready(node):
    node.io.clock = lambda: 0
    node._start_stopped()
    node.checking = True
    assert node.state().value == 'CHECKING' and node.allowed(node.state()) == ['TEXT', 'STOP']
    assert not cmd(node, 'REQUEST_TOOL', '망치').accepted and '점검 중' in node.said[-1]
    node.checking = False
    _start(node)
    assert node.state().value == 'READY' and node.preflight_state == 'PASSED' and '준비됐어요' in node.said[-1]
    assert cmd(node, 'REQUEST_TOOL', '망치').accepted and cmd(node, 'START_ASSEMBLY').accepted
    assert node.results[-1].kind == 'PREFLIGHT' and node.results[-1].outcome == 'PASS'


@pytest.mark.parametrize('checks, failing', [
    (dict(side=False), 'board_check'), (dict(heard=''), 'robot'), (dict(grip='HOLDING'), 'robot'),
    (dict(motion='UNKNOWN'), '로봇 상태를 읽지 못함'),
    (dict(robot_problems=['로봇 상태를 읽을 수 없음']), 'robot'),
    (dict(robot_crash=True), '로봇 자체 점검 실패'),                     # 점검 코드 예외: success=False, problems=[]
    (dict(origin='REAL', safety='UNKNOWN'), '안전 상태를 읽지 못함'),
    (dict(origin='REAL', safety=''), '안전 상태를 읽지 못함'),
    (dict(rois=1), 'hook_rois 1/4개')])                              # 후크 하나만 영역이 있어도 FAIL
def test_startup_check_failure_stays_stopped_until_fixed(node, checks, failing):
    _start(node, **checks)
    assert node.state().value == 'STOPPED' and node.blocked_by_preflight and failing in node.hold_reason
    assert not cmd(node, 'REQUEST_TOOL', '망치').accepted
    assert 'RESUME' in node.allowed(node.state())            # 고친 뒤 재개 -> 다시 점검
    assert cmd(node, 'RESUME').accepted and node._preflight_request == 'resume'
    _checks(node)
    node._worker_step()
    assert node.state().value == 'READY'


def test_assembly_not_ready_only_blocks_assembly(node):
    _start(node, judge_problems=['OpenAI 키 없음'])
    assert node.state().value == 'READY' and '조립 확인은 지금 쓸 수 없어요' in node.said[-1]
    assert 'START_ASSEMBLY' not in node.allowed(node.state())
    assert not cmd(node, 'START_ASSEMBLY').accepted and cmd(node, 'REQUEST_TOOL', '망치').accepted


def test_stop_during_startup_check_is_not_overridden(node, monkeypatch):
    from work_control import preflight as pf
    real_run = pf.Preflight.run

    def run(self):
        cmd(node, 'STOP')                                   # 점검 중 사람이 STOP
        return real_run(self)
    monkeypatch.setattr(pf.Preflight, 'run', run)
    _start(node)
    assert node.state().value == 'STOPPED' and 'STOP' in node.hold_reason and node.blocked_by_preflight
    monkeypatch.setattr(pf.Preflight, 'run', real_run)
    assert cmd(node, 'RESUME').accepted and node._preflight_request == 'resume'      # 점검 없이 READY 가 되지 않음
    _checks(node)
    node._worker_step()
    assert node.state().value == 'READY'


def test_manual_ready_mode_needs_person(node):
    node.cfg.control['startup']['auto_ready'] = False
    _start(node)
    assert node.state().value == 'STOPPED' and '점검 통과' in node.hold_reason
    assert cmd(node, 'RESUME').accepted and node.state().value == 'READY'


def test_preflight_command_queues_and_failure_blocks(node):
    _start(node)
    assert cmd(node, 'PREFLIGHT').accepted and not cmd(node, 'PREFLIGHT').accepted       # 두 번은 안 받음
    node.checking = True                                    # READY 에서 하는 점검: 상태·버튼은 그대로
    assert node.state().value == 'READY' and 'REQUEST_TOOL' in node.allowed(node.state())
    node.checking = False
    _checks(node, side=False)
    node._worker_step()
    assert node.state().value == 'STOPPED' and node.blocked_by_preflight
    cmd(node, 'STOP')                                       # 실패 뒤 STOP 을 눌러도 재개 = 다시 점검
    assert node.blocked_by_preflight and cmd(node, 'RESUME').accepted and node._preflight_request == 'resume'


def test_check_passed_while_stopped_for_other_reason_still_needs_resume(node):
    _start(node)
    cmd(node, 'STOP')
    assert cmd(node, 'PREFLIGHT').accepted
    _checks(node)
    node._worker_step()
    assert node.state().value == 'STOPPED' and node.said[-1] == '점검을 통과했어요.'


def test_config_warnings_name_what_to_fill(node):
    """설정 파일에 무엇이 채워져 있든 같은 결과가 나오게, 시험에 쓰는 값을 여기서 정한다."""
    from work_control.preflight import Preflight
    for p in ('home', 'view_assembly'):
        node.cfg.poses[p] = None
    for h in node.cfg.hooks:
        node.cfg.load('board')['hooks'][h] = None
    node.robot.summary = lambda: ('FAKE', '', '')
    check = Preflight(node)
    check.vision_origin = 'REAL'
    warn = check.config()                                   # fake 로봇: 자세는 안 보고, 후크 위치만 알린다
    assert warn.level == 'WARN' and 'H01' in warn.detail and 'home' not in warn.detail and not warn.required
    node.robot.summary = lambda: ('REAL', '', '')
    warn = check.config()                                   # 실제 로봇: 비어 있는 자세(티칭 필요)도 알린다
    assert all(p in warn.detail for p in ('home', 'view_assembly')) and 'tray' not in warn.detail
    for p in ('home', 'view_assembly'):
        node.cfg.poses[p] = [400.0, 0.0, 300.0, 0.0, 180.0, 0.0]
    for h in node.cfg.hooks:
        node.cfg.load('board')['hooks'][h] = [790.0, 0.0, 400.0]
    assert check.config().level == 'OK'


def test_used_poses_follow_views_and_trays():
    cfg = Config()
    assert set(used_poses(cfg)) == {'home', 'view_assembly'}   # 기본 설정에는 구형 전달 자세 없음
    cfg.control['fetch']['trays'] = ['tray', 'tray_2']
    assert set(used_poses(cfg)) == {'home', 'view_assembly', 'tray', 'tray_2'}


# ---------------- 놓는 자리 (트레이 칸 규칙 없음)
def _locate_with(*targets, trays=()):
    return LocateTools.Response(success=True, origin='FAKE', targets=list(targets), tray_occupied=list(trays))


def _two_trays(node):
    node.cfg.control['fetch']['trays'] = ['tray', 'tray_2']
    node.cfg.poses['tray_2'] = [487.0, 180.0, 52.0, -91.0, 180.0, 0.0]


@pytest.mark.parametrize('on_board', [True, False])
def test_fetch_ignores_tray_occupancy(node, on_board):
    """트레이가 '차 있다'는 결과가 와도 멈추지 않고 첫 놓는 자리에 놓는다"""
    _two_trays(node)
    full = ['tray', 'tray_2']
    node.io.responses = ([_board(H01='hammer'), _near('hammer', 'H01'), _board(H01='')] if on_board
                         else [_board(H01=''), _locate_with(_hammer(), trays=full), _above()])
    assert fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))[0] == Outcome.PASS
    assert node.io.picks[-1].place_id == 'tray'
    rec = node.world.tools['hammer']
    assert rec.location == ToolLocation.HANDED and rec.hook_id == 'tray'


def test_drop_place_skips_slot_without_pose(node):
    _two_trays(node)
    node.cfg.poses['tray'] = None                                # 티칭 전 자리
    node.io.responses = [_board(H01=''), _locate_with(_hammer()), _above()]
    fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert node.io.picks[-1].place_id == 'tray_2'


def test_no_drop_pose_stops_before_picking(node):
    node.cfg.poses['tray'] = None
    node.io.responses = [_board(H01=''), _locate_with(_hammer())]
    with pytest.raises(TaskEnd) as e:
        fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert e.value.reason == 'no_drop_pose' and node.io.picks == []


def test_handed_tool_still_at_drop_spot_is_not_picked_again(node):
    tray = node.cfg.poses['tray']
    node.world.set_tool('hammer', ToolLocation.HANDED, 'tray')
    node.io.responses = [_board(H01=''), _locate_with(_hammer(x=tray[0] + 30.0))]
    assert fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer'))) == (Outcome.PASS, 'already_at_drop')
    assert node.io.picks == [] and '이미 있어요' in node.said[-1]


def test_handed_tool_moved_away_from_drop_spot_is_fetched(node):
    tray = node.cfg.poses['tray']
    node.world.set_tool('hammer', ToolLocation.HANDED, 'tray')
    far = _hammer(x=tray[0] - 300.0)                             # 쓰고 작업대 다른 곳에 내려놓음
    node.io.responses = [_board(H01=''), _locate_with(far), _above(x=far.point_mm[0])]
    assert fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))[0] == Outcome.PASS
    assert node.io.picks[-1].pick_from == 'TABLE'


def test_tidy_picks_up_tool_at_drop_spot(node):
    """정리: 놓는 자리(예전 트레이)의 공구도 작업대 공구로 보고 STOW 를 등록한다"""
    tray = node.cfg.poses['tray']
    node.world.set_tool('hammer', ToolLocation.HANDED, 'tray')
    node.io.responses = [
        _locate_with(_hammer(x=tray[0])),
        _above(x=tray[0]),
    ]
    out = tidy.run_tidy(TaskContext(node, Job(JobKind.TIDY, 'user', 'admin', {'round': 0})))
    assert out == (Outcome.PASS, 'stow_queued:hammer')
    assert node.sched.pending_items(JobKind.STOW) == ['hammer']


# ---------------- 후크 고르기
def test_choose_hook_follows_board_order(node):
    ctx = NS(cfg=node.cfg, hook_point=TaskContext.hook_point)
    hooks = _board(H04='', H01='wrench', H02='').hooks            # 응답 순서와 상관없이 board.yaml 순서
    assert tidy._choose_hook(ctx, hooks) == ('H02', _point('H02'))
    assert tidy._choose_hook(ctx, _board(H05='').hooks) == ('', None)   # board.yaml 에 없는 후크는 쓰지 않음


# ---------------- 움직이기 전 실패
@pytest.mark.parametrize('started', [False, True])
def test_failure_before_motion_does_not_stop_control(node, monkeypatch, started):
    node.world.set_tool('hammer', ToolLocation.SLOT, 'H01')
    def run(name, goal, *a, **k):                       # 공구 앞 이동(MoveTo)은 되고 PickPlace 가 실패
        if not hasattr(goal, 'tool_id'):
            return NS(success=True, reached_posx=[0.0] * 6, motion_started=True)
        return NS(success=False, error_code=int(ErrorCode.UNKNOWN_POSE), failed_stage='CHECK',
                  message='poses.tray 값이 없음', motion_started=started, reached_posx=[0.0] * 6)
    node.io.run = run
    node.cfg.control['views']['board_check'] = {'view': 'side_view'}      # home 이동 없이 바로 PickPlace
    node.cfg.control['views']['table_scan'] = {'view': 'top_view'}
    node.io.responses = [_board(H01='hammer'), _near('hammer', 'H01')]
    assert cmd(node, 'REQUEST_TOOL', '망치').accepted
    node._worker_step()
    assert node.stopped is started
    assert node.world.location('hammer') == (ToolLocation.UNKNOWN if started else ToolLocation.SLOT)


# ---------------- 자세 기억
def test_pose_memory_is_dropped_when_robot_moved_or_stopped(node):
    ctx = TaskContext(node, Job(JobKind.FETCH, 'hammer'))
    ctx.move_to('home')
    ctx.move_to('home')
    assert node.io.poses == ['home']
    node.robot.moved_at = 5                                 # 사람이 로봇을 움직였거나 다른 동작
    ctx.move_to('home')
    assert node.io.poses == ['home', 'home']
    cmd(node, 'STOP')
    assert node.at_pose is None


# ---------------- 설정 교차 검사
@pytest.mark.parametrize('change', [
    lambda c: c.recipe['steps'][0].update(tools=['driver']),
    lambda c: c.load('board').update(hooks=[]),
    lambda c: c.control['fetch'].update(trays=['tray', 'tray_3']),
    lambda c: c.control['fetch'].update(trays=[]),
    lambda c: c.load('robot')['grip'].update(hamer={}),
    lambda c: c.load('cameras')['tools'].update(hamer={}),
    lambda c: c.cameras['side_view']['hook_rois'].update(H05=[0, 0, 1, 1]),
    lambda c: c.control['timeouts_s'].update(service=4.0),                    # udp 영상 대기보다 짧음
    lambda c: c.load('cameras').update(frame_timeout_s=3.0)])
def test_names_must_match_across_config(change):
    cfg = Config()
    assert config_problems(cfg) == []
    change(cfg)
    assert config_problems(cfg)


def test_tool_words_ignore_spaces():
    assert Config().tool_by_word('십자 드라이버') == 'screwdriver' and Config().tool_by_word(' ') == ''


# ---------------- 펜던트 비상정지 (로봇 안전 상태)
def test_pendant_estop_release_and_resume(node):
    from work_interfaces.srv import RecoverRobot
    assert cmd(node, 'REQUEST_TOOL', '망치').accepted                # 큐에 일이 있는 READY
    node._watch_safety('EMERGENCY_STOP', 'EMERGENCY_STOP')            # 펜던트 버튼
    assert node.state().value == 'STOPPED' and 'EMERGENCY_STOP' in node.hold_reason
    assert '비상정지 버튼이 눌렸어요' in node.said[-1] and node.blocked_by_preflight
    assert 'RESUME' not in node.allowed(node.state()) and not cmd(node, 'RESUME').accepted
    assert '버튼이 눌려 있어요' in node.said[-1]

    node._watch_safety('SAFE_OFF', 'SAFE_OFF')                        # 버튼을 풂 -> 서보 꺼짐
    assert '서보를 켜고' in node.said[-1] and 'RESUME' in node.allowed(node.state())
    assert cmd(node, 'RESUME').accepted and node._preflight_request == 'resume'
    _checks(node)
    real_call = node.io.call

    def call(name, req, timeout, abort=None):
        if isinstance(req, RecoverRobot.Request):                     # 로봇이 서보를 켜고 NORMAL 을 알림
            node._watch_safety('NORMAL', 'STANDBY')
            return RecoverRobot.Response(success=True, message='서보 켜짐', safety='NORMAL')
        return real_call(name, req, timeout, abort)
    node.io.call = call
    node._worker_step()
    assert node.state().value == 'READY' and node.sched.snapshot()[1]            # 큐는 그대로 남음
    assert '서보를 다시 켜고 점검할게요' in ' '.join(node.said) and node.said[-1].startswith('점검을 통과')
    assert not any('정상 상태로 돌아왔어요' in x for x in node.said)


def test_safety_stop_during_job_and_check(node):
    node._watch_safety('SAFETY_STOP', 'SAFE_STOP')
    assert node.state().value == 'STOPPED' and '보호 정지' in node.said[-1]
    assert node.robot_safety == 'SAFETY_STOP'
    node._watch_safety('NORMAL', 'STANDBY')                           # 펜던트에서 해제
    assert '정상 상태로 돌아왔어요' in node.said[-1] and node.state().value == 'STOPPED'
    assert cmd(node, 'RESUME').accepted and node._preflight_request == 'resume'   # 다시 점검해야 READY


def test_robot_not_ready_at_startup_is_left_to_the_check(node):
    node.io.clock = lambda: 0
    node._start_stopped()
    node.checking = True
    node._watch_safety('NOT_READY', 'INITIALIZING')                   # 켜지는 중인 로봇
    assert node.said == [] and node.stop_seq == 0                     # 점검을 끊지 않는다
    node.checking = False
    _checks(node, safety='NOT_READY')
    node._worker_step()
    assert node.state().value == 'STOPPED' and 'robot: 로봇 NOT_READY' in node.hold_reason


def test_monitor_refuses_real_robot_with_unknown_safety():
    """실제 로봇은 안전 상태를 모르면 새 동작을 시작하지 않는다. fake 는 Motion.safety 가 없어도 된다"""
    m = RobotMonitor(1.0, clock=lambda: 10**18)
    for origin, safety, refused in (('REAL', 'UNKNOWN', True), ('REAL', '', True), ('REAL', 'NORMAL', False),
                                    ('FAKE', 'UNKNOWN', False)):
        msg = RobotState(origin=origin, motion='STOPPED', grip='EMPTY', safety=safety)
        msg.stamp.sec = 10**9
        m._last = {}
        m.update(msg)
        assert bool(m.problem()) is refused, (origin, safety)


def test_unknown_safety_does_not_stop(node):
    node._watch_safety('UNKNOWN', 'Motion.safety 미구현')
    assert node.state().value == 'READY' and node.said == []


def test_monitor_refuses_motion_when_safety_halted():
    clock = [10**18]
    m = RobotMonitor(1.0, clock=lambda: clock[0])
    msg = RobotState(origin='FAKE', motion='STOPPED', grip='EMPTY', safety='EMERGENCY_STOP')
    msg.stamp.sec = 10**9
    m.update(msg)
    assert 'EMERGENCY_STOP' in m.problem()
    msg.safety = 'NORMAL'
    m.update(msg)
    assert m.problem() == ''


# ---------------- 조립 그만하기 / 조립 촬영 자세 유지
def test_end_assembly_asks_then_tidies(node):
    s = started(node)
    node.sched.submit(Job(JobKind.FETCH, 'wrench', 'system', {'session': s}))     # 자동 공구 전달
    node.sched.submit(Job(JobKind.FETCH, 'hammer', 'voice'))                        # 작업자가 직접 요청
    assert 'END_ASSEMBLY' in node.allowed(node.state())
    assert cmd(node, 'END_ASSEMBLY').accepted and node.session is s and s.active    # 바로 끝내지 않고 묻는다
    assert node.said[-1] == cn.END_QUESTION and 'YES' in node.allowed(node.state())
    assert cmd(node, 'YES').accepted and not node.session.active
    _, q = node.sched.snapshot()
    assert [(j.kind, j.item) for j in q] == [(JobKind.FETCH, 'hammer'), (JobKind.TIDY, 'after_assembly')]
    assert 'END_ASSEMBLY' not in node.allowed(node.state())


def test_end_assembly_no_keeps_session(node):
    s = started(node)
    assert cmd(node, 'END_ASSEMBLY').accepted and cmd(node, 'NO').accepted
    assert node.session is s and s.active and not node.sched.snapshot()[1]


def test_end_assembly_needs_session_and_waits_for_inspect(node):
    assert not cmd(node, 'END_ASSEMBLY').accepted
    s = started(node)
    assert cmd(node, 'END_ASSEMBLY').accepted
    node.sched.current = Job(JobKind.INSPECT, 'step1', 'test', {'session': s})
    assert not cmd(node, 'YES').accepted and node.session is s


def test_back_to_view_after_work_during_assembly(node):
    ctx = TaskContext(node, Job(JobKind.FETCH, 'hammer'))
    assembly.back_to_view(ctx)
    assert node.io.poses == []                                   # 조립 중이 아니면 그대로
    started(node)
    node.sched.submit(Job(JobKind.FETCH, 'wrench'))
    assembly.back_to_view(ctx)
    assert node.io.poses == []                                   # 다음 작업이 있으면 그 뒤에
    node.sched.take(lambda j: True)
    run = assembly.returning_to_view(lambda c: hold('tool_not_found'))
    with pytest.raises(TaskEnd):
        run(ctx)
    assert node.io.poses[-1] == 'view_assembly'                  # 못 찾아도 돌아간다


def test_no_back_to_view_after_robot_problem(node):
    started(node)
    run = assembly.returning_to_view(lambda c: hold('grasp', pause=True))
    with pytest.raises(TaskEnd):
        run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert node.io.poses == []


def test_handoff_second_hand_depth_sends_plan_point(node):
    from work_interfaces.action import HandOff

    phase = HandOff.Goal
    node.cfg.control.setdefault('handoff', {})['hand_depth_samples'] = 2
    zs = iter([177., 181.])
    clock = 1_000_000_000
    sent = []

    def call(name, request, *args):
        nonlocal clock
        clock += 250_000_000
        sec, nanosec = divmod(clock, 10**9)
        stamp = Time(sec=sec, nanosec=nanosec)
        if name == names.CAPTURE_IMAGE:
            return NS(success=True, origin='FAKE', image=NS(data=b'img', header=NS(stamp=stamp)))
        if name == names.LOCATE_HAND_XY:
            return NS(success=True, origin='FAKE', stamp=request.image.header.stamp,
                      found=True, palm_open=True, has_point=True, point_mm=[450., -170., 27.2])
        return NS(success=True, origin='FAKE', stamp=stamp, point_mm=[450., -170., next(zs)])

    def run(name, goal, *args):
        node.io.settled_at = clock
        if goal.phase == phase.TRANSFER:
            sent.append((list(goal.plan_point_mm), list(goal.point_mm)))
            return HandOff.Result(success=True, motion_started=True, received=True, reached_posx=[169., 6., 276., 0., 146., 90.])
        return HandOff.Result(success=True, motion_started=True, reached_posx=[372., -214., 320., 0., 180., 90.])

    node.io.call, node.io.run = call, run
    handoff.deliver(TaskContext(node, Job(JobKind.FETCH, 'hammer')), 'hammer', 'TABLE', _hammer(), '')
    assert sent == [([450., -170., 177.], [450., -170., 181.])]


def test_stow_second_hang_measurement_is_sent_as_latest_with_plan(node):
    node.cfg.control['tidy']['hang_samples'] = 2
    node.io.responses = [_board(H01=''), _targets(_hammer()), _above(), _hang(), _hang(off=(3.0, 2.0)), _board(H01='hammer')]
    assert tidy.run_stow(TaskContext(node, Job(JobKind.STOW, 'hammer')))[0] == Outcome.PASS
    second = node.io.picks[1]
    assert list(second.plan_pin_mm) == [790.0, 100.0, 400.0] and list(second.pin_mm) == [790.0, 103.0, 402.0]
    assert len(node.io.requests) == 6                                   # 보드 · 공구 · 공구 · LocateHang 두 번 · 보드


def test_stow_rejects_second_measurement_of_wrong_hook(node, monkeypatch):
    monkeypatch.setenv('WORK_RL_SAMPLES', '2')
    node.io.responses = [_board(H01=''), _targets(_hammer()), _above(), _hang(), _hang(off=(90.0, 0.0))]
    with pytest.raises(TaskEnd) as error:
        tidy.run_stow(TaskContext(node, Job(JobKind.STOW, 'hammer')))
    assert error.value.pause and error.value.reason.startswith('pin_not_at_hook:H01')
    assert len(node.io.picks) == 1 and node.world.location('hammer') == ToolLocation.UNKNOWN


def test_default_fetch_without_handoff_holds_before_pick(node):
    from pathlib import Path
    node.cfg = Config(str(Path(__file__).resolve().parents[2] / 'work_bringup' / 'config'))
    assert 'trays' not in node.cfg.control['fetch'] and 'tray' not in node.cfg.poses
    assert fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer'))) == (Outcome.HOLD, 'handoff_disabled')
    assert not node.io.requests and not node.io.sent


def test_default_fetch_inherits_enabled_handoff(node, monkeypatch):
    node.handoff_enabled = True
    node.cfg.control['fetch'].pop('trays')
    node.cfg.poses.pop('tray')
    node.io.responses = [_board(H02='hammer'), _near('hammer', 'H02'), _board(H02='')]
    deliveries = []
    monkeypatch.setattr(handoff, 'deliver', lambda ctx, tool, source, target, hook: deliveries.append((tool, source, hook)))
    assert fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer', 'system')))[0] == Outcome.PASS
    assert deliveries == [('hammer', 'HOOK', 'H02')] and not node.io.picks
