"""실제 DB·환경 파일 없이 결과 저장, 로그 필터, 중복 방지와 장애 복구를 확인한다."""
import json
import os
import tempfile
import time
import unittest
import importlib.util
from pathlib import Path
from unittest.mock import Mock, patch

if importlib.util.find_spec('pymongo') is None or importlib.util.find_spec('dotenv') is None:
    raise unittest.SkipTest('MongoDB 저장소 의존성이 필요합니다')

from work_database.mongo_storage import MongoStorage, mongo_settings, record_id
from work_database.storage_template import Storage


class MongoTests(unittest.TestCase):
    def make_storage(self):
        client = Mock()
        collections = {'task_results': Mock(), 'event_logs': Mock()}
        client.__getitem__ = Mock(return_value=collections)
        with patch('work_database.mongo_storage.MongoClient', return_value=client):
            storage = MongoStorage('mongodb://test', 'chat-db')
        self.addCleanup(storage.close)
        return storage, client, collections

    def drain(self, storage):
        deadline = time.monotonic() + 3
        while storage.queue.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(storage.queue.unfinished_tasks, 0)

    def test_both_collections_and_fields(self):
        storage, client, collections = self.make_storage()
        result = {'t': 12.5, 'stamp': {'sec': 12, 'nanosec': 500000000}, 'job_id': 'J1', 'kind': 'FETCH',
                  'item': 'screwdriver', 'item_id': 'screwdriver', 'source': 'ui', 'outcome': 'PASS', 'reason': '완료', 'duration_s': 8.2}
        event = {'t': 12.5, 'stamp': result['stamp'], 'node': 'work_robot', 'job_id': 'J1', 'level': 'INFO', 'stage': 'FETCH', 'msg': '전달 완료'}
        storage.save('task_results', result)
        storage.save('event_logs', event)
        self.drain(storage)
        client.__getitem__.assert_called_once_with('chat-db')
        for table, original in [('task_results', result), ('event_logs', event)]:
            row = collections[table].replace_one.call_args.args[1]
            for key, value in original.items():
                self.assertEqual(row[key], value)
            self.assertEqual(row['_id'], record_id(table, original))
            self.assertIn('received_at', row)
            self.assertEqual(collections[table].create_index.call_count, 2)

    def test_all_languages_and_stable_identity(self):
        event = {'stamp': {'sec': 12, 'nanosec': 1}, 'node': 'work_robot', 'job_id': 'J1', 'level': 'INFO', 'stage': 'FETCH', 'msg': '이동 완료'}
        self.assertEqual(record_id('event_logs', event), record_id('event_logs', dict(event)))
        storage, _, collections = self.make_storage()
        storage.save('event_logs', {'msg': 'ready', 'stage': 'FETCH'})
        storage.save('event_logs', {'msg': 'ready', 'stage': '공구 전달'})
        storage.save('event_logs', {'msg': '', 'stage': 'FETCH'})
        self.drain(storage)
        self.assertEqual(collections['event_logs'].replace_one.call_count, 3)

    def test_database_error_retries_same_document(self):
        storage, _, collections = self.make_storage()
        collections['task_results'].replace_one.side_effect = [OSError('offline'), None]
        with patch.object(storage.stop, 'wait', return_value=False):
            storage.save('task_results', {'job_id': 'J1', 'kind': 'FETCH', 'item': 'hammer'})
            self.drain(storage)
        calls = collections['task_results'].replace_one.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])

    def test_jsonl_is_written_before_mongo_queue_error(self):
        with tempfile.TemporaryDirectory() as folder, patch('work_database.mongo_storage.mongo_settings', return_value=('', '')):
            storage = Storage(folder)
            storage.mongo = Mock()
            storage.mongo.save.side_effect = RuntimeError('full')
            with self.assertRaises(RuntimeError):
                storage.save('task_results', {'job_id': 'J1', 'reason': '완료'})
            self.assertEqual(json.loads((Path(folder) / 'task_results.jsonl').read_text())['job_id'], 'J1')
            storage.close()

    def test_configuration_uses_chat_db_without_exposing_secrets(self):
        with patch.dict(os.environ, {'MONGODB_URI': 'mongodb://explicit', 'MONGODB_DB_NAME': 'explicit-db'}), \
             patch('work_database.mongo_storage.dotenv_values', return_value={'MONGODB_URI': 'mongodb://fallback', 'MONGODB_DB_NAME': 'chat-db'}):
            self.assertEqual(mongo_settings(), ('mongodb://explicit', 'explicit-db'))

    def test_bad_configuration_keeps_local_backup(self):
        with tempfile.TemporaryDirectory() as folder, patch('work_database.mongo_storage.mongo_settings', return_value=('https://invalid', 'db')):
            with self.assertLogs('work_database.storage_template', level='ERROR'):
                storage = Storage(folder)
            self.assertIsNone(storage.mongo)
            storage.save('event_logs', {'msg': '완료'})
            self.assertTrue((Path(folder) / 'event_logs.jsonl').exists())
            storage.close()
