# STATUS: PARTIAL | 비전 | 기존 공구별 파지 규칙
"""기존 05_grasp_rule.py의 구간·파지 위치 선정 규칙."""
import numpy as np
from .pca_core import runs

TOOLS = ('cutter', 'wrench', 'screwdriver', 'hammer')
RULES = {'hammer': ('head', .55), 'wrench': ('head', .55),
         'screwdriver': ('handle', .72)}


def select_grasp(class_id, smooth):
    """비 cutter는 넓은 끝부터 정렬된 profile. cutter는 양방향 동일."""
    if class_id not in TOOLS:
        raise ValueError(f'unsupported class: {class_id}')
    if class_id == 'cutter':
        return 0, 99, 49.5, 40, 59
    mode, ratio = RULES[class_id]
    peak = float(np.percentile(smooth, 98))
    if mode == 'head':
        broad = np.flatnonzero(smooth >= ratio * peak)
        if not len(broad) or broad[-1] >= 65:
            raise ValueError('head boundary ambiguous')
        lo, hi = int(broad[-1])+1, 99
    else:
        rr = [(l,r) for l,r in runs(smooth >= ratio*peak) if l < 35 and r-l+1 >= 15]
        if not rr:
            raise ValueError('wide handle not found')
        lo, hi = max(rr, key=lambda q:q[1]-q[0])
    if hi-lo+1 < 15:
        raise ValueError('handle too short')
    target = lo+(hi-lo)*.65 if class_id == 'hammer' else (lo+hi)/2
    return lo, hi, target, max(lo+3,int(target)-10), min(hi-3,int(target)+10)
