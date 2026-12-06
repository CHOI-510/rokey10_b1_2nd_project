"""관제 + Fake 세계를 이어서 끝까지 돌린다 (ROS 통신 없이 서비스·Action 콜백을 직접 부른다).
TIDY PASS 는 STOW 작업을 큐에 넣은 것뿐이다 -> 개별 STOW PASS 와 후크에 실제로 걸렸는지까지 본다."""
import queue
import threading
from types import SimpleNamespace as NS

import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time  # noqa: E402
from work_common import names  # noqa: E402
from work_common.config import Config  # noqa: E402
from work_common.types import RobotMotion, RobotSafety  # noqa: E402
from work_control import control_node as cn  # noqa: E402
from work_control.scheduler import Scheduler  # noqa: E402
from work_control.tasks import assembly  # noqa: E402
from work_control.world import World  # noqa: E402
from work_fake.fake_world import FakeWorld  # noqa: E402
from work_interfaces.srv import (CaptureImage, InspectBoard, JobCommand, JudgeAssembly,
                                 LocateHang, LocateTools, ReleaseGripper)  # noqa: E402


def make_world(scenario='normal'):
    w = FakeWorld.__new__(FakeWorld)
    w.cfg, w.lock, w.scenario = Config(), threading.RLock(), scenario
    # Test the historical fallback only with explicit fixture settings.
    w.cfg.control['fetch'].update(trays=['tray'], handed_radius_mm=150)
    w.cfg.poses['tray'] = [487.06, 7.69, 52.67, -90.965, 180.0, 0.0]
    w.hooks = {h: '' for h in w.cfg.hooks}
    w.table, w.tray = {}, {t: '' for t in w.cfg.control['fetch']['trays']}
    for i, tool in enumerate(w.cfg.tools):                  # FakeWorld.__init__ 과 같은 배치
        if i < len(w.hooks):
            w.hooks[w.cfg.hooks[i]] = tool
        else:
            w.table[tool] = (360.0 + 50 * len(w.table), 150.0)
    if scenario == 'heading_unknown':
        w._remove_from_hooks('cutter')
        w.table['cutter'] = (350.0, 120.0)
    w.pose, w.look_point, w.held, w.free_at = '', None, '', 0.0
    w.safety, w.busy, w.motion, w.speed = RobotSafety.NORMAL, False, RobotMotion.STOPPED, 0.0
    w.grasp_fail_once = w.hold_once = w.estop_once = w.judge_once = w.no_frame_once = False
    w.capture_count = 0
    w.watch = NS(problem=lambda: '', start=lambda: False)
    w.event, w.now_msg, w.publish_state = (lambda *a, **k: None), Time, (lambda: None)
    return w


class FakeIo:
    """관제의 io 를 Fake 세계의 콜백으로 바로 잇는다"""
    def __init__(self, w):
        self.w, self.settled_at = w, 0
        self.services = {
            names.INSPECT_BOARD: (w.inspect_board, InspectBoard.Response),
            names.LOCATE_TOOLS: (w.locate, LocateTools.Response),
            names.LOCATE_HANG: (w.locate_hang, LocateHang.Response),
            names.CAPTURE_IMAGE: (w.capture_image, CaptureImage.Response),
            names.JUDGE_ASSEMBLY: (w.judge, JudgeAssembly.Response),
            names.RELEASE_GRIPPER: (w.release_gripper, ReleaseGripper.Response),
        }
        self.actions = {names.MOVE_TO: w.move_to, names.PICK_PLACE: w.pick_place}

    def call(self, name, req, timeout, abort=None):
        callback, response_type = self.services[name]
        return callback(req, response_type())

    def run(self, name, goal, timeout, feedback=None, abort=None):
        handle = NS(request=goal, is_cancel_requested=False, publish_feedback=lambda fb: None,
                    succeed=lambda: None, canceled=lambda: None)
        return self.actions[name](handle)

    def pending(self):
        return []

    def cancel_pending(self):
        pass

    def ready(self, name):
        return True

    def missing(self):
        return []


class Robot:
    def __init__(self, w):
        self.w, self.moved_at = w, 0

    def summary(self):
        return 'FAKE', 'STOPPED', 'HOLDING' if self.w.held else 'EMPTY'

    def problem(self, after=0.0, holding=False):
        return '' if bool(self.w.held) == holding else f'grip mismatch (held={self.w.held!r})'

    def unsafe(self):
        return bool(self.w.held)


def make_control(w):
    n = cn.ControlNode.__new__(cn.ControlNode)
    n.cfg, n.sched, n.io = Config(), Scheduler(), FakeIo(w)
    n.cfg.control['fetch'].update(trays=['tray'], handed_radius_mm=150)
    n.cfg.poses['tray'] = [487.06, 7.69, 52.67, -90.965, 180.0, 0.0]
    n.world = World(n.cfg.tools.keys(), n.cfg.hooks)
    n.session, n.lock = assembly.AssemblySession(), threading.RLock()
    n.stopped, n.stop_seq, n.last_reason = False, 0, ''
    n.hold_reason, n.pending, n.robot, n.mode = '', None, Robot(w), 'fake'
    n.texts = queue.Queue(maxsize=5)
    n.at_pose, n.checking, n.blocked_by_preflight, n._preflight_request = None, False, False, None
    n.preflight_items, n.preflight_state, n.control_id, n.closing = [], '', 'C1', threading.Event()
    n.handoff_enabled = False
    n.robot_safety, n.safety_blocked = 'NORMAL', False
    n.releasing, n._spawn = False, lambda fn: fn()      # 그리퍼 열기는 스레드 없이 바로
    n.said, n.results = [], []
    n.announce = lambda text, job_id='': n.said.append(text)
    n.event = lambda *a, **k: None
    n.publish_status = lambda: None
    n.now_msg = Time
    n.result_pub = NS(publish=n.results.append)
    n.get_logger = lambda: NS(error=lambda *_: None)
    return n


def command(n, cmd, item=''):
    return n.on_command(JobCommand.Request(command=cmd, item_id=item, source='test'), JobCommand.Response())


def run_all(n, limit=20):
    for _ in range(limit):
        if not n.sched.snapshot()[1] and not n.sched.snapshot()[0]:
            return
        n._worker_step()
    raise AssertionError('작업이 끝나지 않음')


def results(n):
    return [(r.kind, r.item_id, r.outcome, r.reason) for r in n.results]


def test_fetch_then_tidy_hangs_tool_back():
    w = make_world()
    n = make_control(w)
    first_hook = next(h for h, t in w.hooks.items() if t == 'screwdriver')
    assert command(n, 'REQUEST_TOOL', 'screwdriver').accepted
    run_all(n)
    assert w.tray['tray'] == 'screwdriver' and w.hooks[first_hook] == ''
    assert command(n, 'TIDY').accepted
    run_all(n)
    out = results(n)
    assert ('STOW', 'screwdriver', 'PASS', f'stowed:{first_hook}') in out, out
    assert w.hooks[first_hook] == 'screwdriver' and not w.held and not n.stopped
    assert all(r[2] == 'PASS' for r in out), out


@pytest.mark.parametrize("vision_order", [False, True])
def test_heading_unknown_tool_is_left_on_table(vision_order):
    """두 정리 방식 모두 방향을 모르는 공구는 집지 않는다."""
    w = make_world("heading_unknown")
    n = make_control(w)
    n.cfg.control["tidy"]["vision_order"] = vision_order
    assert command(n, "TIDY").accepted
    run_all(n)
    assert "cutter" in w.table and not n.stopped and not w.held

    out = results(n)
    stows = [r for r in out if r[:2] == ("STOW", "cutter")]
    if vision_order:
        assert not stows, out
        assert any(
            kind == "TIDY" and outcome == "HOLD" and reason == "vision_order_no_eligible_target"
            for kind, _, outcome, reason in out
        ), out
    else:
        assert stows and all(
            r[2:] == ("HOLD", "heading_unknown_near_table:cutter") for r in stows
        ), out


def test_stopped_holding_tool_needs_gripper_release_before_resume():
    """멈춘 채 공구를 쥐고 있으면 재개가 거절된다 -> 그리퍼 열기 -> 재개"""
    w = make_world()
    n = make_control(w)
    w.held, n.stopped, n.hold_reason = 'hammer', True, 'STOP'
    assert not command(n, 'RESUME').accepted
    assert command(n, 'RELEASE_GRIPPER').accepted
    assert w.held == '' and 'hammer' in w.table and n.said[-1] == '그리퍼를 열었어요.'
    assert command(n, 'RESUME').accepted and not n.stopped


def test_home_moves_fake_robot_home():
    w = make_world()
    n = make_control(w)
    assert command(n, 'HOME').accepted
    run_all(n)
    assert w.pose == 'home' and results(n)[-1][3] == 'home_reached'
