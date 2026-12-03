"""관제와 동일한 카메라 토픽을 구독해 손 검출 결과/확인용 영상을 발행한다."""
import json
import math
import os
import time

import cv2
import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage, Image
from std_msgs.msg import String
from work_common.camera_topics import camera_topics
from work_common.config import Config

from .hand_detector import HandDetector
from .hand_point import check_hand
from .stream import LatestFrame, decode_frame
from .preview import PreviewWindow, draw_hand


class HandsStreamNode(Node):
    def __init__(self):
        super().__init__('work_hands_stream')
        cfg = Config(self.declare_parameter('config_dir', '').value)
        path = os.path.join(get_package_share_directory('work_hands'), 'config', 'hands.yaml')
        with open(path, encoding='utf-8') as f:
            hcfg = yaml.safe_load(f)
        view = self.declare_parameter('view_id', 'robot_view').value
        mode = self.declare_parameter('camera_mode', 'topic').value
        fmt = self.declare_parameter('topic_format', 'compressed').value
        cams = camera_topics(cfg.cameras, mode, fmt)
        if view not in cams:
            raise ValueError(f'cameras.yaml 에 없는 view_id: {view}')
        self.view = view
        camera = cams[view]
        self.compressed = camera['transport'] == 'compressed'
        fps = float(self.declare_parameter('max_fps', 10.0).value)
        timeout = float(self.declare_parameter('frame_timeout_s', cfg.load('cameras')['frame_timeout_s']).value)
        if not math.isfinite(fps) or fps <= 0 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('max_fps 와 frame_timeout_s 는 양수여야 함')
        self.min_confidence = float(self.declare_parameter('min_confidence', hcfg['min_confidence']).value)
        if not 0 <= self.min_confidence <= 1:
            raise ValueError('min_confidence 는 0~1 이어야 함')
        options = dict(hcfg.get('detector', {}))
        options['model_path'] = self.declare_parameter('model_path', options.get('model_path', '')).value
        options['num_hands'] = self.declare_parameter('num_hands', options.get('num_hands', 2)).value
        options['input_is_mirrored'] = self.declare_parameter(
            'input_is_mirrored', options.get('input_is_mirrored', False)).value
        self.detector = HandDetector(**options)
        if not self.detector.ready:
            self.get_logger().error(self.detector.reason)
        self.preview = PreviewWindow(self.declare_parameter('show_preview', True).value)
        if self.preview.reason:
            self.get_logger().warning(self.preview.reason)
        self.frames = LatestFrame(timeout)
        self.result_pub = self.create_publisher(String, '/work/hands/stream/result', 10)
        self.preview_pub = self.create_publisher(CompressedImage, '/work/hands/stream/preview/compressed', 1)
        # best effort + depth=1: 추론 중 밀린 영상보다 최신 프레임을 사용한다.
        qos = QoSProfile(depth=1, reliability=qos_profile_sensor_data.reliability,
                         durability=qos_profile_sensor_data.durability)
        self.subscription = self.create_subscription(
            CompressedImage if self.compressed else Image, camera['color'], self.frames.put, qos)
        self.timer = self.create_timer(1.0 / fps, self.process_latest)
        self._last_status = None
        self._last_status_at = 0.0
        self.get_logger().info(f"view={view} input={camera['color']} max_fps={fps}; "
                               'output=/work/hands/stream/{result,preview/compressed}')

    def publish_status(self, status, reason='', **fields):
        # 손 없음(False)과 영상/검출기 문제(null)를 구별한다.
        data = dict(view_id=self.view, status=status, reason=reason, found=None,
                    palm_open=None, confidence=None, pixel_uv=None, handedness=None,
                    hand_count=None, hands=None)
        data.update(fields)
        now = time.monotonic()
        if status != 'ok' and status == self._last_status and now - self._last_status_at < 1.0:
            return
        if status != 'ok':
            self.preview.status(self.view, status)
        self.result_pub.publish(String(data=json.dumps(data, ensure_ascii=False, allow_nan=False)))
        self._last_status, self._last_status_at = status, now

    def process_latest(self):
        self.preview.poll()
        if not self.detector.ready:
            self.publish_status('error', self.detector.reason)
            return
        status, msg = self.frames.take()
        if status == 'idle':
            return
        if msg is None:
            self.publish_status(status, '영상 수신 대기' if status == 'waiting' else '영상 수신 시간 초과')
            return
        # 원본 촬영 시각도 검사한다. 원격 ROS 카메라는 PC 간 시각 동기화가 필요하다.
        stamp = msg.header.stamp
        source_ns = stamp.sec * 1_000_000_000 + stamp.nanosec
        age_s = (self.get_clock().now().nanoseconds - source_ns) / 1e9 if source_ns else None
        if age_s is not None and (age_s > self.frames.timeout_s or age_s < -self.frames.timeout_s):
            self.publish_status('stale', '촬영 시각 만료 또는 카메라와 시계 불일치')
            return
        started = time.monotonic()
        try:
            bgr = decode_frame(msg, self.compressed)
            detected = self.detector.detect_all(bgr)
            for hand in detected:
                check_hand(hand, bgr.shape[1], bgr.shape[0])
            hands = [hand for hand in detected if hand.confidence >= self.min_confidence]
            hand = hands[0] if hands else None
            found = bool(hands)
            elapsed = time.monotonic() - started
            if elapsed > self.frames.timeout_s or (age_s is not None and age_s + elapsed > self.frames.timeout_s):
                self.publish_status('stale', '추론 시간 초과')
                return
            self.publish_status('ok', found=found, palm_open=bool(found and hand.palm_open),
                                hand_count=len(hands),
                                hands=[dict(handedness=h.handedness, palm_open=h.palm_open,
                                            confidence=h.confidence, pixel_uv=[h.u, h.v]) for h in hands],
                                handedness=hand.handedness if hand else None,
                                confidence=hand.confidence if hand else 0.0,
                                pixel_uv=[hand.u, hand.v] if found else None,
                                stamp=dict(sec=stamp.sec, nanosec=stamp.nanosec),
                                frame_id=msg.header.frame_id, source_age_s=age_s,
                                inference_ms=elapsed * 1000.0)
            label = f'HANDS: {len(hands)}' if hands else 'NO HAND'
            for hand in hands:
                draw_hand(bgr, hand, hand.landmarks)
            cv2.putText(bgr, label, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, .65, (0, 255, 255), 2)
            self.preview.show(bgr)
            ok, jpg = cv2.imencode('.jpg', bgr)
            if not ok:
                raise ValueError('미리보기 JPEG 인코딩 실패')
            self.preview_pub.publish(CompressedImage(header=msg.header, format='jpeg', data=jpg.tobytes()))
        except (ValueError, RuntimeError, cv2.error) as exc:
            self.publish_status('error', str(exc))

    def destroy_node(self):
        self.detector.close()
        self.preview.close()
        return super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = HandsStreamNode()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        rclpy.try_shutdown()
