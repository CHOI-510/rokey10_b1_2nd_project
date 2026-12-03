# STATUS: DONE | 관제 | 통신·검사 (교체하지 않음). 검출은 hand_detector.py, GPT 확인은 confirm_template.py
"""손 찾기 노드 (실험 기능): 관제가 준 사진 1장에서 작업자 손을 찾아 돌려준다.
카메라를 직접 열지 않고, 다른 노드를 부르지 않는다 (work_assembly 와 같은 방식). 로봇을 언제 움직일지는 관제가 정한다.
/work/hands/check: 관제 시작 점검용. API 를 부르지 않고 검출기·키·보정값만 본다."""
import os

import yaml
from ament_index_python.packages import get_package_share_directory
from rclpy.callback_groups import ReentrantCallbackGroup
from work_common import names
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.openai_client import LlmClient, LlmUnavailable
from work_common.types import Origin
from work_interfaces.srv import LocateHand, SelfCheck

from .confirm_template import Confirm        # <- 팀원 코드로 교체할 곳
from .hand_detector import HandDetector
from .hand_point import find_hand, load_table_maps


class HandsNode(WorkNode):
    def __init__(self):
        super().__init__('work_hands')
        with open(os.path.join(get_package_share_directory('work_hands'), 'config', 'hands.yaml'), encoding='utf-8') as f:
            self.hcfg = yaml.safe_load(f)
        self.detector = HandDetector(**self.hcfg.get('detector', {}))
        self.table_maps = load_table_maps(self.cfg)
        self.confirm = None
        if self.hcfg.get('llm_confirm'):
            lcfg = self.cfg.load('llm')
            self.llm = LlmClient(lcfg, timeout_s=lcfg['judge_timeout_s'])
            self.confirm = Confirm(self.llm)
        group = ReentrantCallbackGroup()
        self.create_service(LocateHand, names.LOCATE_HAND, self.on_locate, callback_group=group)
        self.create_service(SelfCheck, names.CHECK_HANDS, self.on_check, callback_group=group)
        self.event(f'hands ready (detector={self.detector.ready}, llm_confirm={self.confirm is not None}, '
                   f'좌표 카메라={list(self.table_maps)})', 'INFO' if self.detector.ready else 'WARN')

    def on_locate(self, req, res):
        res.origin, res.stamp = Origin.REAL.value, self.now_msg()
        if not self.detector.ready:
            res.error_code, res.reason = int(ErrorCode.NOT_IMPLEMENTED), self.detector.reason
            return res
        if req.view_id not in self.cfg.cameras or not req.image.data:
            res.error_code, res.reason = int(ErrorCode.INVALID_REQUEST), f'view={req.view_id!r}, 사진 {len(req.image.data)} bytes'
            return res
        try:
            r = find_hand(bytes(req.image.data), self.detector, self.hcfg['min_confidence'],
                          self.table_maps.get(req.view_id), self.confirm)
        except LlmUnavailable as e:
            res.error_code, res.reason = int(ErrorCode.LLM_UNAVAILABLE), str(e)
            self.event(f'손 확인 실패: {e}', 'WARN', 'HANDS', req.job_id)
            return res
        except ValueError as e:
            res.error_code, res.reason = int(ErrorCode.INTERNAL), str(e)
            self.event(f'손 찾기 실패: {e}', 'WARN', 'HANDS', req.job_id)
            return res
        res.success, res.error_code = True, int(ErrorCode.OK)
        res.found, res.palm_open, res.confidence = r.found, r.palm_open, float(r.confidence)
        res.pixel_uv = [float(x) for x in r.pixel_uv]
        res.has_point = r.point_mm is not None
        if res.has_point:
            res.point_mm = [float(x) for x in r.point_mm]
        res.reason = '; '.join([r.reason, *r.notes]).strip('; ')
        self.event(f'{req.view_id}: found={r.found} palm_open={r.palm_open} conf={r.confidence:.2f} '
                   f'point={list(res.point_mm) if res.has_point else None} {res.reason}', stage='HANDS', job_id=req.job_id)
        return res

    def on_check(self, _req, res):
        res.origin = Origin.REAL.value
        problems, warnings = [], []
        if not self.detector.ready:
            problems.append(self.detector.reason)
        if self.confirm is not None and not self.llm.ready:
            problems.append('llm_confirm 인데 OpenAI 를 쓸 수 없음 (.env 의 OPENAI_API_KEY 또는 openai 패키지)')
        if not self.table_maps:
            warnings.append('좌표를 낼 수 있는 고정 카메라가 없음 (cameras.yaml homography + table_z_mm)')
        res.success, res.problems, res.warnings = not problems, problems, warnings
        return res


    def destroy_node(self):
        self.detector.close()
        return super().destroy_node()


def main():
    run_node(HandsNode, threads=2)
