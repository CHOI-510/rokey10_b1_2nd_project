"""걸기 전용 광선-평면 교점. 모든 길이는 mm, 카메라는 optical frame."""
import numpy as np


class HangCalibrationError(ValueError):
    """보정값 누락 또는 잘못된 설정."""


class HangMeasurementError(ValueError):
    """현재 영상에서 신뢰할 수 있는 좌표를 얻지 못함."""


def array(value, shape, name):
    try:
        a = np.asarray(value, dtype=float)
        if a.size != int(np.prod(shape)) or not np.isfinite(a).all():
            raise ValueError
        return a.reshape(shape)
    except (TypeError, ValueError) as exc:
        raise HangCalibrationError(f'{name}: invalid or missing') from exc


def rigid(value, name):
    t = array(value, (4, 4), name)
    r = t[:3, :3]
    if not (np.allclose(t[3], [0, 0, 0, 1]) and
            np.allclose(r.T @ r, np.eye(3), atol=1e-5) and
            np.isclose(np.linalg.det(r), 1, atol=1e-5)):
        raise HangCalibrationError(f'{name}: not a rigid transform')
    return t


def plane(config, name):
    if not isinstance(config, dict):
        raise HangCalibrationError(f'{name}: missing plane')
    p = array(config.get('point_mm'), (3,), name + '.point_mm')
    n = array(config.get('normal'), (3,), name + '.normal')
    norm = np.linalg.norm(n)
    if norm < 1e-9:
        raise HangCalibrationError(f'{name}: zero normal')
    return p, n / norm


def project_plane(uv, K, T_frame_cam, p0, normal, min_cos):
    """픽셀 광선을 평면이 정의된 좌표계로 옮겨 교차. RGB는 왜곡 보정된 영상."""
    k = array(K, (3, 3), 'CameraInfo.K')
    if k[0, 0] <= 0 or k[1, 1] <= 0 or not np.allclose(k[2], [0, 0, 1]):
        raise HangCalibrationError('invalid camera intrinsics')
    try:
        ray = np.linalg.solve(k, [*uv, 1.0])
    except np.linalg.LinAlgError as exc:
        raise HangCalibrationError('singular camera intrinsics') from exc
    origin = T_frame_cam[:3, 3]
    direction = T_frame_cam[:3, :3] @ ray
    denom = float(normal @ direction)
    if abs(denom) / np.linalg.norm(direction) < min_cos:
        raise HangMeasurementError('ray nearly parallel to plane')
    z = float(normal @ (p0 - origin) / denom)
    if not np.isfinite(z) or z <= 0:
        raise HangMeasurementError('intersection not in front of camera')
    result = origin + z * direction
    if not np.isfinite(result).all():
        raise HangMeasurementError('nonfinite intersection')
    return result
