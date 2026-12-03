"""ROS·관제 패키지에 의존하지 않는 손 자료형, 값 검사, JPEG 디코딩."""
import math
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Hand:
    """검출기가 돌려주는 값. u, v = 손바닥 중심 픽셀."""
    u: float
    v: float
    palm_open: bool
    confidence: float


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


def decode(jpeg):
    """jpeg bytes -> BGR. 못 읽으면 ValueError."""
    img = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR) if jpeg else None
    if img is None:
        raise ValueError('사진을 읽을 수 없음')
    return img


