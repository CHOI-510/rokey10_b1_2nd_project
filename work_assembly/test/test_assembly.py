import os
from types import SimpleNamespace as NS

import pytest
import yaml
from work_assembly.judgement import Judgement, check_criteria, check_result
from work_common.config import Config
from work_common.openai_client import LlmUnavailable

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


@pytest.fixture
def criteria():
    with open(os.path.join(ROOT, 'config', 'criteria.yaml'), encoding='utf-8') as f:
        return yaml.safe_load(f)


def test_criteria_matches_recipe(criteria):
    recipe = Config().recipe
    check_criteria(criteria, recipe)
    stages = [recipe['start']] + recipe['steps']                       # 조립 상태 모델 1~5단계와 같은 번호
    assert [st['stage'] for st in stages] == [criteria['steps'][st['id']]['stage'] for st in stages] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize('change', [
    lambda c: c.update(product='other'), lambda c: c['steps'].pop('step2'),
    lambda c: c['steps']['start'].update(criteria=''), lambda c: c.update(min_confidence=0)])
def test_wrong_criteria_stops_the_node(criteria, change):
    change(criteria)
    with pytest.raises(ValueError):
        check_criteria(criteria, Config().recipe)


@pytest.mark.parametrize('verdict, conf, expected', [
    ('PASS', 0.9, 'PASS'), ('PASS', 0.5, 'UNSURE'), ('FAIL', 0.1, 'FAIL'), ('UNSURE', 0.9, 'UNSURE')])
def test_low_confidence_pass_is_unsure(verdict, conf, expected):
    assert check_result(Judgement(verdict, '말', conf), 0.7).verdict == expected


@pytest.mark.parametrize('verdict, conf', [
    ('OK', 0.9), ('pass', 0.9), (True, 0.9), (None, 0.9), ('PASS', float('nan')), ('PASS', 1.5), ('PASS', '높음')])
def test_malformed_result_is_rejected(verdict, conf):
    with pytest.raises(ValueError):
        check_result(Judgement(verdict, '', conf), 0.7)


class Llm:
    ready = True

    def __init__(self, out):
        self.out, self.images = out, None

    def json(self, system, user, images=(), max_tokens=300):
        self.images = images
        if isinstance(self.out, Exception):
            raise self.out
        return self.out


def service(criteria, out, tmp_path, data=b'photo', step_id='step1'):
    pytest.importorskip('rclpy')
    from work_assembly.assembly_node import AssemblyNode, Judge
    from work_interfaces.srv import JudgeAssembly
    (tmp_path / 'ok.jpg').write_bytes(b'reference')
    criteria['steps']['step1']['references'] = [{'file': 'ok.jpg', 'label': '정답'}]
    llm = Llm(out)
    node = NS(criteria=criteria, judge=Judge(llm, criteria, str(tmp_path)), event=lambda *a, **k: None,
              _save=lambda *a: None)
    req = JudgeAssembly.Request(product='assembly_kit', step_id=step_id)
    req.image.data = data
    return AssemblyNode.on_judge(node, req, JudgeAssembly.Response()), llm


def test_connected_judge_sends_reference_then_photo(criteria, tmp_path):
    """assembly_node 에 연결된 Judge (template 또는 팀원 코드)"""
    res, llm = service(criteria, {'verdict': 'PASS', 'advice': '', 'confidence': 0.95}, tmp_path)
    assert res.success and res.verdict == 'PASS' and res.origin == 'REAL'
    assert llm.images[-1][1] == b'photo' and b'reference' in [jpeg for _, jpeg in llm.images[:-1]]


@pytest.mark.parametrize('out', [
    LlmUnavailable('timeout'), {}, [], {'verdict': 'PASS'}, {'verdict': 'YES', 'confidence': 1.0},
    {'verdict': 'PASS', 'confidence': None}, {'verdict': ['PASS'], 'confidence': 1.0}])
def test_failed_judgement_never_passes(criteria, tmp_path, out):
    res, _ = service(criteria, out, tmp_path)
    assert not res.success and res.verdict != 'PASS' and res.error_code != 0


@pytest.mark.parametrize('kw', [{'data': b''}, {'step_id': 'step9'}])
def test_bad_request_does_not_call_api(criteria, tmp_path, kw):
    res, llm = service(criteria, {'verdict': 'PASS', 'confidence': 1.0}, tmp_path, **kw)
    assert not res.success and llm.images is None


def test_missing_reference_photo_is_found_at_startup(criteria, tmp_path):
    pytest.importorskip('rclpy')
    from work_assembly.assembly_node import Judge
    criteria['steps']['step1']['references'] = [{'file': 'none.jpg', 'label': '정답'}]
    with pytest.raises(OSError):
        Judge(Llm({}), criteria, str(tmp_path))


# ---------------- 판단 사진 기록 · 시작 점검
def test_judgement_photo_and_row_are_saved(criteria, tmp_path):
    pytest.importorskip('rclpy')
    import json
    from work_assembly.assembly_node import AssemblyNode
    from work_interfaces.srv import JudgeAssembly
    node = NS(save_dir=str(tmp_path / 'judge'), event=lambda *a, **k: None)
    req = JudgeAssembly.Request(job_id='J1', product='assembly_kit', step_id='step1')
    req.image.data = b'photo'
    AssemblyNode._save(node, req, Judgement('FAIL', '덜 끼워짐', 0.8))
    photos = list((tmp_path / 'judge').glob('*_step1_FAIL.jpg'))
    row = json.loads((tmp_path / 'judge' / 'judgements.jsonl').read_text(encoding='utf-8'))
    assert len(photos) == 1 and photos[0].read_bytes() == b'photo'
    assert row['verdict'] == 'FAIL' and row['photo'] == photos[0].name and row['truth'] == ''


def test_save_failure_only_warns(criteria, tmp_path):
    pytest.importorskip('rclpy')
    from work_assembly.assembly_node import AssemblyNode
    from work_interfaces.srv import JudgeAssembly
    (tmp_path / 'file').write_text('x')
    warned = []
    node = NS(save_dir=str(tmp_path / 'file' / 'judge'), event=lambda *a, **k: warned.append(a[1]))
    AssemblyNode._save(node, JudgeAssembly.Request(step_id='step1'), Judgement('PASS', '', 0.9))
    assert warned == ['WARN']


def test_self_check_without_calling_api(criteria):
    pytest.importorskip('rclpy')
    from work_assembly.assembly_node import AssemblyNode
    from work_interfaces.srv import SelfCheck
    llm = Llm(AssertionError('점검은 API 를 부르지 않는다'))
    r = AssemblyNode.on_check(NS(llm=llm, criteria=criteria), SelfCheck.Request(), SelfCheck.Response())
    assert r.success and r.warnings                                 # 정답 사진이 없는 단계 경고
    llm.ready = False
    assert not AssemblyNode.on_check(NS(llm=llm, criteria=criteria), SelfCheck.Request(), SelfCheck.Response()).success
