# STATUS: DONE (실물 시험 전) | 로봇 | DSR M0609 + OnRobot RG2 실제 제어
"""motion.py 의 Motion 을 두산 DSR_ROBOT2 + RG2(Modbus TCP)로 구현한다. robot_node 는 import 한 줄로 이 클래스를 쓴다.

출처: core_project pegboard_pick (2026-11-30~12-01 실물 시험한 타공판 꺼내기·놓기 코드)를 팀 구조로 옮김.
  - 판 앞 직선 진입 · 고리에서 빼기(외력 감시) · 후퇴 · 매트 위로 옮겨 아래로 돌리기 · 접촉 감지 놓기 = 실물 검증
  - 작업대 집기(approach_table) · 걸기(to_hang_view, hang) = 새로 작성, 실물 미검증 (저속 확인 필요)
  - 큰 이동(자세 이동 · 놓기 위로 돌기 · 작업대 위 · 걸기 촬영 자세)은 MoveIt 으로 충돌 없는 경로를 계획하고 DSR movej/movesj 로
    실행한다 (moveit_planner.py). 판 앞의 짧은 직선(진입 · 들기 · 후퇴 · 마지막 하강 · 걸기)은 DSR movel.
  - 카메라는 쓰지 않는다 (잡을 점은 비전이 손목 depth 로 잼). 매트 높이 depth 보정은 아직 없음 -> 평평한 매트 위에만 놓는다

스레드 (DSR_ROBOT2 는 전역 노드 하나에서 서비스를 부른다 -> 같은 노드를 여러 스레드가 쓰면 안 됨)
  - DSR_ROBOT2 전용 노드 : 동작 함수(한 번에 goal 하나) + 처음 연결. self._dr_lock 으로 한 번에 하나
  - 상태 노드 + 스레드   : get_robot_state · check_motion · RG2 상태를 0.1 초마다 읽어 둔다 -> state() · safety() 는 저장값
  - 정지 노드            : stop() (MoveStop, 다른 스레드에서 불림) · recover_safe_off()
  RG2 는 Modbus 연결 하나를 lock 으로 나눠 쓴다."""
import math
import threading
import time

import numpy as np

from work_common.errors import ErrorCode
from work_common.types import RobotGrip, RobotMotion, RobotSafety

from .motion import HandoffDescentError, Motion, MotionError, dsr_safety
from .moveit_planner import scene_boxes

POLL_S = 0.1
SERVICE_TIMEOUT_S = 1.0
DR_QSTOP = 1                   # MoveStop.stop_mode
CONTROL_RESET_SAFET_OFF = 3    # SetRobotControl
JOINT_LIMIT_DEG = (360.0, 95.0, 135.0, 360.0, 135.0, 360.0)   # 티치펜던트(TP) 관절 범위 (매뉴얼 v3.7.1, J3 만 우리 컨트롤러 135). 알람 1207 2026-12-03
JOINT_MARGIN_DEG = 0.5   # 한계에서 이만큼 안쪽 관절해만 쓴다 (135.1 처럼 경계에서 거부되지 않게)

# robot.yaml 에 없을 때 쓰는 값 (DsrMotion 만 읽는 키). 출처: core_project pegboard_core.DEFAULTS / pegboard.yaml 실측
DEFAULTS = {
    'robot': {'tcp_name': 'Pegboard_RG2_v1', 'tcp_z_mm': 208.4, 'tool_weight_name': 'Tool Weight',
              'tool_weight_kg': 1.53, 'tool_cog_mm': [13.52, 79.74, 0.12], 'tool_inertia': [0.0] * 6,
              'vel': 60, 'acc': 60, 'vel_fast': [100, 60], 'acc_fast': [200, 120],
              'vel_slow': [60, 60], 'acc_slow': [90, 90], 'reach_tol_mm': 3.0, 'reach_tol_deg': 2.0,
              'singularity': 'var_vel'},
    'gripper': {'width_offset_mm': 10.3, 'empty_raw_mm': 11.2, 'empty_margin_mm': 3.0, 'move_timeout_s': 5.0},
    'board': {'approach_mm': 100.0, 'front_x_mm': None, 'retract_mm': 150.0, 'grasp_depth_mm': -4.0, 'finger_tip_ahead_mm': 22.0,
              'tip_board_clear_mm': 1.5, 'max_standoff_mm': 120.0, 'lift_force_abort_n': 35.0, 'lift_mm': 30.0},
    'place': {'clear_mm': 100.0, 'slow_mm': 5.0, 'slow_vel': [5, 10], 'slow_acc': [20, 20], 'contact': True,
              'probe_mm': 20.0, 'contact_n': 6.0, 'settle_s': 0.3, 'release_delay_s': 0.2},
    'table': {'approach_mm': 100.0, 'grasp_dz_mm': 23.0, 'lift_mm': 100.0, 'yaw_offset_deg': -90.0,
              'grip_depth_mm': 20.0, 'max_top_mm': 80.0},
    'moveit': {'enabled': True, 'required': True, 'group': 'manipulator', 'vel_scale': 0.2, 'acc_scale': 0.2,
               'planning_time': 5.0, 'attempts': 3, 'max_points': 12, 'ik_candidates': 3, 'settle_s': 3.0,
               'ompl_execute': False,
               'held_tool_box_mm': [40.0, 250.0, 40.0], 'held_tool_offset_mm': [0.0, 0.0, 0.0],
               'scene': {'desk_z_mm': 7.2, 'desk_x_mm': [-400.0, 912.0], 'desk_half_width_mm': 321.0,
                         'board_thick_mm': 20.0, 'board_half_width_mm': 277.5, 'board_center_y_mm': -8.5,
                         'board_height_mm': 555.0, 'mat_size_mm': [515.0, 515.0], 'mat_thick_mm': 20.0,
                         'operator_zone_y_mm': -321.0, 'operator_zone_depth_mm': 1000.0, 'operator_zone_height_mm': 2000.0}},
    'hang': {'entry_mm': 60.0, 'insert_mm': 30.0, 'lift_mm': 0.0, 'drop_mm': 30.0, 'retract_mm': 120.0},
}


# ---------------------------------------------------------------- 자세 계산 (두산 ZYZ, deg)
def zyz_matrix(a, b, c):
    a, b, c = (math.radians(v) for v in (a, b, c))

    def rz(t):
        return np.array([[math.cos(t), -math.sin(t), 0], [math.sin(t), math.cos(t), 0], [0, 0, 1]])

    ry = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
    return rz(a) @ ry @ rz(c)


def zyz_angles(R):
    R = np.asarray(R, dtype=float)
    sb = math.hypot(R[0, 2], R[1, 2])
    b = math.degrees(math.atan2(sb, R[2, 2]))
    if sb > 1e-6:
        return [math.degrees(math.atan2(R[1, 2], R[0, 2])), b, math.degrees(math.atan2(R[2, 1], -R[2, 0]))]
    if R[2, 2] > 0:
        return [math.degrees(math.atan2(R[1, 0], R[0, 0])), b, 0.0]
    return [math.degrees(math.atan2(-R[1, 0], -R[0, 0])), b, 0.0]


def along_tool_z(pose, d_mm):
    """같은 방향으로 툴 z 를 따라 d_mm (음수 = 뒤로)."""
    p = np.asarray(pose[:3], float) + d_mm * zyz_matrix(*pose[3:6])[:, 2]
    return [*map(float, p), *map(float, pose[3:6])]


def shifted(pose, dx=0.0, dy=0.0, dz=0.0):
    return [float(pose[0]) + dx, float(pose[1]) + dy, float(pose[2]) + dz, *map(float, pose[3:6])]


def down_pose(point, yaw_deg, z):
    """그리퍼가 아래(툴 z = base -z)를 보고 툴 +X 가 yaw_deg(base +X 에서 반시계)를 향하는 posx."""
    x = np.array([math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg)), 0.0])
    zz = np.array([0.0, 0.0, -1.0])
    R = np.column_stack([x, np.cross(zz, x), zz])
    return [float(point[0]), float(point[1]), float(z), *zyz_angles(R)]


def angle_between(abc1, abc2):
    Ra, Rb = zyz_matrix(*abc1), zyz_matrix(*abc2)
    return math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(Ra.T @ Rb) - 1) / 2))))


def board_grasp(point_mm, abc, cfg_board, board_x_mm=None):
    """비전이 손목 depth 로 잰 잡을 점(손잡이 앞면) -> 잡는 TCP 자세. 판 쪽 한계도 검사한다.
    TCP x = 앞면 x + grasp_depth_mm (core_project 실측: 드라이버 앞면이 TCP 보다 4.07 mm 깊음 -> -4).
    거절: 잡을 점이 판 앞면에서 max_standoff_mm 보다 멀거나(depth 이상), 핑거 끝이 판에 닿을 때."""
    grasp = [float(point_mm[0]) + float(cfg_board['grasp_depth_mm']), float(point_mm[1]), float(point_mm[2]),
             *map(float, abc)]
    if board_x_mm is not None:
        standoff = float(board_x_mm) - float(point_mm[0])
        if standoff > float(cfg_board['max_standoff_mm']):
            raise MotionError('APPROACH', f'잡을 점 x {point_mm[0]:.1f} 가 판 앞면 {board_x_mm} 에서 {standoff:.0f} mm 앞 '
                              f'(> {cfg_board["max_standoff_mm"]}) - depth 측정 오류로 보고 움직이지 않음',
                              ErrorCode.INVALID_REQUEST)
        tip = grasp[0] + float(cfg_board['finger_tip_ahead_mm'])
        limit = float(board_x_mm) - float(cfg_board['tip_board_clear_mm'])
        if tip > limit:
            raise MotionError('APPROACH', f'핑거 끝 x {tip:.1f} 가 판 앞면 {board_x_mm} - 여유 '
                              f'{cfg_board["tip_board_clear_mm"]} 를 넘음 (잡을 점 x {point_mm[0]:.1f})',
                              ErrorCode.INVALID_REQUEST)
    return grasp


def unwrap_joints(q, cur):
    """ikin 은 -180~180 으로 답하지만 관절은 +-360 까지 -> 현재에 가까운 쪽."""
    out = []
    for v, c, lim in zip(q, cur, JOINT_LIMIT_DEG):
        cands = [v] if lim < 360 else [v + k * 360.0 for k in (-1, 0, 1)]
        cands = [x for x in cands if abs(x) <= lim] or [v]
        out.append(min(cands, key=lambda x: abs(x - c)))
    return out


def joint_gap(a, b):
    """두 관절값의 최대 차이 (deg)."""
    return max(abs(float(x) - float(y)) for x, y in zip(a, b))


SAME_JOINT_DEG = 0.5      # 이 안이면 이미 목표에 있음 (명령 안 보냄)
REACHED_JOINT_DEG = 1.0   # 이 안이면 도착
MOVED_JOINT_DEG = 1.0     # 출발점에서 이보다 움직였으면 '가다가 멈춤' (지나온 경로를 다시 보내지 않음)
PLAN_START_DEG = 0.5      # 보내기 직전 관절이 계획 출발점에서 이보다 다르면 그 계획은 버린다

_EXECUTORS = {}


def _executor_for(node):
    """노드마다 전용 실행기 하나 (그 노드는 한 번에 한 스레드만 쓴다: 상태 노드 = 상태 스레드, 정지 노드 = _stop_lock)."""
    ex = _EXECUTORS.get(id(node))
    if ex is None:
        from rclpy.executors import SingleThreadedExecutor
        ex = SingleThreadedExecutor()
        ex.add_node(node)
        _EXECUTORS[id(node)] = ex
    return ex


def _merged(cfg_robot):
    out = {}
    for sec, vals in DEFAULTS.items():
        out[sec] = {**vals, **{k: v for k, v in (cfg_robot.get(sec) or {}).items() if v is not None}}
    return out


# ---------------------------------------------------------------- RG2 (Modbus TCP)
class RG2:
    """OnRobot RG2. 레지스터 단위 0.1 mm · 0.1 N. 폭 읽기(267)는 원시값 = 패드 간격 + 약 10.3 mm
    (core_project 실측: 빈손으로 끝까지 닫아도 11.2 mm 가 나오고 grip 비트도 켜진다)."""

    def __init__(self, host, port=502, unit=65):
        from pymodbus.client import ModbusTcpClient
        self.client = ModbusTcpClient(host, port=int(port), timeout=1)
        self.unit, self.lock = unit, threading.Lock()
        self.connected = bool(self.client.connect())

    def _read(self, addr):
        with self.lock:
            r = self.client.read_holding_registers(address=addr, count=1, slave=self.unit)
        if r.isError():
            raise ConnectionError(f'RG2 읽기 실패 (reg {addr}): {r}')
        return r.registers[0]

    def move(self, width_mm, force_n):
        values = [int(round(force_n * 10)), int(round(max(0.0, width_mm) * 10)), 16]
        with self.lock:
            r = self.client.write_registers(address=0, values=values, slave=self.unit)
        if r.isError():
            raise ConnectionError(f'RG2 명령 실패: {r}')

    def raw_width(self):
        return self._read(267) / 10.0

    def status(self):
        """(동작 중, grip 감지)"""
        bits = self._read(268)
        return bool(bits & 1), bool(bits & 2)


# ---------------------------------------------------------------- DsrMotion
class DsrMotion(Motion):
    def __init__(self, node, cfg, dr=None, gripper=None, connect=True, planner=None):
        super().__init__()
        self.node, self.cfg = node, cfg
        self.rc = cfg.load('robot')
        self.p = _merged(self.rc)
        self.ns = self.rc['robot'].get('namespace') or 'dsr01'
        self.log = node.get_logger() if node is not None else None
        self.dr, self.rg = dr, gripper
        self.planner, self._scene_done = planner, False   # MoveIt 계획기 (move_group 이 없으면 None 또는 준비 안 됨)
        self._held_attached = False   # 쥔 공구 상자가 MoveIt 장면에 붙어 있는지 (공구를 쥐었으면 붙어야 큰 이동)
        self._dr_lock, self._stop_lock = threading.RLock(), threading.Lock()
        self._cache = {'robot_state': None, 'motion': None, 'busy': None, 'grip': None, 'raw': None, 't': 0.0,
                       'error': '연결 전'}
        self.ready = dr is not None
        self.held = None              # 쥐고 있는 공구 (tool dict)
        self._after = None            # retreat 가 갈 자세 (놓기 위 / 후크 앞)
        self._closing = threading.Event()
        if connect:
            threading.Thread(target=self._connect, daemon=True).start()

    # ------------------------------------------------------------ 연결 · 상태 읽기
    def _info(self, msg):
        if self.log:
            self.log.info(msg)

    def _warn(self, msg):
        if self.log:
            self.log.warn(msg)

    def _connect(self):
        """DSR_ROBOT2 노드·RG2 연결, TCP·툴 무게 설정 (움직이지 않음). 끝나야 ready."""
        import rclpy
        from dsr_msgs2.srv import CheckMotion, GetRobotState, MoveStop, SetRobotControl
        try:
            self._poll_node = rclpy.create_node('work_robot_dsr_state', namespace=self.ns)
            self._stop_node = rclpy.create_node('work_robot_dsr_stop', namespace=self.ns)
            pre = 'dsr_controller2/'
            self._cli_state = self._poll_node.create_client(GetRobotState, pre + 'system/get_robot_state')
            self._cli_motion = self._poll_node.create_client(CheckMotion, pre + 'motion/check_motion')
            self._cli_stop = self._stop_node.create_client(MoveStop, pre + 'motion/move_stop')
            self._cli_control = self._stop_node.create_client(SetRobotControl, pre + 'system/set_robot_control')
            self._srv = (GetRobotState, CheckMotion, MoveStop, SetRobotControl)
            if self.rg is None:
                g = self.rc['gripper']
                self.rg = RG2(g['host'], g.get('port', 502))
                if not self.rg.connected:
                    self._warn(f'RG2 연결 실패 {g["host"]}:{g.get("port", 502)}')
            threading.Thread(target=self._poll_loop, daemon=True).start()
            tries = 0
            while not self._cli_state.wait_for_service(timeout_sec=1.0):
                if self._closing.is_set() or not rclpy.ok():
                    return
                if tries % 10 == 0:                  # 10 초마다 한 번만 알린다
                    self._warn('두산 서비스 기다리는 중 (dsr_bringup2 실행 확인)')
                tries += 1
            if self.dr is None:
                self.dr = self._import_dsr()
            self._setup_tool()
            if self.p['moveit']['enabled'] and self.planner is None:
                from .moveit_planner import MoveItPlanner
                m = self.p['moveit']
                self.planner = MoveItPlanner(self.ns, self.log, m['group'], m['vel_scale'], m['acc_scale'],
                                             m['planning_time'], m['attempts'])
                if not self.planner.ready(timeout=10.0):
                    self._warn('MoveIt(move_group) 이 아직 없음 -> 큰 이동 전에 다시 확인 '
                               '(system.launch.py robot:=true 면 같이 뜸, 따로는 ros2 launch work_bringup moveit.launch.py)')
            self.ready = True
            self._info('DsrMotion 준비 완료')
        except Exception as e:                       # noqa: BLE001
            self._cache['error'] = f'연결 실패: {e!r}'
            if self.log:
                self.log.error(f'DsrMotion 연결 실패: {e!r}')

    def _import_dsr(self):
        import rclpy
        import DR_init
        dsr_node = rclpy.create_node('work_robot_dsr', namespace=self.ns)
        setattr(DR_init, '__dsr__id', self.ns)        # 클래스 안에서 DR_init.__dsr__id 로 쓰면 이름이 바뀐다
        setattr(DR_init, '__dsr__model', self.rc['robot'].get('model', 'm0609'))
        setattr(DR_init, '__dsr__node', dsr_node)
        import DSR_ROBOT2
        return DSR_ROBOT2

    def _setup_tool(self):
        """연결할 때 한 번: 힘 제어 해제 -> TCP · 툴 무게 등록 · 적용 (수동 모드) -> 특이점 처리."""
        dr, r = self.dr, self.p['robot']
        with self._dr_lock:
            for fn in (dr.release_force, dr.release_compliance_ctrl):
                try:
                    fn()
                except Exception:                    # noqa: BLE001
                    pass
            self._apply_tool()
            # 특이점 처리: 직선 이동이 특이점 근처를 지날 때 관절 속도가 한계를 넘어 보호 정지하지 않게 속도를 줄인다
            # (가상 2026-12-02: 판 방향 자세 사이 movel 에서 J6 8485 deg/s > 225 -> SAFE_OFF)
            mode = {'avoid': 0, 'task_stop': 1, 'var_vel': 2}.get(str(r.get('singularity', 'var_vel')))
            if mode is not None:
                dr.set_singularity_handling(mode)
            tcp, tool = self._current_tool()
            if tcp != r['tcp_name']:                 # TCP 없이는 움직이지 않는다 (예전과 같음)
                raise RuntimeError(f"set_tcp('{r['tcp_name']}') 실패: 현재 {tcp}")
            if tool != r['tool_weight_name']:        # 툴은 goal 마다 다시 확인 (ensure_tool 이 거절)
                self._warn(f"set_tool('{r['tool_weight_name']}') 이 반영되지 않음: 현재 {tool}")
            self._info(f'TCP {tcp} / 툴 무게 {tool}')

    def _current_tool(self):
        dr = self.dr
        return str(dr.get_tcp()).strip(), str(dr.get_tool()).strip()

    def _apply_tool(self):
        """수동 모드에서 툴 무게 · TCP 를 등록(이미 있으면 실패해도 됨)하고 적용한 뒤 자동 모드로 돌아간다.
        자동 모드에서는 적용이 반영되지 않는 일이 있어(가상, 1차 2026-11-14) 항상 수동 모드에서 한다.
        중간에 실패해도 자동 모드 복귀는 한다."""
        dr, r = self.dr, self.p['robot']
        dr.set_robot_mode(dr.ROBOT_MODE_MANUAL)
        time.sleep(0.5)
        try:
            try:        # 에뮬레이터 · 새 컨트롤러에는 'Tool Weight' 가 없다 (OnLogAlarm 1022)
                dr.add_tool(r['tool_weight_name'], float(r['tool_weight_kg']),
                            [float(v) for v in r['tool_cog_mm']], [float(v) for v in r['tool_inertia']])
            except Exception:                        # noqa: BLE001  이미 있으면 실패 -> 그대로 적용
                pass
            time.sleep(0.3)
            dr.set_tool(r['tool_weight_name'])
            time.sleep(0.3)
            try:
                dr.add_tcp(r['tcp_name'], [0, 0, float(r['tcp_z_mm']), 0, 0, 0])
            except Exception:                        # noqa: BLE001
                pass
            time.sleep(0.5)
            dr.set_tcp(r['tcp_name'])
            time.sleep(0.5)
        finally:
            dr.set_robot_mode(dr.ROBOT_MODE_AUTONOMOUS)
            time.sleep(0.5)

    def ensure_tool(self):
        """goal 마다 움직이기 전에 (robot_node). 1차 box_comm/robot.py 와 같은 순서:
        이름 두 개 조회 -> 같으면 끝 -> 다르면 수동 모드에서 등록 · 적용 -> 다시 조회 -> 그래도 다르면 실패.
        TCP 가 풀리면 플랜지 기준으로 움직여 208 mm 아래로 박고, 비전 손목 좌표(핸드-아이)도 TCP 기준이라 같이 틀어진다."""
        if not self.ready:
            return ''                                # 연결 전: 동작 함수가 '연결 안 됨' 으로 실패한다
        r = self.p['robot']
        want = (r['tcp_name'], r['tool_weight_name'])
        with self._dr_lock:
            try:
                before = self._current_tool()
            except Exception as e:                   # noqa: BLE001
                raise MotionError('SETUP', f'TCP · 툴 이름을 읽지 못함: {e!r}', ErrorCode.ROBOT_SETUP_FAILED) from e
            if before == want:
                return ''
            try:
                self._apply_tool()
                after = self._current_tool()
            except Exception as e:                   # noqa: BLE001
                raise MotionError('SETUP', f'TCP · 툴 다시 걸기 실패: {e!r}', ErrorCode.ROBOT_SETUP_FAILED) from e
        if after != want:
            raise MotionError('SETUP', f'TCP · 툴 적용 실패: 기대 {want[0]} / {want[1]}, 현재 {after[0]} / {after[1]}',
                              ErrorCode.ROBOT_SETUP_FAILED)
        note = f'TCP · 툴 다시 걸음: {before[0]} / {before[1]} -> {want[0]} / {want[1]}'
        self._warn(note)
        return note

    def _call(self, node, client, request, timeout=SERVICE_TIMEOUT_S):
        """node 전용 실행기로 응답을 기다린다. rclpy.spin_until_future_complete(node, ...) 는 전역 실행기를 써서
        DSR_ROBOT2(동작) · 상태 읽기 · 정지가 다른 스레드에서 동시에 부르면 'Executor is already spinning' 으로 실패한다."""
        if not client.wait_for_service(timeout_sec=timeout):
            raise TimeoutError(f'{client.srv_name} 없음')
        fut = client.call_async(request)
        _executor_for(node).spin_until_future_complete(fut, timeout_sec=timeout)
        if not fut.done() or fut.result() is None:
            raise TimeoutError(f'{client.srv_name} 응답 없음')
        return fut.result()

    def _poll_loop(self):
        import rclpy
        GetRobotState, CheckMotion = self._srv[0], self._srv[1]
        while rclpy.ok() and not self._closing.is_set():
            c = dict(self._cache)
            try:
                c['robot_state'] = int(self._call(self._poll_node, self._cli_state, GetRobotState.Request()).robot_state)
                c['motion'] = int(self._call(self._poll_node, self._cli_motion, CheckMotion.Request()).status)
                c['error'] = ''
            except Exception as e:                   # noqa: BLE001
                c['robot_state'] = c['motion'] = None
                c['error'] = repr(e)
            try:
                if self.rg is not None and self.rg.connected:
                    c['busy'], c['grip'] = self.rg.status()
                    c['raw'] = self.rg.raw_width()
                else:
                    c['busy'] = c['grip'] = c['raw'] = None
            except Exception:                        # noqa: BLE001
                c['busy'] = c['grip'] = c['raw'] = None
            c['t'] = time.monotonic()
            self._cache = c
            time.sleep(POLL_S)

    def _gap(self, raw):
        return float(raw) - float(self.p['gripper']['width_offset_mm'])

    def _empty(self, raw):
        g = self.p['gripper']
        return float(raw) <= float(g['empty_raw_mm']) + float(g['empty_margin_mm'])

    # ------------------------------------------------------------ Motion: 상태 · 정지 · 점검
    def state(self):
        c = self._cache
        if not self.ready or c['motion'] is None:
            motion = RobotMotion.UNKNOWN
        else:
            motion = RobotMotion.STOPPED if c['motion'] == 0 else RobotMotion.MOVING
        if c['raw'] is None:
            grip = RobotGrip.UNKNOWN
        else:
            grip = RobotGrip.HOLDING if (c['grip'] and not self._empty(c['raw'])) else RobotGrip.EMPTY
        return motion, grip, c['t'] or time.monotonic()

    def safety(self):
        st = self._cache['robot_state']
        if st is None:
            return RobotSafety.UNKNOWN, self._cache['error'] or '상태 모름'
        return dsr_safety(st)

    def stop(self):
        """MoveStop(DR_QSTOP). 다른 스레드에서 불린다 -> 동작용 노드가 아닌 정지 노드로. 실패하면 예외."""
        if not hasattr(self, '_cli_stop'):
            raise RuntimeError('두산 연결 전')
        MoveStop = self._srv[2]
        with self._stop_lock:
            res = self._call(self._stop_node, self._cli_stop, MoveStop.Request(stop_mode=DR_QSTOP))
        if not res.success:
            raise RuntimeError('MoveStop 실패')

    def recover_safe_off(self):
        SetRobotControl = self._srv[3]
        with self._stop_lock:
            res = self._call(self._stop_node, self._cli_control,
                             SetRobotControl.Request(robot_control=CONTROL_RESET_SAFET_OFF), timeout=3.0)
        if not res.success:
            raise RuntimeError('set_robot_control(3) 실패')

    def self_check(self):
        problems, warnings = [], []
        c = self._cache
        if not self.ready:
            problems.append(f'두산 연결 안 됨 ({c["error"]})')
        elif c['robot_state'] is None:
            problems.append(f'두산 상태를 읽지 못함 ({c["error"]})')
        if self.rg is None or not self.rg.connected:
            problems.append(f'RG2 연결 안 됨 ({self.rc["gripper"].get("host")}) - Compute Box 는 동시 접속 1개: '
                            'OnRobot 드라이버가 떠 있으면 pkill -f OnRobotRGControllerServer 후 로봇 노드를 다시 켬 '
                            '(RG2 는 시작할 때 한 번만 연결), 아니면 그리퍼 전원 · 랜선 확인')
        elif c['raw'] is None:
            problems.append('RG2 상태를 읽지 못함')
        elif c['grip'] and not self._empty(c['raw']):
            warnings.append(f'그리퍼가 무언가를 쥐고 있음 (폭 {self._gap(c["raw"]):.1f} mm)')
        if not self.rc.get('board', {}).get('abc_deg'):
            warnings.append('robot.yaml board.abc_deg 없음 -> 타공판에서 꺼내지 못함')
        if self.ready and self._dr_lock.acquire(timeout=0.5):    # 동작 중이면 건너뜀 (그 goal 시작 때 확인했음)
            try:
                tcp, tool = self._current_tool()
                r = self.p['robot']
                if (tcp, tool) != (r['tcp_name'], r['tool_weight_name']):
                    warnings.append(f'TCP · 툴이 다름 ({tcp} / {tool}, 기대 {r["tcp_name"]} / {r["tool_weight_name"]}) '
                                    '-> 다음 동작 전에 다시 건다')
            except Exception as e:                   # noqa: BLE001
                problems.append(f'TCP · 툴 이름을 읽지 못함: {e!r}')
            finally:
                self._dr_lock.release()
        m = self.p['moveit']
        if m['enabled'] and self._planner() is None:
            msg = 'MoveIt(move_group) 없음 -> 큰 이동(자세 이동 · 놓기 위 · 걸기 촬영 자세)을 계획할 수 없음'
            (problems if m['required'] else warnings).append(msg)
        return problems, warnings

    def check_pose(self, name, posx):
        return list(posx)                    # robot_node 가 작업영역 검사로 바꿔 끼운다

    def current_posx(self):
        with self._dr_lock:
            return [float(v) for v in self.dr.get_current_posx(self.dr.DR_BASE)[0]]

    # ------------------------------------------------------------ 이동 기본
    def _need(self):
        self.check_abort()
        if not self.ready or self.dr is None:
            raise MotionError('', '두산 연결 전', ErrorCode.NOT_IMPLEMENTED)

    def _ok(self, stage, what, ret):
        if isinstance(ret, (int, float)) and ret < 0:
            raise MotionError(stage, f'{what} 실패 (ret {ret}) - 펜던트 메시지 확인')

    def _reached(self, pose):
        cur = self.current_posx()
        dist = math.dist(cur[:3], pose[:3])
        ang = angle_between(cur[3:6], pose[3:6])
        r = self.p['robot']
        return dist <= float(r['reach_tol_mm']) and ang <= float(r['reach_tol_deg']), dist, ang

    def _movel(self, stage, name, pose, fast=False, vel=None, acc=None):
        self._need()
        pose = self.check_pose(name, pose)
        r = self.p['robot']
        vel = vel or (r['vel_fast'] if fast else r['vel_slow'])
        acc = acc or (r['acc_fast'] if fast else r['acc_slow'])
        with self._dr_lock:
            self._ok(stage, f'{name} movel', self.dr.movel(list(pose), vel=vel, acc=acc, ref=self.dr.DR_BASE))
        self.check_abort()

    def _joint_target(self, pose):
        return self._joint_targets(pose)[0]

    def _joint_targets(self, pose):
        """pose 에 가는 관절해들을 지금 관절에서 덜 도는 순서로 (ikin 해 공간 0~7, fkin 으로 되돌려 확인)."""
        dr = self.dr
        cur = [float(v) for v in dr.get_current_posj()]
        found = []
        for sol in range(8):
            try:
                q = [float(v) for v in np.asarray(dr.ikin(list(pose), sol, dr.DR_BASE), dtype=float).ravel()]
                back = [float(v) for v in np.asarray(dr.fkin(q, dr.DR_BASE), dtype=float).ravel()]
            except Exception:                        # noqa: BLE001
                continue
            if len(q) != 6 or len(back) != 6 or not all(map(math.isfinite, q)):
                continue
            if math.dist(back[:3], pose[:3]) > 1.0 or angle_between(back[3:6], pose[3:6]) > 1.0:
                continue
            q = unwrap_joints(q, cur)
            if any(abs(v) > lim - JOINT_MARGIN_DEG for v, lim in zip(q, JOINT_LIMIT_DEG)):
                continue                             # 컨트롤러가 거부할 관절해 (예: J3 135.1 > 135)
            if any(math.dist(q, f[0]) < 0.5 for f in found):
                continue
            found.append((q, max(abs(a - b) for a, b in zip(q, cur))))
        if not found:
            raise MotionError('', f'{[round(v, 1) for v in pose]} 에 가는 관절해가 없음', ErrorCode.UNKNOWN_POSE)
        return [q for q, _ in sorted(found, key=lambda f: f[1])]

    # ------------------------------------------------------------ MoveIt
    def _planner(self, refresh=False):
        """준비된 MoveIt 계획기 또는 None.
        준비될 때마다(처음 · move_group 이 다시 떴을 때) 책상 · 판 · 매트를 장면에 넣고, 공구를 쥐고 있으면 다시 붙인다.
        move_group 이 내려가 있는 걸 본 적이 있으면 장면이 비었다고 보고 다시 넣는다."""
        p = self.planner
        if p is None or not self.p['moveit']['enabled']:
            return None
        if refresh:                                  # 큰 이동 직전: move_group 이 그 사이 다시 떴어도 장면 · 쥔 공구가 있게
            self._scene_done = False
        if not p.ready():
            self._scene_done = self._held_attached = False
            return None
        if not self._scene_done:
            m = self.p['moveit']
            front = self.p['board'].get('front_x_mm') or 912.0
            p.set_world(scene_boxes(m['scene'], front, self.cfg.poses.get('tray')))
            p.detach_tool(quiet=True)
            self._scene_done, self._held_attached = True, False
            if self.held is not None:
                self._attach_to(p)
        return p

    def _attach_to(self, p):
        m = self.p['moveit']
        off = [float(v) for v in m['held_tool_offset_mm']]
        try:
            # tool0 은 두산 원본대로 link_6 에서 rpy(pi, -pi/2, 0): +x = 플랜지 정면(TCP 쪽), y = 공구 길이 축, z = 손가락 벌림.
            # 그래서 TCP 까지 거리(tcp_z_mm)는 tool0 의 x 다 (z 에 두면 상자가 손목 옆 약 20 cm 에 붙음)
            p.attach_tool(m['held_tool_box_mm'], [float(self.p['robot']['tcp_z_mm']) + off[0], off[1], off[2]])
            self._held_attached = True
        except MotionError as e:
            self._held_attached = False
            self._warn(f'{e.message} -> 공구를 쥔 채 큰 이동은 다시 붙인 뒤에만')

    def _attach_held(self):
        """쥔 직후. 실패해도 여기서는 멈추지 않는다 (판 앞 직선 빼기는 MoveIt 을 안 씀) -> 다음 큰 이동이 확인한다."""
        self._held_attached = False
        p = self._planner()
        if p is not None and self.held is not None and not self._held_attached:
            self._attach_to(p)

    def _detach_held(self):
        self._held_attached = False
        p = self._planner()
        if p is not None:
            p.detach_tool(quiet=True)

    def _wait_idle(self, timeout=3.0, stable=3):
        """check_motion 이 stable 번 연속 0(정지) 이면 True, timeout 이면 False. 기다리는 중에도 STOP 이면 바로 CANCELLED."""
        end, n = time.monotonic() + timeout, 0
        while time.monotonic() < end:
            self.check_abort()
            n = n + 1 if self.dr.check_motion() == 0 else 0
            if n >= stable:
                return True
            time.sleep(0.03)
        return False

    def _posj(self):
        return [float(v) for v in self.dr.get_current_posj()]

    def _run_planned(self, stage, name, q, wps, kind, planned_from=None):
        """계획된 경유 관절값을 DSR 로 실행: PTP(관절 직선) 면 movej 한 번, OMPL 이면 movesj.
        바로 앞 명령 직후에 보내면 컨트롤러가 받지 않는 일이 있어(core_project 2026-12-01) 정지를 확인한 뒤 보낸다.
        결과는 넷 중 하나: 도착 -> 끝 / 취소(STOP) -> CANCELLED, 명령은 더 안 보냄 / 정지 확인 실패 -> 실패, 명령 안 보냄 /
        미도착 -> 출발점에서 안 움직였으면(명령을 안 받음) 한 번만 다시 보내고, 조금이라도 움직였으면(가다가 멈춤)
        지나온 경로를 다시 보내지 않고 실패 (다음 명령이 지금 자세에서 다시 계획한다).
        planned_from(계획 출발 관절값)이 있으면 보내기 바로 앞에 지금 관절과 비교해 다르면 보내지 않는다."""
        dr, r = self.dr, self.p['robot']
        start = self._posj()
        if joint_gap(start, q) <= SAME_JOINT_DEG:
            return
        what = 'movej' if kind == 'ptp' or len(wps) == 1 else 'movesj'
        err = 0.0
        for attempt in range(2):
            if not self._wait_idle():
                raise MotionError(stage, f'{name}: 로봇이 멈춘 걸 확인하지 못해 {what} 를 보내지 않음 - 펜던트 확인',
                                  ErrorCode.MOTION_FAILED)
            self.check_abort()                       # 보내기 바로 앞: 기다리는 동안 들어온 STOP
            if planned_from is not None:
                off = joint_gap(self._posj(), planned_from)
                if off > PLAN_START_DEG:
                    raise MotionError(stage, f'{name}: 계획한 출발 자세와 지금 자세가 {off:.1f}° 다름 -> 그 계획으로는 '
                                      '움직이지 않음. 다시 명령하면 지금 자세에서 다시 계획', ErrorCode.MOTION_FAILED)
            if what == 'movej':
                ret = dr.movej(list(q), vel=r['vel'], acc=r['acc'])
            else:
                ret = dr.movesj([dr.posj(list(w)) for w in wps], vel=r['vel'], acc=r['acc'])
            self._ok(stage, f'{name} {what}', ret)
            self.check_abort()
            if not self._wait_idle(timeout=60.0):
                raise MotionError(stage, f'{name}: {what} 뒤 60 초 안에 멈추지 않음 - 펜던트 확인', ErrorCode.TIMEOUT)
            now = self._posj()
            err = joint_gap(now, q)
            if err <= REACHED_JOINT_DEG:
                return
            moved = joint_gap(now, start)
            if moved > MOVED_JOINT_DEG:
                raise MotionError(stage, f'{name}: 가다가 멈춤 (출발점에서 {moved:.1f}°, 목표와 {err:.1f}°) - '
                                  '지나온 경로를 다시 보내지 않음. 펜던트 확인 후 다시 명령', ErrorCode.MOTION_FAILED)
            if attempt == 0:
                self._warn(f'{name}: 목표 관절과 {err:.1f}° 차이, 출발점 그대로 -> 명령을 받지 않은 것으로 보고 한 번 더 보냄')
        raise MotionError(stage, f'{name}: {what} 를 두 번 보냈지만 움직이지 않음 (목표와 {err:.1f}°) - 펜던트 메시지 확인',
                          ErrorCode.MOTION_FAILED)

    def _plan_free(self, stage, name, planner, cands, start):
        """관절해 후보 전부에 PTP 먼저 -> 다 막혔을 때만 OMPL.
        PTP 는 DSR movej 와 같은 관절 직선이라, 출발 관절값이 같으면(계획 때 DSR 값을 주고 보내기 직전에 다시 비교)
        MoveIt 이 검사한 관절 경로를 간다 (속도 프로파일은 DSR). OMPL 은 경유점을 솎아 movesj(스플라인)로
        보내 검사한 경로와 달라질 수 있어 moveit.ompl_execute: true 일 때만 실물로 보낸다 (보낼 경로를 다시 검사하기 전까지)."""
        m = self.p['moveit']
        cands = cands[:int(m['ik_candidates'])]
        last = None
        for q in cands:
            try:
                wps, kind = planner.plan_joints(q, name, int(m['max_points']), kinds=('ptp',), start_deg=start)
                return q, wps, kind
            except MotionError as e:
                last = e
                self._warn(f'{name}: 이 관절해로는 직선(PTP) 경로 없음 -> 다음 관절해 ({e.message})')
        if not m.get('ompl_execute'):
            raise MotionError(stage, f'{name}: MoveIt 직선(PTP) 경로가 관절해 {len(cands)} 개 모두 막혀 움직이지 않음 '
                              f'({last.message}). OMPL 우회 경로는 실물 실행을 꺼 둠 (robot.yaml moveit.ompl_execute)',
                              last.code)
        for q in cands:
            try:
                wps, kind = planner.plan_joints(q, name, int(m['max_points']), kinds=('ompl',), start_deg=start)
                self._warn(f'{name}: OMPL 우회 경로로 실행 (경유점 {len(wps)} 개, movesj)')
                return q, wps, kind
            except MotionError as e:
                last = e
                self._warn(f'{name}: 이 관절해로는 우회 경로도 없음 -> 다음 관절해 ({e.message})')
        raise MotionError(stage, f'{name}: MoveIt 이 충돌 없는 경로를 찾지 못해 움직이지 않음 ({last.message})', last.code)

    def _move_free(self, stage, name, pose, joints=None):
        """방향이 크게 바뀌는 이동. MoveIt 으로 충돌 없는 경로를 **계획**하고 DSR 로 실행한다.
        관절해는 덜 도는 것부터 ik_candidates 개, 전부 PTP 먼저 -> OMPL 은 ompl_execute 일 때만 (_plan_free).
        MoveIt 이 없으면 moveit.required 면 움직이지 않고 실패,
        아니면 예전처럼 가장 가까운 관절해로 movej (충돌 검사 없음).
        joints: 관절 목표를 정해서 줄 때 (poses.yaml {joints: [...]} 자세, move_joints). 역기구학을 쓰지 않고, 도착도 관절값으로 확인한다."""
        self._need()
        pose = self.check_pose(name, pose)
        r, m = self.p['robot'], self.p['moveit']
        with self._dr_lock:
            try:
                cands = [[float(v) for v in joints]] if joints is not None else self._joint_targets(pose)
            except MotionError as e:
                raise MotionError(stage, e.message, e.code) from None
            if joint_gap(self._posj(), cands[0]) <= SAME_JOINT_DEG:
                # 이미 목표 자세 (예: home 과 같은 좌표인 view_assembly 를 home 에서 요청). 계획하면 MoveIt 이
                # 'Goal already reached' 로 점 하나짜리 경로를 줘서 실패로 보였다 (2026-12-03) -> 움직이지 않고 성공
                self._info(f'{name}: 이미 목표 자세 -> 움직이지 않음')
            else:
                planner = self._planner(refresh=True) if m['enabled'] else None
                if planner is None:
                    if m['enabled'] and m['required']:
                        raise MotionError(stage, f'{name}: MoveIt(move_group) 이 없어 움직이지 않음 '
                                          '(move_group 실행 또는 robot.yaml moveit.required: false)',
                                          ErrorCode.MOTION_FAILED)
                    self._ok(stage, f'{name} movej', self.dr.movej(cands[0], vel=r['vel'], acc=r['acc']))
                else:
                    if self.held is not None and not self._held_attached:
                        self._attach_to(planner)             # 쥔 직후 못 붙였으면 한 번 더
                        if not self._held_attached:
                            raise MotionError(stage, f'{name}: 쥔 공구를 MoveIt 장면에 붙이지 못해 움직이지 않음 '
                                              '(빈손 모델로 계획하면 공구가 판 · 책상에 부딪힐 수 있음)', ErrorCode.MOTION_FAILED)
                    start = self._posj()
                    q, wps, kind = self._plan_free(stage, name, planner, cands, start)
                    self._run_planned(stage, name, q, wps, kind, planned_from=start)
        self.check_abort()
        end = time.monotonic() + float(m['settle_s'])
        while True:                                # 계획 실행 뒤 잠깐 더 움직이므로 도착을 기다린다
            if joints is not None:
                gap = joint_gap(self._posj(), cands[0])
                ok, dist, ang = gap <= REACHED_JOINT_DEG, 0.0, gap
            else:
                ok, dist, ang = self._reached(pose)
            if ok or time.monotonic() > end:
                break
            time.sleep(0.1)
        if not ok:
            raise MotionError(stage, f'{name} 목표와 {dist:.1f} mm · {ang:.1f}° 차이')

    def _force(self):
        f = self.dr.get_tool_force(self.dr.DR_BASE)
        if not isinstance(f, (list, tuple, np.ndarray)) or len(f) < 3:
            return math.nan
        return math.sqrt(sum(float(v) ** 2 for v in list(f)[:3]))

    def _handoff_force(self):
        try:
            return self._force()
        except Exception:                          # 통신·하드웨어 오류도 '못 읽음' 한 번으로 센다
            return math.nan

    def _watch_force(self, stage, start_f, limit, on_hit):
        """비동기 이동 중 외력 변화를 본다. 넘으면 on_hit(변화) 후 정지. 반환 (넘은 변화 또는 None, 그 전 최대)."""
        hit, peak = None, 0.0
        time.sleep(0.15)                           # 모션 시작 전 check_motion 이 0 을 주는 것을 피한다
        try:
            while True:
                if self.abort.is_set():
                    raise MotionError(stage, '중단됨 (정지 요청)', ErrorCode.CANCELLED)
                f = self._force()
                if not (math.isnan(f) or math.isnan(start_f)):
                    d = abs(f - start_f)
                    if d > limit:
                        self.stop()
                        hit = d
                        break
                    peak = max(peak, d)
                if self.dr.check_motion() == 0:
                    break
                time.sleep(0.02)
        except MotionError:
            self.stop()
            raise
        self.dr.mwait()
        if hit is not None:
            on_hit(hit)
        return hit, peak

    # ------------------------------------------------------------ Motion: 이동 · 그리퍼
    def move_to(self, posx):
        self._move_free('MOVE', 'move_to', [float(v) for v in posx])

    def move_joints(self, name, joints):
        """poses.yaml 에 {joints: [...]} 로 적힌 자세로 관절값 그대로 (역기구학 안 씀, 경로는 MoveIt 계획).
        대기 자세 home (0, -55, 116, 0, 85, 90) 은 TCP 가 몸통 앞(x 약 169)이라 어깨 특이점 근처 -> 좌표로 풀면
        1축 134° 처럼 엉뚱한 해만 나온다 (가상 2026-12-03). 좌표는 poses.yaml 한 곳에만 둔다 (팀 결정 2026-12-03)."""
        q = [float(v) for v in joints]
        if len(q) != 6 or any(abs(v) > lim - JOINT_MARGIN_DEG for v, lim in zip(q, JOINT_LIMIT_DEG)):
            raise MotionError('CHECK', f'{name}: 관절값이 범위 밖 {q} (한계 {JOINT_LIMIT_DEG})', ErrorCode.INVALID_REQUEST)
        self._need()
        with self._dr_lock:
            pose = [float(v) for v in np.asarray(self.dr.fkin(q, self.dr.DR_BASE), dtype=float).ravel()]
        self._move_free('MOVE', name, pose, joints=q)

    def _open(self, tool=None):
        t = tool or self.held or {}
        g = t.get('grip') or {}
        width = float(g.get('open_mm') or self.rc['gripper'].get('max_width_mm', 110))
        force = float(g.get('force_n') or 20)
        self._grip_move(width, force)

    def _grip_move(self, width_mm, force_n):
        if self.rg is None or not self.rg.connected:
            raise MotionError('GRASP', 'RG2 연결 안 됨')
        self.rg.move(width_mm, force_n)
        end = time.monotonic() + float(self.p['gripper']['move_timeout_s'])
        time.sleep(0.3)
        while self.rg.status()[0]:
            if time.monotonic() > end:
                raise MotionError('GRASP', '그리퍼 동작이 끝나지 않음', ErrorCode.TIMEOUT)
            time.sleep(0.1)

    def grip(self, command_mm, force_n):
        """command_mm(공구 폭 - 10)로 닫는다. 끝까지 닫혔으면(빈손) 열고 앞으로 빠진 뒤 GRASP_FAILED.
        RG2 grip 비트는 빈손으로 끝까지 닫혀도 켜지므로 폭(원시값 <= empty_raw_mm + empty_margin_mm)으로 판단한다."""
        self._need()
        self._grip_move(float(command_mm), float(force_n))
        raw = self.rg.raw_width()
        busy, grip = self.rg.status()
        self._info(f'grip 비트 {grip}, 폭 원시 {raw:.1f} mm (패드 간격 {self._gap(raw):.1f})')
        if self._empty(raw) or not grip:
            g = self.p['gripper']
            self.held = None
            self._grip_move(float(self._pending_open or self.rc['gripper'].get('max_width_mm', 110)), float(force_n))
            if self._back_off_pose is not None:     # 판 앞이면 잡기 전 자리로 빠진다 (공구를 안 쥐었으므로)
                self._movel('GRASP', 'back_off', self._back_off_pose)
            limit = float(g['empty_raw_mm']) + float(g['empty_margin_mm'])
            raise MotionError('GRASP', f'빈손: 끝까지 닫힘 (원시 폭 {raw:.1f} mm <= {limit:.1f})', ErrorCode.GRASP_FAILED)
        self._attach_held()                          # 쥔 공구를 MoveIt 장면에 붙여 큰 이동이 공구까지 피해 가게

    def grip_width(self):
        """패드 간격 mm (원시값 - width_offset_mm). 노드가 robot.yaml grip.<공구>.width_mm +- 허용치와 비교한다."""
        return self._gap(self.rg.raw_width())

    def release(self):
        self._need()
        self._open()
        time.sleep(float(self.p['place']['release_delay_s']))
        self.held = None
        self._detach_held()

    def retreat(self):
        self._need()
        if self._after is not None:
            pose, self._after = self._after, None
            self._movel('RETREAT', 'retreat', pose)

    # ------------------------------------------------------------ 타공판에서 꺼내기 (실물 검증된 순서)
    def approach_board(self, target, tool):
        """지금 자세 = MoveTo('board') 의 depth 측정 자세 (x = board.view_x_mm, 방향 board.abc_deg).
        벌림 -> 잡기 전(잡을 점 approach_mm 앞) -> 직선 진입. 판 앞면은 board.front_x_mm."""
        self._need()
        b = self.p['board']
        abc = self.rc.get('board', {}).get('abc_deg')
        if not abc:
            raise MotionError('APPROACH', 'robot.yaml board.abc_deg 가 없음', ErrorCode.INVALID_REQUEST)
        grasp = board_grasp(target.point_mm, abc, b, b.get('front_x_mm'))
        pre = along_tool_z(grasp, -float(b['approach_mm']))
        self.check_pose('board_grasp', grasp)
        self.check_pose('board_pre', pre)
        self._pending_open = float(tool['grip']['open_mm'])
        self._grip_move(self._pending_open, float(tool['grip']['force_n']))
        # 측정 자세 -> 잡기 전 자리는 y · z · x 가 함께 바뀌는 큰 이동: 직선(movel)으로 가면 J5 가 0 을 지나 특이점
        # (관절 속도 초과 -> 보호 정지)에 걸릴 수 있어 관절 공간(MoveIt 계획)으로 간다. 마지막 진입만 +x 직선.
        self._move_free('APPROACH', 'board_pre', pre)
        self._back_off_pose = pre
        self._movel('APPROACH', 'board_grasp', grasp)
        ok, dist, ang = self._reached(grasp)
        if not ok:
            raise MotionError('APPROACH', f'잡는 자세와 {dist:.1f} mm · {ang:.1f}° 차이 - 닫지 않음')
        self.held = tool
        self._grasp = grasp

    def leave_board(self, target, tool):
        """고리에서 +z lift_mm 를 한 번에 올라가며 외력을 본다 (걸리면 정지 -> 실패). 그다음 툴 -z 로 retract_mm."""
        self._need()
        self._back_off_pose = None
        b = self.p['board']
        dr = self.dr
        with self._dr_lock:
            start = self._force()
            self._ok('LIFT', 'lift amovel', dr.amovel([0, 0, float(b['lift_mm']), 0, 0, 0], vel=self.p['robot']['vel_slow'],
                                                      acc=self.p['robot']['acc_slow'], ref=dr.DR_BASE,
                                                      mod=dr.DR_MV_MOD_REL))

            def stuck(d):
                raise MotionError('LIFT', f'들어 올리는 중 외력 변화 {d:.1f} N > {b["lift_force_abort_n"]} N (고리 걸림?) - 쥔 채 멈춤')
            self._watch_force('LIFT', start, float(b['lift_force_abort_n']), stuck)
        cur = self.current_posx()
        self._movel('LIFT', 'board_retract', along_tool_z(cur, -float(b['retract_mm'])))

    # ------------------------------------------------------------ 트레이(매트)에 놓기 (실물 검증된 순서)
    def place_tray(self, posx, tool):
        """지금 높이 그대로 놓기 위로 평행이동 -> 그리퍼를 아래로 돌리며 놓기 위(clear_mm) -> 놓기 slow_mm 위 ->
        마지막은 5 mm/s 로 내려가며 접촉 감지(외력 변화 > contact_n) -> 안정화. 여는 것은 release()."""
        self._need()
        self.held = self.held or tool
        pl = self.p['place']
        place = [float(v) for v in posx]
        above = shifted(place, dz=float(pl['clear_mm']))
        cur = self.current_posx()
        if angle_between(cur[3:6], place[3:6]) > 30.0:      # 판에서 꺼낸 뒤 (그리퍼가 판 방향)
            # 예전에는 판 방향 그대로 매트 위(x 487)까지 옮긴 뒤(carry) 돌렸는데, 그 자세는 팔이 접혀 J3 135.1 로
            # 컨트롤러가 거부했다 (2026-12-03 실물). 충돌은 MoveIt 이 장면(판 · 책상 · 매트 · 쥔 공구)으로 검사하므로
            # 돌리면서 바로 놓기 위로 간다 (관절 공간)
            self._move_free('PLACE', 'place_above', above)
        else:                                              # 작업대에서 집은 뒤 (이미 아래 방향)
            self._movel('PLACE', 'place_above', [above[0], above[1], max(cur[2], above[2]), *above[3:6]], fast=True)
            self._movel('PLACE', 'place_above', above)
        near = shifted(place, dz=float(pl['slow_mm']))
        self._movel('PLACE', 'place_near', near)
        if pl['contact']:
            self._place_until_contact(place)
        else:
            self._movel('PLACE', 'place', place, vel=pl['slow_vel'], acc=pl['slow_acc'])
            time.sleep(float(pl['release_delay_s']))
        self._after = above

    def move_line(self, stage, name, pose, vel=None, acc=None):
        """직선 이동 (base). vel/acc 없으면 robot.vel_slow / acc_slow."""
        target = [float(v) for v in pose]
        self._movel(stage, name, target, vel=vel, acc=acc)
        reached, dist, angle = self._reached(target)
        if not reached:
            raise MotionError(stage, f'{name}: 목표 전에 멈춤 ({dist:.1f} mm / {angle:.1f}°)')

    def descend_until_contact(self, stage, name, target, vel_mm_s, contact_n, bad_reads=3):
        """target 까지 직선(vel_mm_s)으로 가며 외력 변화가 contact_n 을 넘으면 그 자리에서 멈춘다 (손 건네기).
        반환: 넘은 외력 변화(N) = 접촉, 또는 None = 외력을 계속 읽으며 목표 자세에 도착함.
        그 밖에는 HandoffDescentError (그리퍼를 열면 안 되는 경우, 공구를 쥔 채 HOME 복귀 후 재시도 대상):
          - 시작 전 외력값을 못 읽음 -> 움직이지 않음
          - 내려가는 중 외력값을 bad_reads 번 잇달아 못 읽음 -> 정지
          - 접촉 없이 멈췄는데 목표 자세가 아님 (중간에 멈춤)
        정지 요청은 MotionError(CANCELLED) 그대로 (재시도하지 않음).
        (2026-12-04 리뷰: 예전에는 외력을 못 읽거나 중간에 멈춰도 '접촉 없음' 과 같은 None 을 돌려줘 그리퍼를 열 수 있었다)"""
        self._need()
        target = self.check_pose(name, [float(v) for v in target])
        v = float(vel_mm_s)
        hit, peak, bad = None, 0.0, 0
        with self._dr_lock:
            time.sleep(0.1)
            start = self._handoff_force()
            if not math.isfinite(start):
                raise HandoffDescentError(stage, f'{name}: 외력값을 읽을 수 없어 내려가지 않음')
            self._ok(stage, f'{name} amovel', self.dr.amovel(list(target), vel=[v, 30.0], acc=[2 * v, 60.0],
                                                             ref=self.dr.DR_BASE))
            time.sleep(0.15)                       # 모션 시작 전 check_motion 이 0 을 주는 것을 피한다
            try:
                while True:
                    if self.abort.is_set():
                        raise MotionError(stage, '중단됨 (정지 요청)', ErrorCode.CANCELLED)
                    f = self._handoff_force()
                    if not math.isfinite(f):
                        bad += 1
                        if bad >= bad_reads:
                            raise HandoffDescentError(stage, f'{name}: 내려가는 중 외력값을 {bad} 번 잇달아 읽지 못해 멈춤')
                    else:
                        bad = 0
                        d = abs(f - start)
                        if d > float(contact_n):
                            self.stop()
                            hit = d
                            break
                        peak = max(peak, d)
                    if self.dr.check_motion() == 0:
                        break
                    time.sleep(0.02)
            except HandoffDescentError:
                self.stop()
                self._ok(stage, f'{name} 정지 대기', self.dr.mwait())   # 멈춘 뒤에 복구 이동
                raise
            except MotionError:
                self.stop()
                raise
            self._ok(stage, f'{name} 이동 대기', self.dr.mwait())
        z = self.current_posx()[2]
        if hit is not None:
            self._info(f'{name}: 접촉 감지 {hit:.1f} N at z {z:.1f} (목표 대비 {z - target[2]:+.1f}) -> 그 자리에서 멈춤')
            self.check_abort()
            return hit
        ok, dist, ang = self._reached(target)
        if not ok:
            raise HandoffDescentError(stage, f'{name}: 접촉 없이 목표 전에 멈춤 ({dist:.1f} mm / {ang:.1f}°, z {z:.1f})')
        self._info(f'{name}: 목표 z {target[2]:.1f} 도착 (최대 외력 변화 {peak:.1f} N)')
        self.check_abort()
        return None

    def _place_until_contact(self, place):
        pl, dr = self.p['place'], self.dr
        target = self.check_pose('place_probe', shifted(place, dz=-float(pl['probe_mm'])))
        with self._dr_lock:
            time.sleep(0.1)
            start = self._force()
            self._ok('PLACE', 'place probe amovel', dr.amovel(list(target), vel=pl['slow_vel'], acc=pl['slow_acc'],
                                                              ref=dr.DR_BASE))
            hit, peak = self._watch_force('PLACE', start, float(pl['contact_n']), lambda d: None)
        z = self.current_posx()[2]
        if hit is not None:
            self._info(f'접촉 감지 {hit:.1f} N (그 전 최대 {peak:.1f}) at z {z:.1f} (놓기 대비 {z - place[2]:+.1f}) -> {pl["settle_s"]} s')
            time.sleep(float(pl['settle_s']))
        else:
            self._warn(f'접촉 없음: 놓기 아래 {place[2] - z:.1f} mm 까지 내려감 (최대 {peak:.1f} N) -> 그 자리에서 놓음')
            time.sleep(float(pl['release_delay_s']))

    # ------------------------------------------------------------ 작업대에서 집기 (실물 미검증)
    def approach_table(self, target, tool):
        """그리퍼 아래, 툴 +X = yaw_deg + yaw_offset_deg(-90) -> 손잡이 -> 머리 방향이 툴 -Y (손목 카메라 반대쪽).
        우리 RG2 는 손가락이 툴 X 로 벌어지고 카메라가 툴 +Y 쪽이라, 이렇게 잡아야 손잡이를 가로질러 쥐고
        걸기 자세(hang_view [0, 90, 90], 툴 +Y = 위)에서 머리가 아래 · 고리가 위가 된다.
        잡는 높이 (TCP z) = max(작업대 바닥 기준, 잰 윗면 기준). 단일 · 겹친 공구를 따로 나누지 않는다.
          바닥 기준 = 작업대 윗면(top_view table_z_mm) + grasp_dz_mm (23: 핑거 끝 약 1 mm 위)
          윗면 기준 = point z(손목 depth 로 잰 공구 윗면, table_refine) - grip_depth_mm + 핑거 끝 앞 거리(board.finger_tip_ahead_mm)
                      -> 핑거 끝이 잰 윗면보다 grip_depth_mm 아래. 얇은 공구 하나면 바닥 기준이 이기고,
                         다른 공구 위에 얹힌 공구는 윗면 기준으로 그 높이에서 잡는다 (아래 공구에 핑거가 닿지 않게)
          point z 가 작업대보다 max_top_mm 넘게 높으면 depth 오류로 보고 움직이기 전에 거절.
          table_z_mm 가 없으면 예전처럼 point z + grasp_dz_mm."""
        self._need()
        t = self.p['table']
        table_z = (self.cfg.cameras.get('top_view') or {}).get('table_z_mm')
        top = float(target.point_mm[2])
        if table_z is None:
            z = top + float(t['grasp_dz_mm'])
        else:
            if top - float(table_z) > float(t['max_top_mm']):
                raise MotionError('CHECK', f'잰 공구 윗면 z {top:.1f} 이 작업대({float(table_z):.1f})보다 '
                                  f'{float(t["max_top_mm"]):.0f} mm 넘게 높음 - depth 확인', ErrorCode.INVALID_REQUEST)
            floor = float(table_z) + float(t['grasp_dz_mm'])
            z = max(floor, top - float(t['grip_depth_mm']) + float(self.p['board']['finger_tip_ahead_mm']))
            if z > floor:
                self._info(f'table_grasp: 잰 윗면 z {top:.1f} -> 잡는 TCP z {z:.1f} (바닥 기준 {floor:.1f} 보다 높음)')
        grasp = down_pose(target.point_mm, float(target.yaw_deg) + float(t['yaw_offset_deg']), z)
        above = shifted(grasp, dz=float(t['approach_mm']))
        self.check_pose('table_grasp', grasp)
        self.check_pose('table_above', above)
        self._pending_open = float(tool['grip']['open_mm'])
        self._grip_move(self._pending_open, float(tool['grip']['force_n']))
        self._move_free('APPROACH', 'table_above', above)
        self._back_off_pose = above
        self._movel('APPROACH', 'table_grasp', grasp)
        self.held = tool

    def lift(self):
        self._need()
        self._back_off_pose = None
        cur = self.current_posx()
        self._movel('LIFT', 'table_lift', shifted(cur, dz=float(self.p['table']['lift_mm'])))

    # ------------------------------------------------------------ 걸기 (실물 미검증)
    HANG_VIEW_ABC = (0.0, 90.0, 90.0)        # 걸기 촬영 방향 (robot.yaml hang_view.abc_deg): 툴 z = +x(판), 툴 +Y = 위

    def to_hang_view(self, tool, posx):
        """쥔 채 촬영 자세로 (MoveIt 계획). posx = 후크 자리 + hang_view (노드가 계산).
        작업대에서 잡은 뒤 바로 가면 잡은 yaw 에 따라 손목이 크게 돌며 공구가 옆(-y)으로 휘둘려 작업자 구역에 닿아
        계획이 막혔다 (2026-12-03 실물, 드라이버 yaw 14). 그래서 먼저 잡은 자리 위(촬영 높이)에서 방향을 HANG_VIA_ABC 로
        맞춘 뒤 촬영 자세로 간다: 잡은 yaw 와 상관없이 마지막 이동은 툴 x 축 꺾기만 (공구가 xz 평면에서만 움직임).
        경유는 poses.yaml hang_via 고정 자세 (예: [450, 0, 325, 0, 180, 90] = 그리퍼 아래, 툴 +Y(카메라) = +x).
        예전에는 잡은 x, y 위로 올렸는데, 매트 앞쪽(x 약 723)에서는 z 299 위로 못 올라가고 x 550 근처에서도 J5 143 이 되어
        컨트롤러가 거부했다 (실물 2026-12-03, 알람 1207). 고정 자세 x 450 이면 J5 약 109 (URDF 계산).
        경유 높이는 촬영 높이 이상: 꺾을 때 머리(카메라 반대 약 135 mm)가 내려오므로 낮으면 매트에 닿는다.
        poses.yaml 에 hang_via 가 없으면 경유 없이 바로 간다."""
        self.held = self.held or tool
        target = [float(v) for v in posx]
        via = (self.cfg.poses or {}).get('hang_via')
        cur = self.current_posx()
        if via and angle_between(target[3:6], self.HANG_VIEW_ABC) <= 1.0 and angle_between(cur[3:6], self.HANG_VIEW_ABC) > 30.0:
            self._move_free('TO_VIEW', 'hang_via', [float(v) for v in via])
        self._move_free('TO_VIEW', 'hang_view', target)

    def hang(self, tool, ring_mm, pin_mm):
        """꺼내기의 반대: d = pin - ring 만큼 옮기되, 걸쇠 앞(entry_mm)·위(lift_mm)에서 시작 ->
        +x 로 entry_mm + insert_mm 들어감 (pin_mm 은 손목 depth 로 잰 걸쇠 앞쪽 = 끝 근처라 그대로 놓으면 끝에 걸쳐 빠진다)
        -> lift_mm + drop_mm 내려 고리를 건다. release 뒤 retreat 는 -x 로 retract_mm.
        움직이기 전에 거절: 핑거 끝이 판 앞면(board.front_x_mm) - tip_board_clear_mm 를 넘을 때."""
        self._need()
        self.held = self.held or tool
        h = self.p['hang']
        d = np.asarray(pin_mm, float) - np.asarray(ring_mm, float)
        cur = self.current_posx()
        front = shifted(cur, dx=d[0] - float(h['entry_mm']), dy=d[1], dz=d[2] + float(h['lift_mm']))
        over = shifted(front, dx=float(h['entry_mm']) + float(h['insert_mm']))
        down = shifted(over, dz=-(float(h['lift_mm']) + float(h['drop_mm'])))
        b = self.p['board']
        if b.get('front_x_mm') is not None:
            tip = over[0] + float(b['finger_tip_ahead_mm'])
            limit = float(b['front_x_mm']) - float(b['tip_board_clear_mm'])
            if tip > limit:
                raise MotionError('HANG', f'핑거 끝 x {tip:.1f} 가 판 앞면 {b["front_x_mm"]} - 여유 {b["tip_board_clear_mm"]} 를 넘음 '
                                  f'(걸쇠 x {pin_mm[0]:.1f} + 들어갈 {h["insert_mm"]} mm) - 쥔 채 멈춤', ErrorCode.INVALID_REQUEST)
        for name, p in (('hang_front', front), ('hang_over', over), ('hang_down', down)):
            self.check_pose(name, p)
        self._move_free('HANG', 'hang_front', front)          # 촬영 자세 -> 걸쇠 앞: 관절 공간 (특이점 회피)
        self._movel('HANG', 'hang_over', over)
        self._movel('HANG', 'hang_down', down)
        self._after = shifted(down, dx=-float(h['retract_mm']))

    _pending_open = None
    _back_off_pose = None
    _grasp = None
