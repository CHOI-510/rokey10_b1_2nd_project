# STATUS: DONE | 관제 | 검사·좌표 계산 (교체하지 않음). 검출은 hand_detector.py, GPT 확인은 confirm_template.py
"""사진 한 장 -> 손 결과. ROS 없이 시험할 수 있게 노드와 분리했다.
순서: jpeg 디코딩 -> 검출기(OpenCV) -> 값 검사 -> (llm_confirm 이면) GPT-4o 확인 -> 고정 카메라 보정값으로 base 좌표."""
import os
from dataclasses import dataclass, field

import numpy as np
import yaml
from work_common.geometry import homography_apply
from .hand_data import Hand, check_hand, decode


@dataclass
class HandResult:
    found: bool = False
    palm_open: bool = False
    confidence: float = 0.0
    pixel_uv: tuple = (0.0, 0.0)
    point_mm: object = None          # None 이면 좌표 없음 (보정값 없는 카메라)
    reason: str = ''
    notes: list = field(default_factory=list)


class TableMap:
    """고정 카메라 픽셀 -> base (x, y, 작업대 윗면 z). vision 과 같은 보정 파일을 읽기만 한다."""

    def __init__(self, H, table_z_mm):
        self.H, self.z = np.asarray(H, dtype=float), float(table_z_mm)

    def point(self, u, v):
        return np.array([*homography_apply(self.H, u, v), self.z])


def load_table_maps(cfg):
    """{카메라: TableMap}. 손목 카메라, 보정 파일이나 table_z_mm 가 없는 카메라는 뺀다 (그 카메라는 좌표 없이 찾기만)."""
    maps = {}
    for view, c in cfg.cameras.items():
        if cfg.is_wrist(view) or not c.get('homography') or c.get('table_z_mm') is None:
            continue
        path = c['homography'] if os.path.isabs(c['homography']) else os.path.join(cfg.dir, c['homography'])
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                maps[view] = TableMap(yaml.safe_load(f)['H'], c['table_z_mm'])
    return maps


def find_hand(jpeg, detector, min_confidence, table_map=None, confirm=None):
    """반환: HandResult. 검출기·사진 문제는 ValueError, API 실패는 LlmUnavailable 을 그대로 올린다."""
    img = decode(jpeg)
    hand = detector.detect(img)
    if hand is None:
        return HandResult(reason='손이 안 보임')
    h, w = img.shape[:2]
    check_hand(hand, w, h)
    if hand.confidence < min_confidence:
        return HandResult(confidence=hand.confidence, reason=f'신뢰도 낮음 ({hand.confidence:.2f} < {min_confidence})')
    r = HandResult(found=True, palm_open=hand.palm_open, confidence=hand.confidence, pixel_uv=(hand.u, hand.v))
    if r.palm_open and confirm is not None:
        ok, why = confirm.palm_open(jpeg)
        r.palm_open = bool(ok)
        r.notes.append(f'GPT: {why}')
    if table_map is not None:
        r.point_mm = table_map.point(hand.u, hand.v)
    else:
        r.notes.append('이 카메라는 보정값이 없어 좌표 없음')
    return r
