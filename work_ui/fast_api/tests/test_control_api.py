"""실제 ROS 연결 없이 명령 변환·접수 응답·안전 차단을 검증한다."""
import asyncio
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4
from typing import get_args
from httpx import ASGITransport, AsyncClient
from fast_api.integrations.rosbridge import RosbridgeClient, RosbridgeSettings
from fast_api.services.control_service import ControlService
from fast_api.main import app
from fast_api.schemas.control import Command


class ControlTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_websocket_service_reply_is_correlated(self):
        bridge = RosbridgeClient(RosbridgeSettings())
        bridge.connected = True
        bridge._socket = AsyncMock()
        task = asyncio.create_task(bridge.call_service('/work/job_command', {'command': 'REQUEST_TOOL'}, .1))
        for _ in range(5):
            await asyncio.sleep(0)
        sent = json.loads(bridge._socket.send.call_args.args[0])
        self.assertEqual(sent['op'], 'call_service')
        bridge._receive(json.dumps({'op': 'service_response', 'id': 'wrong', 'values': {'accepted': True}}))
        self.assertFalse(task.done())
        bridge._receive(json.dumps({'op': 'service_response', 'id': sent['id'], 'result': True, 'values': {'accepted': True, 'job_id': 'job-1'}}))
        self.assertEqual((await task)['job_id'], 'job-1')
        self.assertEqual(bridge._service_calls, {})

    async def test_timeout_does_not_retry(self):
        bridge = RosbridgeClient(RosbridgeSettings())
        bridge.connected = True
        bridge._socket = AsyncMock()
        with self.assertRaises(TimeoutError):
            await bridge.call_service('/work/job_command', {}, .01)
        self.assertEqual(bridge._socket.send.await_count, 1)
        self.assertEqual(bridge._service_calls, {})

    async def test_stale_disconnected_and_unsafe_commands_are_blocked(self):
        bridge = SimpleNamespace(connected=True, call_service=AsyncMock(return_value={'accepted': True, 'reply': 'queued', 'job_id': 'job-1', 'reason': ''}))
        service = ControlService(bridge)
        self.assertFalse((await service.command('REQUEST_TOOL', 'screwdriver', '드라이버 가져와'))['accepted'])
        service.receive({'state': 'READY', 'robot_safety': 'NORMAL', 'allowed_commands': ['REQUEST_TOOL']})
        service.received_at = time.monotonic() - 3
        self.assertFalse((await service.command('REQUEST_TOOL', 'screwdriver', ''))['accepted'])
        service.receive({'state': 'STOPPED', 'robot_safety': 'EMERGENCY_STOP', 'allowed_commands': ['REQUEST_TOOL']})
        self.assertFalse((await service.command('REQUEST_TOOL', 'screwdriver', ''))['accepted'])
        bridge.call_service.assert_not_awaited()
        service.receive({'state': 'READY', 'robot_safety': 'NORMAL', 'allowed_commands': ['REQUEST_TOOL']})
        reply = await service.command('REQUEST_TOOL', 'screwdriver', '드라이버 가져와')
        self.assertTrue(reply['accepted'])
        self.assertEqual(bridge.call_service.call_args.args, ('/work/job_command', {'command': 'REQUEST_TOOL', 'item_id': 'screwdriver', 'text': '드라이버 가져와', 'source': 'ui'}))

    async def test_busy_controller_accepts_another_request_before_previous_reply(self):
        first_reply = asyncio.Event()

        async def respond(service, args, timeout):
            if args["item_id"] == "screwdriver":
                await first_reply.wait()
            return {"accepted": True, "reply": "queued", "job_id": args["item_id"] or "tidy", "reason": ""}

        bridge = SimpleNamespace(connected=True, call_service=AsyncMock(side_effect=respond))
        service = ControlService(bridge)
        service.receive({"state": "BUSY", "robot_motion": "MOVING", "robot_safety": "NORMAL",
                         "allowed_commands": ["REQUEST_TOOL", "TIDY"]})
        first = asyncio.create_task(service.command("REQUEST_TOOL", "screwdriver", "드라이버 가져와"))
        await asyncio.sleep(0)
        second = await service.command("TIDY", "", "공구 정리해줘")
        self.assertTrue(second["accepted"])
        self.assertEqual(second["reply"], "queued")
        self.assertFalse(first.done())
        first_reply.set()
        self.assertTrue((await first)["accepted"])
        self.assertEqual(bridge.call_service.await_count, 2)

    async def test_busy_queue_requests_ignore_duplicate_ui_safety_gate(self):
        for safety in ["UNKNOWN", "", "NORMAL"]:
            bridge = SimpleNamespace(connected=True, call_service=AsyncMock(return_value={
                "accepted": True, "reply": "queued", "job_id": "queued-job", "reason": ""}))
            service = ControlService(bridge)
            service.receive({"state": "BUSY", "robot_motion": "MOVING", "robot_safety": safety,
                             "allowed_commands": ["REQUEST_TOOL", "TIDY", "START_ASSEMBLY"]})
            self.assertTrue((await service.command("REQUEST_TOOL", "screwdriver", "드라이버 가져와"))["accepted"])
            self.assertTrue((await service.command("TIDY", "", "공구 정리해줘"))["accepted"])
            if safety != "NORMAL":
                self.assertEqual((await service.command("START_ASSEMBLY", "", "조립 시작"))["reason"], "robot_not_safe")
            self.assertEqual(bridge.call_service.await_count, 2)

    async def test_stopped_or_unpermitted_queue_request_is_not_sent(self):
        bridge = SimpleNamespace(connected=True, call_service=AsyncMock())
        service = ControlService(bridge)
        for state, allowed in [("STOPPED", ["REQUEST_TOOL"]), ("CHECKING", ["TIDY"]), ("BUSY", ["TEXT"])]:
            service.receive({"state": state, "robot_safety": "UNKNOWN", "allowed_commands": allowed})
            self.assertFalse((await service.command("REQUEST_TOOL", "screwdriver", ""))["accepted"])
            self.assertFalse((await service.command("TIDY", "", ""))["accepted"])
        bridge.call_service.assert_not_awaited()

    async def test_unknown_ack_and_stop_even_when_stale(self):
        bridge = SimpleNamespace(connected=False, call_service=AsyncMock(side_effect=TimeoutError))
        service = ControlService(bridge)
        reply = await service.stop()
        self.assertEqual(reply['reply'], 'unknown')
        self.assertFalse(reply['accepted'])
        self.assertEqual(bridge.call_service.call_args.args[0], '/work/emergency_stop')

    async def test_tidy_uses_controller_and_requires_permission(self):
        bridge = SimpleNamespace(connected=True, call_service=AsyncMock(return_value={'accepted': True, 'reply': 'queued', 'job_id': 'tidy-1', 'reason': ''}))
        service = ControlService(bridge)
        service.receive({'robot_safety': 'NORMAL', 'allowed_commands': ['REQUEST_TOOL']})
        self.assertFalse((await service.command('TIDY', '', '공구 정리해줘'))['accepted'])
        bridge.call_service.assert_not_awaited()
        service.receive({'robot_safety': 'NORMAL', 'allowed_commands': ['TIDY']})
        self.assertTrue((await service.command('TIDY', '', '공구 정리해줘'))['accepted'])
        bridge.call_service.assert_awaited_once_with('/work/job_command', {'command': 'TIDY', 'item_id': '', 'text': '공구 정리해줘', 'source': 'ui'}, timeout=1.5)

    async def test_http_tidy_contract(self):
        app.state.control_service = SimpleNamespace(command=AsyncMock(return_value={'accepted': True, 'reply': 'queued', 'job_id': 'tidy-1', 'reason': ''}))
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            body = {'request_id': str(uuid4()), 'command': 'TIDY', 'item_id': '', 'text': '공구 정리해줘'}
            response = await client.post('/api/command', json=body)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()['accepted'])
            app.state.control_service.command.assert_awaited_once_with('TIDY', '', '공구 정리해줘')
            body['item_id'] = 'screwdriver'
            self.assertEqual((await client.post('/api/command', json=body)).status_code, 422)
            self.assertEqual(app.state.control_service.command.await_count, 1)

    async def test_http_command_contract(self):
        app.state.control_service = SimpleNamespace(command=AsyncMock(return_value={'accepted': True, 'reply': 'queued', 'job_id': 'test', 'reason': ''}))
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            body = {'request_id': str(uuid4()), 'command': 'REQUEST_TOOL', 'item_id': 'screwdriver', 'text': '드라이버 가져와'}
            self.assertEqual((await client.post('/api/command', json=body)).status_code, 200)
            body['command'] = 'UNKNOWN'
            self.assertEqual((await client.post('/api/command', json=body)).status_code, 422)
            self.assertEqual(app.state.control_service.command.await_count, 1)

    async def test_all_commands_http_to_websocket(self):
        bridge = RosbridgeClient(RosbridgeSettings())
        bridge.connected = True
        sent = []

        async def respond(raw):
            message = json.loads(raw)
            sent.append(message)
            bridge._receive(json.dumps({'op': 'service_response', 'id': message['id'], 'result': True,
                                        'values': {'accepted': True, 'reply': 'done', 'job_id': '', 'reason': ''}}))

        bridge._socket = SimpleNamespace(send=respond)
        service = ControlService(bridge)
        service.receive({'robot_safety': 'NORMAL', 'allowed_commands': list(get_args(Command))})
        app.state.control_service = service
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            for command in get_args(Command):
                with self.subTest(command=command):
                    body = {'request_id': str(uuid4()), 'command': command, 'text': '다음 공구 줘',
                            'item_id': 'screwdriver' if command in {'REQUEST_TOOL', 'CANCEL'} else ''}
                    count = len(sent)
                    response = await client.post('/api/command', json=body)
                    self.assertEqual(response.status_code, 200)
                    if command == 'CONFIRM_STEP':
                        self.assertEqual(response.json()['reason'], 'admin_only')
                        self.assertEqual(len(sent), count)
                        continue
                    self.assertTrue(response.json()['accepted'])
                    self.assertEqual(len(sent), count + 1)
                    message = sent[-1]
                    self.assertEqual(message['op'], 'call_service')
                    self.assertEqual(message['args']['source'], 'ui')
                    if command == 'STOP':
                        self.assertEqual(message['service'], '/work/emergency_stop')
                    else:
                        self.assertEqual(message['service'], '/work/job_command')
                        self.assertEqual(message['args']['command'], command)
                        self.assertEqual(message['args']['item_id'], body['item_id'])
                        self.assertEqual(message['args']['text'], body['text'])
            body = {'request_id': str(uuid4()), 'command': 'CONFIRM_STEP', 'source': 'admin', 'item_id': 'step-1'}
            self.assertEqual((await client.post('/api/command', json=body)).status_code, 422)

    async def test_recovery_and_text_are_not_blocked_by_motion_safety_filter(self):
        bridge = SimpleNamespace(connected=True, call_service=AsyncMock(return_value={'accepted': True}))
        service = ControlService(bridge)
        commands = ['TEXT', 'YES', 'NO', 'RESUME', 'PREFLIGHT', 'CANCEL', 'NEXT_GUIDE']
        service.receive({'robot_safety': 'SAFE_OFF', 'allowed_commands': commands})
        for command in commands:
            self.assertTrue((await service.command(command, '', '네'))['accepted'], command)
        service.received_at = time.monotonic() - 10
        self.assertTrue((await service.command('STOP', '', '멈춰'))['accepted'])
        self.assertEqual(bridge.call_service.call_args.args[0], '/work/emergency_stop')

    async def test_http_rejects_invalid_targets_and_empty_text(self):
        app.state.control_service = SimpleNamespace(command=AsyncMock())
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            for command, item, text in [('REQUEST_TOOL', '', ''), ('CANCEL', 'unknown', ''), ('TEXT', '', '  '), ('DONE', 'screwdriver', ''), ('RESUME', '', '')]:
                body = {'request_id': str(uuid4()), 'command': command, 'item_id': item, 'text': text}
                if command == 'RESUME':
                    body['source'] = 'admin'
                self.assertEqual((await client.post('/api/command', json=body)).status_code, 422)
            app.state.control_service.command.assert_not_awaited()
