"""카메라 한 장의 손 중심, 좌우 및 손가락 자세를 검출한다."""
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .hand_mask import palm_polygon


@dataclass(frozen=True)
class Palm:
    u: float
    v: float
    confidence: float
    is_open: bool
    handedness: str = 'Unknown'
    gesture: str = 'unknown'


def palm_center(points, width, height):
    """Return the five-landmark palm center, or None for invalid input."""
    points = np.asarray(points, dtype=float)
    if points.shape != (21, 2) or not np.isfinite(points).all():
        return None
    u, v = points[[0, 5, 9, 13, 17]].mean(axis=0)
    if not (0 <= u < width and 0 <= v < height):
        return None
    return float(u), float(v)


def fingers_extended(points):
    """Estimate finger extension in the image, independent of palm orientation."""
    for mcp, pip, tip in ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20)):
        proximal = points[mcp] - points[pip]
        distal = points[tip] - points[pip]
        scale = np.linalg.norm(proximal) * np.linalg.norm(distal)
        if not np.isfinite(scale) or scale < 1e-6 or np.dot(proximal, distal) / scale > np.cos(np.deg2rad(160)):
            return False
        if np.linalg.norm(points[tip] - points[0]) <= 1.2 * np.linalg.norm(points[mcp] - points[0]):
            return False
    return True


def classify_gesture(points):
    """네 손가락이 모두 펴졌거나 모두 접힌 경우만 명확한 자세로 분류한다."""
    points = np.asarray(points, dtype=float)
    if points.shape != (21, 2) or not np.isfinite(points).all():
        return 'unknown'
    if fingers_extended(points):
        return 'open'
    for mcp, pip, tip in ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20)):
        a, b = points[mcp] - points[pip], points[tip] - points[pip]
        scale = np.linalg.norm(a) * np.linalg.norm(b)
        root = np.linalg.norm(points[mcp] - points[0])
        if scale < 1e-6 or root < 1e-6:
            return 'unknown'
        angle = np.degrees(np.arccos(np.clip(np.dot(a, b) / scale, -1., 1.)))
        if angle > 100 or np.linalg.norm(points[tip] - points[0]) > 1.15 * root:
            return 'unknown'
    return 'closed'


class AmbiguousHands(ValueError):
    """More than one visible hand; no target selected."""


class PalmDetector:
    def __init__(self, model_path, min_hand_confidence, min_handedness_confidence, reject_multiple=False):
        path = Path(model_path).expanduser()
        if not path.is_file():
            raise ValueError('hand_landmarker.task 경로를 model_path 또는 WORK_HAND_MODEL로 지정하세요')
        import mediapipe as mp

        self.mp = mp
        self.reject_multiple = reject_multiple
        self.min_handedness_confidence = min_handedness_confidence
        vision = mp.tasks.vision
        self.landmarker = vision.HandLandmarker.create_from_options(
            vision.HandLandmarkerOptions(
                base_options=mp.tasks.BaseOptions(model_asset_path=str(path)),
                running_mode=vision.RunningMode.IMAGE,
                num_hands=2,
                min_hand_detection_confidence=min_hand_confidence,
                min_hand_presence_confidence=min_hand_confidence,
            )
        )

    def detect(self, bgr):
        height, width = bgr.shape[:2]
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        result = self.landmarker.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb))
        if self.reject_multiple and len(result.hand_landmarks) > 1:
            raise AmbiguousHands('여러 손이 검출되었습니다. 한 손만 내밀어 주세요.')
        candidates = []
        for landmarks, categories in zip(result.hand_landmarks, result.handedness):
            if len(landmarks) != 21 or not categories:
                continue
            confidence = float(categories[0].score)
            if not self.min_handedness_confidence <= confidence <= 1.0:
                continue
            points = np.array([(p.x * width, p.y * height) for p in landmarks])
            center = palm_center(points, width, height)
            if center is None:
                continue
            u, v = center
            area = float(np.prod(np.ptp(points, axis=0)))
            gesture = classify_gesture(points)
            handedness = categories[0].category_name
            if handedness not in ('Left', 'Right'):
                handedness = 'Unknown'
            candidates.append((area, Palm(float(u), float(v), confidence, gesture == 'open',
                                          handedness, gesture)))
        if not candidates:
            return None
        return max(candidates, key=lambda candidate: candidate[0])[1]

    def detect_masks(self, bgr):
        """Reuse the same IMAGE-mode model; preserve all visible palm candidates."""
        height, width = bgr.shape[:2]
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        result = self.landmarker.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb))
        # Do not silently discard an invalid candidate or replace it with another hand.
        count = len(result.hand_landmarks)
        if count != 1:
            return count, None, None, None
        points = [(p.x * width, p.y * height) for p in result.hand_landmarks[0]]
        mask = palm_polygon(points, (height, width))
        center = palm_center(points, width, height)
        if center is None:
            raise ValueError("invalid palm center")
        return count, mask, center, np.asarray(points, dtype=float)[[0, 5, 9, 13, 17]].reshape(10)

    def close(self):
        self.landmarker.close()
