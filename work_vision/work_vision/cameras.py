# STATUS: DONE | 비전
"""최신 프레임 보관. 구독할 토픽과 형식은 work_common/camera_topics.py 가 정한다.
cv_bridge 없이 bgr8 / rgb8 / 16UC1, compressed(JPEG·PNG), compressedDepth(PNG) 만 변환.
요청 시각 이후에 찍힌 프레임만 준다 -> 로봇이 움직이던 때의 영상을 쓰지 않는다.
color 와 depth 는 header.stamp 가 같은 것끼리만 짝짓는다 (cobot_camera 는 같은 프레임셋에 같은 시각을 넣는다).
카메라 노드와 비전 노드의 시계가 같아야 한다 (다른 PC 면 시간 동기화 필요)."""
import threading
import time
from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np
from sensor_msgs.msg import CameraInfo, CompressedImage, Image
from work_common.errors import ErrorCode
from work_common.qos import CAMERA_QOS


@dataclass
class Frame:
    color: np.ndarray
    depth: np.ndarray = None
    K: list = None
    depth_scale_m: float = 0.001
    capture_posx: list = None
    header: object = None         # color 의 header (촬영 시각)


class FrameError(Exception):
    def __init__(self, code, reason):
        super().__init__(reason)
        self.code, self.reason = code, reason


DEPTH_HEADER = 12             # compressedDepth 는 PNG 앞에 12바이트 설정값이 붙는다


def to_numpy(msg):
    if isinstance(msg, CompressedImage):
        return _decompress(msg)
    if msg.encoding in ('bgr8', 'rgb8'):
        img = np.frombuffer(msg.data, np.uint8).reshape(msg.height, msg.width, 3)
        return img[:, :, ::-1].copy() if msg.encoding == 'rgb8' else img.copy()
    if msg.encoding in ('16UC1', 'mono16'):
        return np.frombuffer(msg.data, np.uint16).reshape(msg.height, msg.width).copy()
    raise ValueError(f'unsupported encoding {msg.encoding}')


def _decompress(msg):
    data = np.frombuffer(msg.data, np.uint8)
    if 'compressedDepth' in msg.format:
        if not msg.format.startswith('16UC1') or 'rvl' in msg.format.lower():
            raise ValueError(f'unsupported depth format {msg.format}')
        img = cv2.imdecode(data[DEPTH_HEADER:], cv2.IMREAD_UNCHANGED) if data.size > DEPTH_HEADER else None
        if img is None or img.dtype != np.uint16 or img.ndim != 2:
            raise ValueError(f'depth 압축을 풀 수 없음 ({msg.format})')
        return img
    img = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if img is None:
        raise ValueError(f'영상 압축을 풀 수 없음 ({msg.format})')
    return img


def stamp_ns(msg):
    return msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec


class CameraHub:
    def __init__(self, node, cams_cfg):
        self.cfg = cams_cfg
        self.cond = threading.Condition()
        self.color = {v: deque(maxlen=5) for v in cams_cfg}
        self.depth = {v: deque(maxlen=5) for v in cams_cfg}
        self.K = {}
        for view, c in cams_cfg.items():
            image_type = CompressedImage if c.get('transport') == 'compressed' else Image
            self._subscribe(node, image_type, c['color'], self.color[view].append)
            if c.get('depth'):
                self._subscribe(node, image_type, c['depth'], self.depth[view].append)
            if c.get('camera_info'):
                self._subscribe(node, CameraInfo, c['camera_info'],
                                lambda m, v=view: self.K.__setitem__(v, list(m.k)))

    def _subscribe(self, node, msg_type, topic, store):
        def on_msg(msg):
            with self.cond:
                store(msg)
                self.cond.notify_all()
        node.create_subscription(msg_type, topic, on_msg, CAMERA_QOS)

    def _newest(self, view, after_ns, depth):
        for color in reversed(self.color[view]):
            if stamp_ns(color) < after_ns:
                break
            if not depth:
                return color, None
            pair = next((d for d in self.depth[view] if stamp_ns(d) == stamp_ns(color)), None)
            if pair is not None:
                return color, pair
        return None

    def wait(self, view, after_ns, timeout_s, depth=False):
        """after_ns 이후에 찍힌 프레임을 기다린다. depth=True 면 같은 시각의 정렬된 depth 포함. 실패: FrameError."""
        if depth and not self.cfg[view].get('depth'):
            raise FrameError(ErrorCode.NO_DEPTH, f'{view}: Depth 가 없는 카메라이거나 udp 모드 (real / topic 사용)')
        end = time.monotonic() + timeout_s
        with self.cond:
            found = self._newest(view, after_ns, depth)
            while found is None and (left := end - time.monotonic()) > 0:
                self.cond.wait(left)
                found = self._newest(view, after_ns, depth)
            color = self.color[view][-1] if self.color[view] else None
            K = self.K.get(view)
        if found is None:
            if color is None:
                raise FrameError(ErrorCode.NO_FRAME, view)
            if depth and stamp_ns(color) >= after_ns:
                raise FrameError(ErrorCode.NO_DEPTH, f'{view}: color 와 같은 시각의 depth 없음')
            raise FrameError(ErrorCode.STALE_FRAME, f'{view}: 요청 이후에 찍힌 프레임 없음')
        color, dmsg = found
        try:
            frame = Frame(color=to_numpy(color), K=K, header=color.header,
                          depth_scale_m=float(self.cfg[view].get('depth_scale_m') or 0.001))
            frame.depth = to_numpy(dmsg) if depth else None
        except ValueError as e:
            raise FrameError(ErrorCode.NO_FRAME, f'{view}: {e}') from e
        if depth:
            if dmsg.header.frame_id != color.header.frame_id or frame.depth.shape != frame.color.shape[:2]:
                raise FrameError(ErrorCode.NO_DEPTH, f'{view}: depth 가 color 에 정렬되지 않음 (align_depth: true 필요)')
            if K is None:
                raise FrameError(ErrorCode.NO_DEPTH, f'{view}: camera_info 없음')
        return frame
