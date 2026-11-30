# STATUS: TEMPLATE | 음성 | 팀원 코드로 교체할 파일
"""문장 -> 소리. 교체할 때는 tts_node.py 의 import 한 줄만 바꾼다."""


class Speaker:
    def __init__(self, node):
        self.node = node

    def say(self, text):
        """TODO(음성 담당): TTS 재생. 지금은 콘솔 출력만 한다."""
        self.node.get_logger().info(f'🔊 {text}')
