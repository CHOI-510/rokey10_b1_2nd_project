"""HandOff 단계 (PICK_HOME -> APPROACH -> TRANSFER).
received 는 그리퍼를 열고 복귀까지 마쳤다는 뜻이다. 사람이 잡았는지는 감지하지 않는다."""
from work_common.errors import ErrorCode
from work_common.geometry import posx_to_matrix
from work_common.stamps import to_ns
from work_common.types import RobotGrip, RobotMotion, RobotSafety
from work_interfaces.action import HandOff
from .correction import ZCorrection
from .motion import HandoffDescentError, MotionError
from .handoff_math import rotation, scan_pose, transfer_poses, workspace_check
import math
import os
import time
import numpy as np


def pose_gap(a, b):
    """두 posx 사이 (위치 mm, 방향 deg). 오일러 숫자를 직접 비교하지 않는다:
    손 위 자세 abc [0, 180, 90] 처럼 B=180 근처는 ZYZ 특이점이라 같은 방향이어도 A·C 가 크게 달라진다."""
    Ta, Tb = posx_to_matrix(a), posx_to_matrix(b)
    dist = float(np.linalg.norm(Ta[:3, 3] - Tb[:3, 3]))
    cos = (np.trace(Ta[:3, :3].T @ Tb[:3, :3]) - 1) / 2
    return dist, math.degrees(math.acos(max(-1., min(1., cos))))


class Handoff:
    def __init__(self, node):
        self.n = node
        self.session = None
        # robot.yaml handoff: 의 값이 기본. 아직 실측 전 초기값이라 실기에서 켜기 전에 확인한다.
        # 순서: home -> 경유(via, 그리퍼 아래 · scan_z, MoveIt) -> 같은 높이로 직선 이동해 카메라가 손 위 (뎁스 측정)
        #       -> 직선으로 TCP 가 손 위 -> 수직으로 vel_mm_s 로 내려가며 외력 감시 -> 열기 -> 직선으로 올라감 -> home
        rc = node.cfg.load('robot')
        hc = rc.get('handoff') or {}
        table = rc.get('table') or {}
        def param(name, key, default):
            return node.declare_parameter(name, hc.get(key, default)).value
        self.scan_z = float(param('handoff_scan_z_mm', 'scan_z_mm', 150.))      # 손 뎁스 측정 TCP z (손을 매트 위에 둠, 2026-12-04)
        self.camera_over_hand = bool(param('handoff_camera_over_hand', 'camera_over_hand', False))   # 측정 때 카메라 오프셋 (기본 없음)
        self.scan_offset = [float(v) for v in param('handoff_scan_offset_xy_mm', 'scan_offset_xy_mm', [0., 0.])]  # TCP = 손 xy + 이 값
        self.min_hand = float(param('handoff_min_hand_above_table_mm', 'min_hand_above_table_mm', 10.))  # 손 z - 작업대 최소
        self.abc = [float(v) for v in param('handoff_abc_deg', 'abc_deg', [0., 180., 90.])]   # 그리퍼 아래, 카메라(툴 +Y) = base +x
        self.via_xy = [float(v) for v in param('handoff_via_xy_mm', 'via_xy_mm', [450., 0.])]  # home 에서 먼저 가는 자리 (scan_z, 같은 방향)
        self.cam = [float(v) for v in table.get('view_cam_in_tool_mm') or [33.9, 77.8, -179.4]]   # 손목 카메라 (툴 좌표)
        self.vel = float(param('handoff_vel_mm_s', 'vel_mm_s', 30.))           # 손 위에서 내려가는 속도
        clear = param('handoff_clearance_mm', 'clearance_mm', 40.)
        self.clearance = float(clear[2] if isinstance(clear, (list, tuple)) else clear)   # 공구 바닥 ~ 손바닥
        self.tool_below = float(param('handoff_tool_below_mm', 'tool_below_mm', table.get('grasp_dz_mm', 24.)))  # TCP ~ 쥔 공구 바닥
        self.min_gap = float(param('handoff_min_gap_mm', 'min_gap_mm', 60.))   # 측정 때 공구 바닥 ~ 손 최소 간격
        self.xy_tol = float(param('handoff_xy_tol_mm', 'xy_tol_mm', 100.))    # 잰 손 xy ~ 카메라 중심
        self.contact_n = float(param('handoff_contact_n', 'contact_n', 5.))    # 내려가다 이만큼 외력 변화면 멈춤
        # 마지막 하강 z 보정 (시험용): none | direct | ppo. goal.plan_point_mm 이 있을 때만 쓰인다.
        self.zcorr = ZCorrection(str(param('handoff_z_correction', 'z_correction', os.environ.get('WORK_RL_HANDOFF', 'none'))),
                                 str(param('handoff_z_model', 'z_model', '')), float(param('handoff_z_limit_mm', 'z_limit_mm', 15.)))
        if self.zcorr.note: node.event(f'리인포스(손 전달): {self.zcorr.note}', stage='REINFORCE')

    def _scan_shift(self):
        """측정 자세 TCP = 손 xy - 이 값 (base, mm). 손목 depth 로 잰 손은 TCP xy + 이 값 근처여야 한다 (xy_tol_mm).
        camera_over_hand: 손목 카메라 오프셋 (카메라가 손 바로 위), 아니면 -scan_offset_xy_mm (기본 0 -> TCP 가 손 xy 바로 위)."""
        if self.camera_over_hand:
            return rotation(self.abc) @ np.asarray(self.cam, dtype=float)
        return np.array([-self.scan_offset[0], -self.scan_offset[1], 0.])

    def fail(self,msg,code=ErrorCode.INVALID_REQUEST):
        raise MotionError('HANDOFF',msg,code)

    def execute(self, handle):
        try:
            result = self.n._execute(handle, HandOff, self.body)
        except Exception:
            self.session = None
            raise
        if not result.success and result.error_code != ErrorCode.HANDOFF_RETRY_READY:
            self.session = None
        return result

    def state(self, required, after=None):
        """멈춤 · 예상 그리퍼 · 안전 NORMAL 확인. after 를 주면 그 뒤에 잰 상태가 올 때까지 최대 1초 기다린다."""
        motion_driver = self.n.motion
        deadline = time.monotonic() + 1.
        while True:
            motion_driver.check_abort()
            motion, grip, measured = motion_driver.state()
            safety, _ = motion_driver.safety()
            now = time.monotonic()
            if safety != RobotSafety.NORMAL:
                break
            if 0 <= now - measured <= .5 and (after is None or measured >= after):
                if grip != required:
                    break
                if motion == RobotMotion.STOPPED:
                    return
            if after is None or now >= deadline:
                break
            time.sleep(.03)
        self.fail('로봇이 멈춤 · 예상 그리퍼 상태 · 안전 NORMAL 이 아님 (움직이지 않음)', ErrorCode.ROBOT_SAFETY_STOP)

    def recover_descent(self, key, why, kind, home, res, stage):
        """하강 실패 (예상치 못한 접촉 · 외력 못 읽음 · 목표 전 정지): 그리퍼를 열지 않고 공구를 쥔 채
        scan_z 까지 직선으로 올라간 뒤 home. 쥔 상태를 다시 확인하고 HANDOFF_RETRY_READY 로 끝낸다
        -> 관제가 같은 job 으로 APPROACH 부터 다시 요청할 수 있다. 복구 이동이 실패하면 그 실패 코드로 끝남 (재시도 없음)."""
        n, m = self.n, self.n.motion
        self.state(RobotGrip.HOLDING, after=time.monotonic())
        n.event(f'handoff: {why} -> 공구를 쥔 채 위로 빠진 뒤 HOME 복귀',
                level='WARN', stage='HANDOFF_RECOVERY', job_id=key[0])
        stage('HANDOFF_RECOVERY', 70)
        actual = n._numbers('handoff stop pose', m.current_posx(), 6)
        if actual[2] < self.scan_z:
            up = [*actual[:2], self.scan_z, *actual[3:]]
            m.move_line('HANDOFF', 'handoff_recovery_up', up,
                        vel=[self.vel, 30.], acc=[2 * self.vel, 60.])
        stage('HOME', 95)
        if kind == 'joints':
            m.move_joints('home', home)
        else:
            m.move_to(home)
        self.state(RobotGrip.HOLDING, after=time.monotonic())
        res.reached_posx = n._numbers('home actual', m.current_posx(), 6)
        self.session = (key, 'HOME', list(res.reached_posx))
        self.fail(f'{why}: 공구를 쥔 채 HOME 복귀 (재시도 가능)', ErrorCode.HANDOFF_RETRY_READY)

    def body(self,goal,res,stage):
        n=self.n; m=n.motion; G=HandOff.Goal
        key=(goal.job_id,goal.tool_id)
        if not all(key): self.fail('job_id 와 tool_id 가 필요함')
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
            if tool is None or goal.pick_from not in ('HOOK','TABLE'): self.fail('모르는 공구 또는 꺼낼 곳 (HOOK / TABLE)')
            target=goal.target
            if target.class_id != goal.tool_id: self.fail('잡을 점의 공구가 요청한 공구와 다름')
            n._check_point('target',target.point_mm,3)
            if not math.isfinite(target.yaw_deg): self.fail('잡을 점 yaw 가 숫자가 아님')
            if goal.pick_from == 'TABLE' and not target.heading_known: self.fail('공구 손잡이 방향을 모름 (작업대)')
            if goal.pick_from=='HOOK': n._hook(goal.pick_hook_id)
            grip=n.cfg.grip(goal.tool_id)
            command,width,force,opened=n._numbers('grip',[grip.get(k) for k in ('command_mm','width_mm','force_n','open_mm')],4)
            if not (0<=command<=n.max_width and 0<width<opened<=n.max_width and force>0): self.fail('robot.yaml 그리퍼 값이 잘못됨')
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
        if self.session is None or self.session[0]!=key: self.fail('손 전달 순서가 맞지 않음 (PICK_HOME -> APPROACH -> TRANSFER)')
        self.state(RobotGrip.HOLDING)
        actual=n._numbers('current actual',m.current_posx(),6)
        dist,ang=pose_gap(actual,self.session[2])
        if dist>2. or ang>2.:
            self.fail(f'손 전달 단계 사이에 로봇 자세가 바뀜 ({dist:.1f} mm / {ang:.1f}°, 기록 {[round(v,1) for v in self.session[2]]} '
                      f'-> 지금 {[round(v,1) for v in actual]})')
        if goal.phase==G.APPROACH and self.session[1]=='HOME':
            try:
                s=self._scan_shift(); xy=[float(v) for v in goal.xy_mm]
                pose=workspace_check([xy[0]-s[0],xy[1]-s[1],self.scan_z,*self.abc],n.workspace)
                via,_=scan_pose([self.via_xy[0]+0.0,self.via_xy[1]],self.scan_z,self.abc,[0.,0.,0.],n.workspace)
            except ValueError as e: self.fail(str(e))
            # home 에서 손 위로 바로 관절 이동하지 않는다: 먼저 via(scan_z, 그리퍼 아래)에서 방향 · 높이를 맞추고
            # 같은 높이로 직선 이동 -> 손 위를 지나는 동안 쥔 공구 바닥이 손보다 약 120 mm 위
            stage('HANDOFF_SCAN',45); m.move_to(via.tolist())
            stage('HANDOFF_SCAN',50); m.move_line('HANDOFF','handoff_scan',pose.tolist())
            actual=n._numbers('scan actual',m.current_posx(),6)
            res.reached_posx=actual
            self.session=(key,'SCAN',actual)
            return
        if goal.phase==G.TRANSFER and self.session[1]=='SCAN':
            stamp=to_ns(goal.stamp); age=n.get_clock().now().nanoseconds-stamp
            if stamp<=0 or not 0<=age<=2_000_000_000: self.fail('손 측정값이 오래됨 (2초 넘음)')
            n._numbers('hand point',goal.point_mm,3)
            point=goal.point_mm
            if len(goal.plan_point_mm)==3:
                point=self.zcorr.point(goal.plan_point_mm,goal.point_mm)
                if point[2]!=goal.point_mm[2]:
                    n.event(f'리인포스(손 전달): 손 z 보정 ({self.zcorr.mode}) 잰 값 {goal.point_mm[2]:.1f} -> {point[2]:.1f} (처음 {goal.plan_point_mm[2]:.1f})',
                            stage='HANDOFF_PLAN',job_id=goal.job_id)
            table_z=float((n.cfg.cameras.get('top_view') or {}).get('table_z_mm') or 0.)
            cam=self._scan_shift()
            try:
                over,down=transfer_poses(point,actual,cam,table_z,self.tool_below,self.clearance,
                                         self.min_gap,self.xy_tol,n.workspace,min_hand_above_table_mm=self.min_hand)
            except ValueError as e: self.fail(str(e))
            kind,home=n._pose('home')
            grip=n.cfg.grip(goal.tool_id)
            opened=float(grip['open_mm'])
            if not math.isfinite(opened) or not 0 < opened <= n.max_width:
                self.fail('그리퍼 여는 폭 값이 잘못됨')
            n.event(f'handoff: 손 {[round(v,1) for v in goal.point_mm]} -> 손 위 {[round(v,1) for v in over[:3]]} '
                    f'-> 내려가기 z {down[2]:.1f} ({self.vel:.0f} mm/s, 접촉 {self.contact_n:.0f} N)',
                    stage='HANDOFF_PLAN',job_id=goal.job_id)
            stage('HANDOFF_PRESENT',60)
            m.move_line('HANDOFF','handoff_over',over.tolist())          # 같은 높이로 TCP 를 손 위로
            try:
                hit=m.descend_until_contact('HANDOFF','handoff_down',down.tolist(),self.vel,self.contact_n)
            except HandoffDescentError as e:
                # 외력값을 못 읽음 · 목표 전에 멈춤: 열지 않고 공구를 쥔 채 HOME 복귀 -> 관제가 재시도
                self.recover_descent(key, e.message, kind, home, res, stage)
            except MotionError as e:
                # 그 밖의 실패 (정지 요청 · 이동 명령 실패): 열지 않고 공구를 쥔 채 위로 빠진 뒤 중단 (재시도 없음)
                n.event(f'handoff: {e.message} -> 공구를 쥔 채 위로 빠지고 중단',level='WARN',stage='HANDOFF',job_id=goal.job_id)
                if e.code != ErrorCode.CANCELLED:
                    try:
                        m.move_line('HANDOFF','handoff_abort_up',over.tolist())
                    except MotionError as up:
                        n.event(f'handoff: 위로 빠지기 실패 ({up.message})',level='WARN',stage='HANDOFF',job_id=goal.job_id)
                self.fail(f'{e.message}: 공구를 쥔 채 중단',e.code if e.code else ErrorCode.MOTION_FAILED)
            if hit is not None:
                # 목표 높이 전에 닿음 = 예상치 못한 접촉 (손이 올라옴 · depth 오류 · 다른 물체).
                # 그리퍼를 열지 않고 공구를 쥔 채 위로 빠져 HOME 복귀 -> 관제가 손을 다시 재고 재시도 (2026-12-04)
                self.recover_descent(key, f'예상치 못한 접촉 {hit:.1f} N (전달 높이 전)', kind, home, res, stage)
            stage('RELEASE',75)
            m.check_abort()
            m.release()
            width=float(m.grip_width())
            if not math.isfinite(width) or abs(width-opened)>n.grip_tol:
                self.fail(f'그리퍼 열림이 확인되지 않음 (폭 {width:.1f} mm, 기대 {opened:.1f})',ErrorCode.MOTION_FAILED)
            stage('RETREAT',85)
            m.move_line('HANDOFF','handoff_up',over.tolist())            # 수직으로 올라간 뒤 home
            stage('HOME',95)
            if kind=='joints': m.move_joints('home',home)
            else: m.move_to(home)
            res.reached_posx=n._numbers('home actual',m.current_posx(),6)
            # received = 그리퍼를 열고 복귀까지 마침. 사람이 실제로 잡았는지는 감지하지 않는다 (팀 합의로 바꿀 수 있음).
            res.received=True
            self.session=None
            return
        self.fail('예상하지 못한 손 전달 단계')
