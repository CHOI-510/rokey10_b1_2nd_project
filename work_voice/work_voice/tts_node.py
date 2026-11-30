# STATUS: DONE | 관제 | 통신 (교체하지 않음). TTS 는 tts_template.py
"""/work/announce 를 말로."""
from std_msgs.msg import String
from work_common import names
from work_common.node_base import WorkNode, run_node
from work_common.qos import EVENT_QOS

from .tts_template import Speaker            # <- 팀원 코드로 교체할 곳


class TtsNode(WorkNode):
    def __init__(self):
        super().__init__('work_tts')
        self.speaker = Speaker(self)
        self.create_subscription(String, names.ANNOUNCE, self.on_announce, EVENT_QOS)

    def on_announce(self, msg):
        try:
            self.speaker.say(msg.data)
        except Exception as e:                # 재생에 실패해도 다음 안내는 계속한다
            self.event(f'TTS 실패: {e!r}', 'ERROR', 'TTS')


def main():
    run_node(TtsNode)
