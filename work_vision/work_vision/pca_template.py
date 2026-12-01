# STATUS: TEMPLATE | 비전 | 팀원 코드로 교체할 파일
"""마스크 -> 축·잡을 점 (픽셀). base 좌표 변환은 geometry.py 가 한다.
교체할 때는 vision_node.py 의 import 한 줄만 바꾼다.
지킬 것: analyze(mask, handle_end, loop_mask, class_id) -> AxisResult. 잡을 수 없는 공구는 ValueError.
class_id 는 검출이 정한 공구 이름 (tools.yaml 키). 공구별 규칙이 필요할 때 쓴다 (template 은 쓰지 않음)."""
import numpy as np

from .data import AxisResult


def analyze(mask, handle_end='wide', loop_mask=None, class_id='', grasp_ratio=0.25, min_ratio=1.15):
    ys, xs = np.nonzero(mask)
    pts = np.stack([xs, ys], 1).astype(float)
    center = pts.mean(0)
    cov = np.cov((pts - center).T)
    w, v = np.linalg.eigh(cov)
    axis = v[:, np.argmax(w)]
    proj = (pts - center) @ axis
    lo, hi = proj.min(), proj.max()

    def width_at(t, band=0.08):
        sel = np.abs(proj - t) < (hi - lo) * band
        if not sel.any():
            return 0.0
        perp = (pts[sel] - center) @ np.array([-axis[1], axis[0]])
        return perp.max() - perp.min()

    heading_known = False
    if loop_mask is not None and loop_mask.any():        # 고리가 있는 쪽이 손잡이
        ly, lx = np.nonzero(loop_mask)
        handle_is_lo = (np.array([lx.mean(), ly.mean()]) - center) @ axis < 0
        heading_known = True
    else:                                                  # 폭 비교 (공구별 규칙)
        w_lo, w_hi = width_at(lo + (hi - lo) * 0.1), width_at(hi - (hi - lo) * 0.1)
        if max(w_lo, w_hi) > min(w_lo, w_hi) * min_ratio:
            handle_is_lo = (w_lo > w_hi) if handle_end == 'wide' else (w_lo < w_hi)
            heading_known = True
        else:
            handle_is_lo = True
    if not handle_is_lo:                                    # axis 를 손잡이 -> 머리 로 맞춘다
        axis, proj, lo, hi = -axis, -proj, -hi, -lo
    grasp = center + axis * (lo + (hi - lo) * grasp_ratio)  # 손잡이 쪽에서 grasp_ratio 지점
    return AxisResult(axis, grasp, center + axis * lo, center + axis * (hi * 0.8), heading_known)
