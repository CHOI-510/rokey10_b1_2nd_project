# STATUS: DONE | 음성 | 명령 해석 (키워드 먼저, 애매하면 LLM)
"""문장 -> 명령. ROS 의존 없음. 관제만 ParseCommand 로 부르고, 실행·되묻기는 관제가 한다.
1) 키워드로 확실하면 바로 반환
2) 애매하면 LLM 에 현재 상황과 함께 묻는다 (결과는 허용된 명령·공구만)
3) 확신이 낮거나 부정·조건문이면 confirm=True -> 관제가 되묻는다"""
from work_common.openai_client import LlmUnavailable
from work_common.types import Command

from . import kw_parse

PARSE_PROMPT = """너는 협동로봇 작업 보조 시스템의 명령 해석기다.
작업자 발화를 아래 JSON 하나로만 답하라.
{{"command": <{commands} 중 하나 또는 "">, "item_id": <{tools} 중 하나 또는 "">, "confidence": 0~1}}
공구 별칭: {aliases}
현재 상황: {context}
간접 표현도 해석하라. 예) "이거 조일 거 줘" -> screwdriver, "두드릴 거" -> hammer.
HOME 은 로봇 팔을 홈(대기) 위치로 보내 달라는 요청, RELEASE_GRIPPER 는 그리퍼(집게)를 열어 달라는 요청이다.
하지 말라는 말, 나중에 하라는 말이면 command 를 "" 로 하라."""

FAST_PATH_MIN = 0.9
MOTION_COMMANDS = (Command.HOME.value, Command.RELEASE_GRIPPER.value)   # 로봇을 바로 움직이는 명령
LLM_COMMANDS = [c.value for c in Command 
                if c not in (Command.TEXT, Command.YES, Command.NO, Command.CONFIRM_STEP)]


class CommandParser:
    def __init__(self, cfg, llm):
        self.cfg, self.llm = cfg, llm
        self.min_conf = cfg.load('llm')['min_confidence']
        self.context, self.step_tool = {}, ''

    def parse(self, text):
        """반환: dict(command, item_id, confidence, method, confirm)"""
        cmd, item, conf = kw_parse.parse(text, self.cfg, self.step_tool)
        method = 'KEYWORD'
        if conf < FAST_PATH_MIN and self.llm.ready:
            try:
                cmd, item, conf = self._ask_llm(text)
                method = 'LLM'
            except (LlmUnavailable, AttributeError, ValueError, TypeError):
                pass                           # 키워드 결과를 그대로 쓴다 (확신이 낮으므로 되묻는다)
        hedged = kw_parse.is_hedged(text, self.cfg.load('voice'))
        if cmd in MOTION_COMMANDS and hedged:      # "홈으로 가지 마" 를 되묻지 않고 아예 명령으로 보지 않는다
            cmd, item, conf = '', '', 0.0
        confirm = bool(cmd) and cmd != 'STOP' and (conf < self.min_conf or hedged)
        return {'command': cmd, 'item_id': item, 'confidence': float(conf), 'method': method, 'confirm': confirm}

    def _ask_llm(self, text):
        tools = self.cfg.tools
        out = self.llm.json(PARSE_PROMPT.format(
            commands=LLM_COMMANDS, tools=list(tools),
            aliases={k: v.get('names_ko', []) for k, v in tools.items()},
            context=self.context or '알 수 없음'), text, max_tokens=60)
        cmd = out.get('command', '')
        return (cmd if cmd in LLM_COMMANDS else '', self.cfg.tool_by_word(str(out.get('item_id') or '')),
                float(out.get('confidence', 0)))
