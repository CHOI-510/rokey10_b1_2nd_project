"""ROS 메시지 기반 스트림 처리 검증 (실제 MediaPipe 추론은 대역 사용)."""
import json
from types import SimpleNamespace as NS

import cv2
import numpy as np
import pytest
from sensor_msgs.msg import CompressedImage, Image

from work_hands.hand_point import Hand
from work_hands.hands_stream_node import HandsStreamNode
from work_hands.stream import LatestFrame


class Publisher:
    def __init__(self):
        self.messages = []

    def publish(self, msg):
        self.messages.append(msg)


@pytest.fixture
def stream():
    # Node 생성/DDS 없이 실제 노드의 프레임 처리·출력 메서드를 시험한다.
    node = NS(view='robot_view', compressed=True, min_confidence=.6,
              detector=NS(ready=True, detect=lambda _: Hand(20., 30., True, .9)),
              frames=LatestFrame(1.5), result_pub=Publisher(), preview_pub=Publisher(),
              _last_status=None, _last_status_at=0.,
              preview=NS(show=lambda _: None, poll=lambda: None, status=lambda *args: None),
              get_clock=lambda: NS(now=lambda: NS(nanoseconds=10_000_000_000)))
    node.publish_status = lambda *a, **kw: HandsStreamNode.publish_status(node, *a, **kw)
    return node


def frame(sec=10):
    msg = CompressedImage(format='jpeg', data=cv2.imencode('.jpg', np.zeros((80, 100, 3), np.uint8))[1].tobytes())
    msg.header.stamp.sec = sec
    msg.header.frame_id = 'robot_camera'
    return msg


def process(node):
    HandsStreamNode.process_latest(node)
    return json.loads(node.result_pub.messages[-1].data)


def test_stream_outputs_result_and_preview(stream):
    stream.frames.put(frame())
    result = process(stream)
    assert result['status'] == 'ok' and result['found'] and result['palm_open']
    assert result['pixel_uv'] == [20., 30.]
    assert result['frame_id'] == 'robot_camera'
    preview = stream.preview_pub.messages[-1]
    assert preview.header.stamp.sec == 10
    assert cv2.imdecode(np.frombuffer(preview.data, np.uint8), cv2.IMREAD_COLOR).any()


def test_no_hand_is_distinct_from_no_video(stream):
    assert process(stream)['found'] is None
    stream.detector.detect = lambda _: None
    stream.frames.put(frame())
    result = process(stream)
    assert result['status'] == 'ok' and result['found'] is False


@pytest.mark.parametrize('sec', [1, 20])
def test_expired_or_future_source_frame(stream, sec):
    stream.frames.put(frame(sec))
    result = process(stream)
    assert result['status'] == 'stale' and result['found'] is None
    assert not stream.preview_pub.messages


def test_malformed_stream_frame(stream):
    msg = frame()
    msg.data = b'broken'
    stream.frames.put(msg)
    assert process(stream)['status'] == 'error'


def test_raw_stream_frame(stream):
    stream.compressed = False
    msg = Image(height=80, width=100, step=300, encoding='bgr8', data=bytes(80 * 300))
    msg.header.stamp.sec = 10
    stream.frames.put(msg)
    assert process(stream)['found'] is True
