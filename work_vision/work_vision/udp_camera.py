# STATUS: DONE | 관제 | UDP 영상 수신 (camera_mode:=udp)
"""cobot_camera 가 보내는 H.264 RTP (udp.layout: rgb) 를 받아 /camera_udp/<카메라>/image_raw 로 발행한다.
- 컬러만 있다. header.stamp 는 받은 시각이다 (촬영 시각은 UDP 에 없음 -> 비전이 cameras.yaml udp.settle_s 만큼 더 기다린다)
- 송신 쪽이 카메라 신호가 없을 때 보내는 검은 NO SIGNAL 화면은 버린다
- 패킷이 깨진 프레임은 버리고 다음 키프레임(약 1초)부터 다시 쓴다. 오류가 나면 2초 뒤 다시 연다"""
import threading
import time

import cv2
import numpy as np
from sensor_msgs.msg import CompressedImage, Image
from work_common.camera_topics import udp_topic
from work_common.node_base import WorkNode, run_node
from work_common.qos import CAMERA_QOS

ELEMENTS = ('udpsrc', 'rtpjitterbuffer', 'rtph264depay', 'avdec_h264', 'videoconvert', 'appsink')
PIPELINE = (
    'udpsrc port={port} reuse=false buffer-size=2097152 '
    'caps="application/x-rtp,media=video,clock-rate=90000,encoding-name=H264,payload=96" '
    '! rtpjitterbuffer latency=50 drop-on-latency=true ! rtph264depay wait-for-keyframe=true '
    '! avdec_h264 output-corrupt=false ! videoconvert ! video/x-raw,format=BGR '
    '! appsink name=sink max-buffers=1 drop=true sync=false')
SILENT_S = 3.0


def load_gst():
    try:
        import gi
        gi.require_version('Gst', '1.0')
        from gi.repository import Gst
    except (ImportError, ValueError) as e:
        raise RuntimeError(f'GStreamer Python 이 없음 ({e}). README 의 UDP 설치 명령 참고') from e
    Gst.init(None)
    missing = [e for e in ELEMENTS if not Gst.ElementFactory.find(e)]
    if missing:
        raise RuntimeError(f'GStreamer 플러그인이 없음: {missing}. README 의 UDP 설치 명령 참고')
    return Gst


def is_no_signal(bgr):
    """검은 바탕에 글자만 있는 NO SIGNAL 화면인지 (거의 안 보이는 화면도 쓰지 않는다)."""
    return float((bgr.max(axis=2) > 48).mean()) < 0.02


class UdpCamera(WorkNode):
    def __init__(self):
        super().__init__('work_udp_camera')
        port = self.declare_parameter('udp_port', 5000).value
        self.gst, self.closing = load_gst(), threading.Event()
        self.threads = []
        for i, view in enumerate(self.cfg.load('cameras')['udp']['views']):
            pubs = (self.create_publisher(Image, udp_topic(view), CAMERA_QOS),
                    self.create_publisher(CompressedImage, udp_topic(view) + '/compressed', CAMERA_QOS))
            thread = threading.Thread(target=self._receive, args=(view, port + i, pubs), daemon=True)
            thread.start()
            self.threads.append(thread)
            self.event(f'{view}: UDP {port + i} 수신 대기')

    def on_shutdown(self):
        self.closing.set()
        for thread in self.threads:
            thread.join(timeout=2.0)

    def _receive(self, view, port, pubs):
        while not self.closing.is_set():
            try:
                self._play(view, port, pubs)
            except Exception as e:
                if not self.closing.is_set():
                    self.get_logger().error(f'{view} (UDP {port}): {e}; 2초 뒤 다시 시도')
                    self.closing.wait(2.0)

    def _play(self, view, port, pubs):
        Gst = self.gst
        pipeline = Gst.parse_launch(PIPELINE.format(port=port))
        sink, bus = pipeline.get_by_name('sink'), pipeline.get_bus()
        last, live = time.monotonic(), None        # live: None 시작, True 수신 중, False 신호 없음
        try:
            if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
                raise RuntimeError('포트를 열 수 없음 (다른 프로그램이 쓰는 중인지 확인)')
            while not self.closing.is_set():
                error = bus.pop_filtered(Gst.MessageType.ERROR)
                if error:
                    raise RuntimeError(error.parse_error()[0].message)
                sample = sink.emit('try-pull-sample', 200 * Gst.MSECOND)
                bgr = to_bgr(Gst, sample) if sample else None
                if bgr is not None and not is_no_signal(bgr):
                    last = time.monotonic()
                    if live is not True:
                        live = True
                        self.get_logger().info(f'{view}: 영상 수신 중 ({bgr.shape[1]}x{bgr.shape[0]})')
                    self._publish(view, bgr, pubs)
                elif live is not False and time.monotonic() - last > SILENT_S:
                    live = False
                    self.get_logger().warning(f'{view}: 영상 없음 (UDP {port}). 송신 주소·포트·방화벽 확인')
        finally:
            pipeline.set_state(Gst.State.NULL)

    def _publish(self, view, bgr, pubs):
        image, compressed = pubs
        stamp, frame_id = self.now_msg(), f'{view}_optical_frame'
        if image.get_subscription_count():
            msg = Image(height=bgr.shape[0], width=bgr.shape[1], encoding='bgr8', step=bgr.shape[1] * 3)
            msg.header.stamp, msg.header.frame_id, msg.data = stamp, frame_id, bgr.tobytes()
            image.publish(msg)
        if compressed.get_subscription_count():
            ok, jpg = cv2.imencode('.jpg', bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if ok:
                msg = CompressedImage(format='jpeg', data=jpg.tobytes())
                msg.header.stamp, msg.header.frame_id = stamp, frame_id
                compressed.publish(msg)


def to_bgr(Gst, sample):
    s, buffer = sample.get_caps().get_structure(0), sample.get_buffer()
    width, height = s.get_value('width'), s.get_value('height')
    ok, info = buffer.map(Gst.MapFlags.READ)
    if not ok:
        return None
    try:
        rows = np.frombuffer(info.data, np.uint8).reshape(height, -1)      # 줄 끝에 빈 바이트가 있을 수 있음
        return rows[:, :width * 3].reshape(height, width, 3).copy()
    finally:
        buffer.unmap(info)


def main():
    run_node(UdpCamera)
