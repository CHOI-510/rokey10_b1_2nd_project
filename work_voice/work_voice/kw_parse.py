# STATUS: DONE | 음성 | 키워드 명령 해석 (LLM 전에 먼저 시도)
"""키워드 기반 명령 해석. ROS 의존 없음.
확신도: 1.0 정지·네/아니요, 0.9 명령 하나만 걸림, 0.5 공구 이름만, 0.3 여러 명령이 걸리거나 부정·조건문"""
from work_common.config import compact


def _has(text, words):
    return any(compact(w) in text for w in words)


def is_hedged(text, vcfg):
    return _has(compact(text), vcfg['hedges'])


def parse(text, cfg, step_tool=''):
    """반환: (command, item_id, confidence). step_tool: 지금 조립 단계에 필요한 공구."""
    vcfg, t = cfg.load('voice'), compact(text)
    if cfg.is_stop(text):
        return 'STOP', '', 1.0
    for cmd, words in vcfg['answers'].items():
        if t in [compact(w) for w in words]:
            return cmd, '', 1.0

    names = [(compact(n), tid) for tid, d in cfg.tools.items() for n in d.get('names_ko', [])]
    tool, rest = '', t
    for name, tid in sorted(names, key=lambda x: -len(x[0])):     # '몽키스패너' 를 '스패너' 보다 먼저
        if name in rest:
            tool, rest = tool or tid, rest.replace(name, '|')
    asks = _has(rest, vcfg['keywords']['REQUEST_TOOL'])
    if not tool and asks and _has(rest, vcfg['next_tool']):
        if not step_tool:
            return '', '', 0.0
        tool = step_tool
        for word in vcfg['next_tool']:
            rest = rest.replace(compact(word), '|')

    words = [(compact(k), cmd) for cmd, ks in vcfg['keywords'].items() if cmd != 'STOP' for k in ks]
    found = []
    for word, cmd in sorted(words, key=lambda x: -len(x[0])):     # '다시 시작' 을 '시작' 보다 먼저
        if word in rest:
            rest = rest.replace(word, '|')
            if cmd not in found and (cmd != 'REQUEST_TOOL' or tool):
                found.append(cmd)
    if not found:
        return ('REQUEST_TOOL', tool, 0.5) if tool else ('', '', 0.0)
    if len(found) == 1 and not is_hedged(text, vcfg):
        return found[0], tool, 0.9
    return found[0], tool, 0.3
