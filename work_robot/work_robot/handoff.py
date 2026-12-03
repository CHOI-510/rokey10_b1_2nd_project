"""HandOff phases. received denotes completed gripper opening, not physical receipt."""
from work_common.errors import ErrorCode
from work_common.stamps import to_ns
from work_common.types import RobotGrip, RobotMotion, RobotSafety
from work_interfaces.action import HandOff
from .motion import MotionError
from .handoff_math import scan_candidate, presentation_candidate
import math
import os
import json
import time
import numpy as np


class Handoff:
    def __init__(self, node):
        self.n = node
        self.session = None
        self.reference = node.declare_parameter('handoff_reference_xyz', [400.,0.,300.]).value
        self.tilt = node.declare_parameter('handoff_scan_tilt_deg',15.).value
        self.pitch = node.declare_parameter('handoff_pitch_deg',75.).value
        # Initial geometry candidates, not measured tool-specific calibration.
        self.offset = node.declare_parameter('handoff_handle_offset_mm',json.loads(os.getenv('WORK_HANDOFF_HANDLE_OFFSET_MM','[0.0,50.0,0.0]'))).value
        self.clearance = node.declare_parameter('handoff_clearance_base_mm',json.loads(os.getenv('WORK_HANDOFF_CLEARANCE_MM','[0.0,0.0,30.0]'))).value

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
            if self.session is not None: self.fail('previous session not finished; recover first')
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
            # Team must agree on this convention: opening + return, not sensed human receipt.
            res.received=True
            self.session=None
            return
        self.fail('unexpected phase')
