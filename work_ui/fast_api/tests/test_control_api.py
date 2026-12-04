"""실제 ROS 연결 없이 명령 변환·접수 응답·안전 차단을 검증한다."""
import asyncio
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4
from httpx import ASGITransport, AsyncClient
from fast_api.integrations.rosbridge import RosbridgeClient, RosbridgeSettings
from fast_api.services.control_service import ControlService
from fast_api.main import app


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

    async def test_unknown_ack_and_stop_even_when_stale(self):
        bridge = SimpleNamespace(connected=False, call_service=AsyncMock(side_effect=TimeoutError))
        service = ControlService(bridge)
        reply = await service.stop()
        self.assertEqual(reply['reply'], 'unknown')
        self.assertFalse(reply['accepted'])
        self.assertEqual(bridge.call_service.call_args.args[0], '/work/emergency_stop')

    async def test_http_command_contract(self):
        app.state.control_service = SimpleNamespace(command=AsyncMock(return_value={'accepted': True, 'reply': 'queued', 'job_id': 'test', 'reason': ''}))
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            body = {'request_id': str(uuid4()), 'command': 'REQUEST_TOOL', 'item_id': 'screwdriver', 'text': '드라이버 가져와'}
            self.assertEqual((await client.post('/api/command', json=body)).status_code, 200)
            body['command'] = 'RESUME'
            self.assertEqual((await client.post('/api/command', json=body)).status_code, 422)
            self.assertEqual(app.state.control_service.command.await_count, 1)
