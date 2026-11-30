# STATUS: DONE | 관제
"""Fake 세계: 비전 서비스 3개 + 로봇 Action 2개 + 조립 판단을 '하나의 가상 작업장'으로 구현.
로봇이 공구를 옮기면 비전 결과도 그에 맞게 바뀐다 -> 관제 시나리오를 끝까지 돌려볼 수 있다.

scenario 파라미터
  normal            : 공구 전부 후크에, 조립은 매번 정상 진행
  hammer_on_table   : 망치가 작업대 위에 있음 (FETCH 작업대 경로 / TIDY 시험)
  judge_fail        : step2 판단이 한 번 FAIL
  judge_unsure      : step1 판단이 계속 UNSURE (3번 뒤 관제 화면에서 사람이 통과시키는 시험)
  judge_error       : step1 판단이 한 번 API 실패
  judge_slow        : 판단에 4초 걸림 (판단 중 STOP 시험)
  missing_tool      : 커터가 어디에도 없음
  grasp_fail        : 첫 PickPlace 가 GRASP 단계에서 실패
  heading_unknown   : 작업대 커터의 위/아래를 모름 (정리 시 재측정 -> HOLD 시험)
  heading_refined   : top_view 는 커터의 위/아래를 모르지만 robot_view 재측정은 성공
  slow              : 로봇 동작이 느림 (끼어들기 시험용)
  hold_after_grasp  : 첫 PickPlace 가 공구를 쥔 채 TRANSFER 에서 실패 (5초 뒤 사람이 빼냈다고 가정)
  no_frame          : step1 사진 촬영이 한 번 NO_FRAME 으로 실패 (DONE 재시도 시험)
  moved_before_stow : 정리 스캔 뒤 작업자가 망치를 가져감
  wrong_tool_hung   : 망치를 걸었는데 side_view 에 다른 공구로 보임
  slow_cancel       : 취소 요청 뒤 3초 지나서 멈춤 (RESUME 거절 시험)
  late_accept       : 첫 goal 을 7초 뒤에 수락 (관제는 5초만 기다림)
  busy_reject       : 첫 goal 을 거절"""
import random
import threading
import time

import cv2
import numpy as np
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from work_common import names
from work_common.control_watch import ControlWatch
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.qos import EVENT_QOS, HEARTBEAT_QOS
from work_common.types import Origin, RobotGrip, RobotMotion, Verdict
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String
from work_interfaces.action import MoveTo, PickPlace
from work_interfaces.msg import GraspTarget, HookState, RobotState
from work_interfaces.srv import CaptureImage, InspectBoard, JudgeAssembly, LocateTools


class FakeWorld(WorkNode):
    def __init__(self):
        super().__init__('work_fake_world')
        self.scenario = self.declare_parameter('scenario', 'normal').value
        self.lock = threading.RLock()
        self.busy, self.motion, self.held, self.free_at = False, RobotMotion.STOPPED, '', 0.0
        self.speed = 3.0 if self.scenario == 'slow' else 1.0
        self.grasp_fail_once = self.scenario == 'grasp_fail'
        self.judge_once = self.scenario in ('judge_fail', 'judge_error')
        self.pose = ''                                # 마지막 MoveTo 자세 (손목 카메라가 보는 곳)
        self.hold_once = self.scenario == 'hold_after_grasp'
        self.no_frame_once = self.scenario == 'no_frame'
        self.late_once = self.scenario == 'late_accept'
        self.reject_once = self.scenario == 'busy_reject'

        # 가상 세계 상태
        self.hooks = {h: c.get('default_tool') or '' for h, c in self.cfg.hooks.items()}
        self.table, self.tray = {}, []
        if self.scenario in ('hammer_on_table', 'moved_before_stow', 'wrong_tool_hung'):
            self._remove_from_hooks('hammer')
            self.table['hammer'] = (420.0, 80.0)
        if self.scenario == 'missing_tool':
            self._remove_from_hooks('cutter')
        if self.scenario in ('heading_unknown', 'heading_refined'):
            self._remove_from_hooks('cutter')
            self.table['cutter'] = (350.0, 120.0)
        self.capture_count = 0

        # 내 파트만 진짜로 붙일 때 해당 쪽 fake 를 끈다 (launch: vision:=true / robot:=true / assembly:=true)
        provide_vision = self.declare_parameter('provide_vision', True).value
        provide_robot = self.declare_parameter('provide_robot', True).value
        provide_judge = self.declare_parameter('provide_judge', True).value
        g = ReentrantCallbackGroup()
        if provide_vision:
            self.create_service(InspectBoard, names.INSPECT_BOARD, self.inspect_board, callback_group=g)
            self.create_service(LocateTools, names.LOCATE_TOOLS, self.locate, callback_group=g)
            self.create_service(CaptureImage, names.CAPTURE_IMAGE, self.capture_image, callback_group=g)
        if provide_judge:
            self.create_service(JudgeAssembly, names.JUDGE_ASSEMBLY, self.judge, callback_group=g)
        self._servers = []
        if provide_robot:
            self.state_pub = self.create_publisher(RobotState, names.ROBOT_STATE, EVENT_QOS)
            self.create_timer(0.2, self.publish_state, callback_group=g)
            self.watch = ControlWatch(self.cfg.load('robot')['control_timeout_s'])
            self.create_subscription(String, names.CONTROL_HEARTBEAT, lambda m: self.watch.beat(m.data),
                                     HEARTBEAT_QOS, callback_group=g)
            kw = dict(callback_group=g, goal_callback=self.on_goal,
                      cancel_callback=lambda _: CancelResponse.ACCEPT)
            self._servers = [ActionServer(self, MoveTo, names.MOVE_TO, self.move_to, **kw),
                             ActionServer(self, PickPlace, names.PICK_PLACE, self.pick_place, **kw)]
        self.event(f'fake world ready (scenario={self.scenario}, vision={provide_vision}, '
                   f'robot={provide_robot}, judge={provide_judge}) hooks={self.hooks}')

    # ---------------- helpers
    def _remove_from_hooks(self, tool):
        for h, c in self.hooks.items():
            if c == tool:
                self.hooks[h] = ''

    def _stamp(self, res):
        res.origin, res.stamp = Origin.FAKE.value, self.now_msg()
        return res

    def _target(self, tool, xy, view):
        unsure = tool == 'cutter' and (self.scenario == 'heading_unknown' or (
            self.scenario == 'heading_refined' and not self.cfg.is_wrist(view)))
        return GraspTarget(class_id=tool, point_mm=[xy[0], xy[1], 15.0],
                           yaw_deg=float(random.uniform(0, 359)), heading_known=not unsure, confidence=0.95)

    # ---------------- vision
    def inspect_board(self, req, res):
        if req.view_id not in self.cfg.cameras:
            res.success, res.error_code, res.reason = False, int(ErrorCode.VIEW_NOT_SUPPORTED), req.view_id
            return self._stamp(res)
        with self.lock:
            res.hooks = [HookState(hook_id=h, occupied=bool(c), class_id=c, confidence=0.97 if c else 0.0)
                         for h, c in self.hooks.items()]
        res.success, res.error_code = True, int(ErrorCode.OK)
        return self._stamp(res)

    def locate(self, req, res):
        if req.view_id not in self.cfg.cameras:
            res.success, res.error_code, res.reason = False, int(ErrorCode.VIEW_NOT_SUPPORTED), req.view_id
            return self._stamp(res)
        wrist = self.cfg.is_wrist(req.view_id)
        if wrist and not req.has_capture_posx:
            res.success, res.error_code, res.reason = False, int(ErrorCode.INVALID_REQUEST), 'capture_posx 필요'
            return self._stamp(res)
        with self.lock:
            if wrist and self.pose in [h['view_pose'] for h in self.cfg.hooks.values()]:
                items = {c: (300.0, 450.0) for c in self.hooks.values() if c}       # 후크 앞에서 봄
            else:
                if not req.class_filter:
                    # 전체 스캔(TIDY) 때만: 작업자가 다 쓴 공구를 트레이에서 작업대로 내려놨다고 가정
                    for t in self.tray:
                        self.table.setdefault(t, (380.0 + 40 * len(self.table), -60.0))
                    self.tray = []
                elif self.scenario == 'moved_before_stow' and 'hammer' in req.class_filter:
                    self.table.pop('hammer', None)
                items = dict(self.table)
        want = set(req.class_filter)
        res.targets = [self._target(t, xy, req.view_id) for t, xy in items.items()
                       if not want or t in want]
        res.success, res.error_code = True, int(ErrorCode.OK)
        return self._stamp(res)

    def capture_image(self, req, res):
        if req.view_id not in self.cfg.cameras:
            res.error_code, res.reason = int(ErrorCode.VIEW_NOT_SUPPORTED), req.view_id
            return self._stamp(res)
        with self.lock:
            self.capture_count += 1
            if self.no_frame_once and self.capture_count > 1:
                self.no_frame_once = False
                res.error_code, res.reason = int(ErrorCode.NO_FRAME), req.view_id
                return self._stamp(res)
        _, jpg = cv2.imencode('.jpg', np.full((48, 64, 3), 128, np.uint8))      # 내용 없는 회색 사진
        res.image = CompressedImage(format='jpeg', data=jpg.tobytes())
        res.image.header.stamp, res.image.header.frame_id = self.now_msg(), req.view_id
        res.success, res.error_code = True, int(ErrorCode.OK)
        return self._stamp(res)

    # ---------------- 조립 판단 (사진은 보지 않고 시나리오대로 답한다)
    def judge(self, req, res):
        res.origin = Origin.FAKE.value
        steps = [s['id'] for s in self.cfg.recipe['steps']]
        first, second = req.step_id == steps[0], req.step_id == steps[min(1, len(steps) - 1)]
        if self.scenario == 'judge_slow':
            time.sleep(4.0)
        verdict, advice = Verdict.PASS, ''
        if self.scenario == 'judge_error' and first and self.judge_once:
            self.judge_once = False
            res.error_code, res.reason = int(ErrorCode.LLM_UNAVAILABLE), 'fake: API 실패'
            return res
        if self.scenario == 'judge_unsure' and first:
            verdict, advice = Verdict.UNSURE, '부품이 손에 가려졌어요.'
        if self.scenario == 'judge_fail' and second and self.judge_once:
            self.judge_once = False
            verdict, advice = Verdict.FAIL, '파란 부품이 덜 끼워졌어요.'
        res.success, res.error_code = True, int(ErrorCode.OK)
        res.verdict, res.advice, res.confidence = verdict.value, advice, 0.9
        self.event(f'fake judge {req.step_id} ({len(req.image.data)} bytes) -> {verdict}', stage='JUDGE')
        return res

    # ---------------- robot
    def publish_state(self):
        with self.lock:
            if self.held and self.motion == RobotMotion.STOPPED and time.monotonic() > self.free_at:
                self.table[self.held] = (400.0, 0.0)          # 사람이 그리퍼에서 빼서 작업대에 놓았다고 가정
                self.held = ''
            grip = RobotGrip.HOLDING if self.held else RobotGrip.EMPTY
            self.state_pub.publish(RobotState(stamp=self.now_msg(), origin=Origin.FAKE.value,
                                              motion=self.motion.value, grip=grip.value))

    def on_goal(self, _goal):
        if self.reject_once:
            self.reject_once = False
            return GoalResponse.REJECT
        if self.late_once:
            self.late_once = False
            time.sleep(7.0)
        with self.lock:
            if self.busy or self.watch.start():        # 관제 신호가 없으면 받지 않음
                return GoalResponse.REJECT
            self.busy = True
        return GoalResponse.ACCEPT

    def _run(self, handle, act, stages, on_stage):
        """stage 마다 feedback 을 보내고 on_stage(stage) 를 실행한다. on_stage 는 실패하면 (code, 설명)."""
        res, t0 = act.Result(), time.monotonic()
        stage, error = '', None
        self.motion = RobotMotion.MOVING
        self.publish_state()
        try:
            for i, stage in enumerate(stages):
                if handle.is_cancel_requested:
                    time.sleep(3.0 if self.scenario == 'slow_cancel' else 0.0)
                    error = (ErrorCode.CANCELLED, 'cancelled')
                    break
                fb = act.Feedback(stage=stage, progress=int(100 * i / len(stages)))
                if hasattr(fb, 'log_msg'):
                    fb.log_msg = 'fake'
                handle.publish_feedback(fb)
                lost = self._work(0.4 * self.speed)
                if lost:
                    self.event(f'{lost} -> 정지', 'ERROR', 'STOP')
                    error = (ErrorCode.CONTROL_LOST, lost)
                    break
                with self.lock:
                    error = on_stage(stage, res)
                if error:
                    break
        finally:                                              # 멈춘 상태를 알린 뒤에 goal 을 끝낸다
            self.motion, self.free_at = RobotMotion.STOPPED, time.monotonic() + 5.0
            self.publish_state()
            self.busy = False
        code, res.message = error or (ErrorCode.OK, '')
        res.success, res.error_code = error is None, int(code)
        if hasattr(res, 'failed_stage'):
            res.failed_stage, res.duration_s = stage if error else '', float(time.monotonic() - t0)
        handle.canceled() if code == ErrorCode.CANCELLED else handle.succeed()
        return res

    def _work(self, seconds):
        """동작하는 시간. 그 사이 관제를 잃으면 바로 이유를 돌려준다 (실제 로봇 노드와 같은 규칙)."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            lost = self.watch.problem()
            if lost:
                return lost
            time.sleep(0.05)
        return self.watch.problem()

    def move_to(self, handle):
        def on_stage(_stage, res):
            self.pose, res.reached_posx = handle.request.pose_name, [0.0] * 6
        return self._run(handle, MoveTo, ['PLAN', 'MOVE'], on_stage)

    def pick_place(self, handle):
        g = handle.request
        stages = ['APPROACH', 'GRASP', 'LIFT'] + (['UNHOOK'] if g.pick_from == 'HOOK' else [])
        stages += ['TRANSFER'] + (['ORIENT', 'HANG'] if g.place_to == 'HOOK' else ['PLACE']) + ['RELEASE']

        def on_stage(stage, res):
            if stage == 'APPROACH' and g.place_to == 'HOOK' and not (g.has_target and g.target.heading_known):
                return ErrorCode.MOTION_FAILED, 'heading unknown'
            if stage == 'GRASP':
                if self.grasp_fail_once:
                    self.grasp_fail_once = False
                    return ErrorCode.GRASP_FAILED, 'fake: gripper fully closed'
                if g.pick_from == 'HOOK' and self.hooks.get(g.pick_hook_id) == g.tool_id:
                    self.hooks[g.pick_hook_id] = ''
                elif g.pick_from == 'TABLE' and g.tool_id in self.table:
                    self.table.pop(g.tool_id)
                else:
                    return ErrorCode.GRASP_FAILED, f'{g.tool_id} not found at {g.pick_hook_id or g.pick_from}'
                self.held, res.grip_width_mm = g.tool_id, 25.0
            if stage == 'TRANSFER' and self.hold_once:
                self.hold_once = False
                return ErrorCode.MOTION_FAILED, 'fake: failed while holding the tool'
            if stage == 'HANG' and self.hooks.get(g.place_id):
                return ErrorCode.HANG_FAILED, f'{g.place_id} occupied'
            if stage == 'RELEASE':
                if g.place_to == 'HOOK':
                    self.hooks[g.place_id] = 'wrench' if self.scenario == 'wrong_tool_hung' else g.tool_id
                else:
                    self.tray.append(g.tool_id)
                self.held = ''
            return None
        return self._run(handle, PickPlace, stages, on_stage)


def main():
    run_node(FakeWorld, threads=6)
