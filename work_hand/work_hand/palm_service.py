"""Single supplied wrist RGB -> per-hand PNG palm masks; no camera or robot calls."""
import cv2
import numpy as np
from sensor_msgs.msg import CompressedImage
from work_common.errors import ErrorCode
from work_common.stamps import to_ns
from work_common.types import Origin


def locate_palm_mask(node, req, res):
    res.origin = Origin.REAL.value
    res.frame_token = req.frame_token
    res.stamp = req.image.header.stamp

    def fail(code, reason):
        res.success, res.error_code, res.reason = False, int(code), reason
        res.palm_masks = []
        return res

    stamp = to_ns(res.stamp)
    age = (node.get_clock().now().nanoseconds - stamp) / 1e9
    if (req.view_id != 'robot_view' or not req.job_id or not req.frame_token
            or not req.image.data or req.image.format != 'png' or stamp <= 0
            or not 0 <= res.stamp.nanosec < 1_000_000_000):
        return fail(ErrorCode.INVALID_REQUEST, 'robot_view, job, token and stamped PNG required')
    if not 0 <= age <= min(node.max_age_s, 1.5):
        return fail(ErrorCode.STALE_FRAME, 'wrist RGB expired or camera clock mismatch')
    try:
        bgr = cv2.imdecode(np.frombuffer(bytes(req.image.data), np.uint8),
                           cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    except cv2.error:
        bgr = None
    if bgr is None or bgr.ndim != 3 or bgr.shape[2] != 3:
        return fail(ErrorCode.INVALID_REQUEST, 'invalid wrist RGB PNG')
    if node.detector is None:
        return fail(ErrorCode.NOT_IMPLEMENTED, 'MediaPipe detector unavailable')
    try:
        count, mask, center, landmarks = node.detector.detect_masks(bgr)
    except (ValueError, cv2.error) as e:
        # Invalid landmark geometry rejects the entire sample (never select another hand).
        res.success, res.error_code, res.reason = True, int(ErrorCode.OK), "INVALID_PALM: " + str(e)
        res.palm_status = res.INVALID_PALM
        res.palm_masks = []
        return res
    except RuntimeError as e:
        return fail(ErrorCode.INTERNAL, f'MediaPipe inference failed: {e}')
    res.palm_status = res.NO_HAND if count == 0 else res.MULTIPLE_HANDS if count > 1 else res.SINGLE_HAND
    encoded = []
    if count == 1:
        res.center_uv = list(center)
        points = np.asarray(landmarks, dtype=float)
        if points.shape != (10,) or not np.isfinite(points).all():
            return fail(ErrorCode.INTERNAL, 'invalid palm landmarks from detector')
        res.palm_landmarks_uv = points.tolist()
        if (mask.dtype != np.bool_ or mask.shape != bgr.shape[:2] or not mask.any()):
            return fail(ErrorCode.INTERNAL, 'invalid palm mask from detector')
        try:
            ok, data = cv2.imencode('.png', mask.astype(np.uint8) * 255)
        except cv2.error as e:
            return fail(ErrorCode.INTERNAL, f'palm PNG encoding failed: {e}')
        if not ok:
            return fail(ErrorCode.INTERNAL, 'palm PNG encoding failed')
        encoded.append(CompressedImage(header=req.image.header, format='png', data=data.tobytes()))
    age = (node.get_clock().now().nanoseconds - stamp) / 1e9
    if not 0 <= age <= min(node.max_age_s, 1.5):
        return fail(ErrorCode.STALE_FRAME, 'wrist RGB expired during inference')
    res.palm_masks = encoded
    res.success, res.error_code = True, int(ErrorCode.OK)
    res.reason = '' if encoded else ('PALM_NOT_DETECTED' if count == 0 else 'MULTIPLE_HANDS')
    return res
