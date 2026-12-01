# STATUS: PARTIAL | 비전 | 공통 PCA 및 단면 분석
"""tool_grasp의 03_pca, 04_width_profile, 05_grasp_rule 연산을 분리."""
import cv2
import numpy as np

BINS = 100


def global_pca(mask):
    mask = np.asarray(mask)
    if mask.ndim != 2 or not mask.size:
        raise ValueError('invalid mask shape')
    mask = mask.astype(bool)
    if mask[[0, -1], :].any() or mask[:, [0, -1]].any():
        raise ValueError('mask touches image border')
    ys, xs = np.nonzero(mask)
    pts = np.column_stack((xs, ys)).astype(np.float32)
    if len(pts) < 50:
        raise ValueError('insufficient mask pixels')
    mean, axes, values = cv2.PCACompute2(pts, mean=None)
    c, a = mean[0], axes[0].copy()
    if values[0, 0] / max(values[1, 0], 1e-9) < 2:
        raise ValueError('insufficient elongated shape')
    if a[1] < 0 or (a[1] == 0 and a[0] < 0):
        a = -a
    b = np.array([-a[1], a[0]])
    s = (pts - c) @ a
    return mask, c, a, b, float(s.min()), float(s.max()), pts


def runs(flags):
    e = np.flatnonzero(np.diff(np.r_[False, flags, False]))
    return list(zip(e[::2], e[1::2] - 1))


def section(mask, origin, normal):
    ts = np.arange(-np.hypot(*mask.shape), np.hypot(*mask.shape) + 1, .5)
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
    rec = [section(mask, c + s * a, b) for s in ss]
    count = np.array([r[0] for r in rec])
    widths = np.array([np.linalg.norm(r[2] - r[1]) + .5 if r[0] else 0 for r in rec])
    pad = np.pad(widths, 2, mode='edge')
    smooth = np.array([np.median(pad[i:i+5]) for i in range(BINS)])
    centers = np.array([(r[1] + r[2]) / 2 if r[0] else [np.nan, np.nan] for r in rec])
    return ss, count, widths, smooth, centers


def broad_end(smooth):
    """기존 35개 구간의 85번째 백분위수 비교; -1=lo, +1=hi, 0=불명."""
    left, right = np.percentile(smooth[:35], 85), np.percentile(smooth[-35:], 85)
    if min(left, right) <= 0 or max(left, right) / min(left, right) < 1.25:
        return 0
    return 1 if right > left else -1


def local_grasp(mask, c, a, b, ss, count, centers, target, fitlo, fithi):
    ids = np.arange(BINS)
    sel = (count == 1) & np.isfinite(centers[:, 0]) & (ids >= fitlo) & (ids <= fithi)
    if sel.sum() < 5:
        raise ValueError('insufficient single-section local support')
    local = centers[sel].astype(np.float32)
    _, axes, values = cv2.PCACompute2(local, mean=None)
    if values[0, 0] <= 0:
        raise ValueError('degenerate local axis')
    axis = axes[0]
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
