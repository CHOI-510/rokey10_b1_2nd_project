"""Conservative central palm support checks, before the existing depth geometry."""
import cv2
import numpy as np

from .hand_depth import top_layer_to_skip

CENTER_RADIUS_PX = 12
MIN_CENTER_SUPPORT = .65
MAX_CENTER_SPREAD_MM = 20.


def validate_surface(frame, mask, center, transform, min_z, max_z):
    depth = np.asarray(frame.depth, dtype=float) * float(frame.depth_scale_m) * 1000.
    height, width = depth.shape
    u, v = np.rint(center).astype(int)
    if not (0 <= u < width and 0 <= v < height and mask[v, u]):
        raise ValueError('PALM_OCCLUDED: center outside palm mask')
    yy, xx = np.ogrid[:height, :width]
    core = (xx-u)**2 + (yy-v)**2 <= CENTER_RADIUS_PX**2
    if np.count_nonzero(core & mask) < MIN_CENTER_SUPPORT * np.count_nonzero(core):
        raise ValueError('PALM_OCCLUDED: insufficient central mask area')
    # Support is relative to the ORIGINAL disk, not the remaining mask.
    # Otherwise 65% mask coverage * 65% depth coverage admits only 42%.
    required = MIN_CENTER_SUPPORT * np.count_nonzero(core)
    core &= mask
    # Check foreground even below the 250 mm usable-depth cutoff. A close
    # tool must not disappear merely because its depth cannot be used for XYZ.
    observed = core & np.isfinite(depth) & (depth >= 100.) & (depth <= 1500.)
    r, c = np.nonzero(observed)
    z = depth[r,c]
    K = np.asarray(frame.K, dtype=float).reshape(3,3)
    if not np.isfinite(K).all() or K[0,0] <= 0 or K[1,1] <= 0:
        raise ValueError('INSUFFICIENT_DEPTH: invalid intrinsics')
    x, y = (c-K[0,2])*z/K[0,0], (r-K[1,2])*z/K[1,1]
    base_z = transform[2,0]*x + transform[2,1]*y + transform[2,2]*z + transform[2,3]
    # 잡고 있는 공구가 손보다 높다. 가장 높은 면과 그 아래 15 mm 는 손 중앙으로 보지 않는다.
    drop = top_layer_to_skip(r, c, base_z, depth.shape, np.ones(z.shape, dtype=bool))
    if drop.any():
        keep = ~drop
        r, c, z, base_z = r[keep], c[keep], z[keep], base_z[keep]
    # Reject substantial central foreground, including too-close samples.
    foreground_points = (base_z > max_z) | (z <= 250.)
    if np.any(foreground_points):
        foreground = np.zeros(depth.shape, np.uint8)
        foreground[r[foreground_points], c[foreground_points]] = 1
        support = cv2.boxFilter(foreground, cv2.CV_32F, (7,7), normalize=False, borderType=cv2.BORDER_CONSTANT)
        if np.max(support) >= 30:
            raise ValueError('PALM_OCCLUDED: nearer surface in central palm')
    usable = z > 250.
    if np.count_nonzero(usable) < required:
        raise ValueError('INSUFFICIENT_DEPTH: central palm depth missing or too close')
    allowed = usable & (base_z > min_z) & (base_z <= max_z)
    if np.count_nonzero(allowed) < required:
        raise ValueError('PALM_OCCLUDED: central surface outside safe hand height')
    lo, hi = np.percentile(z[allowed], [10,90])
    if hi-lo > MAX_CENTER_SPREAD_MM:
        raise ValueError('PALM_OCCLUDED: ambiguous central depth surfaces')
    return mask


def exclude_tool_masks(palm, center, tool_masks):
    """Never take a known tool pixel as a hand; reject overlap at the center."""
    blocked = np.zeros(palm.shape, np.uint8)
    for mask in tool_masks:
        mask = np.asarray(mask)
        if mask.shape != palm.shape or mask.dtype != np.bool_:
            raise ValueError('PALM_OCCLUDED: invalid tool segmentation')
        blocked |= mask.astype(np.uint8)
    blocked = cv2.dilate(blocked, np.ones((5,5), np.uint8)).astype(bool)
    u, v = np.rint(center).astype(int)
    yy, xx = np.ogrid[:palm.shape[0], :palm.shape[1]]
    core = (xx-u)**2 + (yy-v)**2 <= CENTER_RADIUS_PX**2
    if np.any(blocked & core & palm):
        raise ValueError('PALM_OCCLUDED: detected tool overlaps palm center')
    return palm & ~blocked
