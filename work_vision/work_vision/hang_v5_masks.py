# STATUS: PARTIAL | 비전 | 실기 검증 및 통합 승인 필요
"""걸기 대상 선택 및 2D 기준점. 원본 Detection 마스크는 수정하지 않는다."""
import cv2
import numpy as np

from .hang_v5_geometry import HangCalibrationError, HangMeasurementError, array


def select(detections, name, roi, shape, min_area, min_conf, dominance):
    h, w = shape
    x0, y0, x1, y1 = (0, 0, w, h) if roi is None else array(roi, (4,), name + '.roi_px')
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise HangCalibrationError(f'{name}: ROI outside image')
    candidates = []
    for d in detections:
        if d.class_id != name or not np.isfinite(d.confidence) or d.confidence < min_conf:
            continue
        m = np.asarray(d.mask)
        if m.shape != shape or m.dtype != bool:
            raise HangMeasurementError(f'{name}: invalid mask shape or type')
        ys, xs = np.nonzero(m)
        if len(xs) < min_area:
            continue
        if not (x0 <= xs.mean() < x1 and y0 <= ys.mean() < y1):
            continue
        # 잘린 외곽에서는 기준점을 신뢰하지 않는다.
        if xs.min() == 0 or ys.min() == 0 or xs.max() == w - 1 or ys.max() == h - 1:
            continue
        candidates.append((len(xs), d))
    candidates.sort(key=lambda x: x[0], reverse=True)
    if not candidates:
        raise HangMeasurementError(f'{name}: no valid candidate in ROI')
    if name == 'pin' and roi is None:
        # 팀 기존 규약: 목표 후크가 영상 중앙에 오도록 티칭한다.
        # ROI 없이 여러 pin이 보이면 중앙과 가장 가까운 후보를 선택한다.
        def center_distance(item):
            yy, xx = np.nonzero(item[1].mask)
            return float(np.hypot(xx.mean() - (w - 1) / 2, yy.mean() - (h - 1) / 2))
        candidates.sort(key=center_distance)
        if len(candidates) > 1 and (center_distance(candidates[1]) - center_distance(candidates[0])
                                    < 0.05 * np.hypot(w, h)):
            raise HangMeasurementError('pin: ambiguous center-nearest candidates')
    elif len(candidates) > 1 and (name == 'pin' or candidates[0][0] < dominance * candidates[1][0]):
        raise HangMeasurementError(f'{name}: ambiguous candidates')
    return candidates[0][1]


def single_component(mask):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    if count != 2:
        raise HangMeasurementError('mask fragmented; cannot verify complete geometry')
    return labels == 1


def ring_center(mask, edge_margin_px, min_radius_px):
    """채워진 외곽 라벨의 내접원. 재질 폭+오차 여유만큼 경계를 제외한다.

    RGB에서 실제 개구부를 분할한 것이 아니므로 내부 가림은 별도 검증 필요.
    """
    m = single_component(mask)
    dist = cv2.distanceTransform(m.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    radius = float(dist.max()) - edge_margin_px
    if radius < min_radius_px:
        raise HangMeasurementError('ring: insufficient estimated opening')
    _, _, _, uv = cv2.minMaxLoc(dist)
    return np.asarray(uv, dtype=float)


def pin_tip(mask, top_fraction, row_support_fraction, min_consecutive_rows=1):
    """영상 위쪽이 자유단이라는 티칭 조건. 얇은 이상 돌출 행 제외 후 상단 X 중앙값."""
    m = single_component(mask)
    ys, _ = np.nonzero(m)
    counts = m.sum(axis=1)
    supported = np.flatnonzero(counts >= max(1, np.ceil(counts.max() * row_support_fraction)))
    if not len(supported):
        raise HangMeasurementError('pin: no supported top row')
    # 한 행의 돌출 노이즈를 거르기 위해 연속 지지 행을 요구한다.
    runs = np.split(supported, np.flatnonzero(np.diff(supported) != 1) + 1)
    run = next((r for r in runs if len(r) >= min_consecutive_rows), None)
    if run is None:
        raise HangMeasurementError('pin: no consecutive supported top rows')
    top = int(run[0])
    bottom = min(m.shape[0] - 1, top + max(1, int(np.ceil((ys.max() - top + 1) * top_fraction))) - 1)
    yy, xx = np.nonzero(m[top:bottom + 1])
    keep = np.isin(yy + top, run)
    if not keep.any():
        raise HangMeasurementError('pin: empty top band')
    return np.array([np.median(xx[keep]), float(top)])
