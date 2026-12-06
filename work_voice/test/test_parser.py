from work_common.config import Config
from work_voice.parser import CommandParser


class FakeLlm:
    def __init__(self, out):
        self.out, self.calls = out, 0

    @property
    def ready(self):
        return True

    def json(self, *a, **k):
        self.calls += 1
        return self.out


def test_keyword_fast_path_skips_llm():
    llm = FakeLlm({'command': 'TIDY', 'item_id': '', 'confidence': 0.9})
    p = CommandParser(Config(), llm)
    r = p.parse('드라이버 줘')
    assert (r['command'], r['item_id'], r['method']) == ('REQUEST_TOOL', 'screwdriver', 'KEYWORD')
    assert llm.calls == 0
    assert p.parse('멈춰')['command'] == 'STOP' and llm.calls == 0


def test_home_and_release_keywords_and_negatives():
    p = CommandParser(Config(), FakeLlm({'command': 'HOME', 'item_id': '', 'confidence': 0.9}))
    assert p.parse('홈으로 가')['command'] == 'HOME' and p.parse('홈으로 가')['method'] == 'KEYWORD'
    assert p.parse('그리퍼 열어')['command'] == 'RELEASE_GRIPPER'
    assert p.parse('홈으로 가지 마')['command'] == ''               # 부정문은 명령으로 보지 않는다
    assert p.parse('그리퍼 열지 마')['command'] == ''


def test_ambiguous_goes_to_llm_and_is_validated():
    p = CommandParser(Config(), FakeLlm({'command': 'REQUEST_TOOL', 'item_id': '드라이버', 'confidence': 0.8}))
    r = p.parse('이거 조일 거 하나만')
    assert (r['command'], r['item_id'], r['method']) == ('REQUEST_TOOL', 'screwdriver', 'LLM')
    assert not r['confirm']
    low = CommandParser(Config(), FakeLlm({'command': 'TIDY', 'item_id': '', 'confidence': 0.1}))
    assert low.parse('음 그거 좀')['confirm']
    hedged = CommandParser(Config(), FakeLlm({'command': 'TIDY', 'item_id': '', 'confidence': 1.0}))
    assert hedged.parse('정리하지 마')['confirm']
    bad = CommandParser(Config(), FakeLlm({'command': 'DANCE', 'item_id': '', 'confidence': 1.0}))
    assert bad.parse('춤춰')['command'] == ''
