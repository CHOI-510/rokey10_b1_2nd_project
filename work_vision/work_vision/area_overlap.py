"""Fixed-view worktable occlusion inference from visible SEG pixel area.

Small disconnected noise is filtered before area analysis; no bridge or inter-tool Depth comparison is used. A smaller
mask is evidence of missing visible area, not proof of physical support. The
inferred upper/lower labels are diagnostics, never motion authorization.
"""
from dataclasses import dataclass, field
from typing import Mapping
import math
import cv2
import numpy as np
from .overlap_analysis import State  # common labels; ADJACENT is legacy only


@dataclass(frozen=True)
class AreaSettings:
    reference_areas: Mapping = field(default_factory=dict)
    reference_k: list | None = None  # [fx, fy, cx, cy], same color stream
    image_size_wh: tuple = (640, 480)
    capture_height_mm: float = 352.0  # camera origin BASE Z - table Z
    height_tolerance_mm: float = 5.0
    min_down_cos: float = .9962
    intrinsics_relative_tolerance: float = .01
    min_loss_fraction: float = .07  # trial only; also require below normal low
    noise_max_area_px: int = 600
    noise_max_fraction: float = .04
    near_px: int = 4
    contact_px: int = 1
    max_shared_fraction: float = .05
    min_mask_px: int = 50
    min_confidence: float = .5
    bbox_margin_px: int = 20  # legacy helper compatibility only
    mask_margin_px: int = 20  # active 2D visible-mask screen
    upper_max_area_fraction: float = 1.20
    erode_px: int = 1
    min_height_mm: float = -3.0  # grasp Depth filtering only
    max_surface_height_mm: float = 80.0  # match current robot.yaml table.max_top_mm

    def __post_init__(self):
        if (len(self.image_size_wh) != 2 or any(int(x) != x or x < 2 for x in self.image_size_wh)
                or not math.isfinite(self.capture_height_mm) or self.capture_height_mm <= 0
                or not math.isfinite(self.height_tolerance_mm) or self.height_tolerance_mm < 0
                or not .85 <= self.min_down_cos <= 1
                or not 0 < self.intrinsics_relative_tolerance <= .1
                or not 0 < self.min_loss_fraction < 1
                or self.noise_max_area_px < 0
                or not 0 <= self.noise_max_fraction <= .10
                or not 1 <= self.contact_px <= self.near_px
                or not 0 <= self.max_shared_fraction <= 1
                or self.min_mask_px < 1 or not 0 <= self.min_confidence <= 1
                or self.bbox_margin_px < 0 or self.mask_margin_px < 0 or self.erode_px < 0
                or not 1 <= self.upper_max_area_fraction <= 1.5
                or not math.isfinite(self.min_height_mm)
                or not math.isfinite(self.max_surface_height_mm) or self.max_surface_height_mm <= 0):
            raise ValueError('invalid area overlap settings')
        for name in ('near_px','contact_px','min_mask_px','bbox_margin_px','mask_margin_px','erode_px','noise_max_area_px'):
            if not isinstance(getattr(self,name), int):
                raise ValueError(f'{name} must be an integer')
        if not isinstance(self.reference_areas, Mapping):
            raise ValueError('reference_areas must be a mapping')
        for cls, ref in self.reference_areas.items():
            try:
                low, med, high = (float(ref[k]) for k in ('low_px','median_px','high_px'))
            except (KeyError, TypeError, ValueError) as e:
                raise ValueError(f'{cls}: invalid area reference') from e
            if 'min_loss_fraction' in ref:
                minimum_loss = float(ref['min_loss_fraction'])
                if not 0 < minimum_loss < 1:
                    raise ValueError(f'{cls}: invalid min_loss_fraction')
            if not all(map(math.isfinite,(low,med,high))) or not 0 < low <= med <= high <= np.prod(self.image_size_wh):
                raise ValueError(f'{cls}: invalid reference bounds')
        if self.reference_k is not None:
            k = np.asarray(self.reference_k,dtype=float)
            if k.shape != (4,) or not np.isfinite(k).all() or min(k[:2]) <= 0:
                raise ValueError('invalid reference_k')


@dataclass
class AreaResult:
    states: dict
    blocked_by: dict
    nearby: dict
    uncertain: dict
    evidence: list
    area_stats: dict


def validate_capture(T, K, table_z, shape, cfg):
    """Reject mismatched distance/angle/resolution rather than compare bad areas."""
    if tuple(shape[:2][::-1]) != tuple(cfg.image_size_wh):
        raise ValueError('area calibration resolution mismatch')
    T = np.asarray(T,dtype=float)
    K = np.asarray(K,dtype=float).reshape(3,3)
    if (T.shape != (4,4) or not np.isfinite(T).all() or not np.isfinite(K).all()
            or min(K[0,0],K[1,1]) <= 0 or not math.isfinite(table_z)):
        raise ValueError('invalid area capture geometry')
    R=T[:3,:3]
    if not np.allclose(R.T@R,np.eye(3),atol=1e-3) or not np.isclose(np.linalg.det(R),1,atol=1e-3) or not np.allclose(T[3],[0,0,0,1]):
        raise ValueError('invalid area capture transform')
    distance=float(T[2,3]-table_z)
    if T[2,2] > -cfg.min_down_cos:
        raise ValueError('area calibration requires near-perpendicular table view')
    if abs(distance-cfg.capture_height_mm) > cfg.height_tolerance_mm:
        raise ValueError(f'area calibration distance mismatch: {distance:.1f} mm vs {cfg.capture_height_mm:.1f} mm')
    if cfg.reference_k is not None:
        current=np.array([K[0,0],K[1,1],K[0,2],K[1,2]])
        ref=np.asarray(cfg.reference_k,dtype=float)
        if np.any(np.abs(current-ref)>cfg.intrinsics_relative_tolerance*np.maximum(np.abs(ref),1.)):
            raise ValueError('area calibration color intrinsics mismatch')
    return distance


def require_references(cfg, classes):
    """ROS guard requires a complete real baseline; bench viewer may collect it."""
    missing = sorted(set(classes) - set(cfg.reference_areas))
    if missing or cfg.reference_k is None:
        raise ValueError(f"area reference not calibrated: missing={missing}, reference_k={cfg.reference_k is not None}")


def _kernel(radius):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*radius+1,)*2)


def clean_area_masks(detections, cfg):
    """Return copied detections and raw/removed counts keyed by copied identity.

    Use the largest component as a reference-independent scale, so calibration
    and runtime use exactly the same filter. Preserve border components and
    fragments near ANY other raw mask. The sum removed is capped, not just each
    component. Never fill holes, erode the body or mutate the raw detections.
    """
    from copy import copy
    dets=list(detections)
    masks=[np.asarray(d.mask,dtype=bool) for d in dets]
    if any(m.shape!=tuple(cfg.image_size_wh[::-1]) for m in masks):
        raise ValueError('area mask resolution mismatch')
    cleaned=[]; stats={}
    for i,(d,m) in enumerate(zip(dets,masks)):
        n,labels,cc,_=cv2.connectedComponentsWithStats(m.astype(np.uint8),connectivity=8)
        out=m.copy(); removed=0
        if n>2:
            largest=1+int(np.argmax(cc[1:,cv2.CC_STAT_AREA]))
            budget=min(cfg.noise_max_area_px,int(cfg.noise_max_fraction*cc[largest,cv2.CC_STAT_AREA]))
            other=np.zeros_like(m)
            for j,mask in enumerate(masks):
                if j!=i: other |= mask
            protected=cv2.dilate(other.astype(np.uint8),_kernel(cfg.near_px)).astype(bool)
            h,w=m.shape; candidates=[]
            for k in range(1,n):
                if k==largest: continue
                x,y,bw,bh,a=map(int,cc[k]); component=labels==k
                if a>budget or x==0 or y==0 or x+bw==w or y+bh==h or np.any(component&protected): continue
                candidates.append((a,k))
            # If the total is too large, keep all rather than arbitrarily remove fragments.
            if sum(a for a,k in candidates)<=budget:
                for a,k in candidates: out[labels==k]=False; removed+=a
        c=copy(d); c.mask=out; cleaned.append(c)
        stats[id(c)]={'raw_area_px':int(m.sum()),'noise_removed_px':removed}
    return cleaned,stats


def suppress_near_identical_masks(detections):
    """Keep the highest-confidence copy of each near-identical same-class mask."""
    kept = set()
    for i in sorted(range(len(detections)), key=lambda i: detections[i].confidence, reverse=True):
        d = detections[i]
        if any(
            d.class_id == detections[j].class_id
            and (union := np.count_nonzero(d.mask | detections[j].mask))
            and np.count_nonzero(d.mask & detections[j].mask) / union >= .95
            for j in kept
        ):
            continue
        kept.add(i)
    return [d for i, d in enumerate(detections) if i in kept]


def group_occluded_fragments(detections, cfg):
    """Conservative area-only grouping for the one-tool-per-class project.

    Exactly two valid deficit fragments, a still-deficient union and one common
    plausible touching upper tool are required. Disjoint fragments additionally
    need a centroid-to-centroid segment crossing the upper mask. No hidden pixels
    are filled. Grouped masks remain obstacles and are NEVER grasp candidates.
    Ambiguous groups retain their original masks and duplicate rejection.
    """
    from copy import copy
    dets = list(detections)
    by_class = {}
    for d in dets:
        by_class.setdefault(d.class_id, []).append(d)
    if not any(len(parts) == 2 for parts in by_class.values()):
        return dets, {}
    stats = {id(d): measure_area(d, cfg) for d in dets}
    kernel = _kernel(cfg.contact_px)
    masks = {id(d): np.asarray(d.mask, dtype=bool) for d in dets}
    dilated = {i: cv2.dilate(m.astype(np.uint8), kernel).astype(bool) for i, m in masks.items()}
    replacement, removed, groups = {}, set(), {}
    for cls, parts in by_class.items():
        if len(parts) != 2 or any(stats[id(d)]['area_state'] != 'DEFICIT' for d in parts):
            continue
        a, b = parts
        ma, mb = masks[id(a)], masks[id(b)]
        union = ma | mb
        group = copy(a)
        group.mask = union
        group.confidence = min(float(a.confidence), float(b.confidence))
        group_area = measure_area(group, cfg)
        if group_area['area_state'] != 'DEFICIT':
            continue
        possible = []
        for upper in dets:
            if upper.class_id == cls or len(by_class[upper.class_id]) != 1:
                continue
            u = stats[id(upper)]
            if not (u['area_state'] == 'NORMAL' or
                    (u['reason'] == 'area_above_reference' and
                     u['area_px'] <= u['reference_px'] * cfg.upper_max_area_fraction)):
                continue
            um = masks[id(upper)]
            if not all(np.any(dilated[id(part)] & um) for part in parts):
                continue
            shared = np.count_nonzero(union & um) / max(1, min(group_area['area_px'], u['area_px']))
            if shared > cfg.max_shared_fraction:
                continue
            if not np.any(ma & mb):
                line = np.zeros_like(union, dtype=np.uint8)
                def center(m):
                    ys, xs = np.nonzero(m)
                    return int(round(xs.mean())), int(round(ys.mean()))
                cv2.line(line, center(ma), center(mb), 1, 1)
                if not np.any((line != 0) & um & ~union):
                    continue
            possible.append(upper)
        if len(possible) != 1:
            continue
        replacement[id(a)] = group
        removed.add(id(b))
        groups[id(group)] = tuple(parts)
    return [replacement.get(id(d), d) for d in dets if id(d) not in removed], groups


def residual_fragment_px(mask):
    """Calibration-only quality screen; not an overlap state or runtime filter."""
    n,_,cc,_=cv2.connectedComponentsWithStats(np.asarray(mask,dtype=np.uint8),connectivity=8)
    return int(cc[1:,cv2.CC_STAT_AREA].sum()-cc[1:,cv2.CC_STAT_AREA].max()) if n>1 else 0


def mask_box(mask):
    """Inclusive pixel bounds, or None for an empty mask."""
    x,y,w,h=cv2.boundingRect(np.asarray(mask,dtype=np.uint8))
    return (x,y,x+w-1,y+h-1) if w and h else None


def measure_area(det, cfg):
    return _measure_area(det, cfg, mask_box(det.mask))


def _measure_area(det, cfg, box):
    m=np.asarray(det.mask,dtype=bool)
    if m.shape != tuple(cfg.image_size_wh[::-1]):
        raise ValueError('area mask resolution mismatch')
    area=int(np.count_nonzero(m))
    rec=dict(area_px=area, reference_px=None, normal_low_px=None,
             normal_high_px=None, loss_fraction=None, area_state='UNKNOWN', reason='')
    if box is None or area<cfg.min_mask_px:
        rec['reason']='small_mask'; return rec
    if not np.isfinite(det.confidence) or not cfg.min_confidence<=float(det.confidence)<=1:
        rec['reason']='invalid_or_low_confidence'; return rec
    x0,y0,x1,y1=box; h,w=m.shape
    if x0==0 or y0==0 or x1==w-1 or y1==h-1:
        rec['reason']='clipped_mask'; return rec
    ref=cfg.reference_areas.get(det.class_id)
    if ref is None:
        rec['reason']='missing_reference'; return rec
    low,med,high=(float(ref[k]) for k in ('low_px','median_px','high_px'))
    loss=1.-area/med
    rec.update(reference_px=med,normal_low_px=low,normal_high_px=high,loss_fraction=loss)
    if low<=area<=high:
        rec.update(area_state='NORMAL',reason='within_reference_range')
    elif area<low and loss>=float(ref.get('min_loss_fraction', cfg.min_loss_fraction)):
        rec.update(area_state='DEFICIT',reason='area_loss')
    elif area>high:
        rec['reason']='area_above_reference'
    else:
        rec['reason']='below_normal_but_loss_insufficient'
    return rec


def analyze_area(detections, cfg=AreaSettings()):
    """Area-first, no bridge. Only infer direction for one unique normal neighbor.

    Nearby is a pair-selection/diagnostic property, not a fifth state. A loss
    without a visible unique cause, excessive shared pixels, invalid reference,
    or two normal masks touching are unresolved. Never invent a hidden tool.
    """
    dets=list(detections); ids=[id(d) for d in dets]
    if len(set(ids)) != len(ids): raise ValueError('duplicate detection identities')
    masks = {id(d): np.asarray(d.mask, dtype=bool) for d in dets}
    boxes = {i: mask_box(m) for i, m in masks.items()}
    stats = {id(d): _measure_area(d, cfg, boxes[id(d)]) for d in dets}
    # Project contract: at most one physical tool of each class. Multiple masks
    # of one class cannot safely establish a unique blocker or grasp target.
    counts={d.class_id:sum(e.class_id==d.class_id for e in dets) for d in dets}
    for d in dets:
        if counts[d.class_id]>1:
            stats[id(d)].update(area_state='UNKNOWN',reason='duplicate_tool_class')
    near={i:set() for i in ids}; uncertain={i:set() for i in ids}; blocked={i:set() for i in ids}
    pairs=[]; conflicts=set(); incident_by_id={i:[] for i in ids}
    near_kernel, contact_kernel = _kernel(cfg.near_px), _kernel(cfg.contact_px)
    dilated, contact = {}, {}

    def expanded(i, cache, kernel):
        if i not in cache:
            cache[i] = cv2.dilate(masks[i].astype(np.uint8), kernel).astype(bool)
        return cache[i]

    for n,i in enumerate(ids):
        a=boxes[i]
        if a is None: continue
        for j in ids[n+1:]:
            b=boxes[j]
            if b is None or max(a[0]-b[2],b[0]-a[2],a[1]-b[3],b[1]-a[3])>cfg.near_px: continue
            if not (np.any(expanded(i, dilated, near_kernel) & masks[j])
                    or np.any(expanded(j, dilated, near_kernel) & masks[i])): continue
            near[i].add(j); near[j].add(i)
            shared=float(np.count_nonzero(masks[i]&masks[j])/max(1,min(stats[i]['area_px'],stats[j]['area_px'])))
            touching=bool(np.any(expanded(i, contact, contact_kernel) & masks[j])
                          or np.any(expanded(j, contact, contact_kernel) & masks[i]))
            pairs.append(dict(i=i,j=j,shared_fraction=shared,touching=touching,
                              loss_i=stats[i]['loss_fraction'],loss_j=stats[j]['loss_fraction'],reason='near_only'))
            incident_by_id[i].append(pairs[-1]); incident_by_id[j].append(pairs[-1])
            if shared>cfg.max_shared_fraction:
                conflicts.add(frozenset((i,j)))
                uncertain[i].add(j); uncertain[j].add(i)
    # Relax the upper bound ONLY for a potential blocker of a deficit mask.
    def upper_eligible(j):
        a=stats[j]
        return a['area_state']=='NORMAL' or (a['reason']=='area_above_reference'
            and a['reference_px'] is not None
            and a['area_px'] <= a['reference_px']*cfg.upper_max_area_fraction)
    # Infer only a unique potential blocker with eligible visible area.
    # This is an estimate (even touching is not proof of physical stacking).
    for i in ids:
        if stats[i]['area_state']!='DEFICIT': continue
        neighbors=near[i]
        touching={e['j'] if e['i']==i else e['i'] for e in incident_by_id[i]
                  if e['touching']}
        # A non-contacting nearby mask is not a competing blocker. Still
        # require exactly one direct contact; never choose between multiple
        # touching candidates or accept excessive shared pixels.
        if len(touching)==1:
            j=next(iter(touching))
            if upper_eligible(j) and frozenset((i,j)) not in conflicts:
                blocked[i].add(j); continue
        for j in neighbors:
            uncertain[i].add(j); uncertain[j].add(i)
    for e in pairs:
        i,j=e['i'],e['j']; a,b=stats[i]['area_state'],stats[j]['area_state']
        if frozenset((i,j)) in conflicts:
            e['reason']='ambiguous_shared_mask'
        elif j in blocked[i]: e['reason']='j_probably_above_i'
        elif i in blocked[j]: e['reason']='i_probably_above_j'
        elif not e['touching'] and (blocked[i] or blocked[j]):
            # An already explained deficit does not make a separated nearby
            # mask ambiguous just because their bounding regions are close.
            e['reason']='near_only'
        elif a!='NORMAL' or b!='NORMAL' or e['touching']:
            uncertain[i].add(j); uncertain[j].add(i); e['reason']='unresolved_area_or_contact'
    upper={j for v in blocked.values() for j in v}
    states={}
    for i in ids:
        if blocked[i]: states[i]=State.BLOCKED
        elif uncertain[i]: states[i]=State.UNKNOWN
        elif i in upper and upper_eligible(i):
            states[i]=State.UPPER
            stats[i]['upper_area_relaxed']=stats[i]['area_state']!='NORMAL'
        elif stats[i]['area_state']!='NORMAL': states[i]=State.UNKNOWN
        else: states[i]=State.CLEAR
    # Keep the strict V5.4 contact-only policy for class-filtered requests.
    # A separate V5.5 eligibility flag is used for ranked TIDY requests only.
    # It does not change inferred states and cannot certify physical clearance.
    for i in ids:
        incident=incident_by_id[i]
        stats[i]['contact_only_unknown'] = bool(
            states[i]==State.UNKNOWN and stats[i]['area_state']=='NORMAL'
            and uncertain[i] and all(stats[j]['area_state']=='NORMAL' for j in near[i])
            and all(e['shared_fraction']==0.0 for e in incident)
            and all(e['touching'] for e in incident if (e['j'] if e['i']==i else e['i']) in uncertain[i]))
        # A normal mask can be ambiguous because nearby lower masks have
        # multiple potential blockers or because two masks share a few pixels.
        # Also permit a plausible enlarged upper mask only beside a touching
        # DEFICIT, within the existing V5.4 upper limit. Never permit a deficit,
        # clipped/duplicate/uncalibrated mask or excessive shared pixels.
        touching_deficit = any(
            e['touching'] and stats[e['j'] if e['i']==i else e['i']]['area_state']=='DEFICIT'
            for e in incident)
        # For ranked TIDY only, an invalid but non-contacting neighbor is
        # not an area veto for a normal mask. It remains in the full mask
        # clearance screen. Invalid contacting neighbors still veto fallback.
        touching_neighbors = {e['j'] if e['i']==i else e['i'] for e in incident
                              if e['touching']}
        valid_neighbors = all(
            stats[j]['area_state'] in ('NORMAL','DEFICIT') or upper_eligible(j)
            for j in touching_neighbors)
        stats[i]['unknown_fallback_eligible'] = bool(
            states[i]==State.UNKNOWN and not blocked[i] and uncertain[i]
            and upper_eligible(i) and valid_neighbors
            and (stats[i]['area_state']=='NORMAL' or touching_deficit)
            and all(e['shared_fraction']<=cfg.max_shared_fraction for e in incident))
    return AreaResult(states,blocked,near,uncertain,pairs,stats)


def exclusive_inner_masks(detections, shape, erode_px):
    """For precise grasp Depth only, not part of area measurement."""
    masks={id(d):np.asarray(d.mask,dtype=bool) for d in detections}
    occupancy=np.zeros(shape,np.uint16)
    for m in masks.values(): occupancy+=m
    return {i:cv2.erode(m.astype(np.uint8),_kernel(erode_px)).astype(bool)&(occupancy==1)
            for i,m in masks.items()}


def grasp_bbox_check(detection, uv, detections, cfg):
    """2D point-vs-expanded-box diagnostic; does not certify finger clearance."""
    u,v=np.asarray(uv,dtype=float)
    h,w=cfg.image_size_wh[::-1]; r=cfg.bbox_margin_px
    if not np.isfinite([u,v]).all() or not (r<=u<w-r and r<=v<h-r):
        return False, [], 'grasp_near_image_border'
    blockers=[]
    for d in detections:
        if d is detection: continue
        box=mask_box(d.mask)
        if box is None:
            blockers.append(id(d)); continue
        x0,y0,x1,y1=box
        if x0-r<=u<=x1+r and y0-r<=v<=y1+r: blockers.append(id(d))
    return not blockers,blockers,'inside_expanded_other_bbox' if blockers else 'outside_expanded_other_bboxes'


def grasp_bbox_clearance(detection, uv, detections):
    """Minimum Euclidean pixel distance to other raw boxes; None if none.

    This is a diagnostic 2D measure, not a physical clearance certificate.
    Empty other masks are treated as zero clearance (unresolved).
    """
    u, v = np.asarray(uv, dtype=float)
    if not np.isfinite([u,v]).all():
        raise ValueError('invalid grasp pixel')
    distances = []
    for d in detections:
        if d is detection: continue
        box = mask_box(d.mask)
        if box is None:
            return 0.0
        x0,y0,x1,y1 = box
        distances.append(math.hypot(max(x0-u,0.,u-x1), max(y0-v,0.,v-y1)))
    return min(distances) if distances else None


def grasp_mask_screen(detection, uv, detections, cfg, *, pixel_cache=None):
    """Distance to visible, cleaned other masks; no physical collision guarantee.

    Return (clear, blocker IDs, reason, nearest distance). Pixel centers are
    used directly, including subpixel grasp coordinates. Empty masks fail closed.
    """
    u,v=np.asarray(uv,dtype=float)
    h,w=cfg.image_size_wh[::-1]; r=cfg.mask_margin_px
    if not np.isfinite([u,v]).all() or not (r<=u<w-r and r<=v<h-r):
        return False, [], 'grasp_near_image_border', None
    blockers=[]; distances=[]
    for d in detections:
        if d is detection: continue
        m=np.asarray(d.mask,dtype=bool)
        if m.shape!=(h,w) or not m.any():
            distance=0.0
        else:
            ys,xs=(pixel_cache[id(d)] if pixel_cache is not None else np.nonzero(m))
            distance=float(np.sqrt(np.min((xs-u)**2+(ys-v)**2)))
        distances.append(distance)
        if distance<=r: blockers.append(id(d))
    return (not blockers, blockers,
            'inside_other_mask_margin' if blockers else 'outside_other_mask_margin',
            min(distances) if distances else None)
