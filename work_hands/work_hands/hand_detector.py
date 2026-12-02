# STATUS: TEMPLATE | 손 찾기 | 팀원 코드로 채울 파일
"""사진(BGR) -> 손 하나. 채우면 hands_node 가 그대로 쓴다 (다른 파일은 고치지 않아도 된다).

지킬 것:
- HandDetector().ready : 검출할 수 있으면 True (모델 파일이 없거나 import 가 실패하면 False -> 노드가 NOT_IMPLEMENTED 로 답함)
- HandDetector().detect(bgr) -> Hand | None
    Hand(u, v, palm_open, confidence)  u, v = 손바닥 중심 픽셀 (사진 안), confidence 0~1, palm_open = 손바닥을 펴고 있음
    손이 없으면 None. 여러 개면 하나만 고른다 (예: 가장 큰 손, 작업대 건네기 자리에 가까운 손)
- 좌표 변환(픽셀 -> mm)은 하지 않는다. hand_point.py 가 cameras.yaml 보정값으로 한다
- 0.5초 안에 끝나게 (관제는 control.yaml timeouts_s.service 동안 기다린다)

예) MediaPipe Hands (pip install mediapipe):
    import mediapipe as mp
    self.hands = mp.solutions.hands.Hands(static_image_mode=True, max_num_hands=1, min_detection_confidence=0.5)
    r = self.hands.process(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    if not r.multi_hand_landmarks: return None
    lm = r.multi_hand_landmarks[0].landmark          # 0 손목, 5/9/13/17 손가락 뿌리, 8/12/16/20 손끝
    u, v = 손바닥 중심 = 0, 5, 9, 13, 17 번 평균 * (w, h)
    palm_open = 손끝 4개가 모두 손목에서 손가락 뿌리보다 멀다
    confidence = r.multi_handedness[0].classification[0].score
"""
from .hand_point import Hand  # noqa: F401  (채울 때 쓴다)


class HandDetector:
    def __init__(self):
        self.ready = False          # 구현하면 True

    def detect(self, bgr):
        raise NotImplementedError('hand_detector.py 를 채워야 함')
