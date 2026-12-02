"""걸기 대상 선택 및 2D 기준점. 원본 Detection 마스크는 수정하지 않는다."""
import cv2
import numpy as np

from .hang_geometry import HangMeasurementError


def select(detections, name, shape, min_area, min_conf, dominance=1.):
    """Full image: ring by dominant area, pin by nearest image center."""
    h, w = shape
    candidates = []
    for d in detections:
        if d.class_id != name or not np.isfinite(d.confidence) or not min_conf <= d.confidence <= 1:
            continue
        m = np.asarray(d.mask)
        if m.shape != shape or m.dtype != bool:
            raise HangMeasurementError(f'{name}: invalid mask shape or type')
        ys, xs = np.nonzero(m)
        if len(xs) < min_area:
            continue
        if xs.min() == 0 or ys.min() == 0 or xs.max() == w - 1 or ys.max() == h - 1:
            continue
        distance = float(np.hypot(xs.mean() - w/2, ys.mean() - h/2))
        candidates.append((len(xs), distance, d))
    if not candidates:
        raise HangMeasurementError(f'{name}: no valid candidate')
    if name == 'ring':
        candidates.sort(key=lambda x: (x[0], x[2].confidence), reverse=True)
        if len(candidates)>1 and candidates[0][0] < dominance*candidates[1][0]:
            raise HangMeasurementError('ring: ambiguous candidates')
        # Conflicting area and confidence evidence is treated conservatively.
        if len(candidates)>1 and any(x[2].confidence > candidates[0][2].confidence for x in candidates[1:]):
            raise HangMeasurementError('ring: area and confidence disagree')
    else:
        candidates.sort(key=lambda x: x[1])
        if len(candidates)>1 and np.isclose(candidates[0][1],candidates[1][1],atol=1.,rtol=0.):
            raise HangMeasurementError('pin: ambiguous central candidates')
    return candidates[0][2]


def single_component(mask):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    if count != 2:
        raise HangMeasurementError('mask fragmented; cannot verify complete geometry')
    return labels == 1


def ring_center(mask, edge_margin_px, min_radius_px):
    """채워진 외곽 라벨의 내접원. 재질 폭+오차 여유만큼 경계를 제외한다.

    RGB에서 실제 개구부를 분할한 것이 아니므로 내부 가림은 별도 검증 필요.
    """
    ys, xs = np.nonzero(mask)
    if not xs.size:
        raise HangMeasurementError('ring: empty mask')
    x0, x1, y0, y1 = xs.min(), xs.max()+1, ys.min(), ys.max()+1
    m = single_component(mask[y0:y1, x0:x1])
    # This model must label the filled outer silhouette. Reject holes instead of
    # accidentally selecting material as the opening.
    contours, hierarchy = cv2.findContours(m.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is not None and np.any(hierarchy[0,:,3] >= 0):
        raise HangMeasurementError('ring: unexpected hole in filled silhouette')
    m = np.pad(m, 1)
    dist = cv2.distanceTransform(m.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    radius = float(dist.max()) - edge_margin_px
    if radius < min_radius_px:
        raise HangMeasurementError('ring: insufficient estimated opening')
    _, _, _, uv = cv2.minMaxLoc(dist)
    return np.asarray(uv, dtype=float) + [x0-1, y0-1]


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
    u = float(np.median(xx[keep]))
    # Use a supported pixel on the actual top row, not a point outside the mask.
    row = np.flatnonzero(m[top])
    u = float(row[np.argmin(abs(row-u))])
    return np.array([u, float(top)])
