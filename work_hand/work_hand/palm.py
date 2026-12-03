"""MediaPipe Tasks hand landmarks from a single top-view frame."""
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass(frozen=True)
class Palm:
    u: float
    v: float
    confidence: float
    is_open: bool


def fingers_extended(points):
    """Estimate finger extension in the image, independent of palm orientation."""
    for mcp, pip, tip in ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20)):
        proximal = points[mcp] - points[pip]
        distal = points[tip] - points[pip]
        scale = np.linalg.norm(proximal) * np.linalg.norm(distal)
        if scale < 1e-6 or np.dot(proximal, distal) / scale > np.cos(np.deg2rad(160)):
            return False
        if np.linalg.norm(points[tip] - points[0]) <= 1.2 * np.linalg.norm(points[mcp] - points[0]):
            return False
    return True


class PalmDetector:
    def __init__(self, model_path, min_hand_confidence, min_handedness_confidence):
        path = Path(model_path).expanduser()
        if not path.is_file():
            raise ValueError('hand_landmarker.task 경로를 model_path 또는 WORK_HAND_MODEL로 지정하세요')
        import mediapipe as mp

        self.mp = mp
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
        candidates = []
        for landmarks, categories in zip(result.hand_landmarks, result.handedness):
            if len(landmarks) != 21 or not categories:
                continue
            confidence = float(categories[0].score)
            if not self.min_handedness_confidence <= confidence <= 1.0:
                continue
            points = np.array([(p.x * width, p.y * height) for p in landmarks])
            if not np.isfinite(points).all():
                continue
            u, v = points[[0, 5, 9, 13, 17]].mean(axis=0)
            if not (0 <= u < width and 0 <= v < height):
                continue
            area = float(np.prod(np.ptp(points, axis=0)))
            candidates.append((area, Palm(float(u), float(v), confidence, fingers_extended(points))))
        if not candidates:
            return None
        return max(candidates, key=lambda candidate: candidate[0])[1]

    def close(self):
        self.landmarker.close()
