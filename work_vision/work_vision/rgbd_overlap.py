"""RGB-D worktable occlusion inference, calibrated height in mm.
Priority is diagnostic only; not permission to move or certify collision clearance.
The RGB-only analyzer remains separate. No new ROS interfaces or robot commands.
"""
from dataclasses import dataclass
import cv2
import numpy as np
from .overlap_analysis import State, Result, Settings, _shape, _near_boxes


@dataclass(frozen=True)
class DepthSettings:
    # V3 worktable trial settings, native 640x480 pixels.
    near_px: int = 4
    local_px: int = 20
    erode_px: int = 1
    min_samples: int = 10
    min_valid_ratio: float = .30
    min_delta_mm: float = 5.
    max_spread_mm: float = 25.
    min_height_mm: float = -3.
    min_bridge_cover: float = .65
    strong_cover: float = .85
    connected_fraction: float = .90
    adjacent_max_overlap_fraction: float = .01


def base_height_map(depth, K, scale_m, T):
    """Aligned rectified color-depth, optical Z raw units, T in mm."""
    depth=np.asarray(depth,dtype=float); K=np.asarray(K,dtype=float).reshape(3,3); T=np.asarray(T,dtype=float)
    if depth.ndim!=2 or T.shape!=(4,4) or not np.isfinite(T).all() or not np.isfinite(K).all() or min(K[0,0],K[1,1])<=0 or not np.isfinite(scale_m) or scale_m<=0:
        raise ValueError('invalid RGB-D calibration')
    R=T[:3,:3]
    if not np.allclose(R.T@R,np.eye(3),atol=1e-3) or not np.isclose(np.linalg.det(R),1,atol=1e-3) or not np.allclose(T[3],[0,0,0,1]):
        raise ValueError('invalid rigid transform')
    v,u=np.indices(depth.shape); z=depth*scale_m*1000
    h=T[2,0]*(u-K[0,2])*z/K[0,0]+T[2,1]*(v-K[1,2])*z/K[1,1]+T[2,2]*z+T[2,3]
    h[~np.isfinite(depth)|(depth<=0)]=np.nan
    return h



def _sample(region, z, cfg, *, strict=True):
    """Always keep the median and quality metrics for diagnostics if available."""
    count = int(np.count_nonzero(region))
    values = z[region & np.isfinite(z)]
    q = dict(samples=int(values.size), region_pixels=count,
             valid_ratio=float(values.size / max(count, 1)),
             spread_mm=None, median_mm=None, reason='',
             spread_limit_mm=cfg.max_spread_mm if strict else None)
    if values.size:
        p10, med, p90 = np.percentile(values, [10, 50, 90])
        q.update(median_mm=float(med), spread_mm=float(p90-p10))
    if values.size < cfg.min_samples or q['valid_ratio'] < cfg.min_valid_ratio:
        q['reason'] = 'insufficient_depth'
    elif strict and q['spread_mm'] > cfg.max_spread_mm:
        q['reason'] = 'depth_spread'
    return (None if q['reason'] else q['median_mm']), q


def _bridge_rgbd(lower, upper, cfg):
    """Two significant fragments, both near upper, covered centroid-line gap.
    Unlike RGB-only _bridge, does not require each fragment to be elongated:
    tool heads and handles have different shapes. Depth is auxiliary.
    """
    if lower.connected or len(lower.parts) != 2 or not upper.connected:
        return None
    a, b = lower.parts
    ca, cb = a.mean(0), b.mean(0)
    d = cb-ca
    length = np.linalg.norm(d)
    if length < 1e-6:
        return None
    axis = d/length
    start, end = float((a@axis).max()), float((b@axis).min())
    if end-start < cfg.min_gap_px:
        return None
    for part in (a,b):
        xy = part.astype(int)
        if not upper.near[xy[:,1], xy[:,0]].any():
            return None
    t = np.linspace(start+.5, end-.5, max(3, int(np.ceil(end-start))))
    xy = np.rint(ca + (t-ca@axis)[:,None]*axis).astype(int)
    h,w = upper.mask.shape
    if np.any((xy[:,0]<0)|(xy[:,0]>=w)|(xy[:,1]<0)|(xy[:,1]>=h)):
        return None
    cover = float(upper.mask[xy[:,1],xy[:,0]].mean())
    return cover if cover >= cfg.min_bridge_cover else None


def bridge_decision(cover, signed_delta_mm, cfg=DepthSettings()):
    """Mask-first rule. signed_delta = predicted upper Z minus lower Z.

    None means a Depth sample did not pass its independent quality gate.
    A small, inconclusive delta is not a reliable contradiction. A strong
    bridge may survive missing/inconclusive Depth, but never reliable conflict.
    This result is a relation estimate, not a motion permission.
    """
    if signed_delta_mm is None or not np.isfinite(signed_delta_mm):
        evidence = 'UNAVAILABLE'
    elif signed_delta_mm >= cfg.min_delta_mm:
        evidence = 'SUPPORT'
    elif signed_delta_mm <= -cfg.min_delta_mm:
        evidence = 'CONFLICT'
    else:
        evidence = 'INCONCLUSIVE'
    accepted = (cover is not None and np.isfinite(cover) and
                cover >= cfg.min_bridge_cover and evidence != 'CONFLICT' and
                (cover >= cfg.strong_cover or evidence == 'SUPPORT'))
    source = ('mask_depth' if evidence == 'SUPPORT' else 'mask_only') if accepted else None
    return bool(accepted), evidence, source


def analyze_rgbd(detections, base_z, table_z_mm, cfg=DepthSettings()):
    """Return (Result, representative surface heights, exclusive inner masks).

    Whole-mask height is diagnostic, not a gate on CLEAR/UPPER. A valid
    grasp still needs the independent strict local PCA/depth checks.
    All instance IDs are frame-local id(d); pass ALL detections before filtering.
    """
    dets = list(detections)
    z = np.array(base_z, dtype=float, copy=True)
    if z.ndim != 2 or not np.isfinite(table_z_mm):
        raise ValueError('invalid table height map')
    if not (cfg.near_px >= 1 and cfg.local_px >= cfg.near_px and cfg.erode_px >= 0
            and 0 < cfg.min_valid_ratio <= 1 and cfg.min_samples > 0
            and cfg.max_spread_mm > 0 and cfg.min_delta_mm > 0
            and 0 < cfg.min_bridge_cover <= cfg.strong_cover <= 1
            and 0 < cfg.connected_fraction <= 1
            and 0 <= cfg.adjacent_max_overlap_fraction <= .05):
        raise ValueError('invalid overlap settings')
    z[z < table_z_mm+cfg.min_height_mm] = np.nan
    if any(np.asarray(d.mask).shape != z.shape for d in dets):
        raise ValueError('mask/depth mismatch')
    def kernel(r):
        return cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*r+1,)*2)
    def dilate(m,r):
        return cv2.dilate(m.astype(np.uint8),kernel(r)).astype(bool)
    sc = Settings(near_px=cfg.near_px, min_bridge_cover=cfg.min_bridge_cover,
                  connected_fraction=cfg.connected_fraction)
    k = kernel(cfg.near_px)
    shapes = {id(d):_shape(d.mask,sc,k) for d in dets}
    ids = list(shapes)
    masks = {id(d):np.asarray(d.mask,dtype=bool) for d in dets}
    occupancy = np.zeros(z.shape,np.uint16)
    for m in masks.values():
        occupancy += m
    inner = {i:cv2.erode(m.astype(np.uint8),kernel(cfg.erode_px)).astype(bool)
             & (occupancy==1) for i,m in masks.items()}
    stats = {i:_sample(inner[i],z,cfg,strict=False) for i in ids}
    visible = {i:stats[i][0] for i in ids}
    quality = {i:stats[i][1] for i in ids}
    blocked = {i:set() for i in ids}
    adjacent = {i:set() for i in ids}
    uncertain = {i:set() for i in ids}
    evidence = []
    local_masks = {i:dilate(a.mask,cfg.local_px) for i,a in shapes.items() if a is not None}
    for n,i in enumerate(ids):
        a = shapes[i]
        if a is None:
            continue
        for j in ids[n+1:]:
            b = shapes[j]
            if b is None or not _near_boxes(a.bbox,b.bbox,cfg.near_px):
                continue
            if not (np.any(a.near&b.mask) or np.any(b.near&a.mask)):
                continue
            za,qa = _sample(inner[i]&local_masks[j],z,cfg)
            zb,qb = _sample(inner[j]&local_masks[i],z,cfg)
            overlap = float(np.count_nonzero(a.mask&b.mask)/min(a.area,b.area))
            ab,ba = _bridge_rgbd(a,b,sc),_bridge_rgbd(b,a,sc)
            delta = None if za is None or zb is None else zb-za
            depth_evidence = 'NOT_APPLICABLE'
            source = None
            if overlap > sc.max_overlap_fraction or (ab is not None and ba is not None):
                uncertain[i].add(j); uncertain[j].add(i)
                reason = 'ambiguous_mask'
            elif ab is not None or ba is not None:
                lower, upper_id, cover = (i,j,ab) if ab is not None else (j,i,ba)
                signed = None if delta is None else (delta if ab is not None else -delta)
                accepted, depth_evidence, source = bridge_decision(cover, signed, cfg)
                if accepted:
                    blocked[lower].add(upper_id)
                    reason = 'j_above_i' if ab is not None else 'i_above_j'
                else:
                    uncertain[i].add(j); uncertain[j].add(i)
                    reason = 'depth_conflict' if depth_evidence == 'CONFLICT' else 'weak_bridge_without_depth'
            elif a.connected and b.connected and overlap <= cfg.adjacent_max_overlap_fraction:
                adjacent[i].add(j); adjacent[j].add(i); reason = 'near_only'
            else:
                uncertain[i].add(j); uncertain[j].add(i); reason = 'shape_unresolved'
            evidence.append(dict(i=i,j=j,z_i_mm=za,z_j_mm=zb,delta_j_i_mm=delta,
                reason=reason,depth_evidence=depth_evidence,overlap_source=source,depth_i=qa,depth_j=qb,bridge_i_below_j=ab,
                bridge_j_below_i=ba,mask_overlap_fraction=overlap))
    upper = {j for v in blocked.values() for j in v}
    def cycle(start,at,seen):
        if at in seen:
            return False
        seen.add(at)
        return any(n==start or cycle(start,n,seen) for n in blocked[at])
    states = {}
    for i in ids:
        a = shapes[i]
        if cycle(i,i,set()):
            states[i] = State.UNKNOWN
        elif blocked[i]:
            states[i] = State.BLOCKED
        elif a is None or not a.connected or uncertain[i]:
            states[i] = State.UNKNOWN
        elif adjacent[i]:
            states[i] = State.ADJACENT
        elif i in upper:
            states[i] = State.UPPER
        else:
            states[i] = State.CLEAR
    return Result(states,blocked,adjacent,uncertain,evidence,quality),visible,inner
