# STATUS: DONE | 관제 | 통신·실행 순서·안전 검사 (교체하지 않음). 실제 제어는 dsr_motion_template.py
"""로봇 노드 (real). 로봇을 독점하고 한 번에 goal 하나만 실행한다.
  MoveTo(pose_name) -> reached_posx (손목 카메라 촬영 자세로 쓰임)
  PickPlace(tool, pick_from=HOOK|TABLE, place_to=TRAY|HOOK, target) -> 집어서 놓기
  RobotState 를 5Hz 로 발행 -> 관제가 시작·재개를 결정
잡는 방향 규칙: TCP +X = 공구 손잡이 -> 머리 (GraspTarget.yaw_deg). 그래서 걸 때 고리는 항상 같은 쪽.
움직이기 전에 설정값·좌표·작업영역을 검사한다. 취소하면 motion.stop() 을 바로 부르고, 멈춘 뒤에 goal 을 끝낸다.
동작 중 관제 신호가 끊기거나 관제가 다시 시작되면 스스로 멈춘다 (관제 신호가 없으면 goal 도 받지 않는다).
이 노드나 PC 가 꺼지면 소프트웨어로는 멈출 수 없다. 물리 비상정지 장치는 별도로 반드시 둔다."""
import math
import threading
import time

import rclpy
from rclpy.duration import Duration
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup, ReentrantCallbackGroup
from std_msgs.msg import String
from work_common import names
from work_common.control_watch import ControlWatch
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.qos import EVENT_QOS, HEARTBEAT_QOS
from work_common.types import Origin, RobotGrip, RobotMotion
from work_interfaces.action import MoveTo, PickPlace
from work_interfaces.msg import RobotState

from .dsr_motion_template import DsrMotion    # <- 팀원 코드로 교체할 곳
from .motion import MotionError

STOP_WAIT_S = 5.0
STOP_RETRY_S = 0.5


class RobotNode(WorkNode):
    def __init__(self):
        super().__init__('work_robot')
        self.motion = DsrMotion(self, self.cfg)
        self.lock, self.busy = threading.Lock(), False
        rc = self.cfg.load('robot')
        self.workspace, self.max_width = rc['workspace_mm'], rc['gripper']['max_width_mm']
        self.grip_tol = rc['gripper']['grip_ok_tolerance_mm']
        self.watch = ControlWatch(rc['control_timeout_s'])
        self.goal_seq = 0                      # 늦게 끝난 정지 처리가 다음 goal 에 영향을 주지 않게
        self.lost, self.stop_at = '', 0.0      # 관제를 잃은 이유, 다음 정지 시도 시각 (inf 면 정지 명령 성공)
        self.create_subscription(String, names.CONTROL_HEARTBEAT, lambda m: self.watch.beat(m.data),
                                 HEARTBEAT_QOS, callback_group=MutuallyExclusiveCallbackGroup())
        self.state_pub = self.create_publisher(RobotState, names.ROBOT_STATE, EVENT_QOS)
        self.create_timer(0.2, self.publish_state, callback_group=MutuallyExclusiveCallbackGroup())
        kw = dict(callback_group=ReentrantCallbackGroup(), goal_callback=self.on_goal,
                  cancel_callback=self.on_cancel)
        self._servers = [ActionServer(self, MoveTo, names.MOVE_TO, self.do_move_to, **kw),
                         ActionServer(self, PickPlace, names.PICK_PLACE, self.do_pick_place, **kw)]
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

    def publish_state(self):
        motion, grip, measured_at, message = self._state()
        now = self.get_clock().now()           # ROS 시각을 먼저 읽어야 stamp 가 실제 측정보다 늦어지지 않는다
        stamp = (now - Duration(nanoseconds=int((time.monotonic() - measured_at) * 1e9))).to_msg()
        self.state_pub.publish(RobotState(stamp=stamp, origin=Origin.REAL.value,
                                          motion=motion.value, grip=grip.value,
                                          message=self.lost or message))

    def on_goal(self, _goal):
        with self.lock:                        # 확인과 예약을 한 번에 (동시에 온 goal 둘 다 받지 않게)
            if self.busy:
                return GoalResponse.REJECT
            problem = self.watch.start()
            if not problem:
                self.busy, self.lost, self.stop_at = True, '', 0.0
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
                    self.get_logger().error(f'watch error: {e!r}')
            time.sleep(0.1)

    def _watch_once(self):
        """동작 중 관제를 잃으면 정지한다. 정지 명령이 실패하면 성공할 때까지 다시 시도한다."""
        with self.lock:
            if not self.busy:
                return
            first = not self.lost
            self.lost = self.lost or self.watch.problem()
            if not self.lost or time.monotonic() < self.stop_at:
                return
            self.motion.abort.set()
            self.stop_at = time.monotonic() + STOP_RETRY_S
            seq, reason = self.goal_seq, self.lost
        stopped = self._safe_stop()            # 로그보다 정지가 먼저
        with self.lock:
            if stopped and seq == self.goal_seq:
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
    def _execute(self, handle, act, body):
        res, t0 = act.Result(), time.monotonic()
        current = ['']

        def stage(name, progress, log=''):
            current[0] = name
            if self.lost:
                raise MotionError(name, self.lost, ErrorCode.CONTROL_LOST)
            if handle.is_cancel_requested:
                raise MotionError(name, 'cancelled', ErrorCode.CANCELLED)
            fb = act.Feedback(stage=name, progress=progress)
            if hasattr(fb, 'log_msg'):
                fb.log_msg = log
            handle.publish_feedback(fb)
            self.event(f'{name} {log}', stage=name, job_id=handle.request.job_id)

        code, message = ErrorCode.OK, ''
        try:
            try:
                body(handle.request, res, stage)
            except MotionError as e:
                code, message, current[0] = e.code, e.message, e.stage or current[0]
            except NotImplementedError as e:
                code, message = ErrorCode.NOT_IMPLEMENTED, f'motion.{e}'
            except Exception as e:
                code, message = ErrorCode.INTERNAL, repr(e)
            with self.lock:                    # 마지막 동작 중에 끊긴 경우도 성공으로 끝내지 않는다
                self.lost = lost = self.lost or self.watch.problem()
            cancelled = code != ErrorCode.OK and handle.is_cancel_requested
            if lost:
                code, message = ErrorCode.CONTROL_LOST, lost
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

    def _pose(self, name):
        return self._check_point(f'poses.{name}', self.cfg.poses.get(name), 6)

    def _hook(self, hook_id, need_pose):
        hook = self.cfg.hooks.get(hook_id)
        if hook is None:
            raise MotionError('CHECK', f'unknown hook {hook_id}', ErrorCode.INVALID_REQUEST)
        if need_pose:
            self._check_point(f'{hook_id}.default_grasp_posx', hook.get('default_grasp_posx'), 6)
        return hook

    def _check_grip(self, expected_mm):
        width = float(self.motion.grip_width())
        if not abs(width - expected_mm) <= self.grip_tol:      # NaN 이면 실패가 되도록 이 순서로 비교
            raise MotionError('GRASP', f'grip width {width:.1f}mm, expected {expected_mm:.1f}mm',
                              ErrorCode.GRASP_FAILED)
        return width

    # ------------------------------------------------------------ actions
    def do_move_to(self, handle):
        def body(goal, res, stage):
            posx = self._pose(goal.pose_name)
            stage('MOVE', 10, goal.pose_name)
            self.motion.move_to(posx)
            res.reached_posx = self._numbers('current_posx', self.motion.current_posx(), 6)
        return self._execute(handle, MoveTo, body)

    def do_pick_place(self, handle):
        def body(goal, res, stage):
            m, target = self.motion, goal.target if goal.has_target else None
            # 1) 검사: 여기서 실패하면 로봇은 움직이지 않는다
            tool = self.cfg.tools.get(goal.tool_id)
            if tool is None or goal.pick_from not in ('HOOK', 'TABLE') or goal.place_to not in ('TRAY', 'HOOK'):
                raise MotionError('CHECK', f'{goal.tool_id} {goal.pick_from}->{goal.place_to}',
                                  ErrorCode.INVALID_REQUEST)
            command, width, force = self._numbers(
                f'{goal.tool_id} 의 grip_command_mm, grip_width_mm, grip_force_n',
                [tool.get(k) for k in ('grip_command_mm', 'grip_width_mm', 'grip_force_n')], 3)
            if not 0 <= command <= self.max_width or not 0 < width <= self.max_width or force <= 0:
                raise MotionError('CHECK', f'{goal.tool_id} 그리퍼 값이 범위를 벗어남', ErrorCode.INVALID_REQUEST)
            if goal.pick_from == 'TABLE' and target is None:
                raise MotionError('CHECK', 'TABLE 집기에는 target 필요', ErrorCode.INVALID_REQUEST)
            if goal.place_to == 'HOOK' and not (target and target.heading_known):
                raise MotionError('CHECK', '걸기에는 heading 이 확정된 target 필요', ErrorCode.INVALID_REQUEST)
            if target is not None:
                self._check_point('target', target.point_mm, 3)
                if not math.isfinite(target.yaw_deg):
                    raise MotionError('CHECK', 'target.yaw_deg 가 숫자가 아님', ErrorCode.INVALID_REQUEST)
            pick_hook = self._hook(goal.pick_hook_id, target is None) if goal.pick_from == 'HOOK' else None
            place_hook = self._hook(goal.place_id, True) if goal.place_to == 'HOOK' else None
            tray = self._pose(goal.place_id) if goal.place_to == 'TRAY' else None

            # 2) 집기
            stage('APPROACH', 10, goal.pick_hook_id or 'table')
            m.approach_hook(pick_hook, target) if pick_hook else m.approach_table(target)
            stage('GRASP', 25)
            m.grip(command, force)
            res.grip_width_mm = self._check_grip(width)
            stage('LIFT', 40)
            m.leave_hook(pick_hook) if pick_hook else m.lift()
            # 3) 놓기
            stage('HANG' if place_hook else 'PLACE', 65, goal.place_id)
            m.hang(place_hook) if place_hook else m.place_tray(tray)
            stage('RELEASE', 90)
            m.release()
            stage('RETREAT', 95)
            m.retreat()
        return self._execute(handle, PickPlace, body)


def main():
    run_node(RobotNode, threads=6)
