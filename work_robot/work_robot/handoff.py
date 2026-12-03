"""HandOff 단계 (PICK_HOME -> APPROACH -> TRANSFER).
received 는 그리퍼를 열고 복귀까지 마쳤다는 뜻이다. 사람이 잡았는지는 감지하지 않는다."""
from work_common.errors import ErrorCode
from work_common.stamps import to_ns
from work_common.types import RobotGrip, RobotMotion, RobotSafety
from work_interfaces.action import HandOff
from .motion import MotionError
from .handoff_math import scan_candidate, presentation_candidate
import math
import time
import numpy as np


class Handoff:
    def __init__(self, node):
        self.n = node
        self.session = None
        # robot.yaml handoff: 의 값이 기본. 아직 실측 전 초기값이라 실기에서 켜기 전에 확인한다.
        hc = node.cfg.load('robot').get('handoff') or {}
        def param(name, key, default):
            return node.declare_parameter(name, hc.get(key, default)).value
        self.reference = param('handoff_reference_xyz', 'reference_xyz_mm', [400., 0., 300.])
        self.tilt = param('handoff_scan_tilt_deg', 'scan_tilt_deg', 15.)
        self.pitch = param('handoff_pitch_deg', 'pitch_deg', 75.)
        self.offset = param('handoff_handle_offset_mm', 'handle_offset_mm', [0., 50., 0.])
        self.clearance = param('handoff_clearance_base_mm', 'clearance_mm', [0., 0., 30.])

    def fail(self,msg,code=ErrorCode.INVALID_REQUEST):
        raise MotionError('HANDOFF',msg,code)

    def execute(self, handle):
        def body(goal,res,stage):
            try:
                self.body(goal,res,stage)
            except Exception:
                self.session = None
                raise
        result = self.n._execute(handle,HandOff,body)
        if not result.success:
            self.session = None
        return result

    def state(self, required):
        n=self.n
        motion,grip,measured=n.motion.state()
        safety,_=n.motion.safety()
        if not 0 <= time.monotonic()-measured <= .5 or motion != RobotMotion.STOPPED or grip != required or safety != RobotSafety.NORMAL:
            self.fail('stopped robot, expected grip, NORMAL safety required',ErrorCode.ROBOT_SAFETY_STOP)

    def body(self,goal,res,stage):
        n=self.n; m=n.motion; G=HandOff.Goal
        key=(goal.job_id,goal.tool_id)
        if not all(key): self.fail('job_id and tool_id required')
        if goal.phase == G.PICK_HOME:
            if self.session is not None:
                # 이전 전달이 중간에 멈춘 기록. 그리퍼가 비었으면(사람이 공구를 빼 감) 기록만 지우고 새로 시작한다.
                _, grip, _ = n.motion.state()
                if grip != RobotGrip.EMPTY:
                    self.fail('이전 손 전달의 공구를 아직 들고 있음: 공구를 빼거나 정리한 뒤 다시 요청')
                n.event(f'handoff: 이전 전달 기록 정리 ({self.session[0][1]}, 그리퍼 비어 있음)',
                        stage='HANDOFF', job_id=goal.job_id)
                self.session = None
            self.state(RobotGrip.EMPTY)
            tool=n.cfg.tools.get(goal.tool_id)
            if tool is None or goal.pick_from not in ('HOOK','TABLE'): self.fail('unknown tool/source')
            target=goal.target
            if target.class_id != goal.tool_id: self.fail('target tool mismatch')
            n._check_point('target',target.point_mm,3)
            if not math.isfinite(target.yaw_deg): self.fail('invalid target yaw')
            if goal.pick_from == 'TABLE' and not target.heading_known: self.fail('tool handle direction unknown')
            if goal.pick_from=='HOOK': n._hook(goal.pick_hook_id)
            grip=n.cfg.grip(goal.tool_id)
            command,width,force,opened=n._numbers('grip',[grip.get(k) for k in ('command_mm','width_mm','force_n','open_mm')],4)
            if not (0<=command<=n.max_width and 0<width<opened<=n.max_width and force>0): self.fail('invalid grip settings')
            kind,home=n._pose('home')
            tool=dict(tool,id=goal.tool_id,grip=grip)
            stage('APPROACH',10)
            if goal.pick_from=='HOOK': m.approach_board(target,tool)
            else: m.approach_table(target,tool)
            stage('GRASP',25); m.grip(command,force); n._check_grip(width)
            stage('LIFT',40)
            if goal.pick_from=='HOOK': m.leave_board(target,tool)
            else: m.lift()
            stage('HOME',80)
            if kind=='joints': m.move_joints('home',home)
            else: m.move_to(home)
            res.reached_posx=n._numbers('home actual',m.current_posx(),6)
            self.session=(key,'HOME',list(res.reached_posx))
            return
        if self.session is None or self.session[0]!=key: self.fail('handoff session mismatch')
        self.state(RobotGrip.HOLDING)
        actual=n._numbers('current actual',m.current_posx(),6)
        if not np.allclose(actual,self.session[2],atol=2,rtol=0): self.fail('robot pose changed between handoff phases')
        if goal.phase==G.APPROACH and self.session[1]=='HOME':
            try: pose=scan_candidate(goal.xy_mm,self.reference,self.tilt,n.workspace).tolist()
            except ValueError as e: self.fail(str(e))
            # MoveIt retains the held-tool attachment. Existing heartbeat/cancel/watch remain in _execute.
            stage('HANDOFF_SCAN',50); m.move_to(pose)
            actual=n._numbers('scan actual',m.current_posx(),6)
            res.reached_posx=actual
            self.session=(key,'SCAN',actual)
            return
        if goal.phase==G.TRANSFER and self.session[1]=='SCAN':
            stamp=to_ns(goal.stamp); age=n.get_clock().now().nanoseconds-stamp
            if stamp<=0 or not 0<=age<=2_000_000_000: self.fail('stale hand measurement')
            n._numbers('hand point',goal.point_mm,3)
            try:
                candidate=presentation_candidate(goal.point_mm,actual,self.pitch,self.offset,self.clearance,n.workspace).tolist()
            except ValueError as e: self.fail(str(e))
            kind,home=n._pose('home')
            grip=n.cfg.grip(goal.tool_id)
            opened=float(grip['open_mm'])
            if not math.isfinite(opened) or not 0 < opened <= n.max_width:
                self.fail('invalid open width')
            n.event(f'Pitch presentation target: {candidate}',stage='HANDOFF_PLAN',job_id=goal.job_id)
            stage('HANDOFF_PRESENT',60)
            m.move_to(candidate)
            # Existing motion checks arrival and MoveIt path; explicitly recheck actual TCP.
            ok,dist,ang=m._reached(candidate)
            if not ok:
                self.fail(f'presentation arrival error: {dist:.1f} mm / {ang:.1f} deg',ErrorCode.MOTION_FAILED)
            stage('RELEASE',75)
            m.check_abort()
            m.release()
            width=float(m.grip_width())
            if not math.isfinite(width) or abs(width-opened)>n.grip_tol:
                self.fail('gripper opening not confirmed',ErrorCode.MOTION_FAILED)
            stage('RETREAT',85)
            m.move_to(actual)
            stage('HOME',95)
            if kind=='joints': m.move_joints('home',home)
            else: m.move_to(home)
            res.reached_posx=n._numbers('home actual',m.current_posx(),6)
            # received = 그리퍼를 열고 복귀까지 마침. 사람이 실제로 잡았는지는 감지하지 않는다 (팀 합의로 바꿀 수 있음).
            res.received=True
            self.session=None
            return
        self.fail('unexpected phase')
