# STATUS: DONE | 관제 | 통신·실행 순서·안전 검사 (교체하지 않음). 실제 제어는 dsr_motion.py (DsrMotion)
"""로봇 노드 (real). 로봇을 독점하고 한 번에 goal 하나만 실행한다.
  MoveTo(pose_name) -> reached_posx (손목 카메라 촬영 자세로 쓰임)
  PickPlace(tool, pick_from=HOOK|TABLE|HAND, place_to=TRAY|HANG_VIEW|HOOK, target, ring/pin) -> 집어서 놓기
  RobotState 를 5Hz 로 발행 -> 관제가 시작·재개를 결정
잡는 방향 규칙: 공구 손잡이 -> 머리(GraspTarget.yaw_deg)가 TCP -Y (손목 카메라 반대쪽). 실제 회전은 DsrMotion 이 한다 (TCP +X = yaw - 90). 그래서 걸 때 고리는 항상 같은 쪽(위).
움직이기 전에 설정값·좌표·작업영역을 검사한다. 취소하면 motion.stop() 을 바로 부르고, 멈춘 뒤에 goal 을 끝낸다.
동작 중 관제 신호가 끊기거나 관제가 다시 시작되면 스스로 멈춘다 (관제 신호가 없으면 goal 도 받지 않는다).
펜던트 비상정지·보호 정지 등 컨트롤러 안전 상태(Motion.safety)를 RobotState.safety 로 알리고, 그 상태에서는
하던 동작을 끝내고(ROBOT_SAFETY_STOP) 새 goal 을 받지 않는다. SAFE_OFF 는 관제가 요청할 때만 서보를 다시 켠다.
이 노드나 PC 가 꺼지면 소프트웨어로는 멈출 수 없다. 물리 비상정지 장치는 별도로 반드시 둔다."""
import math
import os
import threading
import time

import rclpy
from rclpy.duration import Duration
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup, ReentrantCallbackGroup
from std_msgs.msg import String
from work_common import geometry as geo
from work_common import names
from work_common.control_watch import ControlWatch
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.qos import EVENT_QOS, HEARTBEAT_QOS
from work_common.types import SAFETY_HALT, Origin, RobotGrip, RobotMotion, RobotSafety
from work_interfaces.action import MoveTo, PickPlace, HandOff
from .handoff import Handoff
from work_interfaces.msg import RobotState
from work_interfaces.srv import RecoverRobot, ReleaseGripper, SelfCheck

from .dsr_motion import DsrMotion             # <- 팀원 코드로 교체할 곳 (로봇 담당 구현)
from .motion import MotionError

BOARD_POSE = 'board'                           # MoveTo: 타공판 공구 앞 (point_mm 로 계산)
TABLE_POSE = 'table'                           # MoveTo: 작업대 공구 위 (point_mm = top_view 좌표로 계산)
GRIP_KEYS = ('command_mm', 'width_mm', 'force_n', 'open_mm')      # robot.yaml grip.<공구>
STOP_WAIT_S = 5.0
STOP_RETRY_S = 0.5
RECOVER_WAIT_S = 3.0                           # 서보를 켠 뒤 NORMAL 이 될 때까지 기다리는 시간


class RobotNode(WorkNode):
    def __init__(self):
        super().__init__('work_robot')
        self.motion = DsrMotion(self, self.cfg)
        self.motion.check_pose = lambda name, posx: self._check_point(name, posx, 6)   # 계산한 자세의 작업영역 검사
        self.lock, self.busy = threading.Lock(), False
        self.releasing = False                 # 그리퍼 열기 중 (goal 을 받지 않는다)
        rc = self.cfg.load('robot')
        self.workspace, self.max_width = rc['workspace_mm'], rc['gripper']['max_width_mm']
        self.grip_tol = rc['gripper']['grip_ok_tolerance_mm']
        self.watch = ControlWatch(rc['control_timeout_s'])
        self.goal_seq = 0                      # 늦게 끝난 정지 처리가 다음 goal 에 영향을 주지 않게
        self.lost, self.stop_at = '', 0.0      # 멈춰야 하는 이유(관제 끊김·안전 정지), 다음 정지 시도 시각 (inf 면 끝)
        self.lost_code = ErrorCode.CONTROL_LOST
        self.safety, self.safety_detail = RobotSafety.UNKNOWN, ''      # 마지막으로 읽은 안전 상태 (5Hz)
        self.create_subscription(String, names.CONTROL_HEARTBEAT, lambda m: self.watch.beat(m.data),
                                 HEARTBEAT_QOS, callback_group=MutuallyExclusiveCallbackGroup())
        self.state_pub = self.create_publisher(RobotState, names.ROBOT_STATE, EVENT_QOS)
        self.create_timer(0.2, self.publish_state, callback_group=MutuallyExclusiveCallbackGroup())
        kw = dict(callback_group=ReentrantCallbackGroup(), goal_callback=self.on_goal,
                  cancel_callback=self.on_cancel)
        self._servers = [ActionServer(self, MoveTo, names.MOVE_TO, self.do_move_to, **kw),
                         ActionServer(self, PickPlace, names.PICK_PLACE, self.do_pick_place, **kw)]
        self.handoff = Handoff(self)
        self._servers.append(ActionServer(self, HandOff, names.HANDOFF, self.handoff.execute, **kw))
        self.create_service(SelfCheck, names.CHECK_ROBOT, self.on_check, callback_group=ReentrantCallbackGroup())
        self.create_service(RecoverRobot, names.RECOVER_ROBOT, self.on_recover, callback_group=ReentrantCallbackGroup())
        self.create_service(ReleaseGripper, names.RELEASE_GRIPPER, self.on_release_gripper,
                            callback_group=ReentrantCallbackGroup())
        # executor 가 막혀도 감시는 돌도록 타이머가 아닌 스레드로 (막히면 신호도 못 받으므로 멈추게 된다)
        self.closing = threading.Event()
        self._watcher = threading.Thread(target=self._watch_loop, daemon=True)
        self._watcher.start()
        self.event('robot ready')

    # ------------------------------------------------------------ 상태 · goal 수락 · 정지
    def _state(self):
        """(motion, grip, 장비에서 읽은 시각(monotonic), 오류)"""
        try:
            motion, grip, measured_at = self.motion.state()
            age = time.monotonic() - measured_at
            if not 0.0 <= age < 3600.0:        # NaN, 미래, 다른 시계의 값
                raise ValueError(f'측정 시각이 잘못됨: {measured_at}')
            return RobotMotion(motion), RobotGrip(grip), measured_at, ''
        except Exception as e:
            return RobotMotion.UNKNOWN, RobotGrip.UNKNOWN, time.monotonic(), repr(e)

    def _safety(self):
        """(RobotSafety, 컨트롤러 상태 이름). 읽지 못하면 UNKNOWN."""
        try:
            code, detail = self.motion.safety()
            return RobotSafety(code), str(detail)
        except Exception as e:
            return RobotSafety.UNKNOWN, repr(e)

    def _halt_reason(self):
        """(지금 멈춰야 하는 이유, 에러 코드). 관제 끊김이 먼저, 그다음 컨트롤러 안전 정지."""
        lost = self.watch.problem()
        if lost:
            return lost, ErrorCode.CONTROL_LOST
        if self.safety in SAFETY_HALT:
            return f'로봇 {self.safety.value} ({self.safety_detail})', ErrorCode.ROBOT_SAFETY_STOP
        return '', ErrorCode.CONTROL_LOST

    def publish_state(self):
        motion, grip, measured_at, message = self._state()
        self.safety, self.safety_detail = self._safety()
        now = self.get_clock().now()           # ROS 시각을 먼저 읽어야 stamp 가 실제 측정보다 늦어지지 않는다
        stamp = (now - Duration(nanoseconds=int((time.monotonic() - measured_at) * 1e9))).to_msg()
        self.state_pub.publish(RobotState(stamp=stamp, origin=Origin.REAL.value,
                                          motion=motion.value, grip=grip.value,
                                          message=self.lost or message, control_id=self.watch.heard(),
                                          safety=self.safety.value, safety_detail=self.safety_detail))

    def on_check(self, _req, res):
        """preflight: 움직이지 않고 확인한다. 상태를 읽을 수 있는지, 작업영역, 관제 신호, DsrMotion 자체 점검."""
        res.origin = Origin.REAL.value
        motion, grip, _, error = self._state()
        problems, warnings = [], []
        if error or motion == RobotMotion.UNKNOWN:
            problems.append(f'로봇 상태를 읽을 수 없음 {error}'.strip())
        safety, detail = self._safety()        # 안전 정지 자체는 RobotState.safety 로 관제가 본다
        if safety == RobotSafety.UNKNOWN:
            warnings.append(f'안전 상태를 읽지 못해 펜던트 비상정지를 관제가 알 수 없음 ({detail})')
        if not self.workspace:
            problems.append('robot.yaml workspace_mm 이 없음')
        if not self.watch.heard():
            problems.append('관제 신호(heartbeat)를 듣지 못함')
        try:
            more_problems, more_warnings = self.motion.self_check()
            problems += list(more_problems)
            warnings += list(more_warnings)
        except Exception as e:
            problems.append(f'DsrMotion.self_check 오류: {e!r}')
        missing = sorted(t for t in self.cfg.tools
                         if not all(self.cfg.grip(t).get(k) is not None for k in GRIP_KEYS))
        if missing:
            warnings.append(f'robot.yaml grip 값이 없어 집을 수 없는 공구: {", ".join(missing)}')
        hv = self.cfg.load('robot').get('hang_view') or {}
        if not (hv.get('offset_mm') and hv.get('abc_deg')):
            warnings.append('robot.yaml hang_view 가 없어 정리(걸기)를 못 함')
        res.success, res.problems, res.warnings = not problems, problems, warnings
        return res

    def on_recover(self, _req, res):
        """SAFE_OFF 일 때만 서보를 다시 켠다 (움직이지 않음). 비상정지·보호 정지는 펜던트에서 해제한다."""
        safety, detail = self._safety()
        if self.busy:
            res.message = '동작 중에는 하지 않음'
        elif safety == RobotSafety.NORMAL:
            res.success, res.message = True, '이미 정상'
        elif safety != RobotSafety.SAFE_OFF:
            res.message = f'{safety.value}({detail}) 는 펜던트에서 원인을 확인하고 해제해야 함'
        else:
            self.event('SAFE_OFF -> 서보 다시 켜기 (움직이지 않음)', 'WARN', 'SAFETY')
            try:
                self.motion.recover_safe_off()
                end = time.monotonic() + RECOVER_WAIT_S
                while safety != RobotSafety.NORMAL and time.monotonic() < end:
                    time.sleep(0.1)
                    safety, detail = self._safety()
                res.success = safety == RobotSafety.NORMAL
                res.message = '서보 켜짐' if res.success else f'서보를 켠 뒤 정상 상태를 확인하지 못함 ({detail})'
                if res.success:                    # 복구 뒤 TCP · 툴이 풀렸을 수 있다 (다음 goal 에서도 다시 확인)
                    try:
                        self._ensure_tool()
                    except Exception as e:
                        res.message += f' / TCP · 툴 확인 실패: {getattr(e, "message", e)!s}'
            except NotImplementedError:
                res.message = 'DsrMotion.recover_safe_off 미구현'
            except Exception as e:
                res.message = f'서보 켜기 실패: {e!r}'
        res.safety = safety.value
        return res

    def on_release_gripper(self, _req, res):
        """그리퍼만 연다 (팔은 움직이지 않음). 쥔 공구는 떨어진다. 동작 중·비상정지·보호 정지면 하지 않는다."""
        safety, detail = self._safety()
        with self.lock:
            if self.busy or self.releasing:
                problem = '동작 중에는 하지 않음'
            elif safety in (RobotSafety.EMERGENCY_STOP, RobotSafety.SAFETY_STOP):
                problem = f'{safety.value}({detail}) 는 펜던트에서 먼저 해제해야 함'
            else:
                problem, self.releasing = '', True
        if problem:
            res.message = problem
        else:
            self.event('그리퍼 열기 (팔은 움직이지 않음)', 'WARN', 'GRIPPER')
            try:
                self.motion.release()
                res.success, res.message = True, '그리퍼 열림'
            except NotImplementedError:
                res.message = 'Motion.release 미구현'
            except Exception as e:
                res.message = f'그리퍼 열기 실패: {getattr(e, "message", e)!s}'
            finally:
                with self.lock:
                    self.releasing = False
        res.grip = self._state()[1].value
        return res

    def on_goal(self, _goal):
        safety, detail = self._safety()        # 펜던트 비상정지 등이면 받지 않는다
        with self.lock:                        # 확인과 예약을 한 번에 (동시에 온 goal 둘 다 받지 않게)
            if self.busy or self.releasing:
                return GoalResponse.REJECT
            halted = f'로봇 {safety.value} ({detail})' if safety in SAFETY_HALT else ''
            problem = halted or self.watch.start()
            if not problem:
                self.busy, self.lost, self.stop_at = True, '', 0.0
                self.lost_code = ErrorCode.CONTROL_LOST
                self.goal_seq += 1
                self.motion.abort.clear()
        if problem:
            self.event(f'goal 거절: {problem}', 'WARN', 'CHECK')
            return GoalResponse.REJECT
        return GoalResponse.ACCEPT

    def on_shutdown(self):
        """동작 중에 노드가 꺼지면 정지를 시도한다. stop() 이 ROS 통신을 쓰면 이때는 안 될 수 있다."""
        self.closing.set()
        self._watcher.join(timeout=1.0)
        if self.busy:
            self.motion.abort.set()
            self.motion.stop()

    def _watch_loop(self):
        while rclpy.ok() and not self.closing.is_set():
            try:
                self._watch_once()
            except Exception as e:             # 감시는 어떤 경우에도 계속한다
                if rclpy.ok():
                    self.get_logger().error(f'상태 감시 오류: {e!r}')
            time.sleep(0.1)

    def _watch_once(self):
        """동작 중 관제를 잃거나 컨트롤러가 안전 정지하면 멈춘다. 관제를 잃었을 때 정지 명령이 실패하면
        성공할 때까지 다시 시도한다 (안전 정지는 컨트롤러가 이미 멈췄으므로 한 번만)."""
        with self.lock:
            if not self.busy:
                return
            first = not self.lost
            if not self.lost:
                self.lost, self.lost_code = self._halt_reason()
            if not self.lost or time.monotonic() < self.stop_at:
                return
            self.motion.abort.set()
            self.stop_at = time.monotonic() + STOP_RETRY_S
            seq, reason, code = self.goal_seq, self.lost, self.lost_code
        stopped = self._safe_stop()            # 로그보다 정지가 먼저
        with self.lock:
            if (stopped or code == ErrorCode.ROBOT_SAFETY_STOP) and seq == self.goal_seq:
                self.stop_at = math.inf
        if first:
            self.event(f'{reason} -> 정지', 'ERROR', 'STOP')

    def on_cancel(self, _handle):
        self.motion.abort.set()
        self._safe_stop()
        return CancelResponse.ACCEPT

    def _safe_stop(self):
        try:
            self.motion.stop()
            return True
        except Exception as e:
            self.event(f'stop failed: {e!r}', 'ERROR', 'STOP')
            return False

    def _wait_stopped(self):
        end = time.monotonic() + STOP_WAIT_S
        asked = time.monotonic()               # 정지를 요청한 뒤에 읽은 상태만 믿는다
        while True:
            motion, _, measured_at, _ = self._state()
            if motion == RobotMotion.STOPPED and measured_at > asked:
                return
            if time.monotonic() > end:         # 관제는 RobotState 로도 확인하므로 재개되지 않는다
                self.event('정지를 확인하지 못함', 'ERROR', 'STOP')
                return
            time.sleep(0.05)

    # ------------------------------------------------------------ 공통 실행 틀
    def _ensure_tool(self):
        """컨트롤러의 TCP · 툴 무게가 robot.yaml 값인지 goal 마다 확인한다 (1차 box_comm/robot.py 와 같은 생각).
        펜던트에서 바꿨거나 컨트롤러가 다시 켜졌거나 SAFE_OFF 복구 뒤에 풀린 것을 움직이기 전에 다시 건다."""
        ensure = getattr(self.motion, 'ensure_tool', None)     # Motion 을 상속하지 않은 구현은 건너뜀
        note = ensure() if ensure else ''
        if note:
            self.event(note, 'WARN', 'SETUP')

    def _execute(self, handle, act, body):
        res, t0 = act.Result(), time.monotonic()
        current, started = [''], [False]           # started: 검사(CHECK)를 지나 첫 동작 단계에 들어갔는지

        def stage(name, progress, log=''):
            current[0], started[0] = name, True
            if self.lost:
                raise MotionError(name, self.lost, self.lost_code)
            if handle.is_cancel_requested:
                raise MotionError(name, '취소됨 (관제 요청)', ErrorCode.CANCELLED)
            fb = act.Feedback(stage=name, progress=progress)
            if hasattr(fb, 'log_msg'):
                fb.log_msg = log
            handle.publish_feedback(fb)
            self.event(f'{name} {log}', stage=name, job_id=handle.request.job_id)

        code, message = ErrorCode.OK, ''
        try:
            try:
                self._ensure_tool()                # TCP · 툴 무게 확인 (움직이지 않음). 실패하면 움직이지 않고 끝
                body(handle.request, res, stage)
            except MotionError as e:
                code, message, current[0] = e.code, e.message, e.stage or current[0]
            except NotImplementedError as e:
                code, message = ErrorCode.NOT_IMPLEMENTED, f'motion.{e}'
            except Exception as e:
                code, message = ErrorCode.INTERNAL, repr(e)
            with self.lock:                    # 마지막 동작 중에 끊긴 경우도 성공으로 끝내지 않는다
                if not self.lost:
                    self.lost, self.lost_code = self._halt_reason()
                lost, lost_code = self.lost, self.lost_code
            cancelled = code != ErrorCode.OK and handle.is_cancel_requested
            if lost:
                code, message = lost_code, lost
            elif cancelled:
                code = ErrorCode.CANCELLED
            if lost or cancelled:              # 멈춘 뒤에 goal 을 끝낸다
                self.motion.abort.set()
                self._safe_stop()
                self._wait_stopped()
            self.publish_state()
        finally:
            with self.lock:
                self.busy = False
        res.success, res.error_code, res.message = code == ErrorCode.OK, int(code), message
        res.motion_started = started[0]
        if hasattr(res, 'failed_stage'):
            res.failed_stage = '' if res.success else current[0]
            res.duration_s = float(time.monotonic() - t0)
        if cancelled:
            handle.canceled()
        else:
            handle.succeed()                   # Action 은 끝까지 수행됨. 성공 여부는 res.success 로 판단
        return res

    # ------------------------------------------------------------ 움직이기 전 검사
    @staticmethod
    def _numbers(name, value, size):
        """유한한 숫자가 정확히 size 개인지."""
        if value is None:
            raise MotionError('CHECK', f'{name} 값이 없음', ErrorCode.UNKNOWN_POSE)
        try:
            values = [float(v) for v in value]
        except (TypeError, ValueError):
            values = []
        if len(values) != size or not all(math.isfinite(v) for v in values):
            raise MotionError('CHECK', f'{name} 은 숫자 {size}개여야 함: {value}', ErrorCode.INVALID_REQUEST)
        return values

    def _check_point(self, name, value, size):
        """숫자 개수가 맞고 작업영역 안인지. size: 자세 6, 점 3. 앞 3개가 x, y, z (mm)."""
        values = self._numbers(name, value, size)
        if not self.workspace:
            raise MotionError('CHECK', 'robot.yaml workspace_mm 을 먼저 정해야 함', ErrorCode.INVALID_REQUEST)
        limits = [self._numbers(f'workspace_mm.{k}', self.workspace.get(k), 2) for k in 'xyz']
        if not all(lo <= v <= hi for v, (lo, hi) in zip(values, limits)):
            raise MotionError('CHECK', f'{name} 이 작업영역 밖: {values[:3]}', ErrorCode.INVALID_REQUEST)
        return values

    def _check_yz(self, name, value):
        """숫자 3개이고 y, z 만 작업영역 안인지 (x 는 비전이 잰 판 근처 값이라 검사하지 않음)."""
        values = self._numbers(name, value, 3)
        if not self.workspace:
            raise MotionError('CHECK', 'robot.yaml workspace_mm 을 먼저 정해야 함', ErrorCode.INVALID_REQUEST)
        limits = [self._numbers(f'workspace_mm.{k}', self.workspace.get(k), 2) for k in 'yz']
        if not all(lo <= v <= hi for v, (lo, hi) in zip(values[1:], limits)):
            raise MotionError('CHECK', f'{name} 의 y, z 가 작업영역 밖: {values[1:]}', ErrorCode.INVALID_REQUEST)
        return values

    def _pose(self, name):
        """poses.yaml 자세 -> ('posx', TCP 6개, 작업영역 검사) 또는 ('joints', 관절 6개 deg).
        관절로 적힌 자세: {joints: [...]} (예: home, 어깨 특이점 근처라 좌표로 풀면 엉뚱한 관절해)."""
        value = self.cfg.poses.get(name)
        if isinstance(value, dict):
            if set(value) != {'joints'}:
                raise MotionError('CHECK', f'poses.{name} 은 TCP 6개 또는 {{joints: [6개]}}: {value}', ErrorCode.INVALID_REQUEST)
            return 'joints', self._numbers(f'poses.{name}.joints', value['joints'], 6)
        return 'posx', self._check_point(f'poses.{name}', value, 6)

    def _tcp_pose(self, name):
        """TCP 좌표여야 하는 자세 (놓는 자리 tray 등). _pose 는 (종류, 값) 을 돌려주므로 값만 꺼낸다
        (2026-12-03 실물: 값 대신 ('posx', [...]) 가 place_tray 로 가서 ValueError 'posx')."""
        kind, values = self._pose(name)
        if kind != 'posx':
            raise MotionError('CHECK', f'poses.{name} 은 TCP 좌표 6개여야 함 (관절값 불가)', ErrorCode.INVALID_REQUEST)
        return values

    def _hook(self, hook_id):
        if hook_id not in self.cfg.hooks:
            raise MotionError('CHECK', f'모르는 후크 {hook_id}', ErrorCode.INVALID_REQUEST)
        return hook_id

    def _board_view(self, goal):
        """손목 depth 측정 자세 = 후크 위치의 y + x = board.view_x_mm, z = board.view_z_mm (없으면 후크 z),
        방향 board.abc_deg. 잡으러 들어가는 거리(board.approach_mm)와는 별개다."""
        if not goal.has_point:
            raise MotionError('CHECK', "MoveTo 'board' 에는 point_mm 필요", ErrorCode.INVALID_REQUEST)
        board = self.cfg.load('robot').get('board') or {}
        view_x = self._numbers('robot.yaml board.view_x_mm', [board.get('view_x_mm')], 1)[0]
        abc = self._numbers('robot.yaml board.abc_deg', board.get('abc_deg'), 3)
        _, y, z = self._numbers('point_mm', goal.point_mm, 3)
        if board.get('view_z_mm') is not None:          # 측정 높이 고정 (후크마다 y 만 바뀜)
            z = self._numbers('robot.yaml board.view_z_mm', [board.get('view_z_mm')], 1)[0]
        return self._check_point('board_view', [view_x, y, z] + abc, 6)

    def _table_view(self, goal):
        """작업대 손목 depth 측정 자세: 손목 카메라가 top_view 로 찾은 공구 바로 위에서 아래를 본다.
        카메라는 TCP 에서 떨어져 있어(robot.yaml table.view_cam_in_tool_mm = hand_eye T_tcp_cam 의 이동값,
        툴 좌표) 그리퍼 방향에 따라 base 기준 위치가 바뀐다 -> 방향(view_abc_deg)으로 돌려서 TCP 를 역산한다.
          카메라 목표 = (공구 x, 공구 y, 공구 z + view_height_mm),  TCP = 카메라 목표 - R(abc) @ cam_in_tool
        예: abc [0, 180, 90] (툴 +Y = base +x), cam_in_tool [34, 78, -179] -> TCP = 공구 xy - (78, 34), z = 공구 z + 높이 - 179"""
        if not goal.has_point:
            raise MotionError('CHECK', "MoveTo 'table' 에는 point_mm 필요", ErrorCode.INVALID_REQUEST)
        table = self.cfg.load('robot').get('table') or {}
        abc = self._numbers('robot.yaml table.view_abc_deg', table.get('view_abc_deg'), 3)
        height = self._numbers('robot.yaml table.view_height_mm', [table.get('view_height_mm')], 1)[0]
        cam = self._numbers('robot.yaml table.view_cam_in_tool_mm', table.get('view_cam_in_tool_mm'), 3)
        x, y, z = self._numbers('point_mm', goal.point_mm, 3)
        R = geo.posx_to_matrix([0.0, 0.0, 0.0, *abc])[:3, :3]
        off = R @ cam
        tcp = [x - off[0], y - off[1], z + height - off[2]]
        return self._check_point('table_view', [float(v) for v in tcp] + abc, 6)

    def _hang_view(self, hook_mm):
        """걸기 촬영 자세 = 후크 위치(board.yaml) + robot.yaml hang_view.offset_mm, 방향 hang_view.abc_deg."""
        hv = self.cfg.load('robot').get('hang_view') or {}
        offset = self._numbers('robot.yaml hang_view.offset_mm', hv.get('offset_mm'), 3)
        abc = self._numbers('robot.yaml hang_view.abc_deg', hv.get('abc_deg'), 3)
        hook = self._numbers('hook_mm', hook_mm, 3)      # 판 위의 점이라 작업영역 밖일 수 있다. 계산한 자세만 검사
        return self._check_point('hang_view', [h + o for h, o in zip(hook, offset)] + abc, 6)

    def _check_grip(self, expected_mm):
        width = float(self.motion.grip_width())
        if not abs(width - expected_mm) <= self.grip_tol:      # NaN 이면 실패가 되도록 이 순서로 비교
            raise MotionError('GRASP', f'잡은 폭 {width:.1f} mm, 기대 {expected_mm:.1f} mm (허용 +-{self.grip_tol:g})',
                              ErrorCode.GRASP_FAILED)
        return width

    # ------------------------------------------------------------ actions
    def _hang_retry_up(self, goal, res, stage):
        # Only the immediately preceding same-job HANG_VIEW/retry may authorize this move.
        session = getattr(self, '_hang_retry_session', None)
        self._hang_retry_session = None  # consume even on failure
        opts = self.cfg.control['tidy'].get('hang_retry_up') or {}
        limit = opts.get('max_steps')
        if (opts.get('enabled') is not True or opts.get('step_mm') != 10.0
                or type(limit) is not int or not 1 <= limit <= 3 or goal.has_point):
            raise MotionError('CHECK', 'invalid hang retry settings/request', ErrorCode.INVALID_REQUEST)
        if not session or session['job'] != goal.job_id or session['seq'] + 1 != self.goal_seq or session['steps'] >= limit:
            raise MotionError('CHECK', 'hang retry session missing/expired', ErrorCode.INVALID_REQUEST)
        m = self.motion
        motion, grip, measured, _ = self._state()
        if motion != RobotMotion.STOPPED or grip != RobotGrip.HOLDING or time.monotonic()-measured > 1.0:
            raise MotionError('CHECK', 'hang retry requires stopped robot holding tool', ErrorCode.INVALID_REQUEST)
        self._check_grip(session['width'])
        # No unplanned movej fallback: require the existing collision planner.
        planner = self.cfg.load('robot').get('moveit') or {}
        if planner.get('enabled') is not True or planner.get('required') is not True or planner.get('ompl_execute') is not False or getattr(m, 'held', None) is None:
            raise MotionError('CHECK', 'hang retry requires MoveIt and held tool', ErrorCode.INVALID_REQUEST)
        current = self._numbers('current_posx', m.current_posx(), 6)
        previous = session['last']
        def angle(a, b):
            ra = geo.posx_to_matrix(a)[:3,:3]
            rb = geo.posx_to_matrix(b)[:3,:3]
            trace = sum((ra.T @ rb)[i,i] for i in range(3))
            return math.degrees(math.acos(max(-1., min(1., (trace-1.)/2.))))
        if math.dist(current[:3], previous[:3]) > 2.0 or angle(current, previous) > 2.0:
            raise MotionError('CHECK', 'hang retry pose changed since capture', ErrorCode.INVALID_REQUEST)
        target = list(session['start'])
        target[2] += 10.0 * (session['steps'] + 1)
        self._check_point('hang_retry_up', target, 6)
        # Endpoint is BASE +Z; existing MoveIt PTP planner checks the attached-tool path.
        stage('MOVE', 10, f'hang_retry_up target={target}')
        m.move_to(target)
        reached = self._numbers('current_posx', m.current_posx(), 6)
        if math.dist(reached[:3], target[:3]) > 2.0 or angle(reached, target) > 2.0:
            raise MotionError('MOVE', 'hang retry reached pose outside tolerance', ErrorCode.MOTION_FAILED)
        self._check_grip(session['width'])
        res.reached_posx = reached
        self._hang_retry_session = dict(session, last=reached, steps=session['steps']+1, seq=self.goal_seq)

    def do_move_to(self, handle):
        def body(goal, res, stage):
            if goal.pose_name == 'hang_retry_up':
                self._hang_retry_up(goal, res, stage)
                return
            self._hang_retry_session = None
            if goal.pose_name == BOARD_POSE:
                kind, target = 'posx', self._board_view(goal)
            elif goal.pose_name == TABLE_POSE:
                kind, target = 'posx', self._table_view(goal)
            else:
                kind, target = self._pose(goal.pose_name)
            stage('MOVE', 10, goal.pose_name)
            if kind == 'joints':
                self.motion.move_joints(goal.pose_name, target)
            else:
                self.motion.move_to(target)
            res.reached_posx = self._numbers('current_posx', self.motion.current_posx(), 6)
        return self._execute(handle, MoveTo, body)

    COMBOS = {('HOOK', 'TRAY'), ('TABLE', 'TRAY'), ('TABLE', 'HANG_VIEW'), ('HAND', 'HOOK')}

    def do_pick_place(self, handle):
        def body(goal, res, stage):
            self._hang_retry_session = None
            m, target = self.motion, goal.target if goal.has_target else None
            # 1) 검사: 여기서 실패하면 로봇은 움직이지 않는다
            tool = self.cfg.tools.get(goal.tool_id)
            if tool is None or (goal.pick_from, goal.place_to) not in self.COMBOS:
                raise MotionError('CHECK', f'{goal.tool_id} {goal.pick_from}->{goal.place_to}',
                                  ErrorCode.INVALID_REQUEST)
            grip = self.cfg.grip(goal.tool_id)
            command, width, force, opened = self._numbers(
                f'robot.yaml grip.{goal.tool_id} 의 {", ".join(GRIP_KEYS)}', [grip.get(k) for k in GRIP_KEYS], 4)
            if (not 0 <= command <= self.max_width or not 0 < width <= self.max_width or force <= 0
                    or not width < opened <= self.max_width):
                raise MotionError('CHECK', f'{goal.tool_id} 그리퍼 값이 범위를 벗어남', ErrorCode.INVALID_REQUEST)
            if goal.pick_from in ('TABLE', 'HOOK') and target is None:
                raise MotionError('CHECK', f'{goal.pick_from} 집기에는 target 필요', ErrorCode.INVALID_REQUEST)
            if goal.place_to == 'HANG_VIEW' and not (target and target.heading_known):
                raise MotionError('CHECK', '걸기에는 heading 이 확정된 target 필요', ErrorCode.INVALID_REQUEST)
            if target is not None:                     # 타공판도 비전이 손목 depth 로 잰 잡을 점 -> TCP 가 가는 곳
                self._check_point('target', target.point_mm, 3)
                if not math.isfinite(target.yaw_deg):
                    raise MotionError('CHECK', 'target.yaw_deg 가 숫자가 아님', ErrorCode.INVALID_REQUEST)
            ring = pin = None
            if goal.pick_from == 'HAND':
                if not goal.has_hang:
                    raise MotionError('CHECK', 'HAND -> HOOK 에는 ring_mm/pin_mm 필요', ErrorCode.INVALID_REQUEST)
                # 비전이 잰 고리·걸쇠 위치는 TCP 가 갈 자리가 아니다 -> y, z 만. 계산한 걸기 자세는 Motion 이 check_pose 로
                ring = self._check_yz('ring_mm', goal.ring_mm)
                pin = self._check_yz('pin_mm', goal.pin_mm)
            tool = dict(tool, id=goal.tool_id, grip=grip)   # 그리퍼 값을 Motion 에 넘긴다
            pick_hook = self._hook(goal.pick_hook_id) if goal.pick_from == 'HOOK' else None
            place_hook = self._hook(goal.place_id) if goal.place_to in ('HOOK', 'HANG_VIEW') else None
            tray = self._tcp_pose(goal.place_id) if goal.place_to == 'TRAY' else None
            view = self._hang_view(goal.hook_mm) if goal.place_to == 'HANG_VIEW' else None

            # 2) 집기 (HAND 는 이미 쥐고 있음 -> 그대로 쥐고 있는지만 확인)
            if goal.pick_from == 'HAND':
                res.grip_width_mm = self._check_grip(width)
            else:
                stage('APPROACH', 10, goal.pick_hook_id or 'table')
                m.approach_board(target, tool) if pick_hook else m.approach_table(target, tool)
                stage('GRASP', 25)
                m.grip(command, force)
                res.grip_width_mm = self._check_grip(width)
                stage('LIFT', 40)
                m.leave_board(target, tool) if pick_hook else m.lift()
            # 3) 정리 1단계: 쥔 채 촬영 자세에서 멈춘다 (관제가 LocateHang 을 부른다)
            if goal.place_to == 'HANG_VIEW':
                stage('TO_VIEW', 70, goal.place_id)
                m.to_hang_view(tool, view)
                res.reached_posx = self._numbers('current_posx', m.current_posx(), 6)
                self._hang_retry_session = dict(job=goal.job_id, seq=self.goal_seq, steps=0,
                                                start=list(res.reached_posx), last=list(res.reached_posx), width=width)
                return
            # 4) 놓기
            stage('HANG' if place_hook else 'PLACE', 65, goal.place_id)
            m.hang(tool, ring, pin) if place_hook else m.place_tray(tray, tool)
            stage('RELEASE', 90)
            m.release()
            stage('RETREAT', 95)
            m.retreat()
        return self._execute(handle, PickPlace, body)


def main():
    run_node(RobotNode, threads=6)
