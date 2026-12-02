# STATUS: PARTIAL | 비전 | 공통 PCA 및 단면 분석
"""tool_grasp의 03_pca, 04_width_profile, 05_grasp_rule 연산을 분리."""
import cv2
import numpy as np

from . import grasp_settings as S

BINS = S.BINS


def global_pca(mask):
    mask = np.asarray(mask)
    if mask.ndim != 2 or not mask.size:
        raise ValueError('invalid mask shape')
    mask = mask.astype(bool, copy=False)
    if mask[[0, -1], :].any() or mask[:, [0, -1]].any():
        raise ValueError('mask touches image border')
    ys, xs = np.nonzero(mask)
    pts = np.column_stack((xs, ys)).astype(np.float32)
    if len(pts) < S.MIN_AREA:
        raise ValueError('insufficient mask pixels')
    mean, axes, values = cv2.PCACompute2(pts, mean=None)
    c, a = mean[0], axes[0].copy()
    if values[0, 0] / max(values[1, 0], 1e-9) < S.GLOBAL_MIN_RATIO:
        raise ValueError('insufficient elongated shape')
    if a[1] < 0 or (a[1] == 0 and a[0] < 0):
        a = -a
    b = np.array([-a[1], a[0]])
    s = (pts[:, 0] - c[0]) * a[0] + (pts[:, 1] - c[1]) * a[1]
    return mask, c, a, b, float(s.min()), float(s.max()), pts


def runs(flags):
    e = np.flatnonzero(np.diff(np.r_[False, flags, False]))
    return list(zip(e[::2], e[1::2] - 1))


def _samples(mask, origin, normal, bbox):
    # Restrict the original 0.5px sampling lattice to the foreground bbox.
    # A 1px margin preserves rounded boundary pixels.
    x0, y0, x1, y1 = bbox
    lo, hi = -np.inf, np.inf
    for o, d, mn, mx in zip(origin, normal, (x0-1,y0-1), (x1+1,y1+1)):
        if abs(d) < 1e-12:
            if not mn <= o <= mx:
                return np.empty(0)
            continue
        u, v = sorted(((mn-o)/d, (mx-o)/d))
        lo, hi = max(lo,u), min(hi,v)
    radius = np.hypot(*mask.shape)
    first = max(0, int(np.ceil((lo+radius)*2)))
    last = min(int(np.ceil((2*radius+1)*2))-1, int(np.floor((hi+radius)*2)))
    return -radius + .5*np.arange(first,last+1)


def section(mask, origin, normal, bbox=None):
    if bbox is None:
        x,y,w,h = cv2.boundingRect(mask.astype(np.uint8))
        bbox = (x,y,x+w-1,y+h-1)
    ts = _samples(mask, origin, normal, bbox)
    if not ts.size:
        return 0, None, None
    x, y = np.rint(origin + ts[:, None] * normal).astype(int).T
    valid = (x >= 0) & (x < mask.shape[1]) & (y >= 0) & (y < mask.shape[0])
    hit = np.zeros(len(ts), bool)
    hit[valid] = mask[y[valid], x[valid]]
    rr = runs(hit)
    if not rr:
        return 0, None, None
    l, r = max(rr, key=lambda q: q[1] - q[0])
    return len(rr), origin + ts[l] * normal, origin + ts[r] * normal


def width_profile(mask, c, a, b, lo, hi):
    edges = np.linspace(lo, hi, BINS + 1)
    ss = (edges[:-1] + edges[1:]) / 2
    x,y,w,h = cv2.boundingRect(mask.astype(np.uint8))
    bbox = (x,y,x+w-1,y+h-1)
    rec = [section(mask, c + s * a, b, bbox) for s in ss]
    count = np.array([r[0] for r in rec])
    widths = np.array([np.linalg.norm(r[2] - r[1]) + .5 if r[0] else 0 for r in rec])
    pad = np.pad(widths, 2, mode='edge')
    smooth = np.median(np.lib.stride_tricks.sliding_window_view(pad, 5), axis=1)
    centers = np.array([(r[1] + r[2]) / 2 if r[0] else [np.nan, np.nan] for r in rec])
    return ss, count, widths, smooth, centers


def broad_end(smooth, min_ratio=1.25):
    """기존 35개 구간의 85번째 백분위수 비교; -1=lo, +1=hi, 0=불명."""
    left, right = np.percentile(smooth[:S.END_BINS], S.END_PERCENTILE), np.percentile(smooth[-S.END_BINS:], S.END_PERCENTILE)
    if min(left, right) <= 0 or max(left, right) / min(left, right) < min_ratio:
        return 0
    return 1 if right > left else -1


def local_grasp(mask, c, a, b, ss, count, centers, target, fitlo, fithi):
    ids = np.arange(BINS)
    sel = (count == 1) & np.isfinite(centers[:, 0]) & (ids >= fitlo) & (ids <= fithi)
    if sel.sum() < S.LOCAL_MIN_SUPPORT:
        raise ValueError('insufficient single-section local support')
    local = centers[sel].astype(np.float32)
    mean, axes, values = cv2.PCACompute2(local, mean=None)
    if values[0, 0] <= 0:
        raise ValueError('degenerate local axis')
    axis = axes[0]
    major, minor = map(float, values.ravel()[:2])
    if not np.all(np.isfinite([major, minor])) or major/max(minor, 1e-9) < S.LOCAL_MIN_RATIO:
        raise ValueError('poor local PCA eigenvalue ratio')
    if np.sqrt(max(minor, 0.0)) > S.LOCAL_MAX_RMS_PX:
        raise ValueError('excessive local PCA residual')
    along = (local-mean[0]) @ axis
    if np.ptp(along) < S.LOCAL_MIN_SPAN_PX:
        raise ValueError('insufficient local PCA span')
    normal = np.array([-axis[1], axis[0]])
    s0 = float(np.interp(target, ids, ss))
    n, A, B = section(mask, c + s0 * a, b)
    if n != 1:
        raise ValueError('midpoint has no unique cross-section')
    n, A, B = section(mask, (A+B)/2, normal)
    if n != 1:
        raise ValueError('local closing line has no unique cross-section')
    center = (A+B)/2
    x, y = np.rint(center).astype(int)
    if not (0 <= x < mask.shape[1] and 0 <= y < mask.shape[0] and mask[y, x]):
        raise ValueError('center outside mask')
    return center, axis, A, B
