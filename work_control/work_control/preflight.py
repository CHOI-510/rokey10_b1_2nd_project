# STATUS: DONE | 관제
"""시작 점검 (preflight). 로봇을 움직이지 않고, 유료 API 도 부르지 않는다.
관제가 켜질 때, 사람이 PREFLIGHT 를 누를 때, 점검 실패로 멈춘 뒤 RESUME 할 때 실행한다.

항목                필수   확인하는 것
robot              O     로봇 Action 서버, 이 관제 시작 뒤 측정한 RobotState(STOPPED + EMPTY, 안전 상태 정상.
                         실제 로봇은 안전 상태를 못 읽어도(UNKNOWN) FAIL),
                         로봇이 이 관제의 heartbeat 를 듣는지(control_id 왕복), 끝나지 않은 goal, 로봇 자체 점검
board_check        O     후크 확인 카메라 영상, 공구 모델, 후크 ROI (board.yaml 후크 전부)
table_scan         O     작업대 카메라 영상, 공구 모델, 좌표 보정값
hook_refine        -     손목 카메라 영상·depth·보정값 (없으면 타공판에서 꺼내지 못함)
table_refine       -     손목 카메라 영상·depth·보정값 (없으면 작업대에서 집지 못함: 꺼내기·정리 모두)
hang_check         -     손목 카메라 영상·depth·보정값, 걸기 모델(ring·pin) (없으면 정리(걸기)를 못 함)
assembly           -     조립 판단 서비스·자체 점검(API 키)·조립 사진 카메라. FAIL 이면 조립 시작을 막는다
voice              -     문장 해석 서비스 (없으면 버튼·CLI 만)
config             -     실제 로봇에 쓸 자세가 비어 있는지, 위치가 없는 후크(board.yaml)
필수 항목이 하나라도 FAIL 이면 READY 가 되지 않는다. 필수가 아닌 FAIL 은 그 기능만 못 쓴다."""
from work_common import names
from work_common.types import SAFETY_HALT, Level, Origin, RobotGrip, RobotMotion
from work_interfaces.msg import PreflightItem
from work_interfaces.srv import CheckVision, SelfCheck

from .clients import CallError
from .robot_monitor import unknown_safety
from .startup import POINT_POSES

REQUIRED = ('robot', 'board_check', 'table_scan')
HANDOFF_ENDPOINTS = (names.CAPTURE_IMAGE, names.LOCATE_HAND_XY, names.LOCATE_HAND_DEPTH, names.HANDOFF)
REAL_HANDOFF_ENDPOINTS = (names.CAPTURE_IMAGE, names.LOCATE_HAND_XY, names.CAPTURE_HAND_FRAME,
                          names.LOCATE_PALM_MASK, names.MEASURE_HAND_FRAME, names.LOCATE_HAND_DEPTH, names.HANDOFF)


def missing_handoff(io, mode='fake'):
    endpoints = REAL_HANDOFF_ENDPOINTS if mode == 'real' else HANDOFF_ENDPOINTS
    return [name for name in endpoints if not io.ready(name)]


def item(name, problems=(), warnings=(), required=False):
    problems, warnings = [p for p in problems if p], [w for w in warnings if w]
    level = Level.FAIL if problems else Level.WARN if warnings else Level.OK
    return PreflightItem(name=name, level=level.value, required=required,
                         detail='; '.join([*problems, *warnings]) or 'OK')


def passed(items):
    """필수 항목이 모두 FAIL 이 아니면 True."""
    return not any(i.required and i.level == Level.FAIL.value for i in items)


def failed(items, name):
    return any(i.name == name and i.level == Level.FAIL.value for i in items)


def used_poses(cfg):
    """관제가 로봇에 보낼 수 있는 자세 이름 (실제 로봇이면 값이 있어야 함). 후크 앞·작업대 위 측정 자세는 로봇이 계산하므로 없다."""
    poses = set(cfg.control['fetch'].get('trays', ()))
    poses.update(v.get('pose') for v in cfg.control['views'].values())
    return sorted(p for p in poses if p and p not in POINT_POSES)


class Preflight:
    def __init__(self, node, abort=lambda: False):
        self.node, self.cfg, self.abort = node, node.cfg, abort
        self.t = node.cfg.control['timeouts_s']
        self.vision_origin = ''                # vision() 에서 채움 (실제 비전일 때만 보정값 경고)

    def _call(self, name, req):
        """서비스 응답 또는 (None, 이유)."""
        try:
            return self.node.io.call(name, req, self.t['service'], self.abort), ''
        except CallError as e:
            return None, f'{name} 응답 없음 ({e.code.name})'

    @staticmethod
    def _reported(res, part):
        """자체 점검 응답의 문제 목록. success=False 인데 목록이 비었으면(점검 코드 예외 등) 그것도 문제다."""
        problems = list(res.problems)
        if not res.success and not problems:
            problems.append(f'{part} 자체 점검 실패 (이유 없음: 그 노드 로그 확인)')
        return problems

    def _missing_rois(self, view):
        """board.yaml 후크 중 cameras.yaml <view>.hook_rois 가 비어 있는 것 (관제 쪽 설정으로 이름을 알려 준다)"""
        rois = (self.cfg.cameras.get(view) or {}).get('hook_rois') or {}
        return [h for h in self.cfg.hooks if not rois.get(h)]

    def run(self):
        robot = self.robot()
        items = [robot, *self.vision(), self.voice(), self.config()]
        if self.node.handoff_enabled:
            missing = missing_handoff(self.node.io, self.node.mode)
            items.append(item('handoff', [f'연결 없음: {", ".join(missing)}'] if missing else []))
        return items

    # ---------------------------------------------------------------- 로봇
    def robot(self):
        node, problems, warnings = self.node, [], []
        for action in (names.MOVE_TO, names.PICK_PLACE):
            if not node.io.ready(action):
                problems.append(f'{action} Action 서버 없음')
        if node.io.pending():
            problems.append(f'끝나지 않은 로봇 동작: {", ".join(node.io.pending())}')
        msg, why = node.robot.read(node.io.settled_at)
        if msg is None:
            problems.append(why)
        else:
            if msg.motion == RobotMotion.UNKNOWN.value:
                problems.append('로봇 상태를 읽지 못함 (UNKNOWN: 로봇 연결·DsrMotion.state 확인)')
            elif msg.motion != RobotMotion.STOPPED.value:
                problems.append(f'로봇이 멈춰 있지 않음 ({msg.motion})')
            if msg.grip != RobotGrip.EMPTY.value:
                problems.append(f'그리퍼가 비어 있지 않음 ({msg.grip})')
            if msg.safety in SAFETY_HALT:
                problems.append(f'로봇 {msg.safety} ({msg.safety_detail}) - 펜던트에서 확인')
            elif unknown_safety(msg):
                problems.append(f'로봇 안전 상태를 읽지 못함 ({msg.safety or "비어 있음"}: DsrMotion.safety 확인)')
            if msg.control_id != node.control_id:
                problems.append('로봇이 이 관제의 신호를 듣지 못함 (heartbeat 왕복 실패)')
            if node.mode == 'real' and msg.origin != Origin.REAL.value:
                problems.append(f'real 모드인데 로봇이 {msg.origin}')
        res, why = self._call(names.CHECK_ROBOT, SelfCheck.Request())
        if res is None:
            problems.append(why)
        else:
            problems += self._reported(res, '로봇')
            warnings += list(res.warnings)
        return item('robot', problems, warnings, required=True)

    # ---------------------------------------------------------------- 카메라·비전
    def vision(self):
        views = self.cfg.control['views']
        processes = ['board_check', 'table_scan', 'hook_refine', 'table_refine', 'hang_check']
        cams = sorted({views[p]['view'] for p in processes} | {views['assembly']['view']})
        res, why = self._call(names.CHECK_VISION, CheckVision.Request(view_ids=cams))
        self.vision_origin = res.origin if res is not None else ''
        checks = {v.view_id: v for v in res.views} if res is not None else {}
        real_needed = self.node.mode == 'real' and res is not None and res.origin != Origin.REAL.value
        out = []
        for process in processes:
            view, problems, notes = views[process]['view'], [], []
            v = checks.get(view)
            if res is None:
                problems.append(why)
            elif not res.success:
                problems.append(f'비전 자체 점검 실패 ({res.reason or res.error_code})')
            elif v is None or not v.frame_ok:
                problems.append(f'{view} 영상 없음 {v.detail if v else ""}'.strip())
            else:
                if process == 'hang_check' and not res.hang_model_ready:
                    problems.append('걸기 모델이 올라오지 않음 (hang_model)')
                if process != 'hang_check' and not res.model_ready:
                    problems.append('공구 모델이 올라오지 않음 (tool_model)')
                if process == 'board_check' and v.hook_rois < len(self.cfg.hooks):
                    missing = self._missing_rois(view)
                    problems.append(f'cameras.yaml {view}.hook_rois {v.hook_rois}/{len(self.cfg.hooks)}개'
                                    + (f' (빠진 후크: {", ".join(missing)})' if missing else ''))
                if process != 'board_check' and not v.calibrated:
                    problems.append(f'{view} 좌표 보정값 없음')
                if process != 'board_check' and not v.depth_ok:
                    problems.append(f'{view} depth 없음 ({v.detail})')
            if real_needed:
                problems.append(f'real 모드인데 비전이 {res.origin}')
            required = process in REQUIRED
            out.append(item(process, problems if required else [],
                            notes if required else [f'{p} -> 이 과정은 쓸 수 없음' for p in problems],
                            required=required))
        out.append(self.assembly(res, checks.get(views['assembly']['view']), why))
        return out

    def assembly(self, vision_res, cam, why):
        view, problems, warnings = self.cfg.control['views']['assembly']['view'], [], []
        if vision_res is None:
            problems.append(why)
        elif cam is None or not cam.frame_ok:
            problems.append(f'조립 사진 카메라({view}) 영상 없음')
        res, why = self._call(names.CHECK_ASSEMBLY, SelfCheck.Request())
        if res is None:
            problems.append(why)
        else:
            problems += self._reported(res, '조립 판단')
            warnings += list(res.warnings)
            if self.node.mode == 'real' and res.origin != Origin.REAL.value:
                problems.append(f'real 모드인데 조립 판단이 {res.origin}')
        return item('assembly', problems, warnings)

    # ---------------------------------------------------------------- 음성·설정
    def voice(self):
        ok = self.node.io.ready(names.PARSE_COMMAND)
        return item('voice', warnings=[] if ok else ['문장 해석 서비스 없음 (버튼·CLI 는 됨)'])

    def config(self):
        warnings, cfg = [], self.cfg
        robot = self.node.robot.summary()[0]
        if robot == Origin.REAL.value:
            empty = [p for p in used_poses(cfg) if cfg.poses.get(p) is None]
            if empty:
                warnings.append(f'비어 있는 자세(티칭 필요): {", ".join(empty)}')
        nopos = [h for h in cfg.hooks if not cfg.hook_pos(h)]
        if nopos:
            warnings.append(f'board.yaml 위치가 없어 꺼내기·걸기에 못 쓰는 후크: {", ".join(nopos)}')
        return item('config', warnings=warnings)
