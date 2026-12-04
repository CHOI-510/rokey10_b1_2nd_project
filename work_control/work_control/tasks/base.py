# STATUS: DONE | 관제 (작업영역 검사는 로봇 노드가 한다)
"""task 공통: 비전·로봇·판단 호출을 한 줄로 쓰게 해주는 TaskContext.
task 코드는 '순서'와 과정 이름만 쓴다. 과정마다 쓸 카메라·촬영 자세는 control.yaml views 에서 정한다."""
import math
import time
from contextlib import contextmanager

from work_common import names
from work_common.errors import ErrorCode
from work_common.stamps import to_ns
from work_common.types import Level, Origin, Outcome, ToolLocation, Verdict
from work_interfaces.action import MoveTo, PickPlace
from work_interfaces.msg import GraspTarget
from work_interfaces.srv import CaptureImage, InspectBoard, JudgeAssembly, LocateHand, LocateHandDepth, LocateHang, LocateTools

from ..clients import CallError
from ..startup import POINT_POSES

ROBOT_WAIT_S = 2.0


class TaskEnd(Exception):
    """pause=True: 로봇·공구 상태가 불확실 -> 관제가 큐를 멈추고 사람의 확인(RESUME)을 기다린다."""

    def __init__(self, outcome, reason, pause=False):
        super().__init__(reason)
        self.outcome, self.reason, self.pause = Outcome(outcome), reason, pause


def hold(reason, pause=False):
    raise TaskEnd(Outcome.HOLD, reason, pause)


def run_home(ctx):
    """HOME: 사람이 요청한 홈 이동. 이미 홈이라고 기억해도 다시 보낸다 (그 사이 손으로 옮겼을 수 있다)."""
    ctx.node.at_pose = None
    ctx.move_to('home')
    ctx.announce('홈 위치에 도착했어요.')
    return Outcome.PASS, 'home_reached'


class TaskContext:
    def __init__(self, node, job, aborted=lambda: False):
        self.node, self.job = node, job
        self.aborted = aborted             # 이 작업이 시작된 뒤 STOP 이 있었는지 (바로 RESUME 해도 True)
        self.said = False                  # 작업자에게 이유를 이미 말했는지
        self.origins = set()               # 이 작업에서 쓴 공구·후크 정보의 출처
        self.cfg, self.world, self.sched = node.cfg, node.world, node.sched
        self.io = node.io
        self.t = node.cfg.control['timeouts_s']
        self.min_conf = node.cfg.control['vision']['min_confidence']

    # ---------- 공통 ----------
    def check_stop(self):
        if self.aborted():
            raise CallError(ErrorCode.STOPPED, 'stop requested')

    @contextmanager
    def commit(self):
        """STOP 확인과 상태 변경·작업 등록을 한 번에. 안에서 오래 걸리는 호출(LLM 등) 금지."""
        with self.node.lock:
            self.check_stop()
            yield

    def announce(self, text):
        self.said = True
        self.node.announce(text, job_id=self.job.job_id)

    def event(self, msg, level='INFO', stage=''):
        self.node.event(msg, level=level, stage=stage or self.job.kind.value, job_id=self.job.job_id)

    def tool_name(self, tool):
        return self.cfg.tool_name(tool)

    # ---------- vision ----------
    def require_ready(self, process, say):
        """시작 점검에서 그 과정이 OK 가 아니면 움직이기 전에 알리고 멈춘다. 점검 결과가 없으면 막지 않는다."""
        item = next((i for i in getattr(self.node, 'preflight_items', []) if i.name == process), None)
        if item is not None and item.level != Level.OK.value:
            self.announce(say)
            hold(f'{process}_not_ready: {item.detail}')

    def look(self, process, point=None):
        """과정에 정해진 카메라를 준비한다. 반환: (카메라, 손목 카메라면 촬영 자세 아니면 None)
        point: pose 가 'board'(hook_refine) / 'table'(table_refine) 일 때 로봇이 측정 자세를 계산할 공구 좌표
               (side_view 후크 좌표 / top_view 공구 좌표)"""
        v = self.cfg.control['views'][process]
        view, pose = v['view'], v.get('pose')
        posx = self.move_to(pose, point if pose in POINT_POSES else None) if pose else None
        return view, posx if self.cfg.is_wrist(view) else None

    def capture(self, process):
        """-> 사진 (sensor_msgs/CompressedImage)"""
        view, _ = self.look(process)
        res = self._call(names.CAPTURE_IMAGE, CaptureImage.Request(job_id=self.job.job_id, view_id=view))
        self._need_real(res.origin, '사진')
        if not res.image.data:
            hold(f'{view}: 빈 사진')
        return res.image

    def _need_real(self, origin, what):
        if self.node.mode == 'real' and origin != Origin.REAL.value:
            hold(f'origin_mismatch: mode=real {what}={origin}')

    def locate_hand_xy(self):
        # Existing LocateHand remains one image per request. Only control repeats it.
        view = 'top_view'
        deadline = time.monotonic() + self.t['service']
        samples = []
        last_stamp = 0
        while time.monotonic() < deadline:
            self.check_stop()
            picture = self._call(names.CAPTURE_IMAGE, CaptureImage.Request(job_id=self.job.job_id, view_id=view),
                                 timeout=max(.01, deadline-time.monotonic()))
            self._need_real(picture.origin, '탑뷰 사진')
            stamp = to_ns(picture.image.header.stamp)
            if not picture.image.data or stamp <= self.io.settled_at or stamp <= last_stamp:
                samples.clear()
                continue
            last_stamp = stamp
            if time.monotonic() >= deadline:
                break
            reply = self._call(names.LOCATE_HAND_XY, LocateHand.Request(
                job_id=self.job.job_id, view_id=view, image=picture.image), timeout=max(.01,deadline-time.monotonic()))
            self._need_real(reply.origin, '손 XY')
            xy = list(reply.point_mm[:2])
            if not (reply.found and reply.palm_open and reply.has_point and to_ns(reply.stamp) == stamp
                    and all(math.isfinite(value) for value in xy)):
                samples.clear()
                continue
            if samples and (stamp-samples[-1][0] > 2_000_000_000 or any(math.dist(xy,p)>10.0 for _,p in samples)):
                samples.clear()
            samples.append((stamp,xy))
            samples = [sample for sample in samples if stamp-sample[0] <= 3_000_000_000]
            self.origins.update((picture.origin,reply.origin))
            if len(samples)>=3 and stamp-samples[0][0]>=500_000_000:
                # Latest point belongs to the latest validated observation.
                return xy
        hold('handoff: 정지한 손 XY를 확보하지 못했습니다')

    def locate_hand_depth(self, xy, pose):
        reply = self._call(names.LOCATE_HAND_DEPTH, LocateHandDepth.Request(
            job_id=self.job.job_id, view_id='robot_view', xy_mm=xy, capture_posx=pose))
        self._need_real(reply.origin, '손 XYZ')
        if to_ns(reply.stamp) <= self.io.settled_at or not all(math.isfinite(v) for v in reply.point_mm):
            hold('handoff: 촬영 자세 도착 이후의 유효한 손 XYZ가 필요합니다')
        self.origins.add(reply.origin)
        return reply

    def inspect_board(self, after_motion=False):
        """after_motion: 로봇이 공구를 옮긴 뒤의 확인 -> 확인 자체가 실패해도 큐를 멈춘다."""
        try:
            view, _ = self.look('board_check')
        except TaskEnd as e:
            raise TaskEnd(e.outcome, e.reason, e.pause or after_motion) from e
        req = InspectBoard.Request(job_id=self.job.job_id, view_id=view)
        res = self._call(names.INSPECT_BOARD, req, pause=after_motion)
        self.origins.add(res.origin)
        self.world.update_board([(h.hook_id, h.occupied, h.class_id) for h in res.hooks])
        return res.hooks

    @staticmethod
    def hook_point(h):
        """HookState 의 side_view 좌표 (base, mm). 없거나 숫자가 아니면 None -> 그 후크로 꺼내거나 걸지 않는다."""
        point = list(h.point_mm)
        return point if h.has_point and all(math.isfinite(v) for v in point) else None

    def locate(self, process, classes=(), point=None, *, preserve_order=False):
        """-> GraspTarget[] (confidence 기준 이상만, 높은 순). point: hook_refine·table_refine 에서 측정 자세를 계산할 좌표"""
        view, capture_posx = self.look(process, point)
        req = LocateTools.Request(job_id=self.job.job_id, view_id=view, class_filter=list(classes))
        if capture_posx is not None:
            req.has_capture_posx, req.capture_posx = True, list(capture_posx)
        res = self._call(names.LOCATE_TOOLS, req)
        robot = self.node.robot.summary()[0]
        if capture_posx is not None and robot != res.origin:
            hold(f'origin_mismatch: robot={robot} vision={res.origin} (촬영 자세를 쓸 수 없음)')
        self.origins.add(res.origin)
        valid = [t for t in res.targets if _finite(t)]
        if len(valid) != len(res.targets):
            self.event(f'좌표가 잘못된 target {len(res.targets) - len(valid)}개 제외', 'WARN')
        valid = [t for t in valid if t.confidence >= self.min_conf]
        # Ranked table queries keep the vision response order, not a new score.
        return valid if preserve_order else sorted(valid, key=lambda t: -t.confidence)

    def locate_hang(self, hook, capture_posx):
        """정리 2단계 직전. 공구를 쥔 채 후크 앞 촬영 자세에 있을 때 손목 카메라로 고리·걸쇠를 잰다.
        -> LocateHang 응답 (ring_mm, pin_mm). 실패하면 공구를 쥔 채이므로 pause hold."""
        view = self.cfg.control['views']['hang_check']['view']
        req = LocateHang.Request(job_id=self.job.job_id, hook_id=hook, view_id=view,
                                 capture_posx=list(capture_posx))
        res = self._call(names.LOCATE_HANG, req, pause=True)
        robot = self.node.robot.summary()[0]
        if robot != res.origin:
            hold(f'origin_mismatch: robot={robot} vision={res.origin} (촬영 자세를 쓸 수 없음)', pause=True)
        self.origins.add(res.origin)
        if not all(math.isfinite(v) for v in [*res.ring_mm, *res.pin_mm]):
            hold('locate_hang: 좌표가 유효하지 않음', pause=True)
        if res.confidence < self.min_conf:
            hold(f'locate_hang: 신뢰도 낮음 {res.confidence:.2f}', pause=True)
        self.event(f'{hook} ring={[round(v) for v in res.ring_mm]} pin={[round(v) for v in res.pin_mm]}',
                   stage='HANG_CHECK')
        return res

    def locate_hang_with_retry(self, hook, capture_posx):
        """Only an explicit Pin rim occlusion may trigger a held-tool retry move."""
        opts = self.cfg.control['tidy'].get('hang_retry_up') or {}
        if opts.get('enabled') is not True or self.node.mode != 'real':
            return self.locate_hang(hook, capture_posx)
        count = opts.get('max_steps')
        if type(count) is not int or not 1 <= count <= 3 or opts.get('step_mm') != 10.0:
            hold('invalid hang_retry_up settings', pause=True)
        pose = list(capture_posx)
        expected = f'{names.LOCATE_HANG}: HANG_NOT_SEEN pin: pin tip near estimated ring boundary'
        for step in range(count + 1):
            try:
                return self.locate_hang(hook, pose)
            except TaskEnd as e:
                if e.reason != expected or step == count:
                    raise
            self.node.at_pose = None
            try:
                self._wait_robot(holding=True)
                self.check_stop()
                if self.node.robot.summary()[0] != Origin.REAL.value or self.origins != {Origin.REAL.value}:
                    hold('hang retry: origin mismatch', pause=True)
                self.event(f'{hook} Pin occlusion: retry {step+1}/{count}, BASE Z +10 mm', stage='HANG_CHECK')
                goal = MoveTo.Goal(job_id=self.job.job_id, pose_name='hang_retry_up')
                res = self._run(names.MOVE_TO, goal, self.t['move_to'])
                pose = list(res.reached_posx)
                if len(pose) != 6 or not all(math.isfinite(v) for v in pose):
                    hold('hang retry: invalid reached_posx', pause=True)
                self.check_stop()
                self.event(f'{hook} retry reached_posx={pose}', stage='HANG_CHECK')
            except CallError as e:
                hold(f'hang retry: {e}', pause=True)
            except TaskEnd as e:
                raise TaskEnd(e.outcome, e.reason, pause=True) from e
        hold('hang retry exhausted', pause=True)

    def drop_place(self):
        """공구를 놓는 자리 = control.yaml fetch.trays 중 놓는 자세(poses.yaml)가 있는 첫 칸.
        트레이 칸 점유 규칙은 없앴다: 차 있는지 보지 않고 놓는다 (나중에 손 위치로 건네기로 바뀔 자리)."""
        for t in self.cfg.control['fetch']['trays']:
            if self.cfg.poses.get(t):
                return t
        self.announce('공구를 놓을 자리가 정해지지 않았어요.')
        hold('no_drop_pose')

    def refine_on_table(self, tool, rough, *, ranked=False):
        """작업대에서 집기 직전 (FETCH·STOW 공통). rough = table_scan(top_view) 결과.
        top_view 는 마스크 중심 XY 만 준다 (yaw 0, heading_known False) -> 촬영 위치 전용, 잡을 점으로 쓰지 않는다.
        로봇이 그 위(MoveTo 'table', robot.yaml table.view_*)로 가서 손목 RGB-D 로 잡을 점·yaw·방향을 잰다.
        못 찾거나 손목도 방향(손잡이 쪽)을 모르면 알리고 멈춘다 (아직 쥐기 전이라 pause 하지 않는다).
        table_refine 이 손목 카메라 + pose table 인지는 시작할 때 startup.config_problems 가 검사한다."""
        name = self.tool_name(tool)
        self.require_ready('table_refine', f'손목 카메라 준비가 안 돼서 {name}를 작업대에서 집을 수 없어요.')
        if ranked:
            # Revalidate the selected TIDY class in a fresh full-scene response.
            # Never use the previous frame or silently substitute another class.
            if (self.cfg.load('cameras').get('table_overlap') or {}).get('mode') != 'guard':
                hold('vision_order_requires_overlap_guard')
            scene = self.locate('table_refine', (), point=rough.point_mm, preserve_order=True)
            near = [t for t in scene if t.class_id == tool]
        else:
            # Direct STOW and FETCH keep their original class-filtered policy.
            near = self.locate('table_refine', [tool], point=rough.point_mm)
        if not near:
            self.announce(f'{name}를 가까이서 찾지 못했어요.')
            hold(f'not_found_near_table:{tool}')
        # Coarse yaw is a placeholder. Never borrow it or use a coarse pose to grip.
        target = near[0]
        if not target.heading_known:
            self.announce(f'{name} 손잡이 방향을 모르겠어요. 작업대에 다시 놓아 주세요.')
            hold(f'heading_unknown_near_table:{tool}')
        d = math.hypot(target.point_mm[0] - rough.point_mm[0], target.point_mm[1] - rough.point_mm[1])
        self.event(f'{tool} 손목 depth {[round(v) for v in target.point_mm]} yaw {target.yaw_deg:.0f} '
                   f'(top_view 촬영 중심과 xy {d:.0f} mm)')
        return target

    def at_drop_place(self, target):
        """target 이 놓는 자리(poses.yaml) x, y 에서 fetch.handed_radius_mm 안인지. 방금 건넨 공구를 다시 집지 않기 위해."""
        r = self.cfg.control['fetch'].get('handed_radius_mm') or 0
        for t in self.cfg.control['fetch']['trays']:
            p = self.cfg.poses.get(t)
            if p and r > 0 and math.hypot(target.point_mm[0] - p[0], target.point_mm[1] - p[1]) <= r:
                return True
        return False

    # ---------- 조립 판단 ----------
    def judge(self, product, step_id, image):
        """사진 판단. 판단하지 못하면 hold (통과시키지 않는다)."""
        req = JudgeAssembly.Request(job_id=self.job.job_id, product=product, step_id=step_id, image=image)
        res = self._call(names.JUDGE_ASSEMBLY, req, timeout=self.t['judge'])
        self._need_real(res.origin, '판단')
        if res.verdict not in [v.value for v in Verdict]:
            hold(f'알 수 없는 판단 결과: {res.verdict!r}')
        self.event(f'{step_id} -> {res.verdict} ({res.confidence:.2f})', stage='JUDGE')
        return res

    def _call(self, name, req, pause=False, timeout=None):
        try:
            res = self.io.call(name, req, timeout or self.t['service'], self.aborted)
        except CallError as e:
            hold(f'{name}: {e}', pause)
        if not res.success:
            hold(f'{name}: {_code(res.error_code)} {res.reason}', pause)
        return res

    # ---------- robot ----------
    def _wait_robot(self, holding=False):
        """로봇이 멈춰 있고 그리퍼가 빈 것을 확인한다 (앞 동작이 끝난 뒤에 받은 상태로).
        holding=True: 공구를 쥔 채 이어서 하는 동작 -> 그리퍼가 HOLDING 이어야 한다."""
        end = time.monotonic() + ROBOT_WAIT_S
        while True:
            self.check_stop()
            problem = self.node.robot.problem(self.io.settled_at, holding=holding)
            if not problem:
                return
            if time.monotonic() > end:
                hold(f'robot_not_ready: {problem}', pause=self.node.robot.unsafe())
            time.sleep(0.05)

    def move_to(self, pose_name, point=None):
        """이미 그 자세에 있고 그 뒤로 로봇이 움직이지 않았으면 다시 보내지 않는다 (확인 전 비키기가 반복되지 않게).
        point: pose_name 'board' / 'table' 일 때 로봇이 측정 자세를 계산할 좌표 (MoveTo point_mm)"""
        if pose_name in POINT_POSES and point is None:
            hold(f"MoveTo '{pose_name}' 에 공구 좌표가 없음")
        key = pose_name if point is None else (pose_name, tuple(round(float(v), 1) for v in point))
        at = self.node.at_pose
        if at and at[0] == key and self.node.robot.moved_at <= at[2]:
            self.check_stop()
            return list(at[1])
        self.node.at_pose = None
        self._wait_robot()
        goal = MoveTo.Goal(job_id=self.job.job_id, pose_name=pose_name)
        if point is not None:
            goal.has_point, goal.point_mm = True, [float(v) for v in point]
        res = self._run(names.MOVE_TO, goal, self.t['move_to'])
        posx = list(res.reached_posx)
        if not all(math.isfinite(v) for v in posx):
            hold(f'{pose_name}: 도착 자세가 유효하지 않음 {posx}', pause=True)
        self.node.at_pose = (key, posx, self.io.settled_at)
        return posx

    def pick_place(self, tool, pick_from, place_to, place_id, pick_hook_id='', target=None, hang=None, hook_mm=None):
        """pick_from: HOOK / TABLE / HAND, place_to: TRAY / HOOK / HANG_VIEW
        target: 잡을 점 (TABLE: table_refine 손목 depth, HOOK: hook_refine 손목 depth), hook_mm: 걸 후크 위치 (HANG_VIEW)
        hang: LocateHang 응답 (HAND -> HOOK 일 때). 반환: PickPlace 결과 (HANG_VIEW 면 reached_posx 를 씀)"""
        # 실제 로봇은 실제 비전 정보로만 움직인다 (좌표뿐 아니라 후크 점유도 포함)
        self.node.at_pose = None
        self._wait_robot(holding=pick_from == 'HAND')
        robot = self.node.robot.summary()[0]
        if robot != Origin.FAKE.value and self.origins != {Origin.REAL.value}:
            hold(f'origin_mismatch: robot={robot} vision={sorted(self.origins)}')
        goal = PickPlace.Goal(job_id=self.job.job_id, tool_id=tool, pick_from=pick_from,
                              pick_hook_id=pick_hook_id, place_to=place_to, place_id=place_id)
        if target is not None:
            goal.has_target, goal.target = True, target
        else:
            goal.target = GraspTarget()
        if hang is not None:
            goal.has_hang, goal.ring_mm, goal.pin_mm = True, list(hang.ring_mm), list(hang.pin_mm)
        if hook_mm is not None:
            goal.hook_mm = [float(v) for v in hook_mm]
        try:
            return self._run(names.PICK_PLACE, goal, self.t['pick_place'])
        except TaskEnd as e:
            if e.pause:                    # 공구가 그리퍼에 있거나 떨어졌을 수 있음
                self.world.set_tool(tool, ToolLocation.UNKNOWN)
            raise

    def handoff_action(self, goal, holding=False):
        self.node.at_pose = None
        self._wait_robot(holding=holding)
        origin = self.node.robot.summary()[0]
        if ((self.node.mode == 'real' and origin != Origin.REAL.value)
                or (origin != Origin.FAKE.value and self.origins != {Origin.REAL.value})):
            hold(f'origin_mismatch: robot={origin} vision={sorted(self.origins)}')
        retry_code = ErrorCode.HANDOFF_RETRY_READY if goal.phase == goal.TRANSFER else None
        return self._run(names.HANDOFF, goal, self.t['pick_place'], return_failure=retry_code)

    def _run(self, name, goal, timeout, *, return_failure=None):
        def feedback(msg):
            fb = msg.feedback
            if getattr(fb, 'log_msg', ''):
                self.event(f'{fb.stage} {fb.progress}% {fb.log_msg}', stage=fb.stage)
        try:
            res = self.io.run(name, goal, timeout, feedback, self.aborted)
        except CallError as e:
            hold(f'{name}: {e}', e.motion)
        if not res.success and (return_failure is None or res.error_code != return_failure):
            stage = getattr(res, 'failed_stage', '')
            # 움직이기 전(설정·좌표 검사)에 실패했으면 공구·로봇은 그대로다 -> 멈추지 않고 이 작업만 끝낸다
            hold(f'{name}: {_code(res.error_code)} at {stage} {res.message}', pause=res.motion_started)
        return res


def _code(value):
    try:
        return ErrorCode(value).name
    except ValueError:
        return f'code={value}'


def _finite(target):
    return all(math.isfinite(v) for v in (*target.point_mm, target.yaw_deg, target.confidence))
