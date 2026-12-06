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
    node = NS(backend='gpt4o', criteria=criteria, min_confidence=criteria['min_confidence'],
              judge=Judge(llm, criteria, str(tmp_path)), event=lambda *a, **k: None, _save=lambda *a: None)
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
    node = NS(backend='yolo', save_dir=str(tmp_path / 'judge'), event=lambda *a, **k: None)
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
    node = NS(backend='yolo', save_dir=str(tmp_path / 'file' / 'judge'), event=lambda *a, **k: warned.append(a[1]))
    AssemblyNode._save(node, JudgeAssembly.Request(step_id='step1'), Judgement('PASS', '', 0.9))
    assert warned == ['WARN']


def test_self_check_without_calling_api(criteria):
    pytest.importorskip('rclpy')
    from work_assembly.assembly_node import AssemblyNode
    from work_interfaces.srv import SelfCheck
    llm = Llm(AssertionError('점검은 API 를 부르지 않는다'))
    r = AssemblyNode.on_check(NS(backend="gpt4o", llm=llm, criteria=criteria), SelfCheck.Request(), SelfCheck.Response())
    assert r.success and r.warnings                                 # 정답 사진이 없는 단계 경고
    llm.ready = False
    assert not AssemblyNode.on_check(NS(backend="gpt4o", llm=llm, criteria=criteria), SelfCheck.Request(), SelfCheck.Response()).success

@pytest.mark.parametrize('observed, verdict', [(3, 'PASS'), (2, 'FAIL'), (4, 'UNSURE'), (None, 'UNSURE')])
@pytest.mark.parametrize('backend, score', [('yolo', 0.91), ('smolvlm2', None)])
def test_local_service_maps_recipe_stage(criteria, observed, verdict, backend, score):
    import cv2
    import numpy as np
    from work_assembly.assembly_models import StageAssemblyJudge
    from work_assembly.assembly_node import AssemblyNode
    from work_interfaces.srv import JudgeAssembly

    classifier = NS(predict=lambda image, min_score, min_margin: (observed, score, 0.5))
    min_confidence = criteria['min_confidence'] if backend == 'yolo' else 0.0
    judge = StageAssemblyJudge(classifier, Config().recipe, min_confidence)
    node = NS(backend=backend, criteria=criteria, min_confidence=min_confidence, judge=judge,
              event=lambda *a, **kw: None, _save=lambda *a: None)
    req = JudgeAssembly.Request(product='assembly_kit', step_id='step2')
    req.image.data = cv2.imencode('.jpg', np.zeros((10, 10, 3), dtype=np.uint8))[1].tobytes()
    response = AssemblyNode.on_judge(node, req, JudgeAssembly.Response())
    assert response.success and response.verdict == verdict and response.origin == 'REAL'
    assert response.confidence == pytest.approx(score if score is not None else 0.0)


@pytest.mark.parametrize('backend', ['smolvlm2', 'yolo'])
def test_unavailable_local_model_is_reported_in_self_check(backend):
    from work_assembly.assembly_node import AssemblyNode
    from work_interfaces.srv import SelfCheck

    node = NS(backend=backend, judge=None, model_error='model unavailable')
    response = AssemblyNode.on_check(node, SelfCheck.Request(), SelfCheck.Response())
    assert not response.success and response.problems == ['model unavailable']


@pytest.mark.parametrize('available', [True, False])
def test_default_smol_judge_never_constructs_openai_client(tmp_path, monkeypatch, available):
    import cv2
    import numpy as np
    import rclpy
    from work_assembly import assembly_models, assembly_node
    from work_interfaces.srv import JudgeAssembly, SelfCheck

    loaded = []

    def load_adapter(path):
        loaded.append(path)
        return NS(predict=lambda image, min_score, min_margin: (3, None, None))

    def unexpected_openai(*args, **kwargs):
        pytest.fail('SmolVLM2 mode must not construct an OpenAI client')

    adapter = tmp_path / 'work_models' / 'smolvlm2_v2'
    if available:
        adapter.mkdir(parents=True)
        (adapter / 'adapter_config.json').touch()
        (adapter / 'adapter_model.safetensors').touch()
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(assembly_models, 'SmolStageClassifier', load_adapter)
    monkeypatch.setattr(assembly_node, 'LlmClient', unexpected_openai)
    rclpy.init(args=[])
    try:
        node = assembly_node.AssemblyNode()
        try:
            req = JudgeAssembly.Request(product='assembly_kit', step_id='step2')
            req.image.data = cv2.imencode('.jpg', np.zeros((10, 10, 3), dtype=np.uint8))[1].tobytes()
            check = node.on_check(SelfCheck.Request(), SelfCheck.Response())
            reply = node.on_judge(req, JudgeAssembly.Response())
            assert check.success is available and reply.success is available
            if available:
                assert loaded == [adapter]
                assert reply.verdict == 'PASS' and reply.confidence == 0.0
            else:
                assert not loaded and reply.verdict != 'PASS'
                assert 'adapter_config.json' in check.problems[0] and reply.reason == check.problems[0]
        finally:
            node.destroy_node()
    finally:
        rclpy.shutdown()


@pytest.mark.parametrize('weights, cuda_available, device', [
    ('model.engine', False, 0), ('model.pt', False, 'cpu'), ('model.pt', True, 0),
])
def test_yolo_selects_device_by_model(weights, cuda_available, device, monkeypatch):
    import sys
    import numpy as np
    from work_assembly.assembly_models import YoloStageClassifier

    model = NS(names={i: str(i + 1) for i in range(5)})
    calls = []

    def predict(image, **kwargs):
        calls.append(kwargs['device'])
        return [NS(names=model.names, probs=NS(data=NS(cpu=lambda: NS(
            numpy=lambda: np.array([0.01, 0.01, 0.95, 0.02, 0.01])))))]

    model.predict = predict
    monkeypatch.setitem(sys.modules, 'torch', NS(cuda=NS(is_available=lambda: cuda_available)))
    monkeypatch.setitem(sys.modules, 'ultralytics', NS(YOLO=lambda *a, **kw: model))
    classifier = YoloStageClassifier(weights)
    assert classifier.predict(np.zeros((20, 10, 3), dtype=np.uint8), 0.7, 0.04)[0] == 3
    assert calls == ([device, device] if weights.endswith('.engine') else [device])
