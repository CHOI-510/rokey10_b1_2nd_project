# STATUS: DONE | 관제 | 통신·검사 (교체하지 않음). 판단은 judge_template.py
"""조립 판단 노드: 관제가 준 사진 1장을 판단해서 돌려준다.
단계를 넘기거나 다른 노드를 부르지 않는다 (진행은 관제가 결정). 실패하면 success=False -> 관제가 통과시키지 않는다."""
import os

import yaml
from ament_index_python.packages import get_package_share_directory
from rclpy.callback_groups import ReentrantCallbackGroup
from work_common import names
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.openai_client import LlmClient, LlmUnavailable
from work_common.types import Origin
from work_interfaces.srv import JudgeAssembly

from .judge_template import Judge            # <- 팀원 코드로 교체할 곳
from .judgement import check_criteria, check_result


class AssemblyNode(WorkNode):
    def __init__(self):
        super().__init__('work_assembly')
        share = get_package_share_directory('work_assembly')
        with open(os.path.join(share, 'config', 'criteria.yaml'), encoding='utf-8') as f:
            self.criteria = yaml.safe_load(f)
        check_criteria(self.criteria, self.cfg.recipe)
        lcfg = self.cfg.load('llm')
        llm = LlmClient(lcfg, timeout_s=lcfg['judge_timeout_s'])
        self.judge = Judge(llm, self.criteria, os.path.join(share, 'references'))
        self.create_service(JudgeAssembly, names.JUDGE_ASSEMBLY, self.on_judge,
                            callback_group=ReentrantCallbackGroup())
        self.event(f'assembly ready (llm={"on" if llm.ready else "off: 판단할 수 없음"}, '
                   f'steps={list(self.criteria["steps"])})', 'INFO' if llm.ready else 'WARN')

    def on_judge(self, req, res):
        res.origin = Origin.REAL.value
        if req.product != self.criteria['product'] or req.step_id not in self.criteria['steps'] or not req.image.data:
            res.error_code, res.reason = int(ErrorCode.INVALID_REQUEST), f'{req.product}/{req.step_id}'
            return res
        try:
            j = check_result(self.judge.judge(req.step_id, bytes(req.image.data)), self.criteria['min_confidence'])
        except LlmUnavailable as e:
            res.error_code, res.reason = int(ErrorCode.LLM_UNAVAILABLE), str(e)
            self.event(f'{req.step_id}: {e}', 'WARN', 'JUDGE', req.job_id)
            return res
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            res.error_code, res.reason = int(ErrorCode.INTERNAL), f'판단 결과 형식 오류: {e!r}'
            self.event(f'{req.step_id}: {res.reason}', 'WARN', 'JUDGE', req.job_id)
            return res
        res.success, res.error_code = True, int(ErrorCode.OK)
        res.verdict, res.advice, res.confidence = j.verdict, j.advice, j.confidence
        self.event(f'{req.step_id} -> {j.verdict} ({j.confidence:.2f}) {j.advice}', stage='JUDGE', job_id=req.job_id)
        return res


def main():
    run_node(AssemblyNode, threads=2)
