# STATUS: PARTIAL | 비전 | Width Profile 기반 파지점 및 Local PCA 방향
"""Team AxisResult interface; no ROS, depth, or robot commands.
loop_mask is accepted for API compatibility but deliberately ignored.
Local PCA is returned in axis, signed toward the head. Use geometry_local
for the corresponding robot-coordinate grasp and yaw.
"""
import numpy as np
from .data import AxisResult
from .pca_core import global_pca, width_profile, broad_end_from_widths, local_grasp, mask_bbox
from .grasp_rule import TOOLS, select_grasp
from . import grasp_settings as S


def analyze(mask, handle_end=None, loop_mask=None, class_id='', *, log=lambda _: None, target_shift=0) -> AxisResult:
    """Model class names (Title Case); legacy project IDs accepted at boundary.
    Width-only heading. handle_end must come from cameras.yaml (wide/narrow).
    Ambiguous directions are rejected for all four tools.
    """
    class_id = class_id[:1].upper() + class_id[1:].lower()
    if class_id not in TOOLS:
        raise ValueError(f'unsupported class: {class_id!r}; class_id required')
    if handle_end not in ('wide', 'narrow'):
        raise ValueError('handle_end must be wide or narrow')
    mask, c, a, b, lo, hi, _ = global_pca(mask)
    bbox = mask_bbox(mask)
    profile = width_profile(mask, c, a, b, lo, hi, bbox=bbox)
    rule = S.RULES[class_id]
    smooth = profile[3]
    if class_id == 'Cutter' and S.CUTTER_SHAPE_CHECK:
        middle = np.median(smooth[35:65])
        if middle > 0 and max(np.percentile(smooth[:35],90), np.percentile(smooth[-35:],90))/middle > S.CUTTER_MAX_END_MIDDLE_RATIO:
            raise ValueError('suspect cutter shape')
    left = float(np.percentile(smooth[:S.END_BINS], S.END_PERCENTILE))
    right = float(np.percentile(smooth[-S.END_BINS:], S.END_PERCENTILE))
    ratio = max(left, right) / min(left, right) if min(left, right) > 0 else float('nan')
    log(f'  폭 비교 P{S.END_PERCENTILE} | 시작 {left:.2f}px / 끝 {right:.2f}px | 비율 {ratio:.3f} (기준 {rule.end_ratio:.2f})')
    wide = broad_end_from_widths(left, right, rule.end_ratio)
    if not wide:
        raise ValueError(f'heading: ambiguous broad-end direction (ratio={ratio:.3f}, min={rule.end_ratio})')
    broad_is_handle = handle_end == 'wide'
    side = wide if broad_is_handle else -wide
    # Canonical ordering: broad end first, including Cutter.
    if wide == 1:
        profile = tuple(v[::-1] for v in profile)
    ss, count, _, smooth, centers = profile
    peak = float(np.percentile(smooth, S.PEAK_PERCENTILE))
    threshold = rule.width_fraction * peak
    wide_bins = smooth >= threshold
    from .pca_core import runs
    intervals = runs(wide_bins)
    log(f'  폭 경계 | P{S.PEAK_PERCENTILE} {peak:.2f}px | 기준 {rule.width_fraction:.0%} | 임계 폭 {threshold:.2f}px')
    log(f'  넓은 구간 (0~99, 넓은 쪽부터): {[(int(l), int(r)) for l, r in intervals]}')
    if not broad_is_handle:
        broad_ids = np.flatnonzero(wide_bins)
        last = int(broad_ids[-1]) if broad_ids.size else None
        log(f'  머리 경계 | 마지막 넓은 구간 {last} | 실패 기준 >= {S.MAX_HEAD_END}')
    handle_lo, handle_hi, target, fitlo, fithi = select_grasp(class_id, smooth, broad_is_handle, wide_bins=wide_bins)
    if target_shift:
        target += target_shift
        if not handle_lo + S.FIT_MARGIN_BINS <= target <= handle_hi - S.FIT_MARGIN_BINS:
            raise ValueError('alternate grasp outside handle interior')
        fitlo = max(handle_lo + S.FIT_MARGIN_BINS, int(target) - S.FIT_HALF_BINS)
        fithi = min(handle_hi - S.FIT_MARGIN_BINS, int(target) + S.FIT_HALF_BINS)
    log(f'  손잡이 구간 {handle_lo}~{handle_hi} / 100 | 파지 구간 {target:.1f} | Local PCA {fitlo}~{fithi}')
    grasp, local_axis, _, _ = local_grasp(mask, c, a, b, ss, count, centers,
                                         target, fitlo, fithi, bbox=bbox)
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
