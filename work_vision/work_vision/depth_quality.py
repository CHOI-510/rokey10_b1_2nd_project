"""Local grasp depth only.
Occupancy projection remains separate and unchanged in the team geometry module.
"""
import numpy as np
from work_common import geometry as g
from . import grasp_settings as S


def _geometry(geo, det, frame):
    mask = np.asarray(det.mask, dtype=bool)
    depth = np.asarray(frame.depth)
    try:
        K = np.asarray(frame.K, dtype=float).reshape(3, 3)
        scale = float(frame.depth_scale_m) * 1000.
        T = g.posx_to_matrix(frame.capture_posx) @ geo.T_tcp_cam
    except (ValueError, TypeError, AttributeError) as e:
        raise ValueError('invalid depth geometry') from e
    if (mask.ndim != 2 or depth.shape != mask.shape or not np.isfinite(scale)
            or scale <= 0 or not np.isfinite(K).all() or min(K[0,0], K[1,1]) <= 0
            or T.shape != (4,4) or not np.isfinite(T).all()):
        raise ValueError('invalid depth geometry')
    return mask, depth, K, scale, T


def _pixel(uv, shape):
    uv = np.asarray(uv, dtype=float)
    if uv.shape != (2,) or not np.isfinite(uv).all():
        raise ValueError('invalid depth pixel')
    h, w = shape
    u, v = uv
    x, y = np.rint(uv).astype(int)
    if not (0 <= u < w and 0 <= v < h and 0 <= x < w and 0 <= y < h):
        raise ValueError('depth pixel outside image')
    return u, v, x, y


def _depth_values(mask, depth, scale):
    return depth[mask & np.isfinite(depth) & (depth > 0)].astype(float) * scale


def _project(u, v, vals, max_spread, K, T):
    p10, med, p90 = np.percentile(vals, (10, 50, 90))
    if p90 - p10 > max_spread:
        raise ValueError('inconsistent depth')
    p = g.transform(T, g.deproject(u, v, med, K))
    if not np.isfinite(p).all():
        raise ValueError('invalid projected depth')
    return p


def _local_projector(geo, det, frame, min_samples, max_spread):
    mask, depth, K, scale, T = _geometry(geo, det, frame)
    h, w = mask.shape
    def project(uv):
        u, v, x, y = _pixel(uv, mask.shape)
        for r in S.DEPTH_RADII_PX:
            win = (slice(max(0,y-r),min(h,y+r+1)), slice(max(0,x-r),min(w,x+r+1)))
            vals = _depth_values(mask[win], depth[win], scale)
            if vals.size >= min_samples:
                return _project(u,v,vals,max_spread,K,T)
        raise ValueError('insufficient local depth samples')
    return project


def grasp_projector(geo, det, frame, tool):
    if not geo.needs_depth:
        return geo.projector(det, frame, tool)
    return _local_projector(geo,det,frame,S.DEPTH_MIN_SAMPLES,S.DEPTH_MAX_P90_P10_MM)

