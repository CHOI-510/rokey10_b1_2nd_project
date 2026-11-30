# STATUS: DONE | 비전
"""후크 ROI 판정 (순수 함수). 애매하면 '차 있음 + 종류 모름' -> 관제가 빈 후크로 쓰지 않는다."""
IN_HOOK = 0.3          # 공구 마스크의 이 비율 넘게 ROI 안에 있으면 그 후크의 공구
BLOCKED = 0.1          # 그렇지 않아도 ROI 의 이 비율 넘게 가리면 빈 후크로 보지 않음


def hook_state(roi, dets, loop_class):
    """반환: (occupied, class_id, confidence)"""
    x0, y0, x1, y1 = roi
    inside, covered = [], 0
    for d in dets:
        area, overlap = int(d.mask.sum()), int(d.mask[y0:y1, x0:x1].sum())
        covered = max(covered, overlap)
        if area and overlap > IN_HOOK * area:
            inside.append(d)
    tools = [d for d in inside if d.class_id != loop_class]
    if len({d.class_id for d in tools}) == 1:
        best = max(tools, key=lambda d: d.confidence)
        return True, best.class_id, float(best.confidence)
    blocked = bool(inside) or covered > BLOCKED * (x1 - x0) * (y1 - y0)
    return blocked, '', 0.0
