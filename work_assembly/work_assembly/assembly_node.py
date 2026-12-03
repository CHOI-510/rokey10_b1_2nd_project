# STATUS: DONE | 관제 | 통신·검사 (교체하지 않음). 판단은 judge_template.py
"""조립 판단 노드: 관제가 준 사진 1장을 판단해서 돌려준다.
단계를 넘기거나 다른 노드를 부르지 않는다 (진행은 관제가 결정). 실패하면 success=False -> 관제가 통과시키지 않는다.
판단한 사진과 결과는 data_dir/judge 에 남긴다 (단계별 정확도, 특히 미완성을 PASS 로 본 횟수를 세기 위해).
/work/assembly/check: 관제 시작 점검. 요청을 보내지 않고 선택된 판정기의 준비 상태를 본다."""
import json
import os
import time
from pathlib import Path

import yaml
from ament_index_python.packages import get_package_share_directory
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup
from work_common import names
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.openai_client import LlmClient, LlmUnavailable
from work_common.types import Origin
from work_interfaces.srv import JudgeAssembly, SelfCheck

from .judge_template import Judge
from .judgement import check_criteria, check_result


class AssemblyNode(WorkNode):
    def __init__(self):
        super().__init__('work_assembly')
        share = get_package_share_directory('work_assembly')
        with open(os.path.join(share, 'config', 'criteria.yaml'), encoding='utf-8') as f:
            self.criteria = yaml.safe_load(f)
        check_criteria(self.criteria, self.cfg.recipe)
        self.backend = self.declare_parameter('judge_backend', 'smolvlm2').value
        model_path = self.declare_parameter('judge_model', '').value
        # SmolVLM2 supplies a stage label only. The ROS score is 0.0 when unavailable.
        self.min_confidence = 0.0 if self.backend == 'smolvlm2' else self.criteria['min_confidence']
        self.model_error = ''
        self.llm = self.judge = None
        if self.backend in ('smolvlm2', 'yolo'):
            try:
                from .assembly_models import SmolStageClassifier, StageAssemblyJudge, YoloStageClassifier

                if self.backend == 'smolvlm2':
                    weights = Path(model_path or '~/work_models/smolvlm2_v2').expanduser()
                    for filename in ('adapter_config.json', 'adapter_model.safetensors'):
                        if not (weights / filename).is_file():
                            raise FileNotFoundError(weights / filename)
                    classifier = SmolStageClassifier(weights)
                else:
                    weights = Path(model_path or '~/work_models/assembly_yolo11n.engine').expanduser()
                    if not weights.is_file():
                        raise FileNotFoundError(weights)
                    classifier = YoloStageClassifier(weights)
                self.judge = StageAssemblyJudge(classifier, self.cfg.recipe, self.min_confidence)
                self.event(f'assembly judge ready ({self.backend}: {weights})')
            except Exception as exc:
                self.model_error = f'{self.backend} 조립 모델 초기화 실패: {exc}'
                self.event(self.model_error, 'ERROR')
        elif self.backend == 'gpt4o':
            lcfg = self.cfg.load('llm')
            self.llm = LlmClient(lcfg, timeout_s=lcfg['judge_timeout_s'])
            self.judge = Judge(self.llm, self.criteria, os.path.join(share, 'references'))
            self.event(f'assembly judge (gpt4o, llm={"on" if self.llm.ready else "off"})')
        else:
            raise ValueError(f'Invalid judge_backend: {self.backend}')
        self.save_dir = os.path.join(os.path.expanduser(self.declare_parameter('data_dir', '~/work_data').value), 'judge')
        group = MutuallyExclusiveCallbackGroup()
        self.create_service(JudgeAssembly, names.JUDGE_ASSEMBLY, self.on_judge, callback_group=group)
        self.create_service(SelfCheck, names.CHECK_ASSEMBLY, self.on_check)

    def on_judge(self, req, res):
        res.origin = Origin.REAL.value
        if req.product != self.criteria['product'] or req.step_id not in self.criteria['steps'] or not req.image.data:
            res.error_code, res.reason = int(ErrorCode.INVALID_REQUEST), f'{req.product}/{req.step_id}'
            return res
        if self.judge is None:
            res.error_code, res.reason = int(ErrorCode.INTERNAL), self.model_error
            return res
        try:
            j = check_result(self.judge.judge(req.step_id, bytes(req.image.data)), self.min_confidence)
        except LlmUnavailable as e:
            res.error_code, res.reason = int(ErrorCode.LLM_UNAVAILABLE), str(e)
            self.event(f'{req.step_id}: {e}', 'WARN', 'JUDGE', req.job_id)
            return res
        except (AttributeError, KeyError, RuntimeError, TypeError, ValueError) as e:
            res.error_code, res.reason = int(ErrorCode.INTERNAL), f'{self.backend} 조립 판정 실패: {e!r}'
            self.event(f'{req.step_id}: {res.reason}', 'WARN', 'JUDGE', req.job_id)
            return res
        res.success, res.error_code = True, int(ErrorCode.OK)
        res.verdict, res.advice, res.confidence = j.verdict, j.advice, j.confidence
        confidence = 'N/A' if self.backend == 'smolvlm2' else f'{j.confidence:.2f}'
        self.event(f'{req.step_id} -> {j.verdict} ({self.backend}, confidence={confidence}) {j.advice}',
                   stage='JUDGE', job_id=req.job_id)
        self._save(req, j)
        return res

    def _save(self, req, j):
        """사진 + 결과 한 줄. 저장에 실패해도 판단 결과는 그대로 돌려준다."""
        try:
            os.makedirs(self.save_dir, exist_ok=True)
            name = f"{time.strftime('%Y%m%d_%H%M%S')}_{req.step_id}_{j.verdict}.jpg"
            with open(os.path.join(self.save_dir, name), 'wb') as f:
                f.write(bytes(req.image.data))
            row = dict(t=time.time(), job_id=req.job_id, product=req.product, step_id=req.step_id, verdict=j.verdict,
                       backend=self.backend, confidence=None if self.backend == 'smolvlm2' else round(j.confidence, 3),
                       advice=j.advice, photo=name, truth='')   # truth: 사람이 나중에 채움
            with open(os.path.join(self.save_dir, 'judgements.jsonl'), 'a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
        except OSError as e:
            self.event(f'판단 사진 저장 실패: {e!r}', 'WARN', 'JUDGE', req.job_id)

    def on_check(self, _req, res):
        res.origin = Origin.REAL.value
        if self.backend in ('smolvlm2', 'yolo'):
            res.success = self.judge is not None
            res.problems = [] if res.success else [self.model_error]
            return res
        problems = [] if self.llm.ready else ['OpenAI 를 쓸 수 없음 (.env 의 OPENAI_API_KEY 또는 openai 패키지)']
        no_refs = [i for i, s in self.criteria['steps'].items() if not s.get('references')]
        warnings = [f'정답 사진이 없는 단계: {", ".join(no_refs)}'] if no_refs else []
        res.success, res.problems, res.warnings = not problems, problems, warnings
        return res


def main():
    run_node(AssemblyNode, threads=2)
