"""Tool-specific grasp rules; constants live in grasp_settings.py."""
import numpy as np
from .pca_core import runs
from . import grasp_settings as S

TOOLS = tuple(S.RULES)
RULES = S.RULES


def select_grasp(class_id, smooth, broad_is_handle, *, wide_bins=None):
    if class_id not in RULES:
        raise ValueError(f'unsupported class: {class_id}')
    rule = RULES[class_id]
    if wide_bins is None:
        peak = float(np.percentile(smooth, S.PEAK_PERCENTILE))
        wide_bins = smooth >= rule.width_fraction * peak
    if not broad_is_handle:
        broad = np.flatnonzero(wide_bins)
        if not len(broad) or broad[-1] >= S.MAX_HEAD_END:
            raise ValueError(f'head boundary ambiguous: last={broad[-1] if len(broad) else None}, must be < {S.MAX_HEAD_END}')
        lo, hi = int(broad[-1])+1, len(smooth)-1
    else:
        rr = [(l,r) for l,r in runs(wide_bins)
              if l < S.END_BINS and r-l+1 >= S.MIN_HANDLE_BINS]
        if not rr:
            raise ValueError('wide handle not found')
        lo, hi = max(rr, key=lambda q:q[1]-q[0])
    if hi-lo+1 < S.MIN_HANDLE_BINS:
        raise ValueError('handle too short')
    target = lo+(hi-lo)*rule.grasp_fraction
    return lo, hi, target, max(lo+S.FIT_MARGIN_BINS,int(target)-S.FIT_HALF_BINS), min(hi-S.FIT_MARGIN_BINS,int(target)+S.FIT_HALF_BINS)
