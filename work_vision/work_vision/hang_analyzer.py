"""RGB-D 기반 LocateHang 계산. ROS 노드, 구독, 로봇 이동 없음."""
from dataclasses import dataclass

import numpy as np

from .hang_geometry import (HangCalibrationError, HangMeasurementError, array,
                            plane, project_plane, rigid)
from .hang_masks import pin_tip, ring_center, select


@dataclass(frozen=True)
class HangResult:
    ring_mm: list
    pin_mm: list
    confidence: float
    ring_uv: tuple
    pin_uv: tuple


def number(cfg, key, low, high):
    try:
        v = float(cfg[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise HangCalibrationError(f'{key}: missing') from exc
    if not np.isfinite(v) or not low <= v <= high:
        raise HangCalibrationError(f'{key}: invalid')
    return v


def analyze_hang(detections, image_shape, K, T_base_tcp, T_tcp_cam, hook_id, config, *, depth, depth_scale_m):
    """One synchronized RGB-D frame; common TCP ring plane and measured board plane."""
    if not isinstance(config, dict) or config.get('validated') is not True:
        raise HangCalibrationError('hang settings not validated')
    if config.get('rectified_rgb') is not True:
        raise HangCalibrationError('rectified RGB and matching K required')
    shape = tuple(image_shape[:2])
    if tuple(array(config.get('image_size_wh'), (2,), 'image_size_wh')) != shape[::-1]:
        raise HangCalibrationError('image resolution does not match calibration')
    r_cfg, p_cfg = config['ring'], config['pin']
    tbt, ttc = rigid(T_base_tcp, 'T_base_tcp'), rigid(T_tcp_cam, 'T_tcp_cam')
    tbc = tbt @ ttc
    rp, rn = plane(config.get('ring_plane_tcp'), 'ring_plane_tcp')
    min_conf = number(config, 'min_confidence', 0, 1)
    min_cos = number(config, 'min_ray_plane_cos', 1e-6, 1)
    detections = list(detections)
    ring = select(detections, 'ring', shape,
                  number(r_cfg, 'min_area_px', 1, np.prod(shape)), min_conf,
                  number(r_cfg, 'area_dominance_ratio', 1.000001, 1000))
    pin = select(detections, 'pin', shape,
                 number(p_cfg, 'min_area_px', 1, np.prod(shape)), min_conf)
    ru = ring_center(ring.mask, number(r_cfg, 'edge_margin_px', 0, max(shape)),
                     number(r_cfg, 'min_opening_radius_px', 1, max(shape)))
    pu = pin_tip(pin.mask, number(p_cfg, 'top_fraction', 0.001, 0.5),
                 number(p_cfg, 'row_support_fraction', 0.001, 1),
                 integer(p_cfg, 'min_consecutive_rows', 1, shape[0]))
    rt = project_plane(ru, K, ttc, rp, rn, min_cos)
    rb = tbt[:3, :3] @ rt + tbt[:3, 3]
    from .hang_board_depth import measure_board
    pp, pn = measure_board(depth, depth_scale_m, shape, K, tbc, detections, pin.mask, config['board'])
    # Normal points from camera side into board. Free end is toward camera.
    pp = pp - number(p_cfg, 'protrusion_mm', .001, 1000) * pn
    pb = project_plane(pu, K, tbc, pp, pn, min_cos)
    return HangResult(rb.tolist(), pb.tolist(), float(min(ring.confidence,pin.confidence)), tuple(ru), tuple(pu))


def integer(cfg, key, low, high):
    v = number(cfg, key, low, high)
    if int(v) != v:
        raise HangCalibrationError(f'{key}: expected integer')
    return int(v)


