# STATUS: DONE | 관제 | 판단 결과 형식과 검사 (교체하지 않음)
"""판단 코드(judge_template.py 또는 팀원 코드)가 돌려주는 형식. 이상한 값은 통과시키지 않는다."""
from dataclasses import dataclass

from work_common.recipe import step_ids
from work_common.types import Verdict


@dataclass
class Judgement:
    verdict: str          # PASS / FAIL / UNSURE
    advice: str = ''      # 작업자에게 할 말 (1~2문장)
    confidence: float = 0.0


def check_result(j, min_confidence):
    """형식이 틀리면 ValueError. 확신이 부족한 PASS 는 UNSURE 로 바꾼다."""
    verdict, confidence = Verdict(j.verdict), float(j.confidence)
    if not 0.0 <= confidence <= 1.0:          # NaN 도 여기서 걸린다
        raise ValueError(f'confidence={confidence}')
    if verdict == Verdict.PASS and confidence < min_confidence:
        verdict = Verdict.UNSURE
    return Judgement(verdict.value, str(j.advice or '')[:200], confidence)


def check_criteria(criteria, recipe):
    """recipe.yaml 과 제품·단계 ID 가 맞는지. 안 맞으면 ValueError."""
    if criteria['product'] != recipe['product']:
        raise ValueError(f"제품이 다름: criteria={criteria['product']} recipe={recipe['product']}")
    missing = [i for i in step_ids(recipe) if not criteria['steps'].get(i, {}).get('criteria')]
    if missing:
        raise ValueError(f'criteria.yaml 에 확인 기준이 없는 단계: {missing}')
    if not 0.0 < criteria['min_confidence'] <= 1.0:
        raise ValueError('criteria.yaml min_confidence 는 0 초과 1 이하')
