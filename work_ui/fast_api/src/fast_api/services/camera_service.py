"""카메라 토픽 구독, JPEG 검증, 최신 프레임의 유효 시간을 관리한다."""
import base64
import binascii
import os
import time
from dataclasses import dataclass
from functools import partial

from fast_api.integrations.rosbridge import RosbridgeClient

VIEWS = {"TOP VIEW": "top_view", "SIDE VIEW": "side_view", "ROBOT GRIPPER": "robot_view"}
MAX_IMAGE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class CameraSettings:
    topics: dict[str, str]
    fps: int = 5
    stale_seconds: float = 3.0

    @classmethod
    def from_env(cls):
        mode = os.getenv("CAMERA_MODE", "topic")
        if mode not in ("udp", "topic", "real"):
            raise ValueError("CAMERA_MODE must be udp, topic, or real")
        prefix = "/camera_udp" if mode == "udp" else "/camera"
        topics = {
            camera: os.getenv(f"CAMERA_{camera}_TOPIC", f"{prefix}/{view}/image_raw/compressed")
            for camera, view in VIEWS.items()
        }
        if any(not topic.startswith("/") for topic in topics.values()) or len(set(topics.values())) != 3:
            raise ValueError("Camera topics must be distinct absolute ROS topic names")
        fps = int(os.getenv("CAMERA_FPS", "5"))
        stale = float(os.getenv("CAMERA_STALE_SECONDS", "3"))
        if not 1 <= fps <= 15 or not 0.5 <= stale <= 30:
            raise ValueError("CAMERA_FPS must be 1..15; CAMERA_STALE_SECONDS must be 0.5..30")
        return cls(topics, fps, stale)


class CameraService:
    def __init__(self, rosbridge: RosbridgeClient, settings: CameraSettings):
        self.rosbridge = rosbridge
        self.settings = settings
        self._frames: dict[str, tuple[bytes, float]] = {}
        self._handlers = {}

    async def start(self):
        if self._handlers:
            return
        self.rosbridge.add_disconnect_handler(self._frames.clear)
        for camera, topic in self.settings.topics.items():
            callback = partial(self.receive_frame, camera)
            self._handlers[topic] = callback
            await self.rosbridge.subscribe(
                topic, "sensor_msgs/msg/CompressedImage", callback,
                throttle_rate=round(1000 / self.settings.fps), queue_length=1,
                qos={"reliability": "best_effort", "durability": "volatile",
                     "history": "keep_last", "depth": 1},
            )

    async def close(self):
        try:
            for topic, callback in self._handlers.items():
                await self.rosbridge.unsubscribe(topic, callback)
        finally:
            if self._handlers:
                self.rosbridge.remove_disconnect_handler(self._frames.clear)
            self._handlers.clear()
            self._frames.clear()

    def receive_frame(self, camera: str, message: dict):
        if camera not in self.settings.topics:
            return
        if not any(kind in str(message.get("format", "")).lower() for kind in ("jpeg", "jpg")):
            return
        encoded = message.get("data")
        if not isinstance(encoded, str) or len(encoded) > (MAX_IMAGE_BYTES + 2) // 3 * 4:
            return
        try:
            jpeg = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return
        if len(jpeg) > MAX_IMAGE_BYTES or not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
            return
        self._frames[camera] = (jpeg, time.monotonic())

    def get_frame(self, camera: str) -> bytes | None:
        frame = self._frames.get(camera)
        if not self.rosbridge.connected or frame is None or time.monotonic() - frame[1] > self.settings.stale_seconds:
            return None
        return frame[0]

    def get_status(self):
        return {
            "rosbridge_connected": self.rosbridge.connected,
            "error": self.rosbridge.error,
            "fps": self.settings.fps,
            "cameras": {
                camera: {
                    "topic": topic,
                    "available": self.get_frame(camera) is not None,
                    "age_s": round(time.monotonic() - self._frames[camera][1], 2) if camera in self._frames else None,
                }
                for camera, topic in self.settings.topics.items()
            },
        }
