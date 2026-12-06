"""RGB-D 기반 LocateHang 계산. ROS 노드, 구독, 로봇 이동 없음."""
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np

from .hang_geometry import (HangCalibrationError, HangMeasurementError, array,
                            plane, project_plane, rigid)
from .hang_masks import ranked_candidates, select, selection_roi
from .hang_mask_repair import repair_mask, ring_edge_distances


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


def choose_ring(candidates, dominance, pin_mask, args, enabled, log):
    """Resolve an area tie only when a competing mask fails geometry checks."""
    first_area, _, first = candidates[0]
    if len(candidates) == 1 or first_area >= dominance * candidates[1][0]:
        return first, repair_mask(first.mask, pin_mask, 'ring', args, enabled=enabled, log=log)

    selected = None
    first_error = None
    for area, _, detection in candidates:
        if selected is not None and selected[0] >= dominance * area:
            break
        try:
            measured = repair_mask(detection.mask, pin_mask, 'ring', args, enabled=enabled, log=log)
        except HangMeasurementError as exc:
            log(f'RING candidate area={area} rejected: {exc}')
            if first_error is None:
                first_error = exc
            continue
        if selected is not None:
            raise HangMeasurementError('ring: ambiguous candidates')
        selected = (area, detection, measured)
    if selected is None:
        raise first_error
    return selected[1], selected[2]


def choose_pin(candidates, measure, hook, tolerance, tie_mm, log):
    """Rank independently valid 3D tips against the requested hook."""
    valid = []
    first_error = None
    measured_any = False
    for _, _, detection in candidates:
        try:
            uv, point = measure(detection)
        except HangMeasurementError as exc:
            log(f'PIN candidate rejected: {exc}')
            if first_error is None:
                first_error = exc
            continue
        measured_any = True
        distance = float(np.linalg.norm((point - hook)[1:]))
        log(f'PIN candidate uv={uv.tolist()} base={np.round(point,2).tolist()} yz_error={distance:.2f}mm')
        if distance <= tolerance:
            valid.append((distance, detection, uv, point))
    if not valid:
        if measured_any:
            raise HangMeasurementError('pin not at requested hook')
        raise first_error
    valid.sort(key=lambda item: item[0])
    if len(valid) > 1 and valid[1][0] - valid[0][0] <= tie_mm:
        raise HangMeasurementError('pin: ambiguous requested hook candidates')
    _, pin, uv, point = valid[0]
    return pin, uv, point


def analyze_hang(detections, image_shape, K, T_base_tcp, T_tcp_cam, hook_id, config, *, depth, depth_scale_m, log=lambda _: None,
                 hook_mm=None, pin_match_mm=None):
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
        log(f"DET {i} class={d.class_id} conf={d.confidence:.3f}")
    roi = selection_roi(config.get('selection_roi'), shape)
    log(f'ROI 후보 검사 | 범위 {list(roi) if roi is not None else "전체 영상"}')
    ring_candidates = ranked_candidates(detections, 'ring', shape,
        number(r_cfg, 'min_area_px', 1, np.prod(shape)), min_conf, roi=roi, log=log)
    pin_area = number(p_cfg, 'min_area_px', 1, np.prod(shape))
    if hook_mm is None:
        pin = select(detections, 'pin', shape, pin_area, min_conf, roi=roi, log=log)
        pin_candidates = [(None, None, pin)]
    else:
        pin_candidates = ranked_candidates(detections, 'pin', shape, pin_area, min_conf, roi=roi, log=log)
        hook = array(hook_mm, (3,), 'hook position')
        tolerance = number({'pin_match_mm': pin_match_mm}, 'pin_match_mm', .001, 1000)
    enabled = config.get('mask_repair', {}).get('enabled', True) is True
    pin_detections = [item[2] for item in pin_candidates]
    pin_union = pin_detections[0].mask
    if len(pin_detections) > 1:
        pin_union = np.logical_or.reduce([d.mask for d in pin_detections])
    ring, (rm, ru, rmode) = choose_ring(
        ring_candidates, number(r_cfg, 'area_dominance_ratio', 1.000001, 1000), pin_union,
        (number(r_cfg, 'edge_margin_px', 0, max(shape)),
         number(r_cfg, 'min_opening_radius_px', 1, max(shape))), enabled, log)
    rt = project_plane(ru, K, ttc, rp, rn, min_cos)
    rb = tbt[:3, :3] @ rt + tbt[:3, 3]
    log(f'RING tcp={np.round(rt,2).tolist()} base={np.round(rb,2).tolist()} mode={rmode}')

    from .hang_board_depth import measure_board, exclusion_mask
    p_args = (number(p_cfg, 'top_fraction', .001, .5),
              number(p_cfg, 'row_support_fraction', .001, 1),
              integer(p_cfg, 'min_consecutive_rows', 1, shape[0]))
    board_cfg = config['board']
    length = number(p_cfg, 'protrusion_mm', .001, 1000)
    repair_results = {}
    reference = None
    if hook_mm is not None:
        normal = array(board_cfg.get('normal_base'), (3,), 'board.normal_base')
        norm = np.linalg.norm(normal)
        if norm > 0:
            reference = float(normal @ hook / norm + length)
    # Label each Pin once and include all repaired silhouettes in Depth exclusion.
    rim = ring_edge_distances(ring.mask) if len(pin_detections) > 1 else None
    blocked = detections + [SimpleNamespace(mask=rm)]
    for candidate in pin_detections:
        try:
            pm, pu, pmode = repair_mask(candidate.mask, ring.mask, 'pin', p_args,
                                        enabled=enabled, log=log, other_rim=rim)
        except HangMeasurementError as exc:
            repair_results[id(candidate)] = exc
        else:
            repair_results[id(candidate)] = (pu, pmode)
            blocked.append(SimpleNamespace(mask=pm))
    excluded = exclusion_mask(blocked, shape, board_cfg) if len(pin_detections) > 1 else None

    def measure(candidate):
        repaired = repair_results[id(candidate)]
        if isinstance(repaired, HangMeasurementError):
            raise repaired
        pu, pmode = repaired
        pp, pn = measure_board(depth, depth_scale_m, shape, K, tbc, blocked, candidate.mask,
                               board_cfg, log=log, excluded=excluded, expected_offset=reference)
        log(f'BOARD plane_point={np.round(pp,2).tolist()} normal={pn.tolist()}')
        pp = pp - length * pn
        pb = project_plane(pu, K, tbc, pp, pn, min_cos)
        log(f'PIN uv={pu.tolist()} plane_point={np.round(pp,2).tolist()} base={np.round(pb,2).tolist()} mode={pmode}')
        return pu, pb

    if hook_mm is None:
        pu, pb = measure(pin)
    else:
        tie_mm = number(p_cfg, 'match_tie_mm', 0, 30)
        pin, pu, pb = choose_pin(pin_candidates, measure, hook, tolerance, tie_mm, log)
    log(f'SELECT ring_conf={ring.confidence:.3f} pin_conf={pin.confidence:.3f}')
    log(f'GEOMETRY ring_uv={ru.tolist()} pin_uv={pu.tolist()}')
    return HangResult(rb.tolist(), pb.tolist(), float(min(ring.confidence,pin.confidence)), tuple(ru), tuple(pu))


def integer(cfg, key, low, high):
    v = number(cfg, key, low, high)
    if int(v) != v:
        raise HangCalibrationError(f'{key}: expected integer')
    return int(v)


