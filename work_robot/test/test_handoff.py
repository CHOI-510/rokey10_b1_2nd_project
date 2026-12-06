"""HandOff 손 위 수직 하강: 목표 전에 닿으면 열지 않고 쥔 채 위로 빠져 중단, 닿지 않으면 열고 복귀."""
import time
import types

import pytest
from builtin_interfaces.msg import Time
from work_common.types import RobotGrip, RobotMotion, RobotSafety
from work_interfaces.action import HandOff

from work_robot.handoff import Handoff
from work_common.errors import ErrorCode
from work_robot.motion import HandoffDescentError, MotionError

G = HandOff.Goal
HOME_X = [169.0, 6.0, 276.0, 0.0, 146.0, 90.0]


class FakeMotion:
    def __init__(self, hit=None):
        self.pos, self.calls, self.hit = list(HOME_X), [], hit

    def state(self): return RobotMotion.STOPPED, RobotGrip.HOLDING, time.monotonic()
    def safety(self): return RobotSafety.NORMAL, ''
    def current_posx(self): return list(self.pos)
    def check_abort(self): pass
    def grip_width(self): return 50.0

    def move_to(self, p):
        self.calls.append(('move_to', p[:3])); self.pos = list(p)

    def move_line(self, stage, name, p, vel=None, acc=None):
        self.calls.append((name, p[:3])); self.pos = list(p)

    def descend_until_contact(self, stage, name, target, vel, contact_n):
        self.calls.append((name, target[:3], vel, contact_n)); self.pos = list(target)
        if isinstance(self.hit, Exception):
            raise self.hit
        return self.hit

    def move_joints(self, name, q):
        self.calls.append(('home', q)); self.pos = list(HOME_X)

    def release(self):
        self.calls.append(('release',))


class Cfg:
    cameras = {'top_view': {'table_z_mm': 27.2}}
    handoff = {'scan_z_mm': 320, 'camera_over_hand': True, 'via_xy_mm': [450.0, 0.0]}   # 예전 값 (손을 들고 측정)

    def load(self, key):
        return {'table': {'view_cam_in_tool_mm': [33.9, 77.8, -179.4], 'grasp_dz_mm': 24},
                'handoff': {'vel_mm_s': 30, 'contact_n': 5.0, 'clearance_mm': [0.0, 0.0, 30.0], **self.handoff}}

    def grip(self, tool): return {'open_mm': 50.0}


class Node:
    workspace = {'x': [150, 890], 'y': [-300, 300], 'z': [20, 650]}
    max_width, grip_tol = 110, 9

    def __init__(self, motion):
        self.cfg, self.motion, self.events = Cfg(), motion, []

    def declare_parameter(self, name, value): return types.SimpleNamespace(value=value)
    def _numbers(self, name, value, n): return [float(v) for v in value]
    def _pose(self, name): return 'joints', [0, -55, 116, 0, 85, 90]
    def get_clock(self): return types.SimpleNamespace(now=lambda: types.SimpleNamespace(nanoseconds=time.time_ns()))
    def event(self, msg, **kw): self.events.append(msg)


def run(hit):
    m = FakeMotion(hit)
    h = Handoff(Node(m))
    h.session = (('J1', 'hammer'), 'HOME', list(HOME_X))
    res = types.SimpleNamespace(reached_posx=None, received=False)
    h.body(G(phase=G.APPROACH, job_id='J1', tool_id='hammer', xy_mm=[450.0, -180.0]), res, lambda *a: None)
    now = time.time_ns()
    goal = G(phase=G.TRANSFER, job_id='J1', tool_id='hammer', point_mm=[455.0, -170.0, 177.0],
             stamp=Time(sec=now // 10**9, nanosec=now % 10**9))
    return m, h, res, goal


def test_scan_offset_without_camera_over_hand():
    """camera_over_hand false + scan_offset_xy_mm [-70, 0]: 측정 TCP = 상단 카메라 손 xy + (-70, 0), z 150. 건넬 때는 잰 손 위."""
    m = FakeMotion(None)
    node = Node(m)
    node.cfg.handoff = {'scan_z_mm': 150, 'camera_over_hand': False, 'scan_offset_xy_mm': [-70.0, 0.0], 'via_xy_mm': [365.0, 6.0]}
    h = Handoff(node)
    h.session = (('J1', 'hammer'), 'HOME', list(HOME_X))
    res = types.SimpleNamespace(reached_posx=None, received=False)
    h.body(G(phase=G.APPROACH, job_id='J1', tool_id='hammer', xy_mm=[450.0, -180.0]), res, lambda *a: None)
    assert m.calls[0] == ('move_to', [365.0, 6.0, 150.0]) and m.calls[1][1] == pytest.approx([380.0, -180.0, 150.0])
    now = time.time_ns()
    h.body(G(phase=G.TRANSFER, job_id='J1', tool_id='hammer', point_mm=[455.0, -170.0, 57.0],
             stamp=Time(sec=now // 10**9, nanosec=now % 10**9)), res, lambda *a: None)
    assert ('handoff_over', [455.0, -170.0, 150.0]) in m.calls and res.received is True


def test_handoff_goes_over_hand_down_releases_and_returns():
    m, h, res, goal = run(hit=None)
    h.body(goal, res, lambda *a: None)
    names = [c[0] for c in m.calls]
    assert names == ['move_to', 'handoff_scan', 'handoff_over', 'handoff_down', 'release', 'handoff_up', 'home']
    assert m.calls[3] == ('handoff_down', [455.0, -170.0, 177.0 + 24 + 30], 30.0, 5.0)
    assert m.calls[1][1] == pytest.approx([450.0 - 77.8, -180.0 - 33.9, 320.0])
    assert res.received is True and h.session is None


@pytest.mark.parametrize('why', ['handoff_down: 내려가는 중 외력값을 3 번 잇달아 읽지 못해 멈춤',
                                 'handoff_down: 접촉 없이 목표 전에 멈춤 (40.0 mm / 0.0°, z 271.0)'])
def test_no_force_or_not_arrived_keeps_tool_and_returns_home(why):
    """외력값이 유효하고 목표에 도착한 경우에만 연다: 그 밖에는 열지 않고 위로 빠져 HOME 복귀 -> 재시도 가능."""
    m, h, res, goal = run(hit=HandoffDescentError('HANDOFF', why))
    with pytest.raises(MotionError) as e:
        h.body(goal, res, lambda *a: None)
    names = [c[0] for c in m.calls]
    assert 'release' not in names and names[-2:] == ['handoff_recovery_up', 'home'] and res.received is False
    assert e.value.code == ErrorCode.HANDOFF_RETRY_READY and '공구를 쥔 채 HOME 복귀' in e.value.message
    assert h.session == (('J1', 'hammer'), 'HOME', HOME_X) and res.reached_posx == HOME_X


def test_unexpected_contact_keeps_tool_and_returns_home():
    m, h, res, goal = run(hit=7.0)
    with pytest.raises(MotionError) as e:
        h.body(goal, res, lambda *a: None)
    names = [c[0] for c in m.calls]
    assert 'release' not in names and names[-2:] == ['handoff_recovery_up', 'home']   # 열지 않고 위로 빠진 뒤 HOME
    assert m.calls[-2][1] == [455.0, -170.0, 320.0] and res.received is False
    assert e.value.code == ErrorCode.HANDOFF_RETRY_READY and '예상치 못한 접촉' in e.value.message


def test_other_descent_failure_aborts_without_retry():
    """정지 요청 · 이동 명령 실패 같은 다른 실패는 위로 빠지고 중단 (HOME 복귀·재시도 없음)."""
    m, h, res, goal = run(hit=MotionError('HANDOFF', 'handoff_down amovel 실패 (ret -1)'))
    with pytest.raises(MotionError) as e:
        h.body(goal, res, lambda *a: None)
    names = [c[0] for c in m.calls]
    assert 'release' not in names and names[-1] == 'handoff_abort_up'
    assert e.value.code == ErrorCode.MOTION_FAILED and '공구를 쥔 채 중단' in e.value.message


def test_same_orientation_with_different_euler_numbers_is_not_a_pose_change():
    """B=180 (그리퍼 아래) 는 ZYZ 특이점: [0,180,90] 과 [90,180,180] 은 같은 방향. 실물 2026-12-04 TRANSFER 거절."""
    from work_robot.handoff import pose_gap
    assert pose_gap([372., -214., 320., 0., 180., 90.], [372.5, -214., 320., 90., 180., 180.]) == pytest.approx((0.5, 0.), abs=1e-6)
    assert pose_gap([372., -214., 320., 0., 180., 90.], [372., -214., 320., -179.9, 179.98, -89.9])[1] < 1.
    dist, ang = pose_gap([372., -214., 320., 0., 180., 90.], [372., -214., 325., 0., 180., 90.])
    assert dist == pytest.approx(5.) and ang == pytest.approx(0., abs=1e-6)


def test_transfer_accepts_scan_pose_reported_with_other_euler_numbers():
    m, h, res, goal = run(hit=None)
    x, y, z, a, b, c = h.session[2]
    m.pos = [x, y, z, a + 90., b, c + 90.]                     # 컨트롤러가 같은 방향을 다른 숫자로 줌
    h.body(goal, res, lambda *a: None)
    assert res.received is True


def test_transfer_rejects_real_pose_change():
    m, h, res, goal = run(hit=None)
    m.pos = [*h.session[2][:2], h.session[2][2] + 10., *h.session[2][3:]]
    with pytest.raises(MotionError) as e:
        h.body(goal, res, lambda *a: None)
    assert '자세가 바뀜' in e.value.message and '10.0 mm' in e.value.message
