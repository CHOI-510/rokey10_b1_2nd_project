"""RGB-only occlusion estimates; not a height or robot clearance measurement.

All IDs are frame-local Python detection identities. No ROS dependency.
"""
from dataclasses import dataclass, field
from enum import Enum
import cv2
import numpy as np


class State(str, Enum):
    CLEAR = 'CLEAR'
    UPPER = 'UPPER'
    ADJACENT = 'ADJACENT'
    UNKNOWN = 'UNKNOWN'
    BLOCKED = 'BLOCKED'


@dataclass(frozen=True)
class Settings:
    near_px: int = 4
    min_area: int = 50
    min_component_px: int = 20
    min_component_fraction: float = .07
    connected_fraction: float = .90
    min_axis_ratio: float = 2.0  # covariance eigenvalue ratio
    min_alignment: float = .85
    min_bridge_cover: float = .65
    min_gap_px: float = 3.
    max_overlap_fraction: float = .05


@dataclass
class Result:
    states: dict
    blocked_by: dict
    adjacent: dict
    uncertain: dict
    evidence: list
    visible_depth_quality: dict = field(default_factory=dict)


@dataclass
class _Shape:
    mask: np.ndarray
    bbox: tuple
    area: int
    parts: list
    connected: bool
    near: np.ndarray


def _shape(mask, cfg, kernel):
    m = np.asarray(mask, dtype=bool)
    if m.ndim != 2 or int(m.sum()) < cfg.min_area:
        return None
    u = m.astype(np.uint8)
    x, y, w, h = cv2.boundingRect(u)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(u[y:y+h,x:x+w], connectivity=8)
    area = int(m.sum())
    areas = stats[1:, cv2.CC_STAT_AREA]
    parts = []
    for i in range(1, n):
        if areas[i-1] < max(cfg.min_component_px, cfg.min_component_fraction*area):
            continue
        yy, xx = np.nonzero(labels == i)
        parts.append(np.column_stack((xx+x, yy+y)).astype(float))
    return _Shape(m, (x,y,x+w,y+h), area, parts,
                  bool(len(areas) and areas.max()/area >= cfg.connected_fraction),
                  cv2.dilate(u,kernel).astype(bool))


def _near_boxes(a,b,r):
    x0,y0,x1,y1=a; X0,Y0,X1,Y1=b
    return x0 < X1+r and X0 < x1+r and y0 < Y1+r and Y0 < y1+r


def _axis(points):
    centered=points-points.mean(axis=0)
    vals,vecs=np.linalg.eigh(centered.T@centered/max(len(points),1))
    return vecs[:,-1], float(vals[-1]/max(vals[0],1e-9))


def _bridge(lower, upper, cfg):
    """Require two significant collinear fragments and a blocker spanning their gap.
    Returns coverage score, or None. One-sided occlusions are not inferred.
    """
    if lower.connected or len(lower.parts)!=2 or not upper.connected:
        return None
    a,b=lower.parts
    delta=b.mean(axis=0)-a.mean(axis=0)
    norm=np.linalg.norm(delta)
    if norm < 1e-6:
        return None
    axis=delta/norm
    normal=np.array([-axis[1],axis[0]])
    for p in (a,b):
        v,ratio=_axis(p)
        if ratio < cfg.min_axis_ratio or abs(v@axis)<cfg.min_alignment:
            return None
    a_proj=a@axis; b_proj=b@axis
    start=float(a_proj.max()); end=float(b_proj.min())
    if end-start < cfg.min_gap_px:
        return None
    # Require both fragments to touch the same blocker within the near margin.
    for p in (a,b):
        q=p.astype(int)
        if not np.any(upper.near[q[:,1],q[:,0]]):
            return None
    # Evaluate the extrapolated centreline across the missing segment.
    lateral=float((np.median(a@normal)+np.median(b@normal))/2)
    t=np.linspace(start+0.5,end-0.5,max(3,int(np.ceil(end-start))))
    xy=np.rint(t[:,None]*axis + lateral*normal).astype(int)
    h,w=upper.mask.shape
    if np.any((xy[:,0]<0)|(xy[:,0]>=w)|(xy[:,1]<0)|(xy[:,1]>=h)):
        return None
    cover=float(upper.mask[xy[:,1],xy[:,0]].mean())
    return cover if cover>=cfg.min_bridge_cover else None


def analyze_overlap(detections, cfg=Settings()):
    dets=list(detections)
    if cfg.near_px < 1:
        raise ValueError('near_px must be positive')
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*cfg.near_px+1,)*2)
    shapes={id(d):_shape(d.mask,cfg,kernel) for d in dets}
    ids=list(shapes)
    blocked={i:set() for i in ids}; adjacent={i:set() for i in ids}
    uncertain={i:set() for i in ids}; evidence=[]
    for k,i in enumerate(ids):
        a=shapes[i]
        if a is None: continue
        for j in ids[k+1:]:
            b=shapes[j]
            if b is None or a.mask.shape!=b.mask.shape or not _near_boxes(a.bbox,b.bbox,cfg.near_px): continue
            if not (np.any(a.near & b.mask) or np.any(b.near & a.mask)): continue
            overlap=int(np.count_nonzero(a.mask & b.mask))/min(a.area,b.area)
            ab=_bridge(a,b,cfg); ba=_bridge(b,a,cfg)
            if overlap>cfg.max_overlap_fraction or (ab is not None and ba is not None):
                uncertain[i].add(j); uncertain[j].add(i)
                evidence.append((i,j,'ambiguous_mask_overlap',overlap))
            elif ab is not None:
                blocked[i].add(j); evidence.append((j,i,'bridge',ab))
            elif ba is not None:
                blocked[j].add(i); evidence.append((i,j,'bridge',ba))
            elif not a.connected or not b.connected or overlap>0:
                uncertain[i].add(j); uncertain[j].add(i)
                evidence.append((i,j,'unresolved_contact',overlap))
            else:
                # Two connected touching masks can also be a one-sided occlusion.
                # ADJACENT means proximity only; not proof of independent placement.
                adjacent[i].add(j); adjacent[j].add(i)
                evidence.append((i,j,'near_only',0.))
    # Detect contradictory precedence cycles; never call them upper.
    def reaches(start, at, seen):
        if at in seen: return False
        seen.add(at)
        return any(n==start or reaches(start,n,seen) for n in blocked[at])
    cyclic={i for i in ids if reaches(i,i,set())}
    upper={j for v in blocked.values() for j in v}
    states={}
    for i in ids:
        a=shapes[i]
        if i in cyclic: states[i]=State.UNKNOWN
        elif blocked[i]: states[i]=State.BLOCKED
        elif a is None or not a.connected or uncertain[i]: states[i]=State.UNKNOWN
        elif i in upper and not adjacent[i]: states[i]=State.UPPER
        elif adjacent[i]: states[i]=State.ADJACENT
        else: states[i]=State.CLEAR
    return Result(states,blocked,adjacent,uncertain,evidence)
