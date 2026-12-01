import asyncio
import base64
import json
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from fast_api.integrations.rosbridge import CameraBridge, CameraSettings
from fast_api.main import app

# JPEG marker fixture for transport tests; no image decoder is involved.
JPEG = b"\xff\xd8test-camera\xff\xd9"


def settings():
    with patch.dict(os.environ, {}, clear=True):
        return CameraSettings.from_env()


def publication(camera="ROBOT", data=JPEG):
    return json.dumps({"op": "publish", "topic": settings().topics[camera],
                       "msg": {"format": "jpeg", "data": base64.b64encode(data).decode()}})


class CameraTests(unittest.TestCase):
    def test_topic_modes_and_overrides(self):
        self.assertEqual(settings().topics["ROBOT"], "/camera/robot_view/image_raw/compressed")
        with patch.dict(os.environ, {"CAMERA_MODE": "udp"}, clear=True):
            self.assertEqual(CameraSettings.from_env().topics["ROBOT"],
                             "/camera_udp/robot_view/image_raw/compressed")
        with patch.dict(os.environ, {"CAMERA_MODE": "topic", "CAMERA_TOP_TOPIC": "/custom/jpeg"}, clear=True):
            topics = CameraSettings.from_env().topics
        self.assertEqual(topics["TOP"], "/custom/jpeg")
        self.assertEqual(topics["SIDE"], "/camera/side_view/image_raw/compressed")
        with patch.dict(os.environ, {"CAMERA_FPS": "0"}, clear=True), self.assertRaises(ValueError):
            CameraSettings.from_env()

    def test_only_latest_frame_and_stale_or_disconnected_frames_are_hidden(self):
        bridge = CameraBridge(settings())
        bridge.connected = True
        bridge._receive(publication(data=b"\xff\xd8old\xff\xd9"))
        bridge._receive(publication())
        self.assertEqual(bridge.snapshot("ROBOT"), JPEG)
        self.assertIsNone(bridge.snapshot("TOP"))
        bridge.frames["ROBOT"] = (JPEG, 0)
        self.assertIsNone(bridge.snapshot("ROBOT"))
        bridge._receive(publication())
        bridge.connected = False
        self.assertIsNone(bridge.snapshot("ROBOT"))

    def test_bad_images_and_unrelated_topics_do_not_replace_frame(self):
        bridge = CameraBridge(settings())
        bridge.connected = True
        bridge._receive(publication())
        bridge._receive(publication(data=b"not-a-jpeg"))
        msg = json.loads(publication())
        msg["msg"]["data"] = "!invalid base64!"
        bridge._receive(json.dumps(msg))
        msg["topic"] = "/unrelated"
        bridge._receive(json.dumps(msg))
        self.assertEqual(bridge.snapshot("ROBOT"), JPEG)
        self.assertEqual(len(bridge.frames), 1)

    def test_http_shares_cache_and_reports_missing_signal(self):
        # Don't open a real ROS connection in this HTTP contract test.
        with patch.object(CameraBridge, "start"), TestClient(app) as client:
            bridge = app.state.cameras
            self.assertEqual(client.get("/api/cameras/ROBOT/frame").status_code, 503)
            self.assertEqual(client.get("/api/cameras/UNKNOWN/frame").status_code, 404)
            bridge.connected = True
            bridge._receive(publication())
            for _ in range(2):
                response = client.get("/api/cameras/robot/frame")
                self.assertEqual(response.content, JPEG)
                self.assertEqual(response.headers["content-type"], "image/jpeg")
                self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertTrue(client.get("/api/cameras").json()["cameras"]["ROBOT"]["available"])
            bridge.connected = False
            self.assertEqual(client.get("/api/cameras/ROBOT/frame").status_code, 503)
            self.assertTrue(client.get("/health").json()["ok"])


class Socket:
    def __init__(self, bridge):
        self.bridge = bridge
        self.sent = []
        self.disconnected = asyncio.Event()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def send(self, message):
        self.sent.append(json.loads(message))

    async def __aiter__(self):
        yield publication()
        await self.disconnected.wait()


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_connection_subscriptions_disconnect_and_reconnect(self):
        bridge = CameraBridge(settings())
        first, second = Socket(bridge), Socket(bridge)
        with patch("fast_api.integrations.rosbridge.connect", side_effect=[first, second]):
            bridge.start()
            try:
                for _ in range(50):
                    if bridge.snapshot("ROBOT"):
                        break
                    await asyncio.sleep(0.01)
                self.assertEqual(bridge.snapshot("ROBOT"), JPEG)
                self.assertEqual(len(first.sent), 3)
                self.assertTrue(all(sub["queue_length"] == 1 for sub in first.sent))
                first.disconnected.set()
                await asyncio.sleep(0.02)
                self.assertFalse(bridge.connected)
                self.assertEqual(bridge.frames, {})
                for _ in range(250):
                    if second.sent and bridge.snapshot("ROBOT"):
                        break
                    await asyncio.sleep(0.01)
                self.assertEqual(len(second.sent), 3)
                self.assertEqual(bridge.snapshot("ROBOT"), JPEG)
            finally:
                await bridge.stop()
        self.assertFalse(bridge.connected)


if __name__ == "__main__":
    unittest.main()
