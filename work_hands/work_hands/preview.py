"""손 랜드마크 오버레이와 로컬 OpenCV 확인 창."""
import os
import warnings

import cv2
import numpy as np


CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
)


def draw_hand(bgr, hand, landmarks=None):
    side = getattr(hand, 'handedness', 'Unknown')
    color = {'Left': (255, 160, 0), 'Right': (0, 255, 0)}.get(side, (0, 200, 255))
    label_pos = (max(0, int(hand.u) - 80), max(50, int(hand.v) - 20))
    if landmarks is not None:
        height, width = bgr.shape[:2]
        points = np.rint(landmarks).astype(int)
        points[:, 0] = np.clip(points[:, 0], 0, width - 1)
        points[:, 1] = np.clip(points[:, 1], 0, height - 1)
        for start, end in CONNECTIONS:
            cv2.line(bgr, tuple(points[start]), tuple(points[end]), color, 2)
        for point in points:
            cv2.circle(bgr, tuple(point), 3, (255, 0, 255), -1)
        cv2.rectangle(bgr, tuple(points.min(axis=0)), tuple(points.max(axis=0)), color, 2)
        label_pos = (int(points[:, 0].min()), max(50, int(points[:, 1].min()) - 10))
    cv2.circle(bgr, (int(round(hand.u)), int(round(hand.v))), 12, color, 3)
    label = f'{side} open={hand.palm_open} score={hand.confidence:.2f}'
    text_width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, .55, 2)[0][0]
    label_pos = (max(0, min(label_pos[0], bgr.shape[1] - text_width - 4)),
                 min(label_pos[1], bgr.shape[0] - 4))
    cv2.putText(bgr, label, label_pos, cv2.FONT_HERSHEY_SIMPLEX, .55, color, 2)


class PreviewWindow:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.opened = False
        self.title = 'work_hands - Hand Detection (Q / ESC to quit)'
        self.reason = ''
        # Qt 기반 OpenCV 는 디스플레이가 없으면 예외 대신 프로세스를 종료할 수 있다.
        if enabled and not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
            self.enabled = False
            self.reason = '화면 환경이 없어 OpenCV 창을 열 수 없음. 로컬 데스크톱 터미널에서 실행하세요.'

    def show(self, image):
        if not self.enabled:
            return
        try:
            if not self.opened:
                cv2.namedWindow(self.title, cv2.WINDOW_NORMAL)
                self.opened = True
            cv2.imshow(self.title, image)
        except cv2.error as exc:
            self.enabled = False
            self.opened = False
            self.reason = f'OpenCV 창을 열 수 없음: {exc}'
            warnings.warn(self.reason, RuntimeWarning)

    def status(self, view, status):
        if not self.enabled:
            return
        image = np.zeros((480, 800, 3), dtype=np.uint8)
        labels = {'waiting': 'WAITING FOR CAMERA', 'stale': 'STALE FRAME / CHECK CAMERA CLOCK',
                  'error': 'DETECTION ERROR / CHECK TERMINAL'}
        cv2.putText(image, f'{view}: {labels.get(status, status)}', (20, 60),
                    cv2.FONT_HERSHEY_SIMPLEX, .65, (0, 200, 255), 2)
        self.show(image)

    def poll(self):
        if self.opened:
            key = cv2.waitKey(1) & 0xff
            if key in (27, ord('q')) or cv2.getWindowProperty(self.title, cv2.WND_PROP_VISIBLE) < 1:
                raise KeyboardInterrupt

    def close(self):
        if self.opened:
            cv2.destroyWindow(self.title)
            self.opened = False
