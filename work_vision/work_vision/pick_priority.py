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
