import asyncio
import base64
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient
from websockets.exceptions import ConnectionClosed

from fast_api.integrations.rosbridge import RosbridgeClient, RosbridgeSettings
from fast_api.main import app
from fast_api.services.camera_service import CameraService, CameraSettings

JPEG = b"\xff\xd8test-camera\xff\xd9"  # 통신 검증용 JPEG 표식 데이터이며, 영상 디코딩은 수행하지 않는다.


def settings():
    with patch.dict(os.environ, {"CAMERA_TRANSPORT":"topic","HANDS_AUDIO_MODE":"none"}, clear=True):
        return CameraSettings.from_env()


def payload(data=JPEG):
    return {"format": "bgr8; jpeg compressed bgr8", "data": base64.b64encode(data).decode()}


def publication(camera="ROBOT GRIPPER", data=JPEG):
    return json.dumps({"op": "publish", "topic": settings().topics[camera], "msg": payload(data)})


def make_service():
    bridge = RosbridgeClient(RosbridgeSettings(reconnect_seconds=0.01))
    return bridge, CameraService(bridge, settings())


async def wait_until(condition):
    async with asyncio.timeout(1):
        while not condition():
            await asyncio.sleep(0.001)


class CameraTests(unittest.TestCase):
    def test_topic_modes_and_overrides(self):
        self.assertEqual(settings().topics["ROBOT GRIPPER"], "/camera/robot_view/image_raw/compressed")
        with patch.dict(os.environ, {"CAMERA_MODE": "udp"}, clear=True):
            self.assertEqual(CameraSettings.from_env().topics["ROBOT GRIPPER"],
                             "/camera_udp/robot_view/image_raw/compressed")
        with patch.dict(os.environ, {"CAMERA_TOP_TOPIC": "/custom/jpeg"}, clear=True):
            topics = CameraSettings.from_env().topics
        self.assertEqual(topics["TOP VIEW"], "/custom/jpeg")
        self.assertEqual(topics["SIDE VIEW"], "/camera/side_view/image_raw/compressed")
        with patch.dict(os.environ, {"CAMERA_FPS": "0"}, clear=True), self.assertRaises(ValueError):
            CameraSettings.from_env()
        with patch.dict(os.environ, {"ROSBRIDGE_URL": "http://localhost"}, clear=True), self.assertRaises(ValueError):
            RosbridgeSettings.from_env()

    def test_only_latest_frame_and_stale_or_disconnected_frames_are_hidden(self):
        bridge, service = make_service()
        bridge.connected = True
        service.receive_frame("ROBOT GRIPPER", payload(b"\xff\xd8old\xff\xd9"))
        service.receive_frame("ROBOT GRIPPER", payload())
        self.assertEqual(service.get_frame("ROBOT GRIPPER"), JPEG)
        self.assertIsNone(service.get_frame("TOP VIEW"))
        with patch("fast_api.services.camera_service.time.monotonic", return_value=10**12):
            self.assertIsNone(service.get_frame("ROBOT GRIPPER"))
        bridge.connected = False
        self.assertIsNone(service.get_frame("ROBOT GRIPPER"))

    def test_bad_images_do_not_replace_frame(self):
        bridge, service = make_service()
        bridge.connected = True
        service.receive_frame("ROBOT GRIPPER", payload())
        service.receive_frame("ROBOT GRIPPER", payload(b"not-a-jpeg"))
        service.receive_frame("ROBOT GRIPPER", {"format": "jpeg", "data": "!invalid base64!"})
        service.receive_frame("ROBOT GRIPPER", {**payload(), "format": "png"})
        service.receive_frame("UNKNOWN", payload())
        self.assertEqual(service.get_frame("ROBOT GRIPPER"), JPEG)
        self.assertEqual(set(service.get_status()["cameras"]), {"TOP VIEW", "SIDE VIEW", "ROBOT GRIPPER"})


class HttpTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # 로컬 DB 설정이 카메라 테스트의 구독 구성에 영향을 주지 않게 한다.
        settings = patch("fast_api.services.event_log_service.mongo_settings", return_value=("", ""))
        settings.start()
        self.addCleanup(settings.stop)

    async def test_http_contract_and_shared_service(self):
        # 실제 네트워크 소켓 없이 ASGI 요청으로 라우팅과 응답 모델을 검증한다.
        with patch.dict(os.environ, {"CAMERA_TRANSPORT":"topic","HANDS_AUDIO_MODE":"none"}, clear=True), patch.object(RosbridgeClient, "start", new_callable=AsyncMock):
            async with app.router.lifespan_context(app):
                bridge = app.state.rosbridge
                service = app.state.camera_service
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                    response = await client.get("/api/cameras/ROBOT%20GRIPPER/frame")
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.headers["retry-after"], "1")
                    self.assertEqual((await client.get("/api/cameras/UNKNOWN/frame")).status_code, 404)
                    bridge.connected = True
                    bridge._receive(publication())
                    for _ in range(2):
                        response = await client.get("/api/cameras/robot%20gripper/frame")
                        self.assertEqual(response.content, JPEG)
                        self.assertEqual(response.headers["content-type"], "image/jpeg")
                        self.assertEqual(response.headers["cache-control"], "no-store")
                    response = await client.get("/api/cameras")
                    self.assertEqual(response.headers["cache-control"], "no-store")
                    self.assertEqual(response.json(), service.get_status())
                    self.assertTrue(response.json()["cameras"]["ROBOT GRIPPER"]["available"])
                    self.assertEqual((await client.get("/health")).json(),
                                     {"ok": True, "rosbridge_connected": True})
                    bridge.connected = False
                    self.assertEqual((await client.get("/api/cameras/ROBOT%20GRIPPER/frame")).status_code, 503)
                    schema = (await client.get("/openapi.json")).json()
                    self.assertIn("CameraStatus", schema["components"]["schemas"])
                    self.assertIn("image/jpeg", schema["paths"]["/api/cameras/{camera}/frame"]["get"]["responses"]["200"]["content"])
                self.assertIs(app.state.camera_service, service)
            self.assertEqual(set(bridge._subscriptions), {"/work/control_status", "/work/announce"})
            self.assertIsNone(service.get_status()["cameras"]["ROBOT GRIPPER"]["age_s"])

    async def test_startup_does_not_wait_for_ros_and_shutdown_cancels_reconnect(self):
        with patch("fast_api.integrations.rosbridge.connect", side_effect=OSError("offline")):
            with self.assertLogs("fast_api.integrations.rosbridge", level="WARNING"):
                async with app.router.lifespan_context(app):
                    bridge = app.state.rosbridge
                    await wait_until(lambda: bridge.error is not None)
                    self.assertFalse(bridge.connected)
                    self.assertEqual(len(bridge._subscriptions), 5)
            self.assertIsNone(bridge._task)
            self.assertEqual(set(bridge._subscriptions), {"/work/control_status", "/work/announce"})


class Socket:
    def __init__(self):
        self.sent = []
        self.messages = asyncio.Queue()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def send(self, message):
        self.sent.append(json.loads(message))

    async def __aiter__(self):
        while (message := await self.messages.get()) is not None:
            yield message


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_subscriptions_remain_consistent_when_socket_closes_during_send(self):
        bridge = RosbridgeClient(RosbridgeSettings())
        bridge._socket = AsyncMock()
        bridge._socket.send.side_effect = ConnectionClosed(None, None)
        bridge.connected = True
        received = []
        await bridge.subscribe("/closing", "std_msgs/msg/String", received.append)
        self.assertIn("/closing", bridge._subscriptions)
        await bridge.unsubscribe("/closing", received.append)
        self.assertFalse(bridge._subscriptions)

    async def test_reconnect_clears_frames_and_replays_current_subscriptions(self):
        bridge, service = make_service()
        first, second = Socket(), Socket()
        with patch("fast_api.integrations.rosbridge.connect", side_effect=[first, second]):
            await service.start()
            await bridge.start()
            try:
                await wait_until(lambda: bridge.connected)
                self.assertEqual(len(first.sent), 3)
                self.assertTrue(all(sub["queue_length"] == 1 for sub in first.sent))
                self.assertTrue(all(sub["qos"]["reliability"] == "best_effort" for sub in first.sent))
                await first.messages.put(publication())
                await wait_until(lambda: service.get_frame("ROBOT GRIPPER") is not None)
                await first.messages.put(None)
                await wait_until(lambda: not bridge.connected)
                self.assertIsNone(service.get_status()["cameras"]["ROBOT GRIPPER"]["age_s"])
                await wait_until(lambda: bridge.connected and bool(second.sent))
                self.assertEqual(len(second.sent), 3)
                self.assertIsNone(service.get_frame("ROBOT GRIPPER"))
                await second.messages.put(publication())
                await wait_until(lambda: service.get_frame("ROBOT GRIPPER") is not None)
                self.assertEqual(service.get_frame("ROBOT GRIPPER"), JPEG)
                await service.close()
                self.assertEqual(sum(msg["op"] == "unsubscribe" for msg in second.sent), 3)
            finally:
                await bridge.close()
        self.assertFalse(bridge.connected)
        self.assertIsNone(bridge._task)

    async def test_generic_topics_share_subscription_and_isolate_consumers(self):
        bridge = RosbridgeClient(RosbridgeSettings())
        socket = Socket()
        bridge._socket = socket
        bridge.connected = True
        received = []

        def broken(message):
            raise ValueError("consumer failure")

        await bridge.subscribe("/work/example", "std_msgs/msg/String", broken)
        await bridge.subscribe("/work/example", "std_msgs/msg/String", received.append)
        self.assertEqual(len(socket.sent), 1)
        with self.assertRaises(ValueError):
            await bridge.subscribe("/work/example", "std_msgs/msg/Int32", received.append)
        with self.assertLogs("fast_api.integrations.rosbridge", level="ERROR"):
            bridge._receive(json.dumps({"op": "publish", "topic": "/work/example", "msg": {"data": "hello"}}))
        self.assertEqual(received, [{"data": "hello"}])
        await bridge.unsubscribe("/work/example", broken)
        self.assertEqual(len(socket.sent), 1)
        await bridge.unsubscribe("/work/example", received.append)
        self.assertEqual(socket.sent[-1]["op"], "unsubscribe")
        bridge.connected = False
        await bridge.subscribe("/offline", "std_msgs/msg/String", received.append)
        await bridge.unsubscribe("/offline", received.append)
        self.assertFalse(bridge._subscriptions)


if __name__ == "__main__":
    unittest.main()
