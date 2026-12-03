"""SEG-only rough worktable location. This is never a robot grasp pose."""
import cv2
import numpy as np


def coarse_center(mask, image_shape, min_area=50):
    """Bounding box center of visible instance pixels, including separated fragments.

    Do not require PCA, a continuous mask, or a point inside the mask:
    the center is the camera aiming point, not a grasp point.
    Reject clipped instances because their aiming center is unreliable.
    """
    m = np.asarray(mask, dtype=bool)
    h, w = image_shape[:2]
    if m.shape != (h, w) or np.count_nonzero(m) < min_area:
        raise ValueError('invalid or small coarse mask')
    x, y, bw, bh = cv2.boundingRect(m.astype(np.uint8))
    if x <= 0 or y <= 0 or x + bw >= w or y + bh >= h:
        raise ValueError('coarse mask touches image boundary')
    return np.array([x + (bw - 1) / 2., y + (bh - 1) / 2.])


def coarse_point(det, frame, geo):
    """Return BASE XYZ: XY from Homography; Z is existing table plane only."""
    if geo.needs_depth:
        raise ValueError('coarse scan requires homography geometry')
    confidence = float(det.confidence)
    if not np.isfinite(confidence) or not 0 <= confidence <= 1:
        raise ValueError('invalid coarse confidence')
    uv = coarse_center(det.mask, frame.color.shape)
    point = np.asarray(geo.plane_projector(det, frame)(uv), dtype=float)
    if point.shape != (3,) or not np.isfinite(point).all():
        raise ValueError('invalid coarse coordinates')
    return point.tolist()
