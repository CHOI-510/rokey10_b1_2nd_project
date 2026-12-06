"""Conservative central palm support checks, before the existing depth geometry."""
import cv2
import numpy as np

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
    core &= mask
    valid = core & np.isfinite(depth) & (depth > 250.) & (depth <= 1500.)
    if np.count_nonzero(valid) < MIN_CENTER_SUPPORT * np.count_nonzero(core):
        raise ValueError('INSUFFICIENT_DEPTH: central palm depth missing or too close')
    r, c = np.nonzero(valid)
    z = depth[r,c]
    K = np.asarray(frame.K, dtype=float).reshape(3,3)
    x, y = (c-K[0,2])*z/K[0,0], (r-K[1,2])*z/K[1,1]
    base_z = transform[2,0]*x + transform[2,1]*y + transform[2,2]*z + transform[2,3]
    # Reject substantial central occlusion, including two separated in-band surfaces.
    allowed = (base_z > min_z) & (base_z <= max_z)
    if np.any(base_z > max_z):
        foreground = np.zeros(depth.shape, np.uint8)
        foreground[r[base_z > max_z], c[base_z > max_z]] = 1
        support = cv2.boxFilter(foreground, cv2.CV_32F, (7,7), normalize=False, borderType=cv2.BORDER_CONSTANT)
        if np.max(support) >= 30:
            raise ValueError('PALM_OCCLUDED: nearer surface in central palm')
    if np.count_nonzero(allowed) < MIN_CENTER_SUPPORT * np.count_nonzero(core):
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
