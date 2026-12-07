"""Pure wrist RGB-D geometry; MediaPipe inference belongs to work_hand."""
import math

import cv2
import numpy as np
from work_common import geometry as g


def finite(value, n):
    a = np.asarray(value, dtype=float)
    if a.shape != (n,) or not np.isfinite(a).all():
        raise ValueError('invalid vector')
    return a


def wrist_transform(capture_posx, T_tcp_cam):
    hand_eye = np.asarray(T_tcp_cam, dtype=float)
    if (hand_eye.shape != (4, 4) or not np.isfinite(hand_eye).all()
            or not np.allclose(hand_eye[3], [0, 0, 0, 1])
            or not np.allclose(hand_eye[:3, :3].T @ hand_eye[:3, :3], np.eye(3), atol=1e-3)
            or not np.isclose(np.linalg.det(hand_eye[:3, :3]), 1.0, atol=1e-3)):
        raise ValueError('invalid hand-eye transform')
    transform = g.posx_to_matrix(finite(capture_posx, 6)) @ hand_eye
    if transform[2, 2] > -0.95:
        raise ValueError('wrist camera must face down for hand depth')
    return transform


HAND_DEPTH_MIN_MM = 250.0
HAND_DEPTH_NEAR_PERCENTILE = 10.0
HAND_DEPTH_NEAR_BAND_MM = 10.0
HAND_DEPTH_SUPPORT_WINDOW = (7, 7)
HAND_DEPTH_SUPPORT_MIN = 30


def palm_xyz(frame, xy, transform, min_z, max_z, *, palm_masks=None, preferred_uv=None, verified_ring_hole=None):
    """RGB 손바닥 영역 안의 유효 깊이를 우선 측정한다. 영역 밖의 물체는 후보에서 제외한다."""
    xy = finite(xy, 2)
    depth = np.asarray(frame.depth, dtype=float)
    if depth.ndim != 2 or depth.shape != frame.color.shape[:2]:
        raise ValueError('aligned depth required')
    scale = float(frame.depth_scale_m) * 1000.
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError('invalid depth scale')
    K = np.asarray(frame.K, dtype=float).reshape(3, 3)
    if not np.isfinite(K).all() or K[0,0] <= 0 or K[1,1] <= 0:
        raise ValueError('invalid intrinsics')
    depth_mm = depth * scale
    valid = np.isfinite(depth_mm) & (depth_mm >= 100) & (depth_mm <= 1500)
    rows, cols = np.nonzero(valid)
    z = depth_mm[rows, cols]
    x = (cols - K[0, 2]) * z / K[0, 0]
    y = (rows - K[1, 2]) * z / K[1, 1]
    base_x, base_y, base_z = (
        rx * x + ry * y + rz * z + offset for rx, ry, rz, offset in transform[:3]
    )
    distance = np.hypot(base_x - xy[0], base_y - xy[1])
    in_palm = np.ones(z.shape, dtype=bool)
    if palm_masks is not None:
        matching = []
        for palm_mask in palm_masks:
            palm_mask = np.asarray(palm_mask)
            if palm_mask.shape != depth.shape or palm_mask.dtype != np.bool_:
                raise ValueError('aligned RGB palm mask required')
            inside = palm_mask[rows, cols]
            # 높이로 손을 고르지 않는다. 가까운 물체에 가려진 손을 먼저 배제하면
            # 뒤에 있는 다른 손이나 배경으로 대상을 바꿀 수 있다.
            if np.count_nonzero(inside & (distance <= 65.)) >= 30:
                matching.append(inside)
        if len(matching) != 1:
            raise ValueError('multiple RGB palm candidates near top-view XY' if matching
                             else 'no RGB palm near top-view XY')
        in_palm = matching[0]

    # Without RGB, retain the original conservative check. With a matched
    # palm mask, require dense foreground support; a thin rim or isolated
    # depth return may overlap the mask without obscuring the palm surface.
    closer = in_palm & (distance <= 25.) & (base_z > max_z)
    if closer.any():
        if palm_masks is None:
            raise ValueError('hand target obscured by closer depth')
        close_rows, close_cols = rows[closer], cols[closer]
        close_rows = close_rows - close_rows.min()
        close_cols = close_cols - close_cols.min()
        foreground = np.zeros((close_rows.max() + 1, close_cols.max() + 1), dtype=np.uint8)
        foreground[close_rows, close_cols] = 1
        # Use the same local sample support as the valid palm depth band.
        support = cv2.boxFilter(foreground, cv2.CV_32F, HAND_DEPTH_SUPPORT_WINDOW, normalize=False,
                                borderType=cv2.BORDER_CONSTANT)
        if np.any(support[close_rows, close_cols] >= HAND_DEPTH_SUPPORT_MIN):
            raise ValueError('hand target obscured by closer depth')

    # 최소 촬영 거리와 높이 범위는 손 영역을 얻은 뒤에도 완화하지 않는다.
    near = (in_palm & (z > HAND_DEPTH_MIN_MM) & (distance <= 65.)
            & (base_z > min_z) & (base_z <= max_z))
    if not near.any():
        raise ValueError('no palm-sized depth surface near top-view XY')
    mask = np.zeros(depth.shape, dtype=np.uint8)
    mask[rows[near], cols[near]] = 1
    # Only use pixels at least 15 mm inside a candidate silhouette, away from
    # depth edges, fingers and thin tool features. Require one such region.
    padded = np.pad(mask, 1)
    interior_px = cv2.distanceTransform(padded, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[1:-1, 1:-1]
    radius_mm = interior_px[rows, cols] * z / max(K[0, 0], K[1, 1])
    supported = near & (radius_mm >= 15.)
    if not supported.any():
        raise ValueError('no palm-sized depth surface near top-view XY')
    _, labels = cv2.connectedComponents(mask, connectivity=8)
    indices = np.flatnonzero(supported)
    if np.unique(labels[rows[indices], cols[indices]]).size != 1:
        # A filled ring ROI can split one visible palm into a hole and an
        # exterior. Select the measured hole component only if independently
        # verified by the ring depth separation and all supported surfaces
        # have the same depth band. Never merge disconnected depth geometry.
        uv = finite(preferred_uv, 2) if preferred_uv is not None else None
        hole = np.asarray(verified_ring_hole) if verified_ring_hole is not None else None
        if uv is None or hole is None or hole.shape != depth.shape or hole.dtype != np.bool_:
            raise ValueError('multiple depth candidates near top-view XY')
        u, v = np.rint(uv).astype(int)
        if (not (0 <= u < depth.shape[1] and 0 <= v < depth.shape[0])
                or not hole[v, u] or labels[v, u] == 0
                or np.ptp(np.percentile(z[indices], [10, 90])) > 20.):
            raise ValueError('multiple depth candidates near top-view XY')
        label = labels[v, u]
        indices = indices[labels[rows[indices], cols[indices]] == label]
        if not indices.size:
            raise ValueError('no supported ring-hole palm surface')
    # A low percentile avoids choosing an isolated minimum-depth pixel.
    near_depth = float(np.percentile(z[indices], HAND_DEPTH_NEAR_PERCENTILE))
    lower = near_depth - HAND_DEPTH_NEAR_BAND_MM
    upper = near_depth + HAND_DEPTH_NEAR_BAND_MM
    band = indices[(z[indices] >= lower) & (z[indices] <= upper)]
    band_mask = np.zeros(depth.shape, dtype=np.uint8)
    in_band = near & (z >= lower) & (z <= upper)
    band_mask[rows[in_band], cols[in_band]] = 1
    counts = cv2.boxFilter(band_mask, cv2.CV_32F, HAND_DEPTH_SUPPORT_WINDOW,
                           normalize=False, borderType=cv2.BORDER_CONSTANT)
    band = band[counts[rows[band], cols[band]] >= HAND_DEPTH_SUPPORT_MIN]
    if not band.size:
        raise ValueError('no supported near-depth band')
    if preferred_uv is None:
        i = band[np.argmin(distance[band])]
    else:
        uv = finite(preferred_uv, 2)
        pixel_distance = np.hypot(cols[band]-uv[0], rows[band]-uv[1])
        i = band[np.argmin(pixel_distance)]
    row, col = rows[i], cols[i]
    label = labels[row, col]
    window = np.s_[max(0, row - 3):row + 4, max(0, col - 3):col + 4]
    local_depth = depth_mm[window]
    depths = local_depth[(labels[window] == label)
                         & (local_depth >= lower) & (local_depth <= upper)]
    if depths.size < HAND_DEPTH_SUPPORT_MIN or np.ptp(depths) > 35.:
        raise ValueError('insufficient or discontinuous palm depth')
    point = g.transform(transform, g.deproject(col, row, float(np.median(depths)), K))
    if not min_z < point[2] <= max_z:
        raise ValueError('measured point outside palm height range')
    return finite(point, 3)


def stable_xyz(samples, tolerance=10., duration=.5, minimum=3):
    if len(samples) < minimum:
        return None
    t = np.array([s[0] for s in samples], dtype=np.int64)
    if np.any(np.diff(t) <= 0) or np.any(np.diff(t) > 1_000_000_000) or t[-1]-t[0] < duration*1e9:
        return None
    p = np.array([finite(s[1],3) for s in samples])
    if np.max(np.linalg.norm(p[:,None]-p[None,:],axis=2)) > tolerance:
        return None
    # Return the actual latest observed point, not a synthetic point with a misleading stamp.
    return p[-1]
