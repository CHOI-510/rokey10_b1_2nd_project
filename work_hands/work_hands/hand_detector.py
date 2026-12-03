"""OpenCV BGR 사진 -> MediaPipe 랜드마크 -> 가장 큰 손 하나.

MediaPipe Tasks IMAGE 모드를 사용하므로 서로 다른 카메라의 사진도 처리한다.
모델은 model_path 또는 WORK_HAND_MODEL 환경변수로 지정한다.
"""
import os
import threading

import cv2
import numpy as np

from .hand_point import Hand


class HandDetector:
    def __init__(self, model_path='', num_hands=2, min_detection_confidence=0.5):
        self.ready = False
        self.reason = ''
        self.last_landmarks = None
        self._landmarker = None
        self._lock = threading.Lock()
        model_path = os.path.expanduser(model_path or os.environ.get('WORK_HAND_MODEL', ''))
        try:
            import mediapipe as mp
            self._mp = mp
            if not model_path or not os.path.isfile(model_path):
                raise ValueError('hand_landmarker.task 경로를 hands.yaml model_path 또는 WORK_HAND_MODEL 로 지정하세요')
            options = mp.tasks.vision.HandLandmarkerOptions(
                base_options=mp.tasks.BaseOptions(model_asset_path=model_path),
                running_mode=mp.tasks.vision.RunningMode.IMAGE,
                num_hands=num_hands,
                min_hand_detection_confidence=min_detection_confidence,
                min_hand_presence_confidence=min_detection_confidence,
            )
            self._landmarker = mp.tasks.vision.HandLandmarker.create_from_options(options)
            self.ready = True
        except (ImportError, OSError, ValueError, RuntimeError, AttributeError) as exc:
            self.reason = f'MediaPipe 손 검출기 초기화 실패: {exc}'

    @staticmethod
    def _palm_open(points):
        """엄지를 제외한 네 손가락이 펴졌는지. 손바닥 앞/뒷면은 구별하지 않는다."""
        for mcp, pip, tip in ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20)):
            a, b = points[mcp] - points[pip], points[tip] - points[pip]
            scale = np.linalg.norm(a) * np.linalg.norm(b)
            if scale < 1e-6 or np.dot(a, b) / scale > np.cos(np.deg2rad(160)):
                return False
            if np.linalg.norm(points[tip] - points[0]) <= 1.2 * np.linalg.norm(points[mcp] - points[0]):
                return False
        return True

    def detect(self, bgr):
        if not isinstance(bgr, np.ndarray) or bgr.dtype != np.uint8 or bgr.ndim != 3 or bgr.shape[2] != 3 or not bgr.size:
            raise ValueError('사진은 비어 있지 않은 uint8 BGR 3채널이어야 함')
        # ReentrantCallbackGroup 의 동시 서비스 호출도 같은 인스턴스를 공유한다.
        with self._lock:
            if not self.ready:
                raise ValueError(self.reason or '손 검출기가 닫혀 있음')
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            try:
                result = self._landmarker.detect(self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb))
            except (ValueError, RuntimeError) as exc:
                raise ValueError(f'MediaPipe 손 검출 실패: {exc}') from exc
        self.last_landmarks = None
        height, width = bgr.shape[:2]
        candidates = []
        for landmarks, categories in zip(result.hand_landmarks, result.handedness):
            if len(landmarks) != 21 or not categories:
                continue
            points = np.array([(lm.x * width, lm.y * height) for lm in landmarks])
            score = float(categories[0].score)
            if not np.isfinite(points).all() or not np.isfinite(score) or not 0 <= score <= 1:
                continue
            u, v = points[[0, 5, 9, 13, 17]].mean(axis=0)
            if not (0 <= u < width and 0 <= v < height):
                continue
            area = float(np.prod(np.ptp(points, axis=0)))
            candidates.append((area, Hand(float(u), float(v), self._palm_open(points), score), points))
        if not candidates:
            return None
        _, hand, points = max(candidates, key=lambda item: item[0])
        self.last_landmarks = points.copy()
        return hand

    def close(self):
        with self._lock:
            self.ready = False
            if self._landmarker is not None:
                self._landmarker.close()
                self._landmarker = None
