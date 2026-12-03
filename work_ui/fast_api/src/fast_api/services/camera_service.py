"""카메라 토픽 구독, JPEG 검증, 최신 프레임의 유효 시간을 관리한다."""
import asyncio
import base64
import binascii
import os
import time
from dataclasses import dataclass, field
from functools import partial

from fast_api.integrations.rosbridge import RosbridgeClient
from fast_api.integrations.direct_udp import WiredUdpSource

VIEWS = {"TOP VIEW": "top_view", "SIDE VIEW": "side_view", "ROBOT GRIPPER": "robot_view"}
MAX_IMAGE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class CameraSettings:
    topics: dict[str, str]
    fps: int = 15
    stale_seconds: float = 3.0
    transport: str = 'auto'
    wired_interface: str = ''
    direct_ports: dict[str, int] = field(default_factory=lambda: {camera:5000+i for i,camera in enumerate(VIEWS)})

    @classmethod
    def from_env(cls):
        mode = os.getenv("CAMERA_MODE", "topic")
        if mode not in ("udp", "topic", "real"):
            raise ValueError("CAMERA_MODE must be udp, topic, or real")
        prefix = "/camera_udp" if mode == "udp" else "/camera"
        topics = {
            camera: os.getenv(f"CAMERA_{view.removesuffix('_view').upper()}_TOPIC", f"{prefix}/{view}/image_raw/compressed")
            for camera, view in VIEWS.items()
        }
        if any(not topic.startswith("/") for topic in topics.values()) or len(set(topics.values())) != 3:
            raise ValueError("Camera topics must be distinct absolute ROS topic names")
        fps = int(os.getenv("CAMERA_FPS", "15"))
        stale = float(os.getenv("CAMERA_STALE_SECONDS", "3"))
        if not 1 <= fps <= 15 or not 0.5 <= stale <= 30:
            raise ValueError("CAMERA_FPS must be 1..15; CAMERA_STALE_SECONDS must be 0.5..30")
        transport = os.getenv('CAMERA_TRANSPORT', 'auto')
        if transport not in ('auto', 'topic', 'direct'):
            raise ValueError('CAMERA_TRANSPORT는 auto/topic/direct여야 함')
        base_port = int(os.getenv('CAMERA_UDP_BASE_PORT', '5000'))
        ports = {camera:int(os.getenv(f"CAMERA_DIRECT_{view.removesuffix('_view').upper()}_PORT", str(base_port+i)))
                 for i,(camera,view) in enumerate(VIEWS.items())}
        if len(set(ports.values())) != 3 or any(not 1 <= port <= 65535 for port in ports.values()):
            raise ValueError('직접 영상 UDP 포트는 서로 다른 1~65535여야 함')
        return cls(topics, fps, stale, transport, os.getenv('CAMERA_WIRED_INTERFACE', ''), ports)


class CameraService:
    def __init__(self, rosbridge: RosbridgeClient, settings: CameraSettings, direct_source=None):
        self.rosbridge = rosbridge
        self.settings = settings
        self._frames: dict[str, tuple[bytes, float]] = {}
        self._direct_frames: dict[str, tuple[bytes, float]] = {}
        self._handlers = {}
        self._frame_ids: dict[str, int] = {}
        self._direct_ids: dict[str, int] = {}
        self._next_frame_id = 0
        self._frame_events = {camera:asyncio.Event() for camera in settings.topics}
        self._started = False
        self._transport_task = None
        self.direct_source = direct_source
        if self.direct_source is None and settings.transport != 'topic':
            self.direct_source = WiredUdpSource(settings.direct_ports, self.receive_direct_frame,
                                                self._clear_direct, settings.wired_interface)

    async def start(self):
        if self._started:
            return
        self._started = True
        self.rosbridge.add_disconnect_handler(self._clear_topics)
        if self.direct_source is not None:
            await self.direct_source.start()
        await self.sync_topic_subscriptions()
        if self.settings.transport != 'topic':
            self._transport_task = asyncio.create_task(self._watch_transports())

    async def _watch_transports(self):
        while True:
            await asyncio.sleep(.25)
            await self.sync_topic_subscriptions()

    async def sync_topic_subscriptions(self):
        for camera, topic in self.settings.topics.items():
            want_topic = self.settings.transport == 'topic' or (self.settings.transport == 'auto' and not self._direct_live(camera))
            if want_topic and topic not in self._handlers:
                callback = partial(self.receive_frame, camera)
                self._handlers[topic] = callback
                await self.rosbridge.subscribe(topic, 'sensor_msgs/msg/CompressedImage', callback,
                    throttle_rate=round(1000/self.settings.fps), queue_length=1,
                    qos=dict(reliability='best_effort',durability='volatile',history='keep_last',depth=1))
            elif not want_topic and topic in self._handlers:
                callback = self._handlers.pop(topic)
                await self.rosbridge.unsubscribe(topic, callback)
                self._frames.pop(camera, None)

    async def close(self):
        if self._transport_task is not None:
            self._transport_task.cancel()
            try:
                await self._transport_task
            except asyncio.CancelledError:
                pass
            self._transport_task = None
        try:
            if self.direct_source is not None:
                await self.direct_source.close()
            for topic, callback in list(self._handlers.items()):
                await self.rosbridge.unsubscribe(topic, callback)
        finally:
            if self._started:
                self.rosbridge.remove_disconnect_handler(self._clear_topics)
            self._handlers.clear()
            self._clear_topics()
            self._clear_direct()
            self._started = False

    def _notify_frames(self, cameras):
        for camera in cameras:
            event = self._frame_events[camera]
            self._frame_events[camera] = asyncio.Event()
            event.set()

    def _clear_topics(self):
        self._notify_frames(self.settings.topics)
        self._frames.clear()
        self._frame_ids.clear()

    def _clear_direct(self):
        self._notify_frames(self.settings.topics)
        self._direct_frames.clear()
        self._direct_ids.clear()

    def _cache(self, camera, jpeg, direct=False):
        self._next_frame_id += 1
        frames, ids = (self._direct_frames, self._direct_ids) if direct else (self._frames, self._frame_ids)
        frames[camera] = (jpeg, time.monotonic())
        ids[camera] = self._next_frame_id
        self._notify_frames([camera])

    def receive_direct_frame(self, camera, jpeg):
        if camera in self.settings.topics and len(jpeg) <= MAX_IMAGE_BYTES and jpeg.startswith(b'\xff\xd8') and jpeg.endswith(b'\xff\xd9'):
            self._cache(camera, jpeg, direct=True)

    def receive_frame(self, camera: str, message: dict):
        if camera not in self.settings.topics:
            return
        if not any(kind in str(message.get('format', '')).lower() for kind in ('jpeg', 'jpg')):
            return
        encoded = message.get('data')
        if not isinstance(encoded, str) or len(encoded) > (MAX_IMAGE_BYTES+2)//3*4:
            return
        try:
            jpeg = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return
        if len(jpeg) > MAX_IMAGE_BYTES or not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9'):
            return
        self._cache(camera, jpeg)

    def _direct_live(self, camera):
        frame = self._direct_frames.get(camera)
        return bool(self.direct_source is not None and self.direct_source.link is not None and camera not in self.direct_source.errors and frame is not None
                    and time.monotonic()-frame[1] <= self.settings.stale_seconds)

    def selected_transport(self, camera):
        if self.settings.transport != 'topic' and self._direct_live(camera):
            return 'direct_udp'
        return 'direct_udp' if self.settings.transport == 'direct' else 'ros_topic'

    def get_frame(self, camera: str) -> bytes | None:
        transport = self.selected_transport(camera)
        if transport == 'direct_udp':
            return self._direct_frames[camera][0] if self._direct_live(camera) else None
        frame = self._frames.get(camera)
        if not self.rosbridge.connected or frame is None or time.monotonic()-frame[1] > self.settings.stale_seconds:
            return None
        return frame[0]

    def get_frame_info(self, camera: str):
        jpeg = self.get_frame(camera)
        if jpeg is None:
            return None
        direct = self.selected_transport(camera) == 'direct_udp'
        frames, ids = (self._direct_frames, self._direct_ids) if direct else (self._frames, self._frame_ids)
        return jpeg, ids[camera], max(0., time.monotonic()-frames[camera][1])

    async def wait_frame_info(self, camera, after_id, wait_s):
        """새 캐시 프레임을 기다린다. 영상은 대기열에 쌓지 않고 최신 한 장만 제공한다."""
        deadline = time.monotonic()+wait_s
        while True:
            event = self._frame_events[camera]
            frame = self.get_frame_info(camera)
            if frame is None or after_id is None or frame[1] != after_id:
                return frame
            remaining = deadline-time.monotonic()
            if remaining <= 0:
                return None
            try:
                await asyncio.wait_for(event.wait(), remaining)
            except asyncio.TimeoutError:
                return None

    @property
    def video_connected(self):
        return (self.settings.transport != 'direct' and self.rosbridge.connected) or (
            self.settings.transport != 'topic' and any(self._direct_live(camera) for camera in self.settings.topics))

    def get_status(self):
        link = self.direct_source.link if self.direct_source is not None else None
        errors = self.direct_source.errors if self.direct_source is not None else {}
        cameras = {}
        for camera, topic in self.settings.topics.items():
            transport = self.selected_transport(camera)
            frame = (self._direct_frames if transport == 'direct_udp' else self._frames).get(camera)
            cameras[camera] = dict(topic=topic, transport=transport,
                available=self.get_frame(camera) is not None,
                age_s=round(time.monotonic()-frame[1],2) if frame else None,
                direct_port=self.settings.direct_ports.get(camera), direct_error=errors.get(camera),
                fps_limit=None if transport == 'direct_udp' else self.settings.fps)
        return dict(rosbridge_connected=self.rosbridge.connected, video_connected=self.video_connected,
                    error=self.rosbridge.error, fps=self.settings.fps, transport_mode=self.settings.transport,
                    wired_interface=link.interface if link else None, wired_address=link.address if link else None,
                    direct_error=errors.get('decoder') or errors.get('network'), cameras=cameras)
