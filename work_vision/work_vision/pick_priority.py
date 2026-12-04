"""Separate proposed pick order from permission to execute a robot move."""
import math
from .overlap_analysis import State

RANK={State.CLEAR:1, State.UPPER:2, State.ADJACENT:3, State.UNKNOWN:4, State.BLOCKED:5}


def sort_pick_priority(detections, result):
    # Stable sort preserves detector order within the same priority.
    return sorted(detections,key=lambda d:RANK[result.states[id(d)]])


def filter_pickable(detections, result, *, allow_upper=False):
    # Even CLEAR is not a physical collision certificate. Existing PCA checks apply.
    # allow_upper is for future validated height/clearance control, not current robot.
    allowed={State.CLEAR}
    if allow_upper: allowed.add(State.UPPER)
    return [d for d in sort_pick_priority(detections,result) if result.states[id(d)] in allowed]


def describe(detections,result):
    dets=list(detections)
    names={id(d):f'{d.class_id}@{n+1}' for n,d in enumerate(dets)}
    return [f'#{n+1} {names[id(d)]} {result.states[id(d)].value} '
            f'blocked_by={",".join(sorted(names[i] for i in result.blocked_by[id(d)])) or "-"} '
            f'near={",".join(sorted(names[i] for i in result.adjacent[id(d)])) or "-"} '
            f'uncertain={",".join(sorted(names[i] for i in result.uncertain[id(d)])) or "-"}'
            for n,d in enumerate(sort_pick_priority(dets,result))]


def guard_candidates(candidates, want=()):
    """Existing fixed-Z table motion: return only independently clear candidates.

    Apply the requested class filter AFTER analyzing all detections. Upper tools
    remain diagnostic until measured TCP height and clearance are validated.
    A returned CLEAR is not a collision certificate; existing motion checks remain.
    """
    want = set(want)
    accepted, failed = [], []
    for c in candidates:
        if want and c.detection.class_id not in want:
            continue
        if c.state != State.CLEAR.value:
            failed.append(f'{c.instance_id}: {c.state}; blocked_by={",".join(c.blocked_by) or "-"}')
        elif not c.grasp_valid:
            failed.append(f'{c.instance_id}: {c.reason or "invalid grasp"}')
        elif (c.surface_xyz_mm is None or len(c.surface_xyz_mm) != 3 or
              not all(math.isfinite(v) for v in c.surface_xyz_mm) or
              c.yaw_deg is None or not math.isfinite(c.yaw_deg)):
            failed.append(f'{c.instance_id}: invalid projected grasp')
        else:
            accepted.append(c)
    return accepted, failed


# Active area-based table pipeline (legacy V3 rank/guard preserved for its tests).
AREA_RANK={State.CLEAR:1,State.UPPER:2,State.UNKNOWN:3,State.BLOCKED:4}


def sort_area_priority(detections,result):
    """Pre-PCA order: state, then available area evidence for UNKNOWN."""
    def key(d):
        state = result.states[id(d)]
        if state != State.UNKNOWN:
            return (AREA_RANK[state],)
        loss = result.area_stats[id(d)].get('loss_fraction')
        calibrated = loss is not None and math.isfinite(loss)
        confidence = float(d.confidence)
        return (AREA_RANK[state], not calibrated,
                abs(loss) if calibrated else float('inf'),
                -confidence if math.isfinite(confidence) else float('inf'))
    return sorted(detections, key=key)


def area_gate_reason(c, *, allow_unknown_fallback=True):
    """Area eligibility only; independent of PCA, Depth and mask clearance."""
    if c.state == State.BLOCKED.value:
        return 'probable lower tool'
    a = c.area_stats
    if a.get('grouped_fragment_count', 0) > 1:
        return 'grouped occlusion evidence only'
    loss = a.get('loss_fraction')
    fallback = (c.state == State.UNKNOWN.value and allow_unknown_fallback
                and a.get('unknown_fallback_eligible', False))
    relaxed = (c.state == State.UPPER.value and a.get('upper_area_relaxed', False)
               or fallback and a.get('reason') == 'area_above_reference')
    if loss is None or not math.isfinite(loss) or (a.get('area_state') != 'NORMAL' and not relaxed):
        return 'normal calibrated area required'
    if c.state == State.UNKNOWN.value:
        if not a.get('contact_only_unknown', False) and not fallback:
            return 'unresolved area or possible lower tool'
    elif c.state not in (State.CLEAR.value, State.UPPER.value):
        return 'unsupported overlap state'
    return ''


def area_return_reason(c, *, allow_unknown_fallback=True):
    """Empty string = passes area AND precise checks, not collision certification."""
    reason = area_gate_reason(c, allow_unknown_fallback=allow_unknown_fallback)
    if reason:
        return reason
    if not c.grasp_valid:
        return c.reason or 'invalid grasp'
    if not c.heading_known:
        return 'unknown heading'
    if not c.bbox_clear:
        return c.bbox_reason or 'mask screen failed'
    if (c.surface_xyz_mm is None or len(c.surface_xyz_mm) != 3
            or not all(math.isfinite(v) for v in c.surface_xyz_mm)
            or c.yaw_deg is None or not math.isfinite(c.yaw_deg)
            or not 0 <= c.yaw_deg < 360
            or not math.isfinite(c.detection.confidence) or not 0 <= c.detection.confidence <= 1):
        return 'invalid projected grasp'
    return ''


def guard_area_candidates(candidates, want=()):
    """Preserve final rank; only unfiltered requests may use V5.5 fallback."""
    accepted, failed = [], []
    want = set(want)
    for c in candidates:
        if want and c.detection.class_id not in want:
            continue
        reason = area_return_reason(c, allow_unknown_fallback=not want)
        if reason:
            failed.append(f'{c.instance_id}: {c.state}; {reason}')
        else:
            accepted.append(c)
    return accepted, failed


def rank_area_candidates(candidates):
    """Final order after PCA/depth/mask screen; separate from return policy."""
    def key(c):
        state_rank = AREA_RANK[State(c.state)]
        if c.state != State.UNKNOWN.value:
            return (state_rank,)
        loss = c.area_stats.get('loss_fraction')
        calibrated = loss is not None and math.isfinite(loss)
        ready = calibrated and c.grasp_valid and c.heading_known and c.bbox_clear
        distance = c.bbox_clearance_px
        # None means no other visible mask, only when the screen passed.
        clearance = (float('inf') if c.bbox_clear else 0.) if distance is None else distance
        return (state_rank, not ready, not calibrated,
                abs(loss) if calibrated else float('inf'), -clearance,
                -float(c.detection.confidence))
    ordered = sorted(candidates, key=key)
    for rank, c in enumerate(ordered, 1):
        c.rank = rank
    return ordered
