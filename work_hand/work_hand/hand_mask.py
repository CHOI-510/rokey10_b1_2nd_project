"""정렬된 손목 RGB에서 손바닥 내부를 한정하는 랜드마크 영역을 만든다."""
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
