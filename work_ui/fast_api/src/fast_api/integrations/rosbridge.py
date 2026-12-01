"""One shared rosbridge camera connection, with a bounded latest-frame cache."""
import asyncio
import base64
import binascii
import json
import logging
import os
import time
from dataclasses import dataclass

from websockets.asyncio.client import connect

logger = logging.getLogger(__name__)
VIEWS = {"TOP": "top_view", "SIDE": "side_view", "ROBOT": "robot_view"}
MAX_IMAGE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class CameraSettings:
    url: str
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
        url = os.getenv("ROSBRIDGE_URL", "ws://127.0.0.1:9090")
        if not url.startswith(("ws://", "wss://")):
            raise ValueError("ROSBRIDGE_URL must use ws:// or wss://")
        fps = int(os.getenv("CAMERA_FPS", "5"))
        stale = float(os.getenv("CAMERA_STALE_SECONDS", "3"))
        if not 1 <= fps <= 15 or not 0.5 <= stale <= 30:
            raise ValueError("CAMERA_FPS must be 1..15; CAMERA_STALE_SECONDS must be 0.5..30")
        return cls(url, topics, fps, stale)


class CameraBridge:
    def __init__(self, settings: CameraSettings):
        self.settings = settings
        self.connected = False
        self.error: str | None = None
        self.frames: dict[str, tuple[bytes, float]] = {}
        self._cameras = {topic: camera for camera, topic in settings.topics.items()}
        self._task: asyncio.Task | None = None

    def start(self):
        self._task = asyncio.create_task(self._run())

    async def stop(self):
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def snapshot(self, camera: str) -> bytes | None:
        frame = self.frames.get(camera)
        if not self.connected or frame is None or time.monotonic() - frame[1] > self.settings.stale_seconds:
            return None
        return frame[0]

    def status(self):
        return {
            "rosbridge_connected": self.connected,
            "error": self.error,
            "fps": self.settings.fps,
            "cameras": {
                camera: {
                    "topic": topic,
                    "available": self.snapshot(camera) is not None,
                    "age_s": round(time.monotonic() - self.frames[camera][1], 2) if camera in self.frames else None,
                }
                for camera, topic in self.settings.topics.items()
            },
        }

    def _receive(self, raw):
        message = json.loads(raw)
        if not isinstance(message, dict):
            return
        if message.get("op") == "status" and message.get("level") == "error":
            self.error = str(message.get("msg", "rosbridge subscription error"))[:500]
            logger.warning("rosbridge: %s", self.error)
            return
        camera = self._cameras.get(message.get("topic"))
        if message.get("op") != "publish" or camera is None:
            return
        msg = message.get("msg")
        if not isinstance(msg, dict):
            return
        # CompressedImage is already JPEG. Decode base64 only, no image inference/re-encoding.
        if not any(kind in str(msg.get("format", "")).lower() for kind in ("jpeg", "jpg")):
            return
        encoded = msg.get("data")
        if not isinstance(encoded, str) or len(encoded) > (MAX_IMAGE_BYTES + 2) // 3 * 4:
            return
        try:
            jpeg = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return
        if len(jpeg) > MAX_IMAGE_BYTES or not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
            return
        self.frames[camera] = (jpeg, time.monotonic())

    async def _run(self):
        while True:
            try:
                async with connect(self.settings.url, open_timeout=5, close_timeout=2,
                                   max_size=3 * 1024 * 1024, max_queue=1,
                                   ping_interval=10, ping_timeout=10, proxy=None) as socket:
                    for camera, topic in self.settings.topics.items():
                        await socket.send(json.dumps({
                            "op": "subscribe", "id": f"ui-camera-{camera}",
                            "topic": topic, "type": "sensor_msgs/msg/CompressedImage",
                            "throttle_rate": round(1000 / self.settings.fps), "queue_length": 1,
                            "compression": "none",
                            "qos": {"reliability": "best_effort", "durability": "volatile",
                                    "history": "keep_last", "depth": 1},
                        }))
                    self.connected, self.error = True, None
                    async for raw in socket:
                        try:
                            self._receive(raw)
                        except (ValueError, TypeError, KeyError):
                            logger.warning("Ignored malformed rosbridge camera message")
            except Exception as exc:
                # Camera failures must not terminate the HTTP API. Cancellation propagates.
                self.error = str(exc)[:500]
                logger.warning("Camera rosbridge disconnected: %s", exc)
            finally:
                self.connected = False
                self.frames.clear()
            await asyncio.sleep(2)
