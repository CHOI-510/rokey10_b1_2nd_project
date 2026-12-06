"""정렬된 손목 RGB에서 손바닥 내부를 한정하는 랜드마크 영역을 만든다."""
from pathlib import Path

import cv2
import numpy as np


def palm_polygon(points, shape):
    """손목과 네 손가락 뿌리의 볼록 다각형을 만든다. 손가락·배경은 제외한다."""
    height, width = shape
    points = np.asarray(points, dtype=float)
    if points.shape != (21, 2) or not np.isfinite(points).all():
        raise ValueError('유효한 손 랜드마크 21개가 필요합니다')
    palm = points[[0, 5, 9, 13, 17]]
    if np.any(palm < 0) or np.any(palm[:, 0] >= width) or np.any(palm[:, 1] >= height):
        raise ValueError('손바닥이 영상 경계에 걸려 있습니다')
    hull = cv2.convexHull(np.rint(palm).astype(np.int32))
    if cv2.contourArea(hull) < 100:
        raise ValueError('손바닥 영역이 너무 작습니다')
    mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillConvexPoly(mask, hull, 1)
    return mask.astype(bool)


class RgbPalmDetector:
    def __init__(self, model_path):
        path = Path(model_path).expanduser()
        if not path.is_file():
            raise ValueError('손목 RGB 손 검출 모델이 없습니다. WORK_HAND_MODEL에 hand_landmarker.task를 지정하세요')
        import mediapipe as mp

        self.mp = mp
        self.landmarker = mp.tasks.vision.HandLandmarker.create_from_options(
            mp.tasks.vision.HandLandmarkerOptions(
                base_options=mp.tasks.BaseOptions(model_asset_path=str(path)),
                running_mode=mp.tasks.vision.RunningMode.IMAGE,
                num_hands=2,
                min_hand_detection_confidence=.5,
                min_hand_presence_confidence=.5,
            ))

    def detect(self, bgr):
        height, width = bgr.shape[:2]
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB,
                              data=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        result = self.landmarker.detect(image)
        masks = []
        for landmarks in result.hand_landmarks:
            points = [(p.x*width, p.y*height) for p in landmarks]
            # 잘못된 손 후보를 버리고 다른 손으로 진행하면 대상 선택이 바뀔 수 있어 보류한다.
            masks.append(palm_polygon(points, (height, width)))
        return masks

    def close(self):
        self.landmarker.close()
