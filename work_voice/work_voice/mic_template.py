# STATUS: TEMPLATE | 음성 | 팀원 코드로 교체할 파일
"""마이크 -> 문장. 교체할 때는 voice_node.py 의 import 한 줄만 바꾼다."""


def listen(node):
    """별도 스레드에서 한 번 불린다. wakeword -> 녹음 -> STT -> node.send_text(문장) 을 반복한다.
    - 해석·실행·되묻기는 관제가 한다. node.question 이 있으면 되묻는 중이니 wakeword 없이 네/아니요를 받는다
    - TTS 중·직후에는 일반 명령만 무시하고, 정지 말(node.cfg.is_stop(문장))은 wakeword 없이도 항상 보낸다"""
    node.event('mic: wakeword/STT 미구현 (mic_template)', 'WARN')
