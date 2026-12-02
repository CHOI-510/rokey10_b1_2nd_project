# STATUS: DONE | 관제 | 검사·좌표 계산 (교체하지 않음). 검출은 hand_detector.py, GPT 확인은 confirm_template.py
"""사진 한 장 -> 손 결과. ROS 없이 시험할 수 있게 노드와 분리했다.
순서: jpeg 디코딩 -> 검출기(OpenCV) -> 값 검사 -> (llm_confirm 이면) GPT-4o 확인 -> 고정 카메라 보정값으로 base 좌표."""
import math
import os
from dataclasses import dataclass, field

import cv2
import numpy as np
import yaml
from work_common.geometry import homography_apply


@dataclass
class Hand:
    """검출기가 돌려주는 값. u, v = 손바닥 중심 픽셀."""
    u: float
    v: float
    palm_open: bool
    confidence: float


@dataclass
class HandResult:
    found: bool = False
    palm_open: bool = False
    confidence: float = 0.0
    pixel_uv: tuple = (0.0, 0.0)
    point_mm: object = None          # None 이면 좌표 없음 (보정값 없는 카메라)
    reason: str = ''
    notes: list = field(default_factory=list)


def check_hand(hand, width, height):
    """검출기 결과가 쓸 수 있는 값인지. 아니면 ValueError (검출기 버그를 좌표로 보내지 않게)."""
    if not isinstance(hand, Hand):
        raise ValueError(f'Hand 가 아님: {hand!r}')
    for name in ('u', 'v', 'confidence'):
        value = getattr(hand, name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f'{name}={value!r}')
    if not 0.0 <= hand.confidence <= 1.0:
        raise ValueError(f'confidence={hand.confidence} (0~1)')
    if not (0 <= hand.u < width and 0 <= hand.v < height):
        raise ValueError(f'손 위치 ({hand.u:.0f}, {hand.v:.0f}) 가 사진 밖 ({width}x{height})')
    if not isinstance(hand.palm_open, bool):
        raise ValueError(f'palm_open={hand.palm_open!r}')
    return hand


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


def decode(jpeg):
    """jpeg bytes -> BGR. 못 읽으면 ValueError."""
    img = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR) if jpeg else None
    if img is None:
        raise ValueError('사진을 읽을 수 없음')
    return img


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
