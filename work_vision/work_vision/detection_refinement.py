"""Grasp-only conservative filtering of existing YOLO masks (no extra inference)."""
from dataclasses import dataclass
import cv2
import numpy as np
from . import grasp_settings as S


@dataclass
class _Candidate:
    det: object
    area: int
    bbox: tuple
    crop: np.ndarray


def _iou(a, b):
    x0, y0 = max(a.bbox[0], b.bbox[0]), max(a.bbox[1], b.bbox[1])
    x1, y1 = min(a.bbox[2], b.bbox[2]), min(a.bbox[3], b.bbox[3])
    # Intersection upper bound: avoid even looking at pixels for disjoint/weak overlap.
    upper = max(0,x1-x0)*max(0,y1-y0)
    upper = min(upper, a.area, b.area)
    if upper/(a.area+b.area-upper) < S.DUPLICATE_IOU:
        return 0.
    aa=a.crop[y0-a.bbox[1]:y1-a.bbox[1],x0-a.bbox[0]:x1-a.bbox[0]]
    bb=b.crop[y0-b.bbox[1]:y1-b.bbox[1],x0-b.bbox[0]:x1-b.bbox[0]]
    n=np.count_nonzero(aa & bb)
    return n/(a.area+b.area-n)


def refine(detections, image_shape, view_id=''):
    """Return {id(det): reason} for rejected grasp candidates; never mutate raw masks.
    Use raw detections for board and tray occupancy, not the filtered set.
    """
    h,w=image_shape[:2]
    roi=S.GRASP_ROIS.get(view_id, (0,0,w,h))
    x0,y0,x1,y1=roi
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError(f'invalid grasp ROI: {view_id}')
    rejected, valid = {}, []
    for d in detections:
        mask=np.asarray(d.mask, dtype=bool)
        if mask.shape != (h,w) or not np.isfinite(d.confidence) or not 0 <= d.confidence <= 1:
            rejected[id(d)]='invalid mask or confidence'; continue
        # boundingRect and countNonZero are compiled; connected components only on crop.
        m=mask.astype(np.uint8)
        area=cv2.countNonZero(m)
        if area < S.MIN_AREA:
            rejected[id(d)]='small mask'; continue
        x,y,bw,bh=cv2.boundingRect(m)
        if x<=x0 or y<=y0 or x+bw>=x1 or y+bh>=y1:
            rejected[id(d)]='ROI border or outside'; continue
        crop=mask[y:y+bh,x:x+bw]
        n,_,stats,_=cv2.connectedComponentsWithStats(m[y:y+bh,x:x+bw], connectivity=8)
        if n<2 or stats[1:,cv2.CC_STAT_AREA].max()/area < S.MIN_COMPONENT_FRACTION:
            fraction = stats[1:,cv2.CC_STAT_AREA].max()/area if n >= 2 else 0.0
            rejected[id(d)] = f'fragmented mask: fraction={fraction:.3f}, min={S.MIN_COMPONENT_FRACTION}'
            continue
        valid.append(_Candidate(d,area,(x,y,x+bw,y+bh),crop))
    # Resolve cross-class conflicts first, even if one would have been suppressed
    # by same-class deduplication. Keep distinct same-class objects if not overlapping.
    for i,a in enumerate(valid):
        for b in valid[i+1:]:
            if a.det.class_id != b.det.class_id and _iou(a,b)>=S.DUPLICATE_IOU:
                rejected[id(a.det)]=rejected[id(b.det)]='overlapping conflicting classes'
    kept=[]
    for a in sorted(valid,key=lambda c:c.det.confidence,reverse=True):
        if id(a.det) in rejected: continue
        if any(a.det.class_id==b.det.class_id and _iou(a,b)>=S.DUPLICATE_IOU for b in kept):
            rejected[id(a.det)]='same-class overlapping mask'; continue
        kept.append(a)
    return rejected
