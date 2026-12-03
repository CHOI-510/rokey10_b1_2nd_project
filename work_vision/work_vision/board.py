"""후크 ROI 판정. 불확실한 후크는 빈 후크로 반환하지 않는다."""
import numpy as np

IN_HOOK = 0.3
BLOCKED = 0.1
MASK_IOU_THRESHOLD = 0.7
BOARD_FRAME_COUNT = 3


def hook_state(roi, dets, loop_class, in_hook=IN_HOOK, blocked=BLOCKED):
    x0, y0, x1, y1 = roi
    inside = _inside(roi, dets, in_hook)
    covered = max((int(d.mask[y0:y1, x0:x1].sum()) for d in dets), default=0)
    tools = [d for d in inside if d.class_id != loop_class]
    if len({d.class_id for d in tools}) == 1:
        best = max(tools, key=lambda d: d.confidence)
        return True, best.class_id, float(best.confidence)
    return bool(inside) or covered > blocked * (x1-x0)*(y1-y0), '', 0.0


def _inside(roi, dets, in_hook=IN_HOOK):
    x0,y0,x1,y1 = roi
    out = []
    for d in dets:
        area = int(d.mask.sum())
        if area and int(d.mask[y0:y1,x0:x1].sum()) > in_hook * area:
            out.append(d)
    return out


def deduplicate(dets, threshold=MASK_IOU_THRESHOLD):
    """Class-independent mask NMS, highest confidence first (preview V2)."""
    kept = []
    for d in sorted(dets, key=lambda x: x.confidence, reverse=True):
        m = np.asarray(d.mask, dtype=bool)
        for k in kept:
            n = np.asarray(k.mask, dtype=bool)
            union = np.count_nonzero(m | n)
            if union and np.count_nonzero(m & n) / union >= threshold:
                break
        else:
            kept.append(d)
    return kept


def temporal_state(history, frames=BOARD_FRAME_COUNT):
    occupied = [x for x in history if x[0]]
    if occupied:
        classes = {x[1] for x in occupied if x[1]}
        if len(classes) == 1 and all(x[1] for x in occupied):
            return max(occupied, key=lambda x: x[2])
        return True, '', 0.0
    if len(history) < frames:
        return True, '', 0.0
    return False, '', 0.0


def board_options(config, detector_conf):
    """Validate settings; existing shared detector cannot recover below its floor."""
    n = config.get('frame_count', BOARD_FRAME_COUNT)
    if type(n) is not int or n < 1:
        raise ValueError('board frame_count must be a positive integer')
    values = [float(config.get(k, v)) for k,v in (
        ('mask_iou_threshold', MASK_IOU_THRESHOLD), ('in_hook', IN_HOOK),
        ('blocked', BLOCKED), ('min_confidence', detector_conf))]
    if not all(np.isfinite(v) and 0 < v <= 1 for v in values):
        raise ValueError('board thresholds must be in (0, 1]')
    if values[-1] < detector_conf:
        raise ValueError('board min_confidence cannot be below shared detector threshold')
    return n, *values


def validate_rois(rois, shape):
    h,w = shape[:2]
    for key,roi in rois.items():
        if len(roi) != 4 or not all(type(x) is int for x in roi):
            raise ValueError(f'{key}: invalid ROI')
        x0,y0,x1,y1=roi
        if not (0<=x0<x1<=w and 0<=y0<y1<=h):
            raise ValueError(f'{key}: ROI outside image')
