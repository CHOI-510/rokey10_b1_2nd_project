# STATUS: PARTIAL | 비전 | 실기 검증 및 통합 승인 필요
"""Hang V5. 별도 YAML 없이 팀 도구 치수와 RGB-D를 사용한다."""
from dataclasses import dataclass
import numpy as np
from . import hang_v5_config as c
from .hang_v5_geometry import (HangCalibrationError, HangMeasurementError, rigid,
                            optical_rays, intersect_camera_ray)
from .hang_v5_board_depth import fit_board
from .hang_v5_ring_depth import associated_tool, fit_ring_plane
from .hang_v5_masks import select, ring_center, pin_tip

@dataclass(frozen=True)
class HangResult:
    ring_mm: list
    pin_mm: list
    confidence: float
    ring_uv: tuple
    pin_uv: tuple


def analyze_hang(detections, tool_detections, image_shape, K, D, distortion_model,
                 T_base_tcp, T_tcp_cam, tools, *, depth_mm, min_confidence=.5,
                 expected_tool=None):
    shape = tuple(image_shape[:2])
    if shape != c.IMAGE_SHAPE:
        raise HangCalibrationError('expected 640x480 RGB-D')
    if not np.isfinite(min_confidence) or not 0 <= min_confidence <= 1:
        raise HangCalibrationError('invalid min_confidence')
    tbc = rigid(T_base_tcp, 'T_base_tcp') @ rigid(T_tcp_cam, 'T_tcp_cam')
    ring = select(detections, 'ring', None, shape, c.RING_MIN_AREA, min_confidence, c.RING_DOMINANCE)
    pin = select(detections, 'pin', None, shape, c.PIN_MIN_AREA, min_confidence, 1)
    tool, distance = associated_tool(ring, tool_detections, tools, min_confidence)
    if expected_tool is not None and tool.class_id != expected_tool:
        raise HangMeasurementError('detected tool does not match assigned hook')
    ru = ring_center(ring.mask, c.RING_EDGE_MARGIN, c.RING_MIN_RADIUS)
    pu = pin_tip(pin.mask, c.PIN_TOP_FRACTION, c.PIN_ROW_SUPPORT, c.PIN_MIN_ROWS)
    rp,rn = fit_ring_plane(ring, tool, distance, detections, depth_mm, K, D, distortion_model, tools[tool.class_id])
    bp,bn = fit_board(depth_mm, K, [*detections,*tool_detections], c.BOARD, shape, D, distortion_model)
    rays = optical_rays([ru,pu], K, D, distortion_model)
    rc = intersect_camera_ray(rays[0],rp,rn,c.MIN_RAY_COS,c.CAMERA_DEPTH_RANGE_MM)
    pc = intersect_camera_ray(rays[1],bp+c.PIN_OFFSET_MM*bn,bn,c.MIN_RAY_COS,c.CAMERA_DEPTH_RANGE_MM)
    rb = tbc[:3,:3]@rc + tbc[:3,3]
    pb = tbc[:3,:3]@pc + tbc[:3,3]
    if np.linalg.norm(pb-rb) > c.MAX_SEPARATION_MM:
        raise HangMeasurementError('ring/pin separation exceeds bound')
    return HangResult(rb.tolist(),pb.tolist(),float(min(ring.confidence,pin.confidence,tool.confidence)),tuple(ru),tuple(pu))


def stabilize(results, minimum, max_deviation_mm):
    """성공한 동일 프레임 쌍만 사용. 좌표별 중앙값, 편차 초과 시 전체 실패."""
    if len(results) < minimum:
        raise HangMeasurementError(f'only {len(results)}/{minimum} valid frame pairs')
    rings = np.asarray([r.ring_mm for r in results], dtype=float)
    pins = np.asarray([r.pin_mm for r in results], dtype=float)
    ring, pin = np.median(rings, axis=0), np.median(pins, axis=0)
    deltas = pins - rings
    for name, values, center in [('ring', rings, ring), ('pin', pins, pin),
                                 ('delta', deltas, pin - ring)]:
        if not np.isfinite(values).all() or np.max(np.linalg.norm(values - center, axis=1)) > max_deviation_mm:
            raise HangMeasurementError(f'{name}: inter-frame deviation exceeds bound')
    # 픽셀은 진단용 중앙값이며 실제 한 프레임을 나타내지 않는다.
    return HangResult(ring.tolist(), pin.tolist(), min(r.confidence for r in results),
                      tuple(np.median([r.ring_uv for r in results], axis=0)),
                      tuple(np.median([r.pin_uv for r in results], axis=0)))
