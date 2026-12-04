"""ROS 콜백을 기다리게 하지 않고 작업 결과·전체 이벤트를 MongoDB에 저장한다."""
import hashlib
import json
import logging
import os
import queue
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values
from pymongo import MongoClient

logger = logging.getLogger(__name__)


def mongo_settings():
    """셸 설정을 우선하고 채팅 서버의 설정 파일에서 빈 설정을 보충한다."""
    path = Path(__file__).resolve().parents[2] / 'work_ui' / 'my-next-app' / '.env.local'
    values = dotenv_values(path) if path.is_file() else {}
    return (os.getenv('MONGODB_URI') or os.getenv('MONGO_URI') or values.get('MONGODB_URI') or '',
            os.getenv('MONGODB_DB_NAME') or values.get('MONGODB_DB_NAME') or '')


def record_id(table, row):
    """이벤트는 FastAPI 수집기와 같은 키로 저장해 중복 수집·재시도에 대비한다."""
    stamp = row.get('stamp') or {}
    fields = ['node', 'job_id', 'level', 'stage', 'msg'] if table == 'event_logs' else ['job_id', 'kind', 'item']
    key = [stamp.get('sec', 0), stamp.get('nanosec', 0), *[row.get(k, '') for k in fields]]
    digest = hashlib.sha256(json.dumps(key, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    return f'{table}:{digest}'


class MongoStorage:
    def __init__(self, uri, name):
        self.client = MongoClient(uri, serverSelectionTimeoutMS=3000, connectTimeoutMS=3000,
                                  socketTimeoutMS=3000, waitQueueTimeoutMS=3000, maxPoolSize=2, connect=False)
        self.db = self.client[name]
        self.queue = queue.Queue(maxsize=10000)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._store, name='work-db-mongo', daemon=True)
        self.thread.start()

    def save(self, table, row):
        document = dict(row, _id=record_id(table, row), received_at=datetime.now(timezone.utc))
        self.queue.put_nowait((table, document))

    def _store(self):
        indexed = set()
        while not self.stop.is_set():
            try:
                table, row = self.queue.get(timeout=.1)
            except queue.Empty:
                continue
            try:
                while not self.stop.is_set():
                    try:
                        collection = self.db[table]
                        if table not in indexed:
                            collection.create_index([('t', -1)])
                            collection.create_index([('job_id', 1), ('t', -1)])
                            indexed.add(table)
                        collection.replace_one({'_id': row['_id']}, row, upsert=True)
                        break
                    except Exception as exc:
                        logger.warning('MongoDB 저장 실패, 재시도 대기: %s', type(exc).__name__)
                        self.stop.wait(2)
            finally:
                self.queue.task_done()

    def close(self):
        deadline = time.monotonic() + 5
        while self.queue.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(.05)
        if self.queue.unfinished_tasks:
            logger.error('MongoDB 미저장 기록 %d건: 로컬 JSONL 백업을 확인하세요.', self.queue.unfinished_tasks)
        self.stop.set()
        self.thread.join(timeout=4)
        self.client.close()
