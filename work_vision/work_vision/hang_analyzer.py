"""RGB-D 기반 LocateHang 계산. ROS 노드, 구독, 로봇 이동 없음."""
from dataclasses import dataclass

import numpy as np

from .hang_geometry import (HangCalibrationError, HangMeasurementError, array,
                            plane, project_plane, rigid)
from .hang_masks import select, selection_roi
from .hang_mask_repair import repair_mask, describe
from types import SimpleNamespace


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


def analyze_hang(detections, image_shape, K, T_base_tcp, T_tcp_cam, hook_id, config, *, depth, depth_scale_m, log=lambda _: None):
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
    for i,d in enumerate(detections):
        log(f"DET {i} class={d.class_id} conf={d.confidence:.3f} {describe(d.mask)}")
    roi = selection_roi(config.get('selection_roi'), shape)
    log(f'ROI 후보 검사 | 범위 {list(roi) if roi is not None else "전체 영상"}')
    ring = select(detections, 'ring', shape,
                  number(r_cfg, 'min_area_px', 1, np.prod(shape)), min_conf,
                  number(r_cfg, 'area_dominance_ratio', 1.000001, 1000), roi=roi, log=log)
    pin = select(detections, 'pin', shape,
                 number(p_cfg, 'min_area_px', 1, np.prod(shape)), min_conf, roi=roi, log=log)
    log(f'SELECT ring_conf={ring.confidence:.3f} pin_conf={pin.confidence:.3f}')
    enabled=config.get('mask_repair',{}).get('enabled',True) is True
    rm,ru,rmode=repair_mask(ring.mask,pin.mask,'ring',(
        number(r_cfg,'edge_margin_px',0,max(shape)),
        number(r_cfg,'min_opening_radius_px',1,max(shape))),enabled=enabled,log=log)
    pm,pu,pmode=repair_mask(pin.mask,ring.mask,'pin',(
        number(p_cfg,'top_fraction',.001,.5),
        number(p_cfg,'row_support_fraction',.001,1),
        integer(p_cfg,'min_consecutive_rows',1,shape[0])),enabled=enabled,log=log)
    log(f'GEOMETRY ring_uv={ru.tolist()} pin_uv={pu.tolist()} modes={rmode}/{pmode}')
    rt = project_plane(ru, K, ttc, rp, rn, min_cos)
    rb = tbt[:3, :3] @ rt + tbt[:3, 3]
    from .hang_board_depth import measure_board
    log(f'RING tcp={np.round(rt,2).tolist()} base={np.round(rb,2).tolist()}')
    # Exclude both original and repaired regions from board depth. Never reintroduce removed noise.
    blocked=detections+[SimpleNamespace(mask=rm),SimpleNamespace(mask=pm)]
    pp, pn = measure_board(depth, depth_scale_m, shape, K, tbc, blocked, pin.mask, config['board'], log=log)
    log(f'BOARD plane_point={np.round(pp,2).tolist()} normal={pn.tolist()}')
    # Normal points from camera side into board. Free end is toward camera.
    pp = pp - number(p_cfg, 'protrusion_mm', .001, 1000) * pn
    pb = project_plane(pu, K, tbc, pp, pn, min_cos)
    log(f"PIN plane_point={np.round(pp,2).tolist()} base={np.round(pb,2).tolist()}")
    return HangResult(rb.tolist(), pb.tolist(), float(min(ring.confidence,pin.confidence)), tuple(ru), tuple(pu))


def integer(cfg, key, low, high):
    v = number(cfg, key, low, high)
    if int(v) != v:
        raise HangCalibrationError(f'{key}: expected integer')
    return int(v)


