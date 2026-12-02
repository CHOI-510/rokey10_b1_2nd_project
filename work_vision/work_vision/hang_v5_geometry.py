# STATUS: PARTIAL | 비전 | 실기 검증 및 통합 승인 필요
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


def project_plane(uv, K, T_frame_cam, p0, normal, min_cos, depth_range):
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
    if not depth_range[0] <= z <= depth_range[1]:
        raise HangMeasurementError('intersection outside calibrated camera depth range')
    result = origin + z * direction
    if not np.isfinite(result).all():
        raise HangMeasurementError('nonfinite intersection')
    return result


def optical_rays(uv, K, distortion, distortion_model):
    """Nx2 픽셀 -> Nx3 광선(z=1). CameraInfo는 실제 영상의 K,D를 기술해야 함."""
    import cv2
    k = array(K, (3, 3), 'CameraInfo.K')
    if k[0, 0] <= 0 or k[1, 1] <= 0 or not np.allclose(k[2], [0, 0, 1]):
        raise HangCalibrationError('invalid camera intrinsics')
    if distortion is None:
        raise HangCalibrationError('CameraInfo.D missing')
    d = np.asarray(distortion, dtype=float).reshape(-1)
    if not np.isfinite(d).all():
        raise HangCalibrationError('invalid distortion coefficients')
    uv = np.asarray(uv, dtype=float).reshape(-1, 2)
    if distortion_model not in ('plumb_bob', 'rational_polynomial', 'equidistant', ''):
        raise HangCalibrationError(f'unsupported distortion model: {distortion_model}')
    if not d.size or np.allclose(d, 0, atol=1e-12):
        xy = np.linalg.solve(k, np.c_[uv, np.ones(len(uv))].T).T[:, :2]
    elif distortion_model == 'equidistant' and d.size == 4:
        xy = cv2.fisheye.undistortPoints(uv.reshape(-1, 1, 2), k, d).reshape(-1, 2)
    elif distortion_model in ('plumb_bob', 'rational_polynomial') and d.size in (4, 5, 8, 12, 14):
        xy = cv2.undistortPoints(uv.reshape(-1, 1, 2), k, d).reshape(-1, 2)
    else:
        raise HangCalibrationError('invalid distortion model/coefficients')
    if not np.isfinite(xy).all():
        raise HangCalibrationError('invalid undistorted ray')
    return np.c_[xy, np.ones(len(xy))]


def intersect_camera_ray(ray, p0, normal, min_cos, depth_range):
    denom = float(normal @ ray)
    if abs(denom) / np.linalg.norm(ray) < min_cos:
        raise HangMeasurementError('ray nearly parallel to plane')
    z = float(normal @ p0 / denom)
    if not np.isfinite(z) or not depth_range[0] <= z <= depth_range[1]:
        raise HangMeasurementError('intersection outside camera depth range')
    return ray * z
