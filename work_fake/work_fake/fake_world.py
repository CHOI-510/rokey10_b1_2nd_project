# STATUS: DONE | 관제
"""Fake 세계: 비전 서비스 + 로봇 Action 2개 + 조립 판단 + 손 찾기 + 각 점검 서비스를 '하나의 가상 작업장'으로 구현.
로봇이 공구를 옮기면 비전 결과도 그에 맞게 바뀐다 -> 관제 시나리오를 끝까지 돌려볼 수 있다.

scenario 파라미터
  normal            : 공구를 후크에 하나씩 (후크보다 많은 공구는 작업대), 조립은 매번 정상 진행
  hammer_on_table   : 망치가 작업대 위에 있음 (FETCH 작업대 경로 / TIDY 시험)
  judge_fail        : step2 판단이 한 번 FAIL
  judge_unsure      : step1 판단이 계속 UNSURE (3번 뒤 관제 화면에서 사람이 통과시키는 시험)
  judge_error       : step1 판단이 한 번 API 실패
  judge_slow        : 판단에 4초 걸림 (판단 중 STOP 시험)
  missing_tool      : 커터가 어디에도 없음
  grasp_fail        : 첫 PickPlace 가 GRASP 단계에서 실패
  heading_unknown   : 작업대 커터의 손잡이 쪽을 손목 비전이 모름 (집지 않고 멈춰서 작업대에 남는지)
  slow              : 로봇 동작이 느림 (끼어들기 시험용)
  hold_after_grasp  : 첫 PickPlace 가 공구를 쥔 채 TRANSFER 에서 실패 (5초 뒤 사람이 빼냈다고 가정)
  no_frame          : step1 사진 촬영이 한 번 NO_FRAME 으로 실패 (DONE 재시도 시험)
  moved_before_stow : 정리 스캔 뒤 작업자가 망치를 가져감
  wrong_tool_hung   : 망치를 걸었는데 side_view 에 다른 공구로 보임
  slow_cancel       : 취소 요청 뒤 3초 지나서 멈춤 (RESUME 거절 시험)
  late_accept       : 첫 goal 을 7초 뒤에 수락 (관제는 5초만 기다림)
  busy_reject       : 첫 goal 을 거절
  camera_down       : side_view 영상이 없음 (시작 점검 실패 -> STOPPED 시험)
  no_judge_key      : 조립 판단 API 키가 없음 (시작은 READY, 조립 시작만 막힘)
  hang_not_seen     : 정리 2단계 직전 LocateHang 이 고리·걸쇠를 못 봄 (공구를 쥔 채 멈추는지)
  pendant_estop     : 첫 PickPlace 에서 공구를 든 채 펜던트 비상정지 -> 3초 뒤 버튼을 풂(SAFE_OFF) -> 5초 뒤 공구를 빼냄
  no_hand           : 손 찾기(LocateHand)에서 손이 안 보임
  fist              : 손은 보이지만 주먹 (palm_open=false)
  hand_no_depth     : 손목 카메라에서 손의 깊이를 측정하지 못함
  hand_not_received : 작업자의 공구 인수가 확인되지 않음
  handoff_retry     : 첫 TRANSFER 하강에서 예상치 못한 접촉 -> 공구를 쥔 채 HOME 복귀(HANDOFF_RETRY_READY) -> 재시도에서 전달
  handoff_retry_fail: TRANSFER 하강이 매번 실패 -> 관제가 3회 실패 뒤 공구를 쥔 채 HOLD
놓는 자리(트레이)의 공구도 작업대 공구처럼 보인다 (트레이 칸 규칙 없음). 작업자가 쓰고 나서 작업대 다른 곳에 내려놓는다고
가정한다: 조립 판단이 PASS 일 때, 그리고 정리 스캔 때.

펜던트 비상정지를 손으로 흉내 내기 (아무 때나):
  ros2 param set /work_fake_world robot_safety EMERGENCY_STOP   # 버튼 누름 (SAFETY_STOP·NOT_READY 도 가능)
  ros2 param set /work_fake_world robot_safety SAFE_OFF         # 버튼 풂 -> 관제에서 재개하면 서보를 켬
실행 중 "사람이 고쳤다"를 흉내 내기 (점검 실패 -> 고침 -> 재개 시험):
  ros2 param set /work_fake_world scenario normal
  바로 바뀌는 것은 점검·판단처럼 물어볼 때마다 보는 값이다. 처음에 만든 상황(공구 위치, 트레이)은 그대로다."""
import math
import threading
import time

import cv2
import numpy as np
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rcl_interfaces.msg import SetParametersResult
from work_common import names
from work_common.control_watch import ControlWatch
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.qos import EVENT_QOS, HEARTBEAT_QOS
from work_common.types import SAFETY_HALT, Origin, RobotGrip, RobotMotion, RobotSafety, Verdict
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String
from work_interfaces.action import HandOff, MoveTo, PickPlace
from work_interfaces.msg import GraspTarget, HookState, RobotState, ViewCheck
from work_interfaces.srv import (CaptureImage, CheckVision, InspectBoard, JudgeAssembly, LocateHand, LocateHandDepth,
                                 LocateHang, LocateTools, RecoverRobot, ReleaseGripper, SelfCheck)


class FakeWorld(WorkNode):
    def __init__(self):
        super().__init__('work_fake_world')
        self.scenario = self.declare_parameter('scenario', 'normal').value
        self.safety = RobotSafety(self.declare_parameter('robot_safety', 'NORMAL').value)   # 펜던트 흉내
        self.lock = threading.RLock()
        self.busy, self.motion, self.held, self.free_at = False, RobotMotion.STOPPED, '', 0.0
        self.speed = 3.0 if self.scenario == 'slow' else 1.0
        self.grasp_fail_once = self.scenario == 'grasp_fail'
        self.judge_once = self.scenario in ('judge_fail', 'judge_error')
        self.pose = ''                                # 마지막 MoveTo 자세 (손목 카메라가 보는 곳)
        self.look_point = None                        # MoveTo 'board' / 'table' 의 공구 좌표 (그 앞·위에서 손목 카메라가 봄)
        self.hold_once = self.scenario == 'hold_after_grasp'
        self.no_frame_once = self.scenario == 'no_frame'
        self.late_once = self.scenario == 'late_accept'
        self.reject_once = self.scenario == 'busy_reject'
        self.estop_once = self.scenario == 'pendant_estop'
        self.handoff_contact_once = self.scenario == 'handoff_retry'

        # 가상 세계 상태: 공구를 tools.yaml 순서로 후크에 하나씩 걸고, 후크보다 많은 공구는 작업대에 둔다
        self.hooks = {h: '' for h in self.cfg.hooks}
        self.table, self.tray = {}, {t: '' for t in self.cfg.control['fetch'].get('trays', ())}   # 트레이 칸 -> 공구
        for i, tool in enumerate(self.cfg.tools):
            if i < len(self.hooks):
                self.hooks[self.cfg.hooks[i]] = tool
            else:
                self.table[tool] = (360.0 + 50 * len(self.table), 150.0)
        if self.scenario in ('hammer_on_table', 'moved_before_stow', 'wrong_tool_hung'):
            self._remove_from_hooks('hammer')
            self.table['hammer'] = (420.0, 80.0)
        if self.scenario == 'missing_tool':
            self._remove_from_hooks('cutter')
            self.table.pop('cutter', None)
        if self.scenario == 'heading_unknown':
            self._remove_from_hooks('cutter')
            self.table['cutter'] = (350.0, 120.0)
        self.capture_count = 0
        self.handoff_job = ''
        self.handed_tools = set()  # 직접 건넨 공구; 작업자가 사용 후 내려놓는 것으로 모사

        # 내 파트만 진짜로 붙일 때 해당 쪽 fake 를 끈다 (launch: vision:=true / robot:=true / assembly:=true)
        provide_vision = self.declare_parameter('provide_vision', True).value
        provide_robot = self.declare_parameter('provide_robot', True).value
        provide_judge = self.declare_parameter('provide_judge', True).value
        handoff = self.declare_parameter('handoff_enabled', False).value
        provide_hand_xy = self.declare_parameter('provide_hand_xy', False).value
        g = ReentrantCallbackGroup()
        if provide_vision:
            self.create_service(InspectBoard, names.INSPECT_BOARD, self.inspect_board, callback_group=g)
            self.create_service(LocateTools, names.LOCATE_TOOLS, self.locate, callback_group=g)
            self.create_service(LocateHang, names.LOCATE_HANG, self.locate_hang, callback_group=g)
            self.create_service(CaptureImage, names.CAPTURE_IMAGE, self.capture_image, callback_group=g)
            self.create_service(CheckVision, names.CHECK_VISION, self.check_vision, callback_group=g)
            if handoff:
                self.create_service(LocateHandDepth, names.LOCATE_HAND_DEPTH, self.locate_hand_depth, callback_group=g)
        if provide_judge:
            self.create_service(JudgeAssembly, names.JUDGE_ASSEMBLY, self.judge, callback_group=g)
            self.create_service(SelfCheck, names.CHECK_ASSEMBLY, self.check_judge, callback_group=g)
        if provide_hand_xy:
            self.create_service(LocateHand, names.LOCATE_HAND_XY, self.locate_hand_xy, callback_group=g)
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
            if handoff:
                self._servers.append(ActionServer(self, HandOff, names.HANDOFF, self.handoff, **kw))
            self.create_service(SelfCheck, names.CHECK_ROBOT, self.check_robot, callback_group=g)
            self.create_service(RecoverRobot, names.RECOVER_ROBOT, self.recover_robot, callback_group=g)
            self.create_service(ReleaseGripper, names.RELEASE_GRIPPER, self.release_gripper, callback_group=g)
        self.add_on_set_parameters_callback(self._on_params)
        self.event(f'fake world ready (scenario={self.scenario}, vision={provide_vision}, '
                   f'robot={provide_robot}, judge={provide_judge}, hand_xy={provide_hand_xy}) hooks={self.hooks}')

    def _on_params(self, params):
        """ros2 param set /work_fake_world scenario normal -> 사람이 문제를 고친 것처럼."""
        for p in params:
            if p.name == 'robot_safety':
                try:
                    safety = RobotSafety(str(p.value))
                except ValueError:
                    return SetParametersResult(successful=False, reason=f'robot_safety: {[s.value for s in RobotSafety]}')
                self._set_safety(safety, '펜던트 흉내')
            if p.name == 'scenario':
                with self.lock:
                    old, self.scenario = self.scenario, str(p.value)
                self.event(f'scenario {old} -> {self.scenario} (점검·판단은 바로 바뀜, 공구 위치는 그대로)', 'WARN', 'SCENARIO')
        return SetParametersResult(successful=True)

    def _set_safety(self, safety, why):
        with self.lock:
            old, self.safety = self.safety, safety
        if old != safety:
            self.event(f'로봇 안전 상태 {old.value} -> {safety.value} ({why})', 'WARN', 'SAFETY')

    def _release_estop(self):
        if self.safety == RobotSafety.EMERGENCY_STOP:
            self._set_safety(RobotSafety.SAFE_OFF, '비상정지 버튼을 풂')

    def release_gripper(self, _req, res):
        """그리퍼만 연다. 쥔 공구는 작업대에 떨어진 것으로 둔다. 실제 로봇 노드와 같은 거절 규칙."""
        with self.lock:
            return self._release_gripper(res)

    def _release_gripper(self, res):
        if self.busy:
            res.message = '동작 중에는 하지 않음'
        elif self.safety in (RobotSafety.EMERGENCY_STOP, RobotSafety.SAFETY_STOP):
            res.message = f'{self.safety.value} 는 펜던트에서 먼저 해제해야 함'
        else:
            if self.held:
                self.table[self.held] = (400.0, 0.0)
                self.held = ''
            res.success, res.message = True, 'fake: 그리퍼 열림'
        res.grip = (RobotGrip.HOLDING if self.held else RobotGrip.EMPTY).value
        return res

    def recover_robot(self, _req, res):
        """SAFE_OFF 면 서보를 켠 것처럼 NORMAL 로. 실제 로봇 노드와 같은 규칙."""
        if self.busy:
            res.message = '동작 중에는 하지 않음'
        elif self.safety == RobotSafety.SAFE_OFF:
            self._set_safety(RobotSafety.NORMAL, '서보 켜기')
            res.success, res.message = True, 'fake: 서보 켜짐'
        elif self.safety == RobotSafety.NORMAL:
            res.success, res.message = True, '이미 정상'
        else:
            res.message = f'{self.safety.value} 는 펜던트에서 해제'
        res.safety = self.safety.value
        return res

    # ---------------- helpers
    def _remove_from_hooks(self, tool):
        for h, c in self.hooks.items():
            if c == tool:
                self.hooks[h] = ''

    def _stamp(self, res):
        res.origin, res.stamp = Origin.FAKE.value, self.now_msg()
        return res

    def _hook_point(self, hook):
        """후크 위치: board.yaml 값, 없으면 fake 값 (후크마다 y 를 띄운다)"""
        pos = self.cfg.hook_pos(hook)
        if pos:
            return pos
        i = self.cfg.hooks.index(hook)
        return [790.0, -150.0 + 100.0 * i, 420.0]

    def _looking_at(self, hook):
        """MoveTo('board') 로 간 공구 앞이 이 후크인지 (y 가 50 mm 안)"""
        return self.look_point is not None and abs(self._hook_point(hook)[1] - self.look_point[1]) < 50.0

    def _target(self, tool, xy):
        """top_view(table_scan): 마스크 중심 XY 만 (촬영 위치 전용). 실제 비전처럼 yaw 0, 방향 모름"""
        return GraspTarget(class_id=tool, point_mm=[xy[0], xy[1], 15.0],
                           yaw_deg=0.0, heading_known=False, confidence=0.95)

    def _heading_unsure(self, tool):
        """손목 비전이 손잡이 쪽을 못 정하는 공구 (table_refine 결과가 heading_known False)"""
        return tool == 'cutter' and self.scenario == 'heading_unknown'

    # ---------------- vision
    def inspect_board(self, req, res):
        if req.view_id not in self.cfg.cameras:
            res.success, res.error_code, res.reason = False, int(ErrorCode.VIEW_NOT_SUPPORTED), req.view_id
            return self._stamp(res)
        with self.lock:
            res.hooks = [HookState(hook_id=h, occupied=bool(c), class_id=c, confidence=0.97 if c else 0.0,
                                   has_point=True, point_mm=self._hook_point(h))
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
        if wrist and self.pose == 'board':                  # 타공판 공구 앞: 손목 depth 로 잰 잡을 점
            with self.lock:
                res.targets = [GraspTarget(class_id=c, point_mm=[795.0, *self._hook_point(h)[1:]], yaw_deg=270.0,
                                           heading_known=False, confidence=0.93)
                               for h, c in self.hooks.items()
                               if c and (not req.class_filter or c in req.class_filter) and self._looking_at(h)]
            res.success, res.error_code = True, int(ErrorCode.OK)
            return self._stamp(res)
        if wrist and self.pose == 'table':                  # 작업대 공구 위: 손목 depth 로 잰 잡을 점 (top_view 와 수 mm 차이)
            with self.lock:
                items = dict(self.table)
                items.update({tool: self._drop_xy(slot) for slot, tool in self.tray.items() if tool})
            want, look = set(req.class_filter), self.look_point
            res.targets = [GraspTarget(class_id=t, point_mm=[xy[0] + 3.0, xy[1] - 2.0, 40.0], yaw_deg=90.0,
                                       heading_known=not self._heading_unsure(t), confidence=0.9)
                           for t, xy in items.items()
                           if (not want or t in want)
                           and look is not None and math.hypot(xy[0] - look[0], xy[1] - look[1]) < 60.0]
            res.success, res.error_code = True, int(ErrorCode.OK)
            return self._stamp(res)
        with self.lock:
            if not req.class_filter:
                self._worker_puts_down_tray_tools()        # 전체 스캔(TIDY): 다 쓴 공구를 작업대에 내려놓음
            elif self.scenario == 'moved_before_stow' and 'hammer' in req.class_filter:
                self.table.pop('hammer', None)
            items = dict(self.table)
            items.update({tool: self._drop_xy(slot) for slot, tool in self.tray.items() if tool})   # 놓는 자리 공구도 보인다
            res.tray_occupied = []
        want = set(req.class_filter)
        res.targets = [self._target(t, xy) for t, xy in items.items() if not want or t in want]
        res.success, res.error_code = True, int(ErrorCode.OK)
        return self._stamp(res)

    def locate_hang(self, req, res):
        """공구를 쥔 채 그 후크 앞 촬영 자세(PickPlace HANG_VIEW)에 있어야 고리·걸쇠가 보인다."""
        with self.lock:
            seen = req.hook_id in self.cfg.hooks and bool(self.held) and self.pose == f'hang:{req.hook_id}'
        if self.scenario == 'hang_not_seen' or not seen:
            with self.lock:
                self.free_at = time.monotonic() + 5.0          # 실패: 5초 뒤 사람이 공구를 빼 간다고 가정
            res.success, res.error_code = False, int(ErrorCode.HANG_NOT_SEEN)
            res.reason = 'fake: ring 0개, pin 1개' if seen else f'fake: {req.hook_id} 걸기 자세에서 쥔 공구가 없음'
            return self._stamp(res)
        pin = [float(v) for v in self._hook_point(req.hook_id)]        # 화면 가운데 걸쇠 = 그 후크
        res.ring_mm, res.pin_mm, res.confidence = [pin[0] - 2.0, pin[1] - 2.0, pin[2] - 5.0], pin, 0.9
        res.success, res.error_code = True, int(ErrorCode.OK)
        return self._stamp(res)

    def _drop_xy(self, slot):
        p = self.cfg.poses.get(slot) or [487.0, 0.0]
        return (float(p[0]), float(p[1]))

    def _worker_puts_down_tray_tools(self):
        for tool in sorted(getattr(self, 'handed_tools', ())):
            self.table.setdefault(tool, (380.0 + 40 * len(self.table), -60.0))
        if hasattr(self, 'handed_tools'):
            self.handed_tools.clear()
        for slot, tool in self.tray.items():
            if tool:
                self.table.setdefault(tool, (380.0 + 40 * len(self.table), -60.0))
                self.tray[slot] = ''

    def check_vision(self, req, res):
        res.model_ready, res.hang_model_ready, res.tray_areas_set = True, True, True
        for view in list(req.view_ids) or list(self.cfg.cameras):
            down = self.scenario == 'camera_down' and view == 'side_view'
            known = view in self.cfg.cameras
            res.views.append(ViewCheck(view_id=view, frame_ok=known and not down, depth_ok=True, calibrated=known,
                                       hook_rois=len(self.cfg.hooks), detail='(fake 시나리오 camera_down)' if down else ''))
        res.success, res.error_code = True, int(ErrorCode.OK)
        return self._stamp(res)

    def check_robot(self, _req, res):
        res.origin, res.success = Origin.FAKE.value, True
        return res

    def check_judge(self, _req, res):
        res.origin = Origin.FAKE.value
        if self.scenario == 'no_judge_key':
            res.problems = ['fake: OpenAI 키 없음']
        res.success = not res.problems
        return res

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

    # ---------------- 손 찾기 (사진은 보지 않고 시나리오대로 답한다)
    FAKE_HAND_MM = (450.0, -250.0)          # 작업대 위 건네기 자리 (가상)
    FAKE_HOME_POSX = [169.0, 6.0, 276.0, 0.0, 146.0, 90.0]   # 손 전달 재시도 응답의 HOME 자세 (가상)

    def locate_hand_xy(self, req, res):
        res.origin, res.stamp = Origin.FAKE.value, req.image.header.stamp
        if req.view_id not in self.cfg.cameras or not req.image.data:
            res.error_code, res.reason = int(ErrorCode.INVALID_REQUEST), f'view={req.view_id!r}'
            return res
        res.success, res.error_code = True, int(ErrorCode.OK)
        if self.scenario == 'no_hand':
            res.reason = 'fake: 손이 안 보임'
            return res
        res.found, res.palm_open, res.confidence = True, self.scenario != 'fist', 0.9
        res.pixel_uv = [32.0, 24.0]
        if not self.cfg.is_wrist(req.view_id):
            z = self.cfg.cameras[req.view_id].get('table_z_mm') or 0.0
            res.has_point, res.point_mm = True, [*self.FAKE_HAND_MM, float(z)]
        return res

    def locate_hand_depth(self, req, res):
        with self.lock:
            if (req.view_id != 'robot_view' or self.scenario == 'hand_no_depth'
                    or (self.handoff_job and (self.handoff_job != req.job_id or self.pose != 'handoff_view'))):
                res.error_code, res.reason = int(ErrorCode.NO_DEPTH), 'fake: 손 깊이 없음'
            else:
                res.success = True
                res.point_mm = [*req.xy_mm, 55.0]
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
            verdict, advice = Verdict.FAIL, '3단계 부품이 덜 끼워졌어요.'
        res.success, res.error_code = True, int(ErrorCode.OK)
        res.verdict, res.advice, res.confidence = verdict.value, advice, 0.9
        if verdict == Verdict.PASS:
            with self.lock:
                self._worker_puts_down_tray_tools()          # 그 단계에 쓴 공구는 다 썼다고 가정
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
                                              motion=self.motion.value, grip=grip.value,
                                              control_id=self.watch.heard(),
                                              safety=self.safety.value, safety_detail=self.safety.value))

    def on_goal(self, _goal):
        if self.reject_once:
            self.reject_once = False
            return GoalResponse.REJECT
        if self.late_once:
            self.late_once = False
            time.sleep(7.0)
        with self.lock:
            if self.safety in SAFETY_HALT or self.busy or self.watch.start():   # 안전 정지·관제 신호 없음이면 거절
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
            res.motion_started = True                         # fake 는 검사 단계가 없다
            for i, stage in enumerate(stages):
                if handle.is_cancel_requested:
                    time.sleep(3.0 if self.scenario == 'slow_cancel' else 0.0)
                    error = (ErrorCode.CANCELLED, 'cancelled')
                    break
                fb = act.Feedback(stage=stage, progress=int(100 * i / len(stages)))
                if hasattr(fb, 'log_msg'):
                    fb.log_msg = 'fake'
                handle.publish_feedback(fb)
                error = self._work(0.4 * self.speed)
                if error:
                    self.event(f'{error[1]} -> 정지', 'ERROR', 'STOP')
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

    def _halted(self):
        """(에러 코드, 이유) 또는 None. 실제 로봇 노드와 같은 규칙: 관제 끊김 먼저, 그다음 안전 정지."""
        lost = self.watch.problem()
        if lost:
            return ErrorCode.CONTROL_LOST, lost
        if self.safety in SAFETY_HALT:
            return ErrorCode.ROBOT_SAFETY_STOP, f'로봇 {self.safety.value}'
        return None

    def _work(self, seconds):
        """동작하는 시간. 그 사이 관제를 잃거나 안전 정지하면 바로 (코드, 이유)를 돌려준다."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            halted = self._halted()
            if halted:
                return halted
            time.sleep(0.05)
        return self._halted()

    def move_to(self, handle):
        g = handle.request

        def on_stage(_stage, res):
            if g.pose_name in ('board', 'table') and not g.has_point:
                return ErrorCode.INVALID_REQUEST, f"fake: MoveTo '{g.pose_name}' 에 point_mm 없음"
            self.pose, res.reached_posx = g.pose_name, [0.0] * 6
            self.look_point = list(g.point_mm) if g.has_point else None
            return None
        return self._run(handle, MoveTo, ['PLAN', 'MOVE'], on_stage)

    def pick_place(self, handle):
        g = handle.request
        if g.pick_from == 'HAND':                             # 정리 2단계: 이미 쥐고 있음
            stages = ['HANG', 'RELEASE']
        else:
            stages = ['APPROACH', 'GRASP', 'LIFT'] + (['UNHOOK'] if g.pick_from == 'HOOK' else [])
            stages += ['TRANSFER'] + (['TO_VIEW'] if g.place_to == 'HANG_VIEW' else ['PLACE', 'RELEASE'])
        combos = {('HOOK', 'TRAY'), ('TABLE', 'TRAY'), ('TABLE', 'HANG_VIEW'), ('HAND', 'HOOK')}

        def on_stage(stage, res):
            if (g.pick_from, g.place_to) not in combos:
                return ErrorCode.INVALID_REQUEST, f'{g.pick_from}->{g.place_to}'
            if g.place_to == 'TRAY' and g.place_id not in self.tray:
                return ErrorCode.INVALID_REQUEST, 'legacy tray delivery is not configured'
            if stage == 'APPROACH' and g.place_to == 'HANG_VIEW' and not (g.has_target and g.target.heading_known):
                return ErrorCode.MOTION_FAILED, 'heading unknown'
            if stage == 'APPROACH' and g.pick_from in ('HOOK', 'TABLE') and not g.has_target:
                return ErrorCode.INVALID_REQUEST, f'fake: {g.pick_from} 집기에 target 없음'
            if stage == 'HANG' and (self.held != g.tool_id or not g.has_hang):
                return ErrorCode.INVALID_REQUEST, f'fake: {g.tool_id} 를 쥐고 있지 않거나 ring/pin 없음'
            if stage == 'GRASP':
                if self.grasp_fail_once:
                    self.grasp_fail_once = False
                    return ErrorCode.GRASP_FAILED, 'fake: gripper fully closed'
                if not self._grasp_tool(g.tool_id, g.pick_from, g.pick_hook_id):
                    return ErrorCode.GRASP_FAILED, f'{g.tool_id} not found at {g.pick_hook_id or g.pick_from}'
                res.grip_width_mm = 25.0
            if stage == 'TRANSFER' and self.estop_once:      # 공구를 든 채 펜던트 비상정지
                self.estop_once, self.safety = False, RobotSafety.EMERGENCY_STOP
                self.event('fake: 펜던트 비상정지 버튼 누름 (3초 뒤 풂)', 'WARN', 'SAFETY')
                threading.Timer(3.0, self._release_estop).start()
                return ErrorCode.ROBOT_SAFETY_STOP, '로봇 EMERGENCY_STOP'
            if stage == 'TRANSFER' and self.hold_once:
                self.hold_once = False
                return ErrorCode.MOTION_FAILED, 'fake: failed while holding the tool'
            if stage == 'TO_VIEW':
                self.pose = f'hang:{g.place_id}'
                res.reached_posx = [0.0] * 6
            if stage == 'HANG' and self.hooks.get(g.place_id):
                return ErrorCode.HANG_FAILED, f'{g.place_id} occupied'
            if stage == 'PLACE' and g.place_id not in self.tray:
                return ErrorCode.MOTION_FAILED, f'fake: 놓는 자리 {g.place_id} 가 없음'
            if stage == 'RELEASE':
                if g.place_to == 'HOOK':
                    self.hooks[g.place_id] = 'wrench' if self.scenario == 'wrong_tool_hung' else g.tool_id
                else:
                    if self.tray[g.place_id]:                     # 트레이 칸 규칙 없음: 먼저 있던 공구는 옆으로 밀린 것으로
                        x, y = self._drop_xy(g.place_id)
                        self.table[self.tray[g.place_id]] = (x - 60.0, y)
                    self.tray[g.place_id] = g.tool_id
                self.held = ''
            return None
        res = self._run(handle, PickPlace, stages, on_stage)
        if res.success and g.place_to == 'HANG_VIEW':
            self.free_at = float('inf')                       # 정리 2단계를 기다리는 중: 사람이 빼 가지 않음
        return res

    def handoff(self, handle):
        g = handle.request
        stages = {
            g.PICK_HOME: ['GRASP', 'HOME'],
            g.APPROACH: ['HAND_VIEW'],
            g.TRANSFER: ['PRESENT', 'WAIT_RECEIPT', 'RELEASE', 'RETREAT'],
        }.get(g.phase)
        if stages is None:
            self.busy = False
            handle.abort()
            return HandOff.Result(error_code=int(ErrorCode.INVALID_REQUEST), message='fake: 알 수 없는 단계')

        def on_stage(stage, res):
            if stage == 'GRASP':
                if self.grasp_fail_once:
                    self.grasp_fail_once = False
                    return ErrorCode.GRASP_FAILED, 'fake: gripper fully closed'
                if self.held or not self._grasp_tool(g.tool_id, g.pick_from, g.pick_hook_id):
                    return ErrorCode.GRASP_FAILED, 'fake: 공구를 잡을 수 없음'
                self.handoff_job = g.job_id
            elif stage == 'RETREAT':
                self.pose, self.handoff_job = 'home', ''
            elif self.handoff_job != g.job_id or self.held != g.tool_id:
                return ErrorCode.INVALID_REQUEST, 'fake: 이 작업의 공구를 쥐고 있지 않음'
            elif stage == 'HOME':
                self.pose = 'home'
            elif stage == 'HAND_VIEW':
                if self.pose != 'home':
                    return ErrorCode.INVALID_REQUEST, 'fake: HOME에서 시작해야 함'
                self.pose, res.reached_posx = 'handoff_view', [*g.xy_mm, 250.0, 0.0, 180.0, 0.0]
            elif stage == 'PRESENT' and (self.pose != 'handoff_view' or g.stamp.sec <= 0):
                return ErrorCode.INVALID_REQUEST, 'fake: 손목 촬영 좌표가 필요함'
            elif stage == 'PRESENT' and self._handoff_descent_fails():
                # 실기 HandOff 와 같은 계약: 그리퍼는 열지 않고 공구를 쥔 채 위로 빠져 HOME 복귀
                self.pose, res.reached_posx = 'home', list(self.FAKE_HOME_POSX)
                return ErrorCode.HANDOFF_RETRY_READY, 'fake: 내려가다 예상치 못한 접촉; HOME confirmed with tool held'
            elif stage == 'WAIT_RECEIPT' and self.scenario == 'hand_not_received':
                return ErrorCode.TIMEOUT, 'fake: 인수 확인 없음'
            elif stage == 'RELEASE':
                self.handed_tools = getattr(self, 'handed_tools', set())
                self.handed_tools.add(g.tool_id)
                self.held, res.received = '', True
            return None

        res = self._run(handle, HandOff, stages, on_stage)
        if (res.success and g.phase != g.TRANSFER) or res.error_code == ErrorCode.HANDOFF_RETRY_READY:
            self.free_at = float('inf')                       # 공구를 쥔 채 다음 단계(재시도)를 기다림
        return res

    def _handoff_descent_fails(self):
        if self.scenario == 'handoff_retry_fail':
            return True
        if getattr(self, 'handoff_contact_once', False):
            self.handoff_contact_once = False
            return True
        return False

    def _grasp_tool(self, tool, source, hook):
        if source == 'HOOK' and self.hooks.get(hook) == tool:
            self.hooks[hook] = ''
        elif source == 'TABLE' and tool in self.table:
            self.table.pop(tool)
        elif source == 'TABLE' and tool in self.tray.values():
            for slot, item in self.tray.items():
                if item == tool:
                    self.tray[slot] = ''
        else:
            return False
        self.held = tool
        return True

def main():
    run_node(FakeWorld, threads=6)
