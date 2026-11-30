import queue
import threading
from types import SimpleNamespace as NS

import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time  # noqa: E402
from work_common.config import Config  # noqa: E402
from work_common.errors import ErrorCode  # noqa: E402
from work_common.types import JobKind, Outcome, ToolLocation  # noqa: E402
from work_control import control_node as cn  # noqa: E402
from work_control.clients import CallError  # noqa: E402
from work_control.scheduler import Job, Scheduler  # noqa: E402
from work_control.tasks import assembly, fetch, tidy  # noqa: E402
from work_control.tasks.base import TaskContext, TaskEnd, hold  # noqa: E402
from work_control.world import World  # noqa: E402
from work_interfaces.msg import GraspTarget, HookState  # noqa: E402
from work_interfaces.msg import RobotState  # noqa: E402
from work_interfaces.srv import (CaptureImage, InspectBoard, JobCommand, JudgeAssembly,  # noqa: E402
                                 LocateTools, ParseCommand)
from work_control.startup import PROCESSES, config_problems  # noqa: E402
from work_control.robot_monitor import RobotMonitor  # noqa: E402


class Io:
    def __init__(self):
        self.goals, self.cancels, self.responses = [], 0, []
        self.sent, self.settled_at, self.requests, self.poses = 0, 0, [], []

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
        return NS(success=True, reached_posx=[0.0] * 6)


class Robot:
    def __init__(self):
        self.origin, self.reason, self.is_unsafe = 'FAKE', '', False

    def summary(self):
        return self.origin, 'STOPPED', 'EMPTY'

    def problem(self, after=0.0):
        return self.reason

    def unsafe(self):
        return self.is_unsafe


@pytest.fixture
def node():
    n = cn.ControlNode.__new__(cn.ControlNode)     # ROS 통신 없이 로직만
    n.cfg, n.sched, n.io = Config(), Scheduler(), Io()
    n.world = World(n.cfg.tools.keys(), n.cfg.hooks.keys())
    n.session, n.lock = assembly.AssemblySession(), threading.RLock()
    n.stopped, n.stop_seq, n.last_reason = False, 0, ''
    n.hold_reason, n.pending, n.robot, n.mode = '', None, Robot(), 'fake'
    n.texts = queue.Queue(maxsize=5)
    n.said, n.results = [], []
    n.announce = lambda text, job_id='': n.said.append(text)
    n.event = lambda *a, **k: None
    n.publish_status = lambda: None
    n.now_msg = Time
    n.result_pub = NS(publish=n.results.append)
    n.get_logger = lambda: NS(error=lambda *_: None)
    return n


def cmd(n, command, item=''):
    return n.on_command(JobCommand.Request(command=command, item_id=item, source='test'), JobCommand.Response())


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
def _board(**hooks):
    return InspectBoard.Response(success=True, origin='FAKE', hooks=[
        HookState(hook_id=h, occupied=bool(c), class_id=c) for h, c in hooks.items()])


def _targets(*targets, origin='FAKE'):
    return LocateTools.Response(success=True, origin=origin, targets=list(targets))


def _hammer(x=400.0):
    return GraspTarget(class_id='hammer', point_mm=[x, 0.0, 15.0], heading_known=True, confidence=0.9)


def test_stow_does_not_use_old_coordinates(node):
    node.io.responses = [_board(H01=''), _targets()]
    with pytest.raises(TaskEnd) as e:
        tidy.run_stow(TaskContext(node, Job(JobKind.STOW, 'hammer', payload={'target': _hammer()})))
    assert e.value.reason == 'tool_moved_before_stow' and node.io.sent == 0


@pytest.mark.parametrize('hung, ok', [('hammer', True), ('wrench', False), ('', False)])
def test_stow_checks_tool_class(node, hung, ok):
    node.io.responses = [_board(H01=''), _targets(_hammer()), _board(H01=hung)]
    ctx = TaskContext(node, Job(JobKind.STOW, 'hammer'))
    if ok:
        assert tidy.run_stow(ctx)[0] == Outcome.PASS
    else:
        with pytest.raises(TaskEnd) as e:
            tidy.run_stow(ctx)
        assert e.value.pause and node.world.location('hammer') == ToolLocation.UNKNOWN


def test_fetch_verify_error_blocks_but_keeps_handed(node):
    failed = InspectBoard.Response(success=False, error_code=int(ErrorCode.NO_FRAME))
    node.io.responses = [_board(H01='hammer'), failed]
    with pytest.raises(TaskEnd) as e:
        fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert e.value.pause and node.world.location('hammer') == ToolLocation.HANDED


def test_real_robot_rejects_fake_vision(node):
    node.robot.origin = 'REAL'
    node.io.responses = [_board(H01='hammer')]         # 좌표 없이 후크 점유만 써도 막는다
    with pytest.raises(TaskEnd) as e:
        fetch.run(TaskContext(node, Job(JobKind.FETCH, 'hammer')))
    assert 'origin_mismatch' in e.value.reason and node.io.sent == 0


def test_fake_robot_pose_not_used_with_real_vision(node):
    node.io.responses = [_targets(_hammer(), origin='REAL')]
    with pytest.raises(TaskEnd) as e:
        TaskContext(node, Job(JobKind.STOW, 'hammer')).locate('table_refine', ['hammer'])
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
def _state(stamp_s, motion='STOPPED', grip='EMPTY', origin='REAL'):
    ns = int(stamp_s * 1e9)
    return RobotState(stamp=Time(sec=ns // 10**9, nanosec=ns % 10**9), origin=origin, motion=motion, grip=grip)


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
    n._interpret('문장', 'voice', n.stop_seq)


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
    assert (judge.product, judge.step_id, bytes(judge.image.data)) == ('demo_toy', 'step1', b'jpg')
    assert r.outcome == 'PASS' and s.step_id(node.cfg.recipe) == 'step2' and s.waiting and '2단계' in node.said[-1]


def test_whole_assembly_including_start_check(node):
    assert cmd(node, 'START_ASSEMBLY').accepted
    s = node.session
    node.io.responses = [_photo(), _verdict('PASS')]
    node._worker_step()
    assert s.started and s.step_id(node.cfg.recipe) == 'step1'
    for _ in range(3):
        inspect(node, _photo(), _verdict('PASS'))
    assert not s.active and [r.item_id for r in node.results] == ['start', 'step1', 'step2', 'step3']
    assert [j.kind for j in node.sched.snapshot()[1]] == [JobKind.TIDY]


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
@pytest.mark.parametrize('process', PROCESSES)
@pytest.mark.parametrize('view', ['top_view', 'side_view', 'robot_view'])
def test_any_process_can_use_any_camera(node, process, view):
    wrist = view == 'robot_view'
    node.cfg.control['views'][process] = {'view': view, 'pose': 'view_table'} if wrist else {'view': view}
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
        ctx.locate(process, ['hammer'], 'board_H01')
        assert node.io.requests[0].has_capture_posx is wrist
    assert node.io.requests[0].view_id == view and node.io.poses == (['view_table'] if wrist else [])


def test_hook_pose_and_fixed_camera_with_pose(node):
    ctx = TaskContext(node, Job(JobKind.FETCH, 'hammer'))
    assert ctx.look('hook_refine', 'board_H03')[0] == 'robot_view'
    node.cfg.control['views']['board_check'] = {'view': 'side_view', 'pose': 'home'}    # 로봇이 비켜 준다
    assert ctx.look('board_check') == ('side_view', None) and node.io.poses == ['board_H03', 'home']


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
def test_control_starts_stopped_until_person_resumes(node):
    node.io.clock = lambda: 123
    node._start_stopped()
    assert node.state().value == 'STOPPED' and node.hold_reason and node.io.settled_at == 123
    assert not cmd(node, 'REQUEST_TOOL', '망치').accepted and not cmd(node, 'START_ASSEMBLY').accepted
    node.robot.reason = '로봇이 멈춘 상태가 아니에요 (MOVING)'
    assert not cmd(node, 'RESUME').accepted
    node.robot.reason = ''
    assert cmd(node, 'RESUME').accepted and cmd(node, 'REQUEST_TOOL', '망치').accepted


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
