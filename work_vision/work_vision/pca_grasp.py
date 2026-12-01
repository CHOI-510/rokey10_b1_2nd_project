# STATUS: PARTIAL | 비전 | Width Profile 기반 파지점 및 Local PCA 방향
"""Team AxisResult interface; no ROS, depth, or robot commands.
loop_mask is accepted for API compatibility but deliberately ignored.
Local PCA is returned in axis, signed toward the head. Existing geometry.py
uses grasp -> head_point instead; integrating local yaw needs team approval.
"""
import numpy as np
from .data import AxisResult
from .pca_core import global_pca, width_profile, broad_end, local_grasp
from .grasp_rule import TOOLS, select_grasp


def analyze(mask, handle_end='wide', loop_mask=None, class_id='') -> AxisResult:
    """Return pixel coordinates or raise ValueError. Width-only heading.

    Hammer/wrench: broad end is head; screwdriver: broad end is handle.
    Cutter: use the configured wide/narrow handle convention, since its
    original midpoint rule did not determine heading. Reject ambiguity
    for every class, including cutter, as requested.
    """
    if class_id not in TOOLS:
        raise ValueError(f'unsupported class: {class_id!r}; class_id required')
    if handle_end not in ('wide', 'narrow'):
        raise ValueError('handle_end must be wide or narrow')
    mask, c, a, b, lo, hi, _ = global_pca(mask)
    profile = width_profile(mask, c, a, b, lo, hi)
    wide = broad_end(profile[3])
    if not wide:
        raise ValueError('ambiguous broad-end direction')
    if class_id == 'cutter':
        side = wide if handle_end == 'wide' else -wide
    else:
        side = wide if class_id == 'screwdriver' else -wide
        # Preserve original rule's canonical ordering (broad end first).
        if wide == 1:
            profile = tuple(v[::-1].copy() for v in profile)
    ss, count, widths, smooth, centers = profile
    _, _, target, fitlo, fithi = select_grasp(class_id, smooth)
    grasp, local_axis, _, _ = local_grasp(mask, c, a, b, ss, count, centers,
                                         target, fitlo, fithi)
    if side == 1:
        a, lo, hi = -a, -hi, -lo
    # Global endpoints retain the team template's geometry semantics.
    handle_point = c + a * lo
    head_point = c + a * (hi * .8)
    axis = np.asarray(local_axis, dtype=float)
    norm = np.linalg.norm(axis)
    if not np.isfinite(norm) or norm <= 0:
        raise ValueError('invalid local axis')
    axis /= norm
    dot = float(axis @ a)
    if not np.isfinite(dot) or abs(dot) <= np.finfo(float).eps:
        raise ValueError('local axis cannot be oriented toward head')
    if dot < 0:
        axis = -axis
    if not np.all(np.isfinite([*grasp, *handle_point, *head_point, *axis])):
        raise ValueError('non-finite PCA result')
    return AxisResult(axis=axis, grasp=grasp, handle_end=handle_point,
                      head_point=head_point, heading_known=True)
