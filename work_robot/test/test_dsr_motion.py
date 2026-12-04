"""DsrMotion (dsr_motion.py) 로직 시험: 가짜 두산 API · 가짜 RG2 로 움직임 순서와 실패 처리만 본다 (실물 아님)."""
import math

import pytest

pytest.importorskip('rclpy')
from work_common.config import Config  # noqa: E402
from work_common.errors import ErrorCode  # noqa: E402
from work_common.types import RobotGrip, RobotMotion, RobotSafety  # noqa: E402
from work_interfaces.msg import GraspTarget  # noqa: E402
from work_robot.dsr_motion import DsrMotion, board_grasp, down_pose, zyz_matrix  # noqa: E402
from work_robot.motion import HandoffDescentError, MotionError  # noqa: E402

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

    q = [0.0] * 6

    def get_current_posj(self):
        return list(self.q)

    def posj(self, q):
        return list(q)

    def movesj(self, qs, vel=None, acc=None):
        self.q = list(qs[-1])
        self.pose = self.fkin(qs[-1], None)
        self.log.append(('movesj', [round(v, 2) for v in self.pose]))
        return 0

    def ikin(self, pose, sol, ref):              # 관절값 대신 번호표 (fkin 이 자세로 되돌린다)
        self.qs = getattr(self, 'qs', []) + [list(pose)]
        return [float(len(self.qs)), 0.0, 0.0, 0.0, 0.0, float(sol)]

    def fkin(self, q, ref):
        return list(self.qs[int(round(q[0])) - 1])

    def movej(self, q, vel=None, acc=None):
        self.q = list(q)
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


class FakePlanner:
    """MoveIt 대신: plan 은 결과를 미리 정해 둔다 (fail = 실패시킬 계획 횟수, kind = 'ptp' | 'ompl')."""

    def __init__(self, kind='ptp', fail=0, up=True):
        self.kind, self.fail, self.up, self.calls, self.scene, self.held = kind, fail, up, [], [], []

    def ready(self, timeout=0.0):
        return self.up

    on_plan = None                               # 계획 직후에 할 일 (계획과 실행 사이 자세가 바뀌는 경우 등)

    def plan_joints(self, q, label='move', max_points=12, kinds=('ptp', 'ompl'), start_deg=None):
        self.calls.append((label, kinds))
        self.starts = getattr(self, 'starts', []) + [None if start_deg is None else list(start_deg)]
        if self.on_plan:
            self.on_plan()
        if self.fail > 0:
            self.fail -= 1
            raise MotionError('', f'MoveIt {label}: 계획 실패 (충돌)')
        if self.kind not in kinds:                 # kind='ompl' = PTP 는 막히고 우회 경로만 있음
            raise MotionError('', f'MoveIt {label}: 직선 경로 충돌')
        return ([[v + 1.0 for v in q], list(q)] if self.kind == 'ompl' else [list(q)]), self.kind

    def set_world(self, boxes):
        self.scene = [b[0] for b in boxes]
        self.world_sets = getattr(self, 'world_sets', 0) + 1

    attach_fails = False

    def attach_tool(self, size, center):
        if self.attach_fails:
            raise MotionError('', 'MoveIt 공구 붙이기 실패')
        self.held.append('attach')
        self.held_center = list(center)

    def detach_tool(self, quiet=False):
        self.held.append('detach')
        return True


def motion(pose=VIEW, object_raw=34.3, planner=None):
    m = DsrMotion(None, Config(), dr=FakeDR(pose), gripper=FakeRG(object_raw), connect=False,
                  planner=planner or FakePlanner())
    m.p['board']['front_x_mm'] = 818.0       # 시험 기하는 판 앞면 818 기준으로 고정 (실제 설정값과 무관하게)
    m.stops = []
    m.stop = lambda: m.stops.append(1)
    return m


def moves(m):
    return [(k, p[:3]) for k, p in m.dr.log]


def test_board_pick_and_tray_place():
    m = motion()
    m.approach_board(GraspTarget(point_mm=[769.0, -50.0, 395.0]), TOOL)
    assert moves(m) == [('movej', [665.0, -50.0, 395.0]), ('movel', [765.0, -50.0, 395.0])]   # 잡기 전: 관절 공간, 진입: 직선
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
    assert kinds == ['movel', 'movej', 'movel', 'amovel'] and m.stops == [1]   # 빼기 -> 돌리며 놓기 위로 -> 5 mm 위 -> 프로브
    assert m.dr.log[-3][1][2] == pytest.approx(152.67)                          # 판 방향 그대로 옮기는 carry 없음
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


SCAN = [455., -170., 320., 0., 180., 90.]
DOWN = [455., -170., 241., 0., 180., 90.]


def test_handoff_descent_contact_returns_force_change():
    """목표 전 접촉은 반환값(N). 정지 후 handoff.py 가 공구를 쥔 채 HOME 복귀 -> 재시도."""
    m = motion(pose=SCAN)
    samples = iter([0., 7.])
    m.dr.force = lambda: [0., 0., next(samples, 7.)]
    assert m.descend_until_contact('HANDOFF', 'handoff_down', DOWN, 30., 5.) == pytest.approx(7.)
    assert m.dr.log == [('amovel', DOWN)] and m.stops == [1]


@pytest.mark.parametrize('force,reason,moves,stops', [
    ([None], '외력값을 읽을 수 없어', False, []),
    ([0., None, None, None], '3 번 잇달아', True, [1]),
])
def test_handoff_descent_missing_force_is_retryable(force, reason, moves, stops):
    """외력 못 읽음은 HandoffDescentError (= 재시도 대상, MotionError 의 하위 클래스)."""
    m = motion(pose=SCAN)
    samples = iter(force)
    m.dr.force = lambda: None if (value := next(samples, 0.)) is None else [0., 0., value]
    with pytest.raises(HandoffDescentError, match=reason):
        m.descend_until_contact('HANDOFF', 'handoff_down', DOWN, 30., 5.)
    assert m.dr.log == ([('amovel', DOWN)] if moves else [])
    assert m.stops == stops


def test_handoff_descent_early_stop_is_retryable():
    m = motion(pose=SCAN)
    m.dr.stopped_at = [*SCAN[:2], 275., *SCAN[3:]]
    with pytest.raises(HandoffDescentError, match='목표 전에 멈춤'):
        m.descend_until_contact('HANDOFF', 'handoff_down', DOWN, 30., 5.)


def test_handoff_descent_brief_sensor_dropout_can_recover():
    """한두 번 못 읽었다가 다시 읽히면 계속 내려간다."""
    m = motion(pose=SCAN)
    samples = iter([0., None, None, 0., None, None, 0.])
    m.dr.force = lambda: None if (value := next(samples, 0.)) is None else [0., 0., value]
    assert m.descend_until_contact('HANDOFF', 'handoff_down', DOWN, 30., 5.) is None
    assert m.current_posx() == DOWN and not m.stops


def test_descend_refuses_without_valid_force_or_arrival():
    """외력값이 유효하고 목표에 도착한 경우에만 None (= 그리퍼를 열어도 됨). 아니면 MotionError (2026-12-04 리뷰)."""
    tgt = [455.0, -170.0, 241.0, 0.0, 180.0, 90.0]
    m = motion(pose=[455.0, -170.0, 320.0, 0.0, 180.0, 90.0])
    m.dr.force = lambda: None                                          # 시작 전 외력을 못 읽음 -> 움직이지 않음
    with pytest.raises(MotionError) as e:
        m.descend_until_contact('HANDOFF', 'handoff_down', tgt, 30.0, 5.0)
    assert '외력' in e.value.message and m.dr.log == []
    m = motion(pose=[455.0, -170.0, 320.0, 0.0, 180.0, 90.0])
    calls = {'n': 0}

    def flaky():                                                       # 시작값만 읽히고 내려가는 중엔 못 읽음
        calls['n'] += 1
        return [0.0, 0.0, 0.0] if calls['n'] == 1 else [float('nan')] * 3
    m.dr.force = flaky
    m.dr.busy_polls = 10
    m.dr.amovel = (lambda orig: lambda *a, **k: (orig(*a, **k), setattr(m.dr, 'busy_polls', 10))[0])(m.dr.amovel)
    with pytest.raises(MotionError) as e:
        m.descend_until_contact('HANDOFF', 'handoff_down', tgt, 30.0, 5.0)
    assert '외력' in e.value.message and m.stops
    m = motion(pose=[455.0, -170.0, 320.0, 0.0, 180.0, 90.0])
    m.dr.stopped_at = [455.0, -170.0, 280.0, 0.0, 180.0, 90.0]         # 접촉 없이 중간에 멈춤
    with pytest.raises(MotionError) as e:
        m.descend_until_contact('HANDOFF', 'handoff_down', tgt, 30.0, 5.0)
    assert '목표 전에 멈춤' in e.value.message


def test_table_grasp_height_from_measured_top():
    """잡는 높이 = max(작업대 + 24, 잰 윗면 - grip_depth 10 + 핑거 끝 22). 단일 · 겹친 공구를 나누지 않는다."""
    table = 27.2
    for top, want in ((27.2, table + 24), (37.0, table + 24), (60.0, 72.0), (85.0, 97.0)):   # 위 카메라 값 · 얇은 공구 · 두꺼운 · 얹힌 공구
        m = motion(pose=[400.0, 0.0, 200.0, 0.0, 180.0, 90.0])
        m.cfg.cameras.setdefault('top_view', {})['table_z_mm'] = table
        m.p['table']['grip_depth_mm'] = 10.0                             # robot.yaml (2026-12-04 20 -> 10)
        m.approach_table(GraspTarget(point_mm=[400.0, 0.0, top], yaw_deg=0.0, heading_known=True), TOOL)
        assert m.dr.pose[2] == pytest.approx(want)
    m = motion(pose=[400.0, 0.0, 200.0, 0.0, 180.0, 90.0])
    m.cfg.cameras.setdefault('top_view', {})['table_z_mm'] = table
    with pytest.raises(MotionError) as e:                                 # 작업대보다 80 mm 넘게 높음 -> depth 오류
        m.approach_table(GraspTarget(point_mm=[400.0, 0.0, table + 81.0], yaw_deg=0.0, heading_known=True), TOOL)
    assert e.value.stage == 'CHECK' and m.dr.log == []


def test_table_grasp_puts_head_away_from_camera():
    """손잡이 -> 머리(yaw) = 툴 -Y (카메라 반대), 손가락(툴 X)은 공구 축에 수직. 걸기 자세에서는 툴 +Y = 위 -> 고리가 위."""
    for yaw in (0.0, 30.0, 135.0, 270.0):
        m = motion(pose=[400.0, 0.0, 300.0, 0.0, 180.0, 0.0])
        m.approach_table(GraspTarget(point_mm=[400.0, 0.0, 27.2], yaw_deg=yaw, heading_known=True), TOOL)
        R = zyz_matrix(*m.dr.pose[3:])
        head = [math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), 0.0]
        assert -R[:, 1] == pytest.approx(head, abs=1e-9)                       # 머리 = 툴 -Y
        assert R[:, 0] @ head == pytest.approx(0.0, abs=1e-9)                  # 손가락 벌림 축 ⟂ 공구 축
        assert R[:, 2] == pytest.approx([0, 0, -1], abs=1e-9) and m.dr.pose[2] == pytest.approx(27.2 + 24)
    assert zyz_matrix(0.0, 90.0, 90.0)[:, 1] == pytest.approx([0, 0, 1], abs=1e-9)    # 걸기 자세: 툴 +Y(카메라·고리) = 위


def test_large_moves_are_planned_by_moveit():
    """큰 이동은 MoveIt 계획 뒤 실행: PTP 면 movej. 장면(책상 · 판 · 매트 · 작업자 구역)을 먼저 넣는다."""
    p = FakePlanner()
    m = motion(pose=[541.0, -36.8, 353.5, 2.3, 91.0, 90.2], planner=p)
    m.move_to([450.0, 65.0, 500.0, 0.0, 90.0, 90.0])
    assert m.dr.log[-1] == ('movej', [450.0, 65.0, 500.0, 0.0, 90.0, 90.0]) and p.calls == [('move_to', ('ptp',))]
    assert p.scene == ['desk', 'pegboard', 'operator_zone', 'mat']


def test_ompl_detour_is_not_executed_unless_enabled():
    """PTP 가 관절해 전부에서 막히면 기본은 움직이지 않음. ompl_execute: true 면 그때만 OMPL 경로를 movesj 로."""
    p = FakePlanner(kind='ompl')
    m = motion(pose=[541.0, -36.8, 353.5, 2.3, 91.0, 90.2], planner=p)
    with pytest.raises(MotionError) as e:
        m.move_to([450.0, 65.0, 500.0, 0.0, 90.0, 90.0])
    assert 'ompl_execute' in e.value.message and m.dr.log == []
    assert p.calls and all(k == ('ptp',) for _, k in p.calls)          # OMPL 은 계획도 안 함
    m.p['moveit']['ompl_execute'] = True
    p.calls.clear()
    m.move_to([450.0, 65.0, 500.0, 0.0, 90.0, 90.0])
    assert m.dr.log[-1] == ('movesj', [450.0, 65.0, 500.0, 0.0, 90.0, 90.0])
    kinds = [k for _, k in p.calls]
    assert kinds[-1] == ('ompl',) and kinds.index(('ompl',)) == len([k for k in kinds if k == ('ptp',)])  # PTP 전부 먼저


def test_moveit_tries_next_ik_solution_then_refuses():
    p = FakePlanner(fail=1)                                            # 첫 관절해는 충돌 -> 다음 해로 성공
    m = motion(planner=p)

    def ikin(pose, sol, ref):                                          # 해 공간마다 다른 관절값
        m.dr.qs = getattr(m.dr, 'qs', []) + [list(pose)]
        return [float(len(m.dr.qs)), 0.0, 0.0, 0.0, float(sol) * 10, 0.0]
    m.dr.ikin = ikin
    m.move_to([450.0, 0.0, 450.0, 0.0, 90.0, 90.0])
    assert len(p.calls) == 2 and m.dr.log[-1][0] == 'movej'
    p.fail = 99
    with pytest.raises(MotionError) as e:
        m.move_to([500.0, 0.0, 450.0, 0.0, 90.0, 90.0])
    assert 'MoveIt' in e.value.message and m.dr.log[-1][1][0] == 450.0          # 움직이지 않음


def test_no_moveit_never_moves_when_required():
    m = motion(planner=FakePlanner(up=False))
    with pytest.raises(MotionError) as e:
        m.move_to([450.0, 0.0, 450.0, 0.0, 90.0, 90.0])
    assert 'MoveIt' in e.value.message and m.dr.log == []
    assert any('MoveIt' in p for p in m.self_check()[0])
    m.p['moveit']['required'] = False                                   # 허용하면 예전처럼 movej
    m.move_to([450.0, 0.0, 450.0, 0.0, 90.0, 90.0])
    assert m.dr.log[-1][0] == 'movej'


def test_held_tool_is_attached_while_holding():
    p = FakePlanner()
    m = motion(planner=p)
    m.approach_board(GraspTarget(point_mm=[769.0, -50.0, 395.0]), TOOL)
    m.grip(14.0, 20)
    m._planner()
    assert 'attach' in p.held and m._held_attached
    tcp = float(m.p['robot']['tcp_z_mm'])
    off = m.p['moveit']['held_tool_offset_mm']
    assert p.held_center == [tcp + off[0], off[1], off[2]]   # tool0 +x = 플랜지 정면 (z 면 손목 옆에 붙음), y = 머리 쪽 치우침
    m.release()
    assert p.held[-1] == 'detach'


def test_hang_view_goes_via_board_facing_tilt():
    """작업대에서 잡은 뒤 촬영 자세로: poses.yaml hang_via 고정 자세 [450, 0, 325, 0, 180, 90] 을 거쳐 -> 촬영 자세 (b 만 꺾기).
    잡은 자리와 상관없이 같은 경유 (2026-12-03 실물: 매트 앞쪽은 z 299 위로 못 올라가고, x 550 근처는 J5 143 거부)."""
    via = [450.0, 0.0, 325.0, 0.0, 180.0, 90.0]
    for pose in ([486.0, -4.0, 151.0, 0.0, 180.0, 14.0], [723.0, 200.0, 151.0, 0.0, 180.0, 203.0]):
        m = motion(pose=pose)
        m.cfg.poses['hang_via'] = via
        m.to_hang_view(TOOL, [700.0, 65.0, 325.0, 0.0, 90.0, 90.0])
        assert moves(m) == [('movej', [450.0, 0.0, 325.0]), ('movej', [700.0, 65.0, 325.0])]
        assert m.dr.log[-2][1][3:] == [0.0, 180.0, 90.0]
    m = motion(pose=[650.0, 65.0, 325.0, 0.0, 95.0, 90.0])               # 이미 판 방향 (판에서 꺼낸 뒤 등) -> 경유 없음
    m.cfg.poses['hang_via'] = via
    m.to_hang_view(TOOL, [700.0, 65.0, 325.0, 0.0, 90.0, 90.0])
    assert moves(m) == [('movej', [700.0, 65.0, 325.0])]
    m = motion(pose=[486.0, -4.0, 151.0, 0.0, 180.0, 14.0])              # poses.yaml 에 hang_via 가 없으면 바로
    m.cfg.poses.pop('hang_via', None)
    m.to_hang_view(TOOL, [700.0, 65.0, 325.0, 0.0, 90.0, 90.0])
    assert moves(m) == [('movej', [700.0, 65.0, 325.0])]


def test_joint_pose_goes_by_joint_values_not_ik():
    """poses.yaml {joints: [...]} 자세 (home) 는 역기구학 없이 그 관절값으로 (어깨 특이점 근처라 좌표로 풀면 엉뚱한 해)."""
    home_q = [0.0, -55.0, 116.0, 0.0, 85.0, 90.0]
    m = motion(pose=[541.0, -36.8, 353.5, 2.3, 91.0, 90.2])
    ik_calls = []
    orig_ikin, orig_fkin = m.dr.ikin, m.dr.fkin
    m.dr.ikin = lambda *a: ik_calls.append(1) or orig_ikin(*a)
    m.dr.fkin = lambda q, ref: [169.4, 6.3, 276.1, 0.1, 146.1, 90.1] if list(q) == home_q else orig_fkin(q, ref)
    m.move_joints('home', home_q)
    assert ik_calls == [] and m.dr.q == home_q and m.dr.log[-1][0] == 'movej'
    m.move_to([450.0, 0.0, 450.0, 0.0, 90.0, 90.0])                   # TCP 자세는 역기구학
    assert ik_calls != []


def test_joint_pose_beyond_controller_limit_never_moves():
    m = motion(pose=[541.0, -36.8, 353.5, 2.3, 91.0, 90.2])
    with pytest.raises(MotionError) as e:
        m.move_joints('home', [0.0, -55.0, 140.0, 0.0, 85.0, 90.0])  # J3 140 > 135
    assert e.value.stage == 'CHECK' and m.dr.log == []


def test_already_at_goal_does_not_plan_or_move():
    """이미 목표 자세면 계획 · 명령 없이 성공 (Goal already reached 로 점 하나짜리 경로를 받아 실패로 보였음, 2026-12-03)."""
    home_q = [0.0, -55.0, 116.0, 0.0, 85.0, 90.0]
    p = FakePlanner()
    m = motion(pose=[169.4, 6.3, 276.1, 0.1, 146.1, 90.1], planner=p)
    m.dr.q = list(home_q)                                             # 이미 대기 자세
    m.dr.fkin = lambda q, ref: [169.4, 6.3, 276.1, 0.1, 146.1, 90.1]
    m.move_joints('home', home_q)
    assert p.calls == [] and m.dr.log == []


def test_joint_solutions_beyond_controller_limit_are_not_used():
    """컨트롤러 3축 범위 +-135 를 넘는 관절해는 쓰지 않는다 (2026-12-03 실물: J3 135.1 거부, 알람 1207)."""
    m = motion()

    def ikin(pose, sol, ref):                                          # 해 0: J3 135.1 (거부됨), 해 1: J3 120
        m.dr.qs = getattr(m.dr, 'qs', []) + [list(pose)]
        return [float(len(m.dr.qs)), 0.0, 135.1 if sol == 0 else 120.0, 0.0, 143.2 if sol == 1 else 100.0, 0.0]   # 해 1: J5 143.2
    m.dr.ikin = ikin
    qs = m._joint_targets([500.0, 0.0, 400.0, 0.0, 90.0, 90.0])
    assert qs and all(abs(q[2]) <= 134.5 and abs(q[4]) <= 134.5 for q in qs)

    def ikin_over(pose, sol, ref):                                     # 모든 해가 J3 140
        m.dr.qs = getattr(m.dr, 'qs', []) + [list(pose)]
        return [float(len(m.dr.qs)), 0.0, 140.0, 0.0, 0.0, 0.0]
    m.dr.ikin = ikin_over
    with pytest.raises(MotionError):                                   # 범위 안 해가 없으면 움직이지 않고 실패
        m._joint_targets([500.0, 0.0, 400.0, 0.0, 90.0, 90.0])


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
    # 걸쇠 앞 60 (고리 높이 = pin_mm, lift 0) -> +x 60 + 30 (걸쇠 끝보다 30 mm 더 들어감) -> 30 내려 걸기
    assert moves(m) == [('movej', [518.0, 2.0, 305.0]), ('movel', [608.0, 2.0, 305.0]), ('movel', [608.0, 2.0, 275.0])]
    m.release()
    m.retreat()
    assert moves(m)[-1] == ('movel', [488.0, 2.0, 275.0])


def test_hang_refuses_when_fingers_would_hit_board():
    m = motion(pose=[780.0, 0.0, 300.0, 0.0, 90.0, 90.0])     # 들어가면 TCP 810 -> 핑거 끝 832 > 818 - 1.5
    with pytest.raises(MotionError) as e:
        m.hang(TOOL, [700.0, 0.0, 290.0], [710.0, 2.0, 295.0])
    assert e.value.stage == 'HANG' and m.dr.log == []


# ---------------- TCP · 툴 무게 (goal 마다 확인, 1차 box_comm/robot.py 와 같은 순서)
class ToolDR(FakeDR):
    """컨트롤러의 TCP · 툴 등록 · 적용. manual_only: 자동 모드에서는 적용이 반영되지 않음 (가상)."""
    ROBOT_MODE_MANUAL, ROBOT_MODE_AUTONOMOUS = 0, 1

    def __init__(self, tcp='Pegboard_RG2_v1', tool='Tool Weight', registered=('Pegboard_RG2_v1',), stuck=False):
        super().__init__(VIEW)
        self.tcp, self.tool, self.mode, self.stuck = tcp, tool, 1, stuck
        self.registered = set(registered)

    def get_tcp(self): return self.tcp
    def get_tool(self): return self.tool
    def set_robot_mode(self, mode): self.mode = mode; self.log.append(('mode', mode))

    def add_tool(self, name, weight, cog, inertia):
        self.log.append(('add_tool', name, weight, tuple(cog)))
        if name in self.registered:
            raise RuntimeError('already exists')
        self.registered.add(name)

    def add_tcp(self, name, pos):
        self.log.append(('add_tcp', name, pos[2]))
        if name in self.registered:
            raise RuntimeError('already exists')
        self.registered.add(name)

    def set_tool(self, name):
        self.log.append(('set_tool', name))
        if name in self.registered and self.mode == self.ROBOT_MODE_MANUAL and not self.stuck:
            self.tool = name

    def set_tcp(self, name):
        self.log.append(('set_tcp', name))
        if name in self.registered and self.mode == self.ROBOT_MODE_MANUAL and not self.stuck:
            self.tcp = name
            return 0
        return -1


def tool_motion(dr, monkeypatch):
    import work_robot.dsr_motion as dm
    monkeypatch.setattr(dm.time, 'sleep', lambda s: None)
    m = DsrMotion(None, Config(), dr=dr, gripper=FakeRG(34.3), connect=False, planner=FakePlanner())
    m.ready = True
    return m


def test_tool_already_set_is_only_read(monkeypatch):
    m = tool_motion(ToolDR(), monkeypatch)
    assert m.ensure_tool() == '' and m.dr.log == []                 # 이름 두 개만 읽고 끝 (모드 전환 없음)


def test_lost_tcp_is_set_again_before_moving(monkeypatch):
    dr = ToolDR(tcp='Flange', tool='')                               # 펜던트에서 바꿈 · 컨트롤러 재시작
    m = tool_motion(dr, monkeypatch)
    note = m.ensure_tool()
    assert 'Flange' in note and (dr.tcp, dr.tool) == ('Pegboard_RG2_v1', 'Tool Weight')
    assert ('add_tool', 'Tool Weight', 1.53, (13.52, 79.74, 0.12)) in dr.log      # 없던 툴 무게를 등록
    assert dr.log[0] == ('mode', 0) and dr.log[-1] == ('mode', 1)                 # 수동에서 걸고 자동으로 복귀


def test_tool_that_cannot_be_set_stops_goal_before_moving(monkeypatch):
    dr = ToolDR(tcp='Flange', stuck=True)
    m = tool_motion(dr, monkeypatch)
    with pytest.raises(MotionError) as e:
        m.ensure_tool()
    assert e.value.code == ErrorCode.ROBOT_SETUP_FAILED and e.value.stage == 'SETUP'
    assert dr.mode == dr.ROBOT_MODE_AUTONOMOUS and not any(k[0] in ('movej', 'movel', 'movesj') for k in dr.log)


def test_unconnected_motion_does_not_touch_tool(monkeypatch):
    m = tool_motion(ToolDR(tcp='Flange'), monkeypatch)
    m.ready = False
    assert m.ensure_tool() == '' and m.dr.log == []


def test_self_check_warns_about_other_tcp(monkeypatch):
    m = tool_motion(ToolDR(tcp='Flange'), monkeypatch)
    _, warnings = m.self_check()
    assert any('Flange' in w and '다시 건다' in w for w in warnings)


# ---------------- 계획한 경로 실행 (_run_planned): STOP · 정지 확인 실패 · 가다가 멈춤 · 공구 장면
GOAL = [450.0, 65.0, 500.0, 0.0, 90.0, 90.0]


def movej_calls(m):
    return [k for k, _ in m.dr.log if k in ('movej', 'movesj')]


def test_stop_while_waiting_for_idle_sends_no_motion():
    m = motion()

    def busy():                                  # 아직 움직이는 중에 STOP 이 들어옴
        m.abort.set()
        return 2
    m.dr.check_motion = busy
    with pytest.raises(MotionError) as e:
        m.move_to(GOAL)
    assert e.value.code == ErrorCode.CANCELLED and movej_calls(m) == []


def test_unconfirmed_idle_sends_no_motion():
    m = motion()
    m.dr.check_motion = lambda: 2                # 정지가 확인되지 않음
    wait = m._wait_idle
    m._wait_idle = lambda timeout=3.0, stable=3: wait(0.1, stable)
    with pytest.raises(MotionError) as e:
        m.move_to(GOAL)
    assert e.value.code == ErrorCode.MOTION_FAILED and '보내지 않음' in e.value.message and movej_calls(m) == []


def test_partial_move_is_not_sent_again():
    m = motion()
    m.dr.q = [-50.0] * 6                         # 가짜 관절값은 번호표라 출발점을 멀리 둔다
    sent = []

    def halfway(q, vel=None, acc=None):          # 보호 정지 등으로 가다가 멈춤
        sent.append(list(q))
        m.dr.q = [a + (b - a) / 2 for a, b in zip(m.dr.q, q)]
        return 0
    m.dr.movej = halfway
    with pytest.raises(MotionError) as e:
        m.move_to(GOAL)
    assert len(sent) == 1 and '가다가 멈춤' in e.value.message and e.value.code == ErrorCode.MOTION_FAILED


def test_ignored_command_is_sent_once_more():
    m = motion()
    m.dr.q = [-50.0] * 6
    real, sent = m.dr.movej, []

    def first_ignored(q, vel=None, acc=None):    # 앞 명령 직후라 컨트롤러가 안 받음 -> 출발점 그대로
        sent.append(list(q))
        return 0 if len(sent) == 1 else real(q, vel, acc)
    m.dr.movej = first_ignored
    m.move_to(GOAL)
    assert len(sent) == 2 and m.dr.log[-1] == ('movej', GOAL)


def test_held_tool_must_be_in_scene_before_large_move():
    p = FakePlanner()
    m = motion(planner=p)
    m.approach_board(GraspTarget(point_mm=[769.0, -50.0, 395.0]), TOOL)
    p.attach_fails = True
    m.grip(14.0, 20)                             # 쥐기는 성공 (판 앞 직선 빼기는 MoveIt 을 안 씀)
    assert m.held is not None and not m._held_attached
    before = list(m.dr.log)
    with pytest.raises(MotionError) as e:
        m.move_to(GOAL)
    assert '붙이지 못해' in e.value.message and m.dr.log == before
    p.attach_fails = False                       # 다음 큰 이동 때 다시 붙이고 간다
    m.move_to(GOAL)
    assert m._held_attached and m.dr.log[-1] == ('movej', GOAL)


def test_scene_and_held_tool_are_sent_again_after_move_group_restart():
    p = FakePlanner()
    m = motion(planner=p)
    m.approach_board(GraspTarget(point_mm=[769.0, -50.0, 395.0]), TOOL)
    m.grip(14.0, 20)
    p.up = False                                 # move_group 이 내려감 -> 장면이 비었다고 본다
    assert m._planner() is None and not m._scene_done
    p.up, p.scene, p.held = True, [], []
    assert m._planner() is p
    assert p.scene == ['desk', 'pegboard', 'operator_zone', 'mat'] and p.held[-1] == 'attach'


def test_moveit_joint_limits_match_robot_code():
    """config/moveit/joint_limits.yaml 위치 한계 == dsr_motion.JOINT_LIMIT_DEG (한쪽만 바꾸면 관절해가 계획에서 거절됨)."""
    import os
    import yaml
    from work_robot.dsr_motion import JOINT_LIMIT_DEG
    path = os.path.join(os.path.dirname(__file__), '..', '..', 'work_bringup', 'config', 'moveit', 'joint_limits.yaml')
    limits = yaml.safe_load(open(path, encoding='utf-8'))['joint_limits']
    for i, lim in enumerate(JOINT_LIMIT_DEG, 1):
        j = limits[f'joint_{i}']
        assert j['has_position_limits']
        assert math.degrees(j['max_position']) == pytest.approx(lim, abs=0.01)
        assert math.degrees(j['min_position']) == pytest.approx(-lim, abs=0.01)


def test_plan_starts_from_dsr_joints_and_is_dropped_if_robot_moved():
    """계획은 DSR 에서 읽은 관절값에서 하고, 보내기 직전에 관절이 그 값과 다르면 그 계획으로는 움직이지 않는다."""
    p = FakePlanner()
    m = motion(planner=p)
    m.dr.q = [-50.0] * 6
    m.move_to(GOAL)
    assert p.starts[-1] == [-50.0] * 6 and m.dr.log[-1] == ('movej', GOAL)
    m.dr.q = [-50.0] * 6
    p.on_plan = lambda: setattr(m.dr, 'q', [-48.0] + [-50.0] * 5)   # 계획 뒤 2° 움직임 (펜던트 · 다른 명령)
    before = list(m.dr.log)
    with pytest.raises(MotionError) as e:
        m.move_to([500.0, 0.0, 450.0, 0.0, 90.0, 90.0])
    assert '출발 자세' in e.value.message and m.dr.log == before


def test_scene_is_sent_again_before_every_large_move():
    """move_group 이 두 명령 사이에 다시 떠서 내려간 걸 못 봤어도, 큰 이동 직전에 장면 · 쥔 공구를 다시 넣는다."""
    p = FakePlanner()
    m = motion(planner=p)
    m.approach_board(GraspTarget(point_mm=[769.0, -50.0, 395.0]), TOOL)
    m.grip(14.0, 20)
    p.scene, p.held = [], []                     # 새 move_group: 장면이 비어 있음 (ready 는 계속 True)
    m.move_to(GOAL)
    assert p.scene == ['desk', 'pegboard', 'operator_zone', 'mat'] and p.held[-1] == 'attach'
    assert m.dr.log[-1] == ('movej', GOAL)
