"""관제 통신 전용 rosbridge WebSocket 클라이언트. DDS/로봇 Action 직접 호출 없음."""
import asyncio
import json
import logging

from websockets.asyncio.client import connect


class HandsBridge:
    def __init__(self, url, topics, on_frame, on_disconnect, fps=5., logger=None):
        if not url.startswith(('ws://', 'wss://')):
            raise ValueError('rosbridge_url 은 ws:// 또는 wss:// 주소여야 함')
        self.url, self.topics = url, topics
        self.on_frame, self.on_disconnect = on_frame, on_disconnect
        self.fps = fps
        self.logger = logger or logging.getLogger(__name__)
        self.socket = None
        self.connected = False
        self.error = ''
        self.advertised = set()
        self._send_lock = asyncio.Lock()

    async def _send(self, message):
        await self.socket.send(json.dumps(message, ensure_ascii=False, allow_nan=False))

    async def publish(self, topic, message_type, message):
        if not self.connected:
            return False
        async with self._send_lock:
            try:
                if topic not in self.advertised:
                    await self._send(dict(op='advertise', topic=topic, type=message_type, latch=False, queue_size=1))
                    self.advertised.add(topic)
                await self._send(dict(op='publish', topic=topic, msg=message))
                return True
            except Exception as exc:
                self.error = str(exc)[:300]
                return False

    def receive(self, raw):
        message = json.loads(raw)
        if not isinstance(message, dict):
            return
        if message.get('op') == 'status' and message.get('level') == 'error':
            self.error = str(message.get('msg', 'rosbridge 오류'))[:300]
            self.logger.warning('rosbridge 허용 토픽/타입 확인: %s', self.error)
        elif message.get('op') == 'publish' and message.get('topic') in self.topics:
            if isinstance(message.get('msg'), dict):
                self.on_frame(self.topics[message['topic']], message['msg'])

    async def run(self):
        while True:
            try:
                async with connect(self.url, open_timeout=5, close_timeout=2,
                                   max_size=8 * 1024 * 1024, max_queue=1,
                                   ping_interval=10, ping_timeout=10, proxy=None) as socket:
                    self.socket = socket
                    self.advertised.clear()
                    for topic in self.topics:
                        await self._send(dict(op='subscribe', id=f'hands:{topic}', topic=topic,
                                              type='sensor_msgs/msg/CompressedImage',
                                              throttle_rate=round(1000 / self.fps), queue_length=1,
                                              compression='none',
                                              qos=dict(reliability='best_effort', durability='volatile',
                                                       history='keep_last', depth=1)))
                    self.connected, self.error = True, ''
                    async for raw in socket:
                        try:
                            self.receive(raw)
                        except (ValueError, TypeError):
                            self.logger.warning('잘못된 rosbridge 메시지를 무시함')
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.error = str(exc)[:300]
                self.logger.warning('rosbridge 연결 실패: %s', self.error)
            finally:
                self.connected = False
                self.socket = None
                self.advertised.clear()
                self.on_disconnect()
            await asyncio.sleep(2.)
