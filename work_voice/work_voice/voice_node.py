# STATUS: DONE | 관제 | 통신·문장 해석 (교체하지 않음). 마이크(wakeword·STT)는 mic_template.py
"""음성 노드: 말 -> 문장 -> 관제. 해석 결과의 실행·되묻기·정지는 모두 관제가 한다.
  listen() (wakeword -> STT) -> send_text(문장) -> 관제 JobCommand(TEXT)
  관제 -> ParseCommand -> 해석 결과 (관제만 호출)
input_mode: none(해석 서비스만) | keyboard(터미널 입력) | mic(mic_template)
실행: ros2 run work_voice voice_node --ros-args -p input_mode:=keyboard"""
import threading

import rclpy
from rclpy.callback_groups import ReentrantCallbackGroup
from work_common import names
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.openai_client import LlmClient
from work_common.qos import STATUS_QOS
from work_common.types import Command
from work_interfaces.msg import ControlStatus
from work_interfaces.srv import JobCommand, ParseCommand

from .mic_template import listen             # <- 팀원 코드로 교체할 곳
from .parser import CommandParser


class VoiceNode(WorkNode):
    def __init__(self):
        super().__init__('work_voice')
        mode = self.declare_parameter('input_mode', 'none').value
        use_llm = self.declare_parameter('use_llm_in_fake', False).value or self.mode == 'real'
        self.parser = CommandParser(self.cfg, LlmClient(self.cfg.load('llm'), enabled=use_llm))
        self.question = ''                     # 관제가 되묻는 중이면 그 질문
        g = ReentrantCallbackGroup()
        self.job_cli = self.create_client(JobCommand, names.JOB_COMMAND, callback_group=g)
        self.create_service(ParseCommand, names.PARSE_COMMAND, self.on_parse, callback_group=g)
        self.create_subscription(ControlStatus, names.CONTROL_STATUS, self.on_status, STATUS_QOS)
        source = {'keyboard': self._keyboard, 'mic': self._mic}.get(mode)
        if source:
            threading.Thread(target=source, daemon=True).start()
        self.event(f'voice ready (input={mode}, llm={"on" if self.parser.llm.ready else "off"}, '
                   f'env={self.parser.llm.env_file or "없음"})')

    def _mic(self):
        try:
            listen(self)
        except Exception as e:
            self.event(f'마이크 입력이 멈춤: {e!r}', 'ERROR', 'VOICE')

    def _keyboard(self):
        print('문장을 입력하세요 (예: 드라이버 줘 / 정리해 / 다 했어):')
        while rclpy.ok():
            try:
                text = input('> ').strip()
            except EOFError:
                return
            if text:
                self.send_text(text)

    def send_text(self, text):
        """STT 결과(또는 키보드 입력)를 관제로 보낸다."""
        if not self.job_cli.wait_for_service(timeout_sec=2.0):
            self.event('work_control 없음', 'WARN', 'VOICE')
            return
        self.job_cli.call_async(JobCommand.Request(command=Command.TEXT.value, source='voice', text=text))

    def on_status(self, s):
        self.question = s.confirm_question
        tools = next((x.get('tools', []) for x in self.cfg.recipe['steps'] if x['id'] == s.step_id), [])
        self.parser.step_tool = tools[0] if len(tools) == 1 else ''
        self.parser.context = {
            'state': s.state, 'hold_reason': s.hold_reason,           # "다시 해 봐" -> 멈춰 있으면 RESUME
            'session': s.session, 'step': f'{s.step}/{s.total_steps}', 'step_id': s.step_id,
            'step_tools': tools, 'tools': {t.tool_id: t.location for t in s.tools}}

    def on_parse(self, req, res):
        p = self.parser.parse(req.text)
        res.success = bool(p['command'])
        res.error_code = int(ErrorCode.OK if res.success else ErrorCode.INVALID_COMMAND)
        res.command, res.item_id = p['command'], p['item_id']
        res.confidence, res.method, res.needs_confirmation = p['confidence'], p['method'], p['confirm']
        self.event(f'"{req.text}" -> {res.command} {res.item_id} ({res.method} {res.confidence:.2f}'
                   f'{", 되묻기" if res.needs_confirmation else ""})', stage='PARSE')
        return res


def main():
    run_node(VoiceNode, threads=3)
