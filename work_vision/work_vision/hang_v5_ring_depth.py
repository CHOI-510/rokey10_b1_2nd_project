# STATUS: PARTIAL | 비전 | 동적 고리 중앙면 추정, 실물 검증 필요
"""Ring에 인접한 공구 표면 점군으로 가시 표면을 추정하고 중앙면으로 이동."""
import cv2
import numpy as np
from . import hang_v5_config as c
from .hang_v5_geometry import HangCalibrationError, HangMeasurementError, optical_rays


class RingDepthError(HangMeasurementError):
    pass


def associated_tool(ring, tools, known_tools, min_confidence):
    distance = cv2.distanceTransform((~ring.mask).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    candidates = []
    for det in tools:
        if det.class_id not in known_tools or not np.isfinite(det.confidence) or det.confidence < min_confidence:
            continue
        if det.mask.shape != ring.mask.shape or det.mask.dtype != bool:
            raise HangMeasurementError('tool mask shape/type mismatch')
        if det.mask.sum() < 50:
            continue
        gap = float(np.min(distance[det.mask]))
        if gap <= c.TOOL_MAX_GAP_PX:
            candidates.append((gap, det))
    candidates.sort(key=lambda x: x[0])
    if not candidates:
        raise HangMeasurementError('no tool adjacent to selected ring')
    if len(candidates) > 1 and candidates[1][0] - candidates[0][0] < c.TOOL_AMBIGUITY_PX:
        raise HangMeasurementError('ambiguous ring/tool association')
    return candidates[0][1], distance


def fit_ring_plane(ring, tool, distance, hang_detections, depth_mm, K, D, model, tool_cfg):
    try:
        thickness = float(tool_cfg['thickness_mm'])
    except (KeyError, TypeError, ValueError) as e:
        raise HangCalibrationError(f'tools.yaml {tool.class_id}.thickness_mm required') from e
    if not np.isfinite(thickness) or thickness <= 0:
        raise HangCalibrationError(f'tools.yaml {tool.class_id}.thickness_mm invalid')
    if depth_mm is None or np.shape(depth_mm) != tool.mask.shape:
        raise RingDepthError('aligned tool depth missing')
    # 공구 가장자리 및 고리/핀 검출 영역 제외. 손잡이 장착부 가까운 면만 사용.
    mask = cv2.erode(tool.mask.astype(np.uint8), np.ones((5,5),np.uint8)).astype(bool)
    blocked = np.zeros(mask.shape, np.uint8)
    for det in hang_detections:
        if det.mask.shape != mask.shape:
            raise RingDepthError('hang mask shape mismatch')
        blocked |= det.mask.astype(np.uint8)
    mask &= ~cv2.dilate(blocked, np.ones((5,5),np.uint8)).astype(bool)
    z = np.asarray(depth_mm, float)
    mask &= (distance <= c.TOOL_NEAR_RADIUS_PX) & np.isfinite(z) & (z >= c.CAMERA_DEPTH_RANGE_MM[0]) & (z <= c.CAMERA_DEPTH_RANGE_MM[1])
    y,x = np.nonzero(mask)
    if len(x) < c.TOOL_MIN_POINTS:
        raise RingDepthError('insufficient valid tool surface depth near ring')
    # 결정론적 분산 표본, 계산량 제한.
    if len(x) > 2000:
        ids = np.linspace(0, len(x)-1, 2000, dtype=int)
        y,x = y[ids],x[ids]
    pts = optical_rays(np.c_[x,y], K, D, model) * z[y,x,None]
    rng = np.random.default_rng(42)
    best, score = None, 0
    for _ in range(120):
        a,b,d = pts[rng.choice(len(pts),3,replace=False)]
        n = np.cross(b-a,d-a); norm = np.linalg.norm(n)
        if norm < 1e-8: continue
        n /= norm
        if abs(n[2]) < c.TOOL_MIN_FACING_COS: continue
        count = np.count_nonzero(np.abs((pts-a)@n) <= c.TOOL_PLANE_THRESHOLD_MM)
        if count > score: best,score = (a,n),count
    if best is None: raise RingDepthError('tool plane not found')
    a,n = best
    for _ in range(2):
        good = np.abs((pts-a)@n) <= c.TOOL_PLANE_THRESHOLD_MM
        if good.sum() < c.TOOL_MIN_POINTS or good.mean() < c.TOOL_MIN_INLIER_RATIO:
            raise RingDepthError('tool plane support too low')
        selected = pts[good]; a = selected.mean(axis=0)
        _,_,vh = np.linalg.svd((selected-a).T@(selected-a)); n=vh[-1]
    good = np.abs((pts-a)@n) <= c.TOOL_PLANE_THRESHOLD_MM
    if good.sum() < c.TOOL_MIN_POINTS or good.mean() < c.TOOL_MIN_INLIER_RATIO:
        raise RingDepthError('refined tool plane support too low')
    if min(np.ptp((pts[good]-a)@vh[:2].T,axis=0)) < c.TOOL_MIN_SPAN_MM or abs(n[2]) < c.TOOL_MIN_FACING_COS:
        raise RingDepthError('tool plane coverage/angle invalid')
    if n@a > 0: n=-n  # toward camera
    # 가시 표면 뒤쪽으로 반 두께: 고리가 공구 중앙면에 놓인다는 가정.
    return a - n * thickness * c.TOOL_CENTER_FRACTION, n
