"""ROS 영상 메시지 디코딩과 최신 프레임 보관. 카메라/로봇 제어는 하지 않는다."""
import time

import cv2
import numpy as np

from .hand_point import decode


def decode_frame(msg, compressed=False):
    if compressed:
        return decode(bytes(msg.data))
    if msg.encoding not in ('bgr8', 'rgb8'):
        raise ValueError(f'지원하지 않는 컬러 인코딩: {msg.encoding}')
    if msg.width <= 0 or msg.height <= 0 or msg.step < msg.width * 3:
        raise ValueError('잘못된 영상 크기/step')
    data = np.frombuffer(msg.data, dtype=np.uint8)
    if data.size != msg.height * msg.step:
        raise ValueError('영상 크기와 data 길이가 다름')
    # Image.step 은 행 끝의 padding 을 포함할 수 있다.
    bgr = data.reshape(msg.height, msg.step)[:, :msg.width * 3].reshape(msg.height, msg.width, 3)
    return cv2.cvtColor(bgr, cv2.COLOR_RGB2BGR) if msg.encoding == 'rgb8' else bgr.copy()


class LatestFrame:
    """추론 사이에 받은 중간 프레임은 덮어쓴다. 같은 프레임을 재처리하지 않는다."""
    def __init__(self, timeout_s, clock=time.monotonic):
        self.timeout_s, self.clock = timeout_s, clock
        self.pending = None
        self.received_at = None

    def put(self, msg):
        self.received_at = self.clock()
        self.pending = msg

    def status(self):
        if self.received_at is None:
            return 'waiting'
        if self.clock() - self.received_at > self.timeout_s:
            return 'stale'
        return 'frame' if self.pending is not None else 'idle'

    def take(self):
        if self.received_at is None:
            return 'waiting', None
        if self.clock() - self.received_at > self.timeout_s:
            self.pending = None
            return 'stale', None
        msg, self.pending = self.pending, None
        return ('frame', msg) if msg is not None else ('idle', None)
