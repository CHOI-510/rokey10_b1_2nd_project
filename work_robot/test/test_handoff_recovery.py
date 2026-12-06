import time
from types import SimpleNamespace

import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time
from work_common.config import Config
from work_common.errors import ErrorCode
from work_common.types import RobotGrip, RobotMotion, RobotSafety
from work_interfaces.action import HandOff
from work_robot.handoff import Handoff
from work_robot.motion import HandoffDescentError, Motion, MotionError


HOME = [169., 6., 276., 0., 146., 90.]
SCAN_Z = float(Config().load('robot')['handoff']['scan_z_mm'])   # robot.yaml 값을 그대로 (바뀌어도 테스트가 깨지지 않게)
_OFF = Config().load('robot')['handoff'].get('scan_offset_xy_mm', [0., 0.])   # 측정 TCP = 손 xy + 이 값 (robot.yaml)
SCAN = [455. + float(_OFF[0]), -170. + float(_OFF[1]), SCAN_Z, 0., 180., 90.]   # 손 (455, -170) 을 잰 측정 자세


class FakeMotion(Motion):
    def __init__(self, fail_recovery):
        super().__init__()
        self.pos = SCAN.copy()
        self.calls = []
        self.fail_descent = True
        self.fail_recovery = fail_recovery

    def state(self):
        return RobotMotion.STOPPED, RobotGrip.HOLDING, time.monotonic()

    def safety(self):
        return RobotSafety.NORMAL, ''

    def current_posx(self):
        return self.pos

    def move_to(self, pose):
        self.calls.append(('via', list(pose)))
        self.pos = list(pose)

    def move_line(self, stage, name, pose, vel=None, acc=None):
        self.calls.append((name, list(pose)))
        self.pos = list(pose)

    def descend_until_contact(self, stage, name, target, vel_mm_s, contact_n):
        self.calls.append((name, list(target)))
        if self.fail_descent:
            self.pos[2] = 120.
            raise HandoffDescentError(stage, 'unexpected contact')
        self.pos = list(target)

    def move_joints(self, name, joints):
        self.calls.append((name, list(joints)))
        if self.fail_recovery:
            raise MotionError('HOME', 'home move failed')
        self.pos = HOME.copy()

    def release(self):
        self.calls.append(('release',))

    def grip_width(self):
        return float(Config().grip('hammer')['open_mm'])


def build_handoff(fail_recovery=False):
    motion = FakeMotion(fail_recovery)
    node = SimpleNamespace(
        cfg=Config(), motion=motion, workspace={'x': [100., 890.], 'y': [-300., 300.], 'z': [20., 650.]},
        max_width=110., grip_tol=9.,
        declare_parameter=lambda name, value: SimpleNamespace(value=value),
        _numbers=lambda name, value, n: list(value),
        _pose=lambda name: ('joints', [0., -55., 116., 0., 85., 90.]),
        get_clock=lambda: SimpleNamespace(now=lambda: SimpleNamespace(nanoseconds=time.time_ns())),
        event=lambda *args, **kwargs: None,
    )

    def execute(handle, action, body):
        result = action.Result()
        try:
            body(handle.request, result, lambda *args: None)
        except MotionError as error:
            result.error_code, result.message = int(error.code), error.message
        else:
            result.success = True
        return result

    node._execute = execute
    handoff = Handoff(node)
    handoff.session = (('J1', 'hammer'), 'SCAN', SCAN.copy())
    return motion, handoff


def goal(phase, **kwargs):
    return SimpleNamespace(request=HandOff.Goal(phase=phase, job_id='J1', tool_id='hammer', **kwargs))


def transfer():
    sec, nanosec = divmod(time.time_ns(), 10**9)
    return goal(HandOff.Goal.TRANSFER, point_mm=[455., -170., 57.], stamp=Time(sec=sec, nanosec=nanosec))   # 매트 위 손


def test_contact_preserves_grip_and_same_job_can_approach_again():
    motion, handoff = build_handoff()

    result = handoff.execute(transfer())

    assert not result.success and not result.received
    assert result.error_code == ErrorCode.HANDOFF_RETRY_READY
    assert list(result.reached_posx) == HOME
    assert [call[0] for call in motion.calls] == ['handoff_over', 'handoff_down', 'handoff_recovery_up', 'home']
    assert motion.calls[2][1] == [455., -170., SCAN_Z, 0., 180., 90.]
    assert handoff.session == (('J1', 'hammer'), 'HOME', HOME)
    assert handoff.execute(goal(HandOff.Goal.APPROACH, xy_mm=[455., -170.])).success

    motion.fail_descent = False
    assert handoff.execute(transfer()).received
    assert [call[0] for call in motion.calls].count('release') == 1


def test_failed_home_recovery_does_not_allow_retry_or_release():
    motion, handoff = build_handoff(fail_recovery=True)

    result = handoff.execute(transfer())

    assert not result.success and not result.received
    assert result.error_code == ErrorCode.MOTION_FAILED and handoff.session is None
    assert all(call[0] != 'release' for call in motion.calls)


def test_z_correction_limits_jump_from_plan_point():
    from work_robot.correction import ZCorrection
    downs = []
    for mode in ('none', 'direct'):
        motion, handoff = build_handoff()
        motion.fail_descent = False
        handoff.zcorr = ZCorrection(mode, limit_mm=15.)
        g = transfer()
        g.request.point_mm = [455., -170., 80.]            # 최근 잰 손 z
        g.request.plan_point_mm = [455., -170., 40.]       # 처음 잰 손 z (40 mm 차이)
        assert handoff.execute(g).received
        downs.append(next(c[1][2] for c in motion.calls if c[0] == 'handoff_down'))
    assert abs((downs[0] - downs[1]) - 25.) < 1e-6        # direct: 40 -> 15 로 제한, 목표가 25 mm 낮아짐
