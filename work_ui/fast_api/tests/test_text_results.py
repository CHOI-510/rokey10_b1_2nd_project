"""문장 접수 응답과 비동기 결과의 순서·동시 요청·전환 조건을 검증한다."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from fast_api.main import app
from fast_api.integrations.rosbridge import RosbridgeClient, RosbridgeSettings
from fast_api.services.control_service import ControlService
from fast_api.services.text_results import TextResults


def result(text_id="t1", text="안녕", outcome="UNRECOGNIZED", source="ui"):
    return {"text_id": text_id, "source": source, "text": text, "result": outcome,
            "command": "", "job_id": "", "reason": "unrecognized_command"}


class TextResultTests(unittest.IsolatedAsyncioTestCase):
    async def test_early_result_and_identity(self):
        store = TextResults()
        store.receive(result(source="voice"))
        self.assertIsNone(await store.wait("t1", "안녕", .001))
        store.receive(result())
        self.assertEqual((await store.wait("t1", "안녕", .001))["result"], "UNRECOGNIZED")
        self.assertIsNone(await store.wait("t1", "다른 문장", .001))
        self.assertIsNone(await store.wait("t2", "안녕", .001))
        self.assertEqual(store.pending, {})

    async def test_concurrent_out_of_order_results(self):
        store = TextResults()
        first = asyncio.create_task(store.wait("t1", "안녕", .1))
        second = asyncio.create_task(store.wait("t2", "조립 시작", .1))
        await asyncio.sleep(0)
        store.receive(result("t2", "조립 시작", "EXECUTED"))
        self.assertEqual((await second)["result"], "EXECUTED")
        self.assertFalse(first.done())
        store.receive(result("t1", "다른 문장"))
        self.assertFalse(first.done())
        store.receive(result())
        self.assertEqual((await first)["text"], "안녕")
        self.assertEqual(store.pending, {})

    async def test_cache_bound_and_cancellation(self):
        store = TextResults()
        for i in range(300):
            store.receive(result(str(i)))
        self.assertEqual(len(store.recent), 256)
        task = asyncio.create_task(store.wait("pending", "안녕"))
        await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(store.pending, {})

    async def test_http_websocket_outcomes_before_or_after_ack(self):
        for early in (True, False):
            for outcome in ("EXECUTED", "CONFIRM", "REJECTED", "UNRECOGNIZED", "PARSE_ERROR", "IGNORED"):
                with self.subTest(early=early, outcome=outcome):
                    bridge = RosbridgeClient(RosbridgeSettings())
                    service = ControlService(bridge)
                    await service.start()
                    bridge.connected = True
                    service.receive({"robot_safety": "NORMAL", "allowed_commands": ["TEXT"]})
                    message = result(outcome=outcome)

                    def publish():
                        bridge._receive(json.dumps({"op": "publish", "topic": "/work/text_result", "msg": message}))

                    async def respond(raw):
                        sent = json.loads(raw)
                        if early:
                            publish()
                        bridge._receive(json.dumps({"op": "service_response", "id": sent["id"], "result": True,
                                                    "values": {"accepted": True, "reply": "parsing", "job_id": "t1"}}))
                        if not early:
                            asyncio.get_running_loop().call_soon(publish)

                    bridge._socket = SimpleNamespace(send=AsyncMock(side_effect=respond))
                    app.state.control_service = service
                    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                        response = await client.post("/api/command", json={"request_id": str(uuid4()), "command": "TEXT", "text": "안녕"})
                    self.assertEqual(response.status_code, 200)
                    body = response.json()
                    self.assertEqual(body["text_result"], outcome)
                    self.assertEqual(body["accepted"], outcome in {"EXECUTED", "CONFIRM"})
                    self.assertEqual(body["text_id"], "t1")
                    if outcome == "UNRECOGNIZED":
                        self.assertEqual(body["reason"], "unrecognized_command")
                    bridge._socket.send.assert_awaited_once()

    async def test_missing_or_timed_out_result_never_reports_unrecognized(self):
        bridge = SimpleNamespace(connected=True, call_service=AsyncMock(return_value={"accepted": True, "reply": "parsing", "job_id": "t1"}))
        service = ControlService(bridge)
        service.receive({"allowed_commands": ["TEXT"]})
        service.text_results.wait = AsyncMock(return_value=None)
        reply = await service.command("TEXT", "", "안녕")
        self.assertEqual(reply["reply"], "unknown")
        self.assertEqual(reply["reason"], "text_result_timeout")
        self.assertNotIn("text_result", reply)
        bridge.call_service.assert_awaited_once()
        bridge.call_service.return_value["job_id"] = ""
        self.assertEqual((await service.command("TEXT", "", "안녕"))["reason"], "text_result_missing")
