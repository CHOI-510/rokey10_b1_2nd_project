"""수신한 모든 ROS 이벤트를 언어와 관계없이 기존 MongoDB에 저장한다."""
import asyncio
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values
from pymongo import MongoClient
from pymongo.errors import ConfigurationError, InvalidURI

logger = logging.getLogger(__name__)


def mongo_settings():
    # 채팅 서버와 같은 DB를 사용하며 셸의 명시적인 설정을 우선한다.
    path = Path(__file__).resolve().parents[4] / "my-next-app" / ".env.local"
    values = dotenv_values(path) if path.is_file() else {}
    return tuple(os.getenv(key, values.get(key) or "") for key in ("MONGODB_URI", "MONGODB_DB_NAME"))


class EventLogService:
    def __init__(self, bridge):
        self.bridge = bridge
        self.queue = asyncio.Queue(maxsize=10000)
        self.client = None
        self.collection = None
        self.task = None

    async def start(self):
        uri, name = mongo_settings()
        if not uri or not name:
            logger.warning("이벤트 로그 저장 비활성: MONGODB_URI와 MONGODB_DB_NAME이 필요합니다.")
            return
        try:
            self.client = MongoClient(uri, serverSelectionTimeoutMS=3000, connectTimeoutMS=3000,
                                      socketTimeoutMS=3000, waitQueueTimeoutMS=3000, maxPoolSize=2,
                                      connect=False)
            self.collection = self.client[name]["event_logs"]
        except (ConfigurationError, InvalidURI, ValueError):
            logger.error("이벤트 로그 저장 비활성: MongoDB 연결 설정을 확인해 주세요.")
            return
        self.task = asyncio.create_task(self._store())
        await self.bridge.subscribe("/work/event_log", "work_interfaces/msg/LogEvent", self.receive,
                                    queue_length=100, qos={"reliability": "reliable", "durability": "volatile", "depth": 100})

    def receive(self, message):
        text = message.get("msg")
        stamp = message.get("stamp") or {}
        key = [stamp.get("sec", 0), stamp.get("nanosec", 0),
               *[message.get(k, "") for k in ("node", "job_id", "level", "stage")], text if isinstance(text, str) else ""]
        digest = hashlib.sha256(json.dumps(key, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
        row = {"_id": f"event_logs:{digest}", "t": stamp.get("sec", 0) + stamp.get("nanosec", 0) * 1e-9,
               "stamp": dict(stamp), "received_at": datetime.now(timezone.utc),
               **{key: message.get(key, "") for key in ("node", "job_id", "level", "stage")},
               "msg": text if isinstance(text, str) else ""}
        try:
            self.queue.put_nowait(row)
        except asyncio.QueueFull:
            logger.error("이벤트 로그 저장 대기열 초과: 새 로그를 저장하지 못했습니다.")

    async def _store(self):
        while True:
            row = await self.queue.get()
            try:
                while True:
                    try:
                        # 같은 ID로 재시도해 응답 유실 시에도 중복 기록하지 않는다.
                        await asyncio.to_thread(self.collection.replace_one, {"_id": row["_id"]}, row, upsert=True)
                        break
                    except Exception as exc:
                        logger.warning("이벤트 로그 DB 저장 실패, 재시도 대기: %s", type(exc).__name__)
                        await asyncio.sleep(2)
            finally:
                self.queue.task_done()

    async def close(self):
        if self.task is not None:
            await self.bridge.unsubscribe("/work/event_log", self.receive)
            try:
                await asyncio.wait_for(self.queue.join(), timeout=5)
            except TimeoutError:
                logger.error("종료 시 저장하지 못한 이벤트 로그가 %d개 남았습니다.", self.queue.qsize() + 1)
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
        if self.client is not None:
            await asyncio.to_thread(self.client.close)
