"""DsrMotion (dsr_motion.py) 로직 시험: 가짜 두산 API · 가짜 RG2 로 움직임 순서와 실패 처리만 본다 (실물 아님)."""
import math

import pytest

pytest.importorskip('rclpy')
from work_common.config import Config  # noqa: E402
from work_common.errors import ErrorCode  # noqa: E402
from work_common.types import RobotGrip, RobotMotion, RobotSafety  # noqa: E402
from work_interfaces.msg import GraspTarget  # noqa: E402
from work_robot.dsr_motion import DsrMotion, board_grasp, down_pose, zyz_matrix  # noqa: E402
from work_robot.motion import MotionError  # noqa: E402

VIEW = [450.0, -50.0, 395.0, 0.0, 90.0, 90.0]      # MoveTo('board') 측정 자세 (x 450 고정)
TRAY = [487.06, 7.69, 52.67, -90.965, 180.0, 0.0]
TOOL = {'id': 'screwdriver', 'grip': {'width_mm': 24.0, 'open_mm': 44.0, 'command_mm': 14.0, 'force_n': 20}}


class FakeDR:
    DR_BASE, DR_MV_MOD_REL = 0, 1

    def __init__(self, pose):
        self.pose, self.log = list(pose), []
        self.force = lambda: [0.0, 0.0, 0.0]
        self.busy_polls = 0

    def movel(self, pose, vel=None, acc=None, ref=None):
        self.log.append(('movel', [round(v, 2) for v in pose]))
        self.pose = list(pose)
        return 0

    def amovel(self, pose, vel=None, acc=None, ref=None, mod=0):
        if mod == self.DR_MV_MOD_REL:
            pose = [a + b for a, b in zip(self.pose[:3], pose[:3])] + self.pose[3:]
        self.log.append(('amovel', [round(v, 2) for v in pose]))
        self.target, self.busy_polls = list(pose), 3
        return 0

    def check_motion(self):
        if self.busy_polls:
            self.busy_polls -= 1
            return 2
        return 0

    def mwait(self):
        if getattr(self, 'target', None) is not None:
            self.pose, self.target = (self.stopped_at or self.target), None
            self.stopped_at = None

    stopped_at = None

    def get_tool_force(self, ref=None):
        return self.force()

    def get_current_posx(self, ref=None):
        return [list(self.pose), 0]

    def get_current_posj(self):
        return [0.0] * 6

    def ikin(self, pose, sol, ref):              # 관절값 대신 번호표 (fkin 이 자세로 되돌린다)
        self.qs = getattr(self, 'qs', []) + [list(pose)]
        return [float(len(self.qs)), 0.0, 0.0, 0.0, 0.0, float(sol)]

    def fkin(self, q, ref):
        return list(self.qs[int(round(q[0])) - 1])

    def movej(self, q, vel=None, acc=None):
        self.pose = self.fkin(q, None)
        self.log.append(('movej', [round(v, 2) for v in self.pose]))
        return 0


class FakeRG:
    connected = True

    def __init__(self, object_raw=None):
        self.object_raw, self.raw = object_raw, 50.0

    def move(self, width, force):
        self.raw = max(width, self.object_raw) if self.object_raw and width < self.object_raw else max(width, 11.2)

    def status(self):
        return False, True                       # 빈손으로 닫혀도 grip 비트는 켜진다 (실측)

    def raw_width(self):
        return self.raw


def motion(pose=VIEW, object_raw=34.3):
    m = DsrMotion(None, Config(), dr=FakeDR(pose), gripper=FakeRG(object_raw), connect=False)
    m.stops = []
    m.stop = lambda: m.stops.append(1)
    return m


def moves(m):
    return [(k, p[:3]) for k, p in m.dr.log]


def test_board_pick_and_tray_place():
    m = motion()
    m.approach_board(GraspTarget(point_mm=[769.0, -50.0, 395.0]), TOOL)
    assert moves(m) == [('movel', [665.0, -50.0, 395.0]), ('movel', [765.0, -50.0, 395.0])]   # approach 100 -> 앞면 - 4
    m.grip(14.0, 20)
    assert m.grip_width() == pytest.approx(24.0)                     # 원시 34.3 - 10.3
    m.leave_board(None, TOOL)
    assert moves(m)[-2:] == [('amovel', [765.0, -50.0, 425.0]), ('movel', [615.0, -50.0, 425.0])]
    calls = {'n': 0}

    def force():                                # 놓기 프로브 중 3 번째 읽기부터 접촉
        calls['n'] += 1
        return [0.0, 0.0, 10.0 if calls['n'] > 3 else 0.0]
    m.dr.force = force
    m.dr.stopped_at = [*TRAY[:2], TRAY[2] + 1.0, *TRAY[3:]]
    m.place_tray(TRAY, TOOL)
    kinds = [k for k, _ in m.dr.log[-4:]]
    assert kinds == ['movel', 'movej', 'movel', 'amovel'] and m.stops == [1]   # 옮기기 -> 아래로 -> 5 mm 위 -> 프로브
    assert m.dr.log[-4][1][2] == 425.0 and m.dr.log[-3][1][2] == pytest.approx(152.67)
    m.release()
    m.retreat()
    assert m.dr.log[-1] == ('movel', [round(v, 2) for v in [*TRAY[:2], TRAY[2] + 100, *TRAY[3:]]]) and m.held is None


def test_empty_grip_fails_and_backs_off():
    m = motion(object_raw=None)
    m.approach_board(GraspTarget(point_mm=[769.0, -50.0, 395.0]), TOOL)
    with pytest.raises(MotionError) as e:
        m.grip(14.0, 20)
    assert e.value.code == ErrorCode.GRASP_FAILED and '빈손' in e.value.message
    assert m.rg.raw == 44.0 and moves(m)[-1] == ('movel', [665.0, -50.0, 395.0]) and m.held is None


def test_hammer_is_not_mistaken_for_empty():
    m = motion(object_raw=12.5 + 10.3)              # 망치 12.5 mm -> 원시 22.8 (빈손 11.2 + 3 보다 큼)
    m.approach_board(GraspTarget(point_mm=[769.0, -50.0, 395.0]), {**TOOL, 'grip': {**TOOL['grip'], 'open_mm': 32.5}})
    m.grip(2.5, 20)
    assert m.grip_width() == pytest.approx(12.5)


def test_board_clearance_refuses_before_moving():
    m = motion()
    with pytest.raises(MotionError):
        m.approach_board(GraspTarget(point_mm=[800.0, -50.0, 395.0]), TOOL)   # 핑거 끝 818 > 816.5
    assert m.dr.log == []
    with pytest.raises(MotionError):
        board_grasp([800.0, 0.0, 0.0], [0, 90, 90], m.p['board'], 818)
    assert board_grasp([790.0, 0.0, 0.0], [0, 90, 90], m.p['board'], 818)[0] == 786.0
    with pytest.raises(MotionError) as e:                                     # 판에서 128 mm 앞 = depth 이상
        m.approach_board(GraspTarget(point_mm=[690.0, -50.0, 395.0]), TOOL)
    assert '120' in e.value.message and m.dr.log == []
    assert board_grasp([698.0, 0.0, 0.0], [0, 90, 90], m.p['board'], 818)[0] == 694.0   # 120 mm 까지는 허용


def test_stuck_hook_stops_and_fails_holding():
    m = motion()
    m.approach_board(GraspTarget(point_mm=[769.0, -50.0, 395.0]), TOOL)
    m.grip(14.0, 20)
    m.dr.force = iter([[0, 0, 0]] + [[0, 0, 50.0]] * 10).__next__
    with pytest.raises(MotionError) as e:
        m.leave_board(None, TOOL)
    assert e.value.stage == 'LIFT' and m.stops == [1] and m.held is not None


def test_down_pose_points_tool_x_along_yaw():
    for yaw in (0.0, 90.0, 200.0):
        R = zyz_matrix(*down_pose([0, 0], yaw, 0)[3:])
        assert R[:, 2] == pytest.approx([0, 0, -1], abs=1e-9)
        assert R[:, 0] == pytest.approx([math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), 0], abs=1e-9)
    assert zyz_matrix(*VIEW[3:])[:, 2] == pytest.approx([1, 0, 0], abs=1e-9)     # board.abc_deg -> 판(+x) 방향
    assert zyz_matrix(*VIEW[3:])[:, 1] == pytest.approx([0, 0, 1], abs=1e-9)     # 툴 y = 위 (카메라가 그리퍼 위)


def test_table_grasp_puts_head_away_from_camera():
    """손잡이 -> 머리(yaw) = 툴 -Y (카메라 반대), 손가락(툴 X)은 공구 축에 수직. 걸기 자세에서는 툴 +Y = 위 -> 고리가 위."""
    for yaw in (0.0, 30.0, 135.0, 270.0):
        m = motion(pose=[400.0, 0.0, 300.0, 0.0, 180.0, 0.0])
        m.approach_table(GraspTarget(point_mm=[400.0, 0.0, 27.2], yaw_deg=yaw, heading_known=True), TOOL)
        R = zyz_matrix(*m.dr.pose[3:])
        head = [math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), 0.0]
        assert -R[:, 1] == pytest.approx(head, abs=1e-9)                       # 머리 = 툴 -Y
        assert R[:, 0] @ head == pytest.approx(0.0, abs=1e-9)                  # 손가락 벌림 축 ⟂ 공구 축
        assert R[:, 2] == pytest.approx([0, 0, -1], abs=1e-9) and m.dr.pose[2] == pytest.approx(27.2 + 25)
    assert zyz_matrix(0.0, 90.0, 90.0)[:, 1] == pytest.approx([0, 0, 1], abs=1e-9)    # 걸기 자세: 툴 +Y(카메라·고리) = 위


def test_state_and_safety_from_cache():
    m = motion()
    m._cache.update(robot_state=1, motion=0, grip=True, raw=34.3, t=1.0)
    assert m.state()[:2] == (RobotMotion.STOPPED, RobotGrip.HOLDING) and m.safety()[0] == RobotSafety.NORMAL
    m._cache.update(motion=2, raw=11.2)
    assert m.state()[:2] == (RobotMotion.MOVING, RobotGrip.EMPTY)                # 끝까지 닫힘 = 빈손
    m._cache.update(robot_state=None, motion=None, raw=None)
    assert m.state()[:2] == (RobotMotion.UNKNOWN, RobotGrip.UNKNOWN) and m.safety()[0] == RobotSafety.UNKNOWN
    m._cache.update(robot_state=6)
    assert m.safety()[0] == RobotSafety.EMERGENCY_STOP


def test_hang_moves_by_pin_minus_ring():
    m = motion(pose=[568.0, 0.0, 300.0, 0.0, 90.0, 90.0])
    m.hang(TOOL, [700.0, 0.0, 290.0], [710.0, 2.0, 295.0])
    # 걸쇠 앞 60·위 30 -> +x 60 + 20 (걸쇠 끝보다 20 mm 더 들어감) -> 35 내려 걸기
    assert moves(m) == [('movel', [518.0, 2.0, 335.0]), ('movel', [598.0, 2.0, 335.0]), ('movel', [598.0, 2.0, 300.0])]
    m.release()
    m.retreat()
    assert moves(m)[-1] == ('movel', [478.0, 2.0, 300.0])


def test_hang_refuses_when_fingers_would_hit_board():
    m = motion(pose=[780.0, 0.0, 300.0, 0.0, 90.0, 90.0])     # 들어가면 TCP 810 -> 핑거 끝 832 > 818 - 1.5
    with pytest.raises(MotionError) as e:
        m.hang(TOOL, [700.0, 0.0, 290.0], [710.0, 2.0, 295.0])
    assert e.value.stage == 'HANG' and m.dr.log == []
