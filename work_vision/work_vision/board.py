# STATUS: DONE | 비전
"""후크 ROI 판정 (순수 함수). 애매하면 '차 있음 + 종류 모름' -> 관제가 빈 후크로 쓰지 않는다.
좌표: 차 있으면 그 공구 마스크 중 ROI 안 부분의 중앙, 비었으면 ROI 중앙 (픽셀). base 변환은 vision_node."""
import numpy as np

IN_HOOK = 0.3          # 공구 마스크의 이 비율 넘게 ROI 안에 있으면 그 후크의 공구
BLOCKED = 0.1          # 그렇지 않아도 ROI 의 이 비율 넘게 가리면 빈 후크로 보지 않음


def hook_state(roi, dets, loop_class):
    """반환: (occupied, class_id, confidence)"""
    x0, y0, x1, y1 = roi
    inside = _inside(roi, dets)
    covered = max((int(d.mask[y0:y1, x0:x1].sum()) for d in dets), default=0)
    tools = [d for d in inside if d.class_id != loop_class]
    if len({d.class_id for d in tools}) == 1:
        best = max(tools, key=lambda d: d.confidence)
        return True, best.class_id, float(best.confidence)
    blocked = bool(inside) or covered > BLOCKED * (x1 - x0) * (y1 - y0)
    return blocked, '', 0.0


def _inside(roi, dets):
    """마스크의 IN_HOOK 넘게 ROI 안에 있는 검출 (hook_state 와 같은 기준)."""
    x0, y0, x1, y1 = roi
    out = []
    for d in dets:
        area = int(d.mask.sum())
        if area and int(d.mask[y0:y1, x0:x1].sum()) > IN_HOOK * area:
            out.append(d)
    return out

