"""전체 언어 수집·단계 보존·DB 장애 복구를 실제 ROS와 DB 없이 검증한다."""
import asyncio
import os
import importlib.util
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fast_api.services.event_log_service import EventLogService, mongo_settings


class EventLogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bridge = SimpleNamespace(subscribe=AsyncMock(), unsubscribe=AsyncMock())
        self.service = EventLogService(self.bridge)

    async def test_all_languages_are_saved_and_fields_are_preserved(self):
        for text in ("control ready", "STEP_1 done 123", "", "🔧", None, "공구 이동 완료", "STEP_2 볼트 체결", "ㄱㄴ", "가"):
            self.service.receive({"msg": text, "stage": "ASSEMBLY", "job_id": "J1", "level": "INFO",
                                  "node": "work_control", "stamp": {"sec": 12, "nanosec": 500000000}})
            row = self.service.queue.get_nowait()
            self.assertEqual(row["msg"], text or "")
            self.assertEqual(row["stage"], "ASSEMBLY")
            self.assertEqual(row["job_id"], "J1")
            self.assertEqual(row["node"], "work_control")
            self.assertEqual(row["level"], "INFO")
            self.assertEqual(row["t"], 12.5)
            self.assertEqual(row["stamp"], {"sec": 12, "nanosec": 500000000})

    async def test_korean_stage_saves_english_or_empty_message(self):
        for text in ("STEP_1 done", "", None):
            self.service.receive({"msg": text, "stage": "볼트 체결"})
            row = self.service.queue.get_nowait()
            self.assertEqual(row["stage"], "볼트 체결")
            self.assertEqual(row["msg"], text or "")
        self.service.receive({"msg": "ready", "stage": None})
        self.assertEqual(self.service.queue.get_nowait()['msg'], 'ready')

    async def test_ros_database_and_fastapi_use_same_event_id(self):
        path = Path(__file__).resolve().parents[3] / 'work_database' / 'work_database' / 'mongo_storage.py'
        spec = importlib.util.spec_from_file_location('mongo_storage_contract', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.service.receive({'msg': '전달 완료', 'stage': 'FETCH', 'stamp': {'sec': 12, 'nanosec': 345},
                              'job_id': 'J1', 'node': 'work_robot', 'level': 'INFO'})
        row = self.service.queue.get_nowait()
        self.assertEqual(row['_id'], module.record_id('event_logs', row))

    async def test_subscription_and_background_save(self):
        collection = Mock()
        client = Mock()
        client.__getitem__ = Mock(return_value={"event_logs": collection})
        with patch("fast_api.services.event_log_service.mongo_settings", return_value=("mongodb://test", "same-chat-db")), \
             patch("fast_api.services.event_log_service.MongoClient", return_value=client):
            await self.service.start()
        client.__getitem__.assert_called_once_with("same-chat-db")
        self.assertEqual(self.bridge.subscribe.call_args.args[:2], ("/work/event_log", "work_interfaces/msg/LogEvent"))
        try:
            self.service.receive({"msg": "영문 mixed message", "stage": "RESULT"})
            await asyncio.wait_for(self.service.queue.join(), 2)
            row = collection.replace_one.call_args.args[1]
            self.assertEqual(row["msg"], "영문 mixed message")
            collection.replace_one.assert_called_once_with({"_id": row["_id"]}, row, upsert=True)
        finally:
            await self.service.close()
        self.bridge.unsubscribe.assert_awaited_once()
        client.close.assert_called_once()

    async def test_database_failure_retries_same_event(self):
        collection = Mock()
        collection.replace_one.side_effect = [OSError("offline"), None]
        self.service.collection = collection
        self.service.receive({"msg": "단계 완료"})
        with patch("fast_api.services.event_log_service.asyncio.sleep", new=AsyncMock()):
            task = asyncio.create_task(self.service._store())
            try:
                await asyncio.wait_for(self.service.queue.join(), 2)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        self.assertEqual(collection.replace_one.call_count, 2)
        self.assertEqual(collection.replace_one.call_args_list[0], collection.replace_one.call_args_list[1])

    async def test_missing_configuration_does_not_subscribe(self):
        with patch("fast_api.services.event_log_service.mongo_settings", return_value=("", "")):
            await self.service.start()
        self.bridge.subscribe.assert_not_awaited()
        await self.service.close()

    async def test_full_queue_does_not_block_ros_callback(self):
        self.service.queue = asyncio.Queue(maxsize=1)
        self.service.receive({"msg": "첫 로그"})
        with self.assertLogs("fast_api.services.event_log_service", level="ERROR"):
            self.service.receive({"msg": "다음 로그"})
        self.assertEqual(self.service.queue.qsize(), 1)

    async def test_invalid_database_configuration_does_not_stop_control(self):
        with patch("fast_api.services.event_log_service.mongo_settings", return_value=("https://invalid", "db")), \
             self.assertLogs("fast_api.services.event_log_service", level="ERROR"):
            await self.service.start()
        self.bridge.subscribe.assert_not_awaited()
        await self.service.close()

    def test_explicit_environment_overrides_chat_settings(self):
        with patch.dict(os.environ, {"MONGODB_URI": "mongodb://explicit", "MONGODB_DB_NAME": "explicit-db"}), \
             patch("fast_api.services.event_log_service.dotenv_values", return_value={"MONGODB_URI": "mongodb://fallback", "MONGODB_DB_NAME": "fallback-db"}):
            self.assertEqual(mongo_settings(), ("mongodb://explicit", "explicit-db"))
