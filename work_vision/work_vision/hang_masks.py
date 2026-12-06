"""걸기 대상 선택 및 2D 기준점. 원본 Detection 마스크는 수정하지 않는다."""
import cv2
import numpy as np

from .hang_geometry import HangCalibrationError, HangMeasurementError

# Maximum size of one detached component and combined detached area ratio.
NOISE_LIMITS = {'ring': (300, .015), 'pin': (4, .02)}


def components(mask):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    areas = stats[1:, cv2.CC_STAT_AREA].astype(int)
    order = np.argsort(-areas, kind='stable')
    return labels, [int(i)+1 for i in order], [int(areas[i]) for i in order]


def noise_size(areas, name):
    limit, ratio_limit = NOISE_LIMITS[name]
    largest = max(areas[1:])
    ratio = sum(areas[1:]) / sum(areas)
    return largest <= limit and ratio <= ratio_limit, largest, limit, ratio, ratio_limit


def touches_edge(mask):
    return mask[[0, -1], :].any() or mask[:, [0, -1]].any()


def selection_roi(value, shape):
    """Validate native-image half-open ROI; None keeps legacy full-frame selection."""
    if value is None:
        return None
    h, w = shape
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or any(type(v) is not int for v in value)):
        raise HangCalibrationError('selection_roi must contain four integer pixels')
    x0, y0, x1, y1 = value
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise HangCalibrationError('selection_roi outside image or empty')
    return x0, y0, x1, y1


def ranked_candidates(detections, name, shape, min_area, min_conf, *, roi=None, log=lambda _: None):
    """Filter by centroid only; preserve original mask and selection rules."""
    roi = selection_roi(roi, shape)
    h, w = shape
    candidates = []
    for i, d in enumerate(detections):
        if d.class_id != name or not np.isfinite(d.confidence) or not min_conf <= d.confidence <= 1:
            continue
        m = np.asarray(d.mask)
        if m.shape != shape or m.dtype != bool:
            raise HangMeasurementError(f'{name}: invalid mask shape or type')
        if touches_edge(m):
            labels, ids, areas = components(m)
            if len(areas) < 2 or not noise_size(areas, name)[0]:
                continue
            m = labels == ids[0]
            if touches_edge(m):
                continue
        ys, xs = np.nonzero(m)
        if len(xs) < min_area:
            continue
        u, v = float(xs.mean()), float(ys.mean())
        inside = roi is None or (roi[0] <= u < roi[2] and roi[1] <= v < roi[3])
        if roi is not None:
            log(f'ROI 후보 | {name} #{i} | 중심 [{u:.1f}, {v:.1f}] px | 면적 {len(xs)} px | 신뢰도 {d.confidence:.1%} | '+('유지' if inside else '제외'))
        if not inside:
            continue
        distance = float(np.hypot(u - w/2, v - h/2))
        candidates.append((len(xs), distance, d))
    if roi is not None:
        log(f'ROI 결과 | {name} 유효 후보 {len(candidates)}개')
    if not candidates:
        raise HangMeasurementError(f'{name}: no valid candidate')
    return sorted(candidates, key=lambda c: -c[0] if name == 'ring' else c[1])


def select(detections, name, shape, min_area, min_conf, dominance=1., *, roi=None, log=lambda _: None):
    candidates = ranked_candidates(detections, name, shape, min_area, min_conf, roi=roi, log=log)
    if len(candidates) > 1:
        first, second = candidates[:2]
        if name == 'ring' and first[0] < dominance * second[0]:
            raise HangMeasurementError('ring: ambiguous candidates')
        if name == 'pin' and np.isclose(first[1], second[1], atol=1., rtol=0):
            raise HangMeasurementError('pin: ambiguous central candidates')
    area, _, detection = candidates[0]
    if roi is not None:
        log(f'ROI 선택 | {name} | 면적 {area} px | 신뢰도 {detection.confidence:.1%}')
    return detection


def single_component(mask):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    if count != 2:
        raise HangMeasurementError('mask fragmented; cannot verify complete geometry')
    return labels == 1


def ring_center(mask, edge_margin_px, min_radius_px, *, known_single=False):
    """채워진 외곽 라벨의 내접원. 재질 폭+오차 여유만큼 경계를 제외한다.

    RGB에서 실제 개구부를 분할한 것이 아니므로 내부 가림은 별도 검증 필요.
    """
    ys, xs = np.nonzero(mask)
    if not xs.size:
        raise HangMeasurementError('ring: empty mask')
    x0, x1, y0, y1 = xs.min(), xs.max()+1, ys.min(), ys.max()+1
    m = mask[y0:y1, x0:x1]
    if not known_single:
        m = single_component(m)
    # This model must label the filled outer silhouette. Reject holes instead of
    # accidentally selecting material as the opening.
    contours, hierarchy = cv2.findContours(m.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is not None and np.any(hierarchy[0,:,3] >= 0):
        raise HangMeasurementError('ring: unexpected hole in filled silhouette')
    m = np.pad(m, 1)
    dist = cv2.distanceTransform(m.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    peak = float(dist.max())
    if peak - edge_margin_px < min_radius_px:
        raise HangMeasurementError('ring: insufficient estimated opening')
    # An elongated opening can have many equal maxima. Use a supported peak
    # pixel nearest their center instead of the first pixel in scan order.
    peaks = np.argwhere(dist == peak)
    nearest = np.argmin(np.sum((peaks - peaks.mean(axis=0)) ** 2, axis=1))
    dy, dx = peaks[nearest]
    return np.array([x0 + dx - 1, y0 + dy - 1], dtype=float)


def pin_tip(mask, top_fraction, row_support_fraction, min_consecutive_rows=1, *, known_single=False):
    """영상 위쪽이 자유단이라는 티칭 조건. 얇은 이상 돌출 행 제외 후 상단 X 중앙값."""
    m = mask if known_single else single_component(mask)
    ys, _ = np.nonzero(m)
    counts = m.sum(axis=1)
    # A short wide artifact must not set the support threshold for the whole Pin.
    width = np.percentile(counts[ys.min():ys.max() + 1], 90)
    supported = np.flatnonzero(counts >= max(1, np.ceil(width * row_support_fraction)))
    # 한 행의 돌출 노이즈를 거르기 위해 연속 지지 행을 요구한다.
    runs = np.split(supported, np.flatnonzero(np.diff(supported) != 1) + 1)
    run = next((r for r in runs if len(r) >= min_consecutive_rows), None)
    if run is None:
        raise HangMeasurementError('pin: no consecutive supported top rows')
    top = int(run[0])
    bottom = min(m.shape[0] - 1, top + max(1, int(np.ceil((ys.max() - top + 1) * top_fraction))) - 1)
    yy, xx = np.nonzero(m[top:bottom + 1])
    keep = np.isin(yy + top, run)
    u = float(np.median(xx[keep]))
    # Use a supported pixel on the actual top row, not a point outside the mask.
    row = np.flatnonzero(m[top])
    u = float(row[np.argmin(abs(row-u))])
    return np.array([u, float(top)])
