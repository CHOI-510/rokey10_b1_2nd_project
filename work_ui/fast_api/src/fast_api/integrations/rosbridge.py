"""카메라와 HTTP 처리에서 독립된 공통 ROS 토픽 통신을 담당한다."""
import asyncio
import json
import logging
import os
from uuid import uuid4
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

logger = logging.getLogger(__name__)
MessageHandler = Callable[[dict[str, Any]], None]
DisconnectHandler = Callable[[], None]


@dataclass(frozen=True)
class RosbridgeSettings:
    url: str = "ws://127.0.0.1:9090"
    reconnect_seconds: float = 2.0

    @classmethod
    def from_env(cls):
        url = os.getenv("ROSBRIDGE_URL", "ws://127.0.0.1:9090")
        if not url.startswith(("ws://", "wss://")):
            raise ValueError("ROSBRIDGE_URL must use ws:// or wss://")
        return cls(url=url)


@dataclass
class Subscription:
    message_type: str
    options: dict[str, Any]
    callbacks: list[MessageHandler] = field(default_factory=list)


class RosbridgeClient:
    def __init__(self, settings: RosbridgeSettings):
        self.settings = settings
        self.connected = False
        self.error: str | None = None
        self._subscriptions: dict[str, Subscription] = {}
        self._disconnect_callbacks: list[DisconnectHandler] = []
        self._lock = asyncio.Lock()
        self._socket = None
        self._task: asyncio.Task | None = None
        self._advertised: set[str] = set()
        self._service_calls: dict[str, asyncio.Future] = {}

    async def start(self):
        """백그라운드에서 연결을 시도하며, ROS 연결 여부와 관계없이 앱을 시작한다."""
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def close(self):
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            finally:
                self._task = None

    def add_disconnect_handler(self, callback: DisconnectHandler):
        if callback not in self._disconnect_callbacks:
            self._disconnect_callbacks.append(callback)

    def remove_disconnect_handler(self, callback: DisconnectHandler):
        self._disconnect_callbacks.remove(callback)

    async def subscribe(self, topic: str, message_type: str, callback: MessageHandler,
                        *, throttle_rate: int = 0, queue_length: int = 1,
                        qos: dict[str, Any] | None = None):
        options = {"throttle_rate": throttle_rate, "queue_length": queue_length,
                   "compression": "none"}
        if qos is not None:
            options["qos"] = dict(qos)
        async with self._lock:
            subscription = self._subscriptions.get(topic)
            if subscription is not None:
                if subscription.message_type != message_type or subscription.options != options:
                    raise ValueError(f"Conflicting subscription settings for {topic}")
                if callback not in subscription.callbacks:
                    subscription.callbacks.append(callback)
                return
            subscription = Subscription(message_type, options, [callback])
            self._subscriptions[topic] = subscription
            if self.connected:
                try:
                    await self._send_subscription(topic, subscription)
                except ConnectionClosed:
                    # 등록된 구독은 연결이 복구되면 다시 요청한다.
                    pass

    async def unsubscribe(self, topic: str, callback: MessageHandler):
        async with self._lock:
            subscription = self._subscriptions.get(topic)
            if subscription is None or callback not in subscription.callbacks:
                return
            subscription.callbacks.remove(callback)
            if not subscription.callbacks:
                del self._subscriptions[topic]
                if self.connected:
                    try:
                        await self._socket.send(json.dumps({
                            "op": "unsubscribe", "id": f"ui-topic:{topic}", "topic": topic,
                        }))
                    except ConnectionClosed:
                        # 로컬에서 이미 해제한 구독은 재연결 시 다시 요청하지 않는다.
                        pass

    async def publish(self, topic: str, message_type: str, message: dict) -> bool:
        """기존 공유 연결로 발행한다. 연결이 끊겼을 때 오래된 요청을 대기열에 쌓지 않는다."""
        async with self._lock:
            if not self.connected or self._socket is None:
                return False
            try:
                if topic not in self._advertised:
                    await self._socket.send(json.dumps({"op": "advertise", "topic": topic,
                                                        "type": message_type, "latch": False}))
                    self._advertised.add(topic)
                await self._socket.send(json.dumps({"op": "publish", "topic": topic, "msg": message}, ensure_ascii=False))
                return True
            except ConnectionClosed:
                return False

    async def call_service(self, service: str, args: dict, timeout: float = 1.5) -> dict:
        """요청별 응답을 연결한다. 시간 초과·재연결 시 명령을 자동 재전송하지 않는다."""
        if service not in {"/work/job_command", "/work/emergency_stop"}:
            raise ValueError("허용되지 않은 관제 서비스")
        call_id = f"ui-service:{uuid4()}"
        future = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(timeout):
                async with self._lock:
                    if not self.connected or self._socket is None:
                        raise ConnectionError("관제 연결 끊김")
                    self._service_calls[call_id] = future
                    await self._socket.send(json.dumps({
                        "op": "call_service", "id": call_id, "service": service, "args": args,
                    }, ensure_ascii=False))
                return await future
        finally:
            self._service_calls.pop(call_id, None)
            if not future.done():
                future.cancel()

    async def _send_subscription(self, topic: str, subscription: Subscription):
        await self._socket.send(json.dumps({
            "op": "subscribe", "id": f"ui-topic:{topic}", "topic": topic,
            "type": subscription.message_type, **subscription.options,
        }))

    def _receive(self, raw):
        message = json.loads(raw)
        if not isinstance(message, dict):
            return
        if message.get("op") == "service_response":
            future = self._service_calls.get(message.get("id"))
            if future is not None and not future.done():
                values = message.get("values")
                if message.get("result") is False or not isinstance(values, dict):
                    future.set_exception(ConnectionError("관제 서비스 응답 오류"))
                else:
                    future.set_result(values)
            return
        if message.get("op") == "status" and message.get("level") == "error":
            self.error = str(message.get("msg", "rosbridge subscription error"))[:500]
            logger.warning("rosbridge: %s", self.error)
            return
        topic, payload = message.get("topic"), message.get("msg")
        if message.get("op") != "publish" or not isinstance(topic, str) or not isinstance(payload, dict):
            return
        subscription = self._subscriptions.get(topic)
        if subscription is not None:
            for callback in tuple(subscription.callbacks):
                try:
                    callback(payload)
                except Exception:
                    # 한 수신 처리기의 오류가 다른 수신 처리기로의 메시지 전달을 막지 않도록 한다.
                    logger.exception("ROS message handler failed for %s", topic)

    async def _run(self):
        while True:
            try:
                async with connect(self.settings.url, open_timeout=5, close_timeout=2,
                                   max_size=3 * 1024 * 1024, max_queue=1,
                                   ping_interval=10, ping_timeout=10, proxy=None) as socket:
                    async with self._lock:
                        self._socket = socket
                        self._advertised.clear()
                        for topic, subscription in self._subscriptions.items():
                            await self._send_subscription(topic, subscription)
                        self.connected, self.error = True, None
                    async for raw in socket:
                        try:
                            self._receive(raw)
                        except (ValueError, TypeError):
                            logger.warning("Ignored malformed rosbridge message")
            except Exception as exc:
                self.error = str(exc)[:500]
                logger.warning("ROS connection to %s failed: %s", self.settings.url, exc)
            finally:
                for future in tuple(self._service_calls.values()):
                    if not future.done():
                        future.set_exception(ConnectionError("관제 연결 끊김: 접수 여부 미확인"))
                self.connected = False
                self._socket = None
                self._advertised.clear()
                for callback in tuple(self._disconnect_callbacks):
                    try:
                        callback()
                    except Exception:
                        logger.exception("ROS disconnect handler failed")
            await asyncio.sleep(self.settings.reconnect_seconds)
