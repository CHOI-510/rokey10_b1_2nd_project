import pytest
from work_common.config import Config
from work_voice.kw_parse import parse

CFG = Config()


@pytest.mark.parametrize('text, command, item', [
    ('야 드라이버 줘', 'REQUEST_TOOL', 'screwdriver'), ('몽키스패너 줘', 'REQUEST_TOOL', 'wrench'),
    ('스패너 줘', 'REQUEST_TOOL', 'spanner'), ('정리해 줘', 'TIDY', ''), ('다 했어', 'DONE', ''),
    ('조립 다 됐어', 'DONE', ''), ('다 끝냈어', 'DONE', ''), ('다시 시작해', 'RESUME', ''),
    ('드라이버 필요 없어', 'CANCEL', 'screwdriver'), ('조립 시작하자', 'START_ASSEMBLY', ''),
    ('다시 점검해', 'PREFLIGHT', ''), ('점검해 줘', 'PREFLIGHT', '')])
def test_clear(text, command, item):
    assert parse(text, CFG) == (command, item, 0.9)


@pytest.mark.parametrize('text', ['멈춰!', '스탑', '그만해', '잠깐만', '정지해 줘'])
def test_stop(text):
    assert parse(text, CFG)[0] == 'STOP'


@pytest.mark.parametrize('text', ['시작 전에 드라이버 줘', '정리하지 마', '망치 정리해 줘', '완료되면 정리해', '망치'])
def test_unclear(text):
    assert parse(text, CFG)[2] < 0.6


def test_next_tool_and_answers():
    assert parse('다음 거 줘', CFG, 'wrench') == ('REQUEST_TOOL', 'wrench', 0.9)
    assert parse('다음 거 줘', CFG)[0] == ''
    assert parse('다음 뭐 해?', CFG)[0] == 'NEXT_GUIDE'
    assert parse('네.', CFG)[0] == 'YES' and parse('아니요', CFG)[0] == 'NO'
    assert parse('네모난 거', CFG)[0] == ''
