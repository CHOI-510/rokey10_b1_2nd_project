"""기존 FastAPI의 공유 카메라 캐시를 읽고 손 관측만 반환하는 HTTP 클라이언트."""
import asyncio
import logging
import math
import time
from urllib.parse import quote

import httpx

from .camera_input import CameraFrame, MAX_IMAGE_BYTES


class FastApiCameraClient:
    def __init__(self, url, cameras, on_frame, on_camera_status, on_disconnect,
                 fps=15., timeout_s=1.5, frame_timeout_s=3., client=None, logger=None):
        self.url, self.cameras = url.rstrip('/'), cameras
        self.on_frame, self.on_camera_status, self.on_disconnect = on_frame, on_camera_status, on_disconnect
        self.fps, self.frame_timeout_s = fps, frame_timeout_s
        self.http = client or httpx.AsyncClient(timeout=timeout_s, trust_env=False)
        self.logger = logger or logging.getLogger(__name__)
        self.connected = False
        self.rosbridge_connected = False
        self.video_connected = False
        self.transports = {}
        self.error = ''
        self.result_error = ''
        self.frame_ids = {}
        self._generation = 0

    async def fetch_camera(self, view, camera):
        started = time.monotonic()
        generation = self._generation
        params = {}
        if self.transports.get(view) == 'direct_udp' and view in self.frame_ids:
            params = dict(after_id=self.frame_ids[view], wait_ms=500)
        try:
            response = await self.http.get(f'{self.url}/api/cameras/{quote(camera, safe="")}/frame', params=params)
            if generation != self._generation:
                return False
            self.transports[view] = response.headers.get('X-Camera-Transport', self.transports.get(view, 'ros_topic'))
            if response.status_code == 204:
                return False
            if response.status_code == 503:
                self.on_camera_status(view, 'waiting', 'FastAPI에 유효한 카메라 영상이 없음')
                return False
            response.raise_for_status()
            frame_id = response.headers.get('X-Camera-Frame-Id', '')
            age = float(response.headers.get('X-Camera-Age-S', 'nan'))
            if not frame_id or not math.isfinite(age) or age < 0:
                raise ValueError('FastAPI 영상 메타데이터 없음. 업데이트한 FastAPI를 재시작하세요')
            jpeg = response.content
            if len(jpeg) > MAX_IMAGE_BYTES or not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9'):
                raise ValueError('FastAPI가 반환한 JPEG 형식/크기 오류')
            if self.frame_ids.get(view) == frame_id:
                return False  # 같은 캐시 영상을 새 촬영으로 취급하지 않는다.
            now = time.monotonic()
            waited = float(response.headers.get('X-Camera-Wait-S', '0'))
            if not math.isfinite(waited) or waited < 0:
                raise ValueError('FastAPI 영상 대기 시간 형식 오류')
            captured_at = now - age - max(0., now - started - waited)
            error = 'FastAPI 영상 수신 후 유효 시간 초과' if now - captured_at > self.frame_timeout_s else ''
            packet = CameraFrame(view, jpeg, dict(sec=0, nanosec=0), frame_id, now,
                                 captured_at, captured_at + self.frame_timeout_s, now - captured_at, error,
                                 response.headers.get('X-Camera-Transport', 'ros_topic'))
            self.frame_ids[view] = frame_id
            self.on_frame(view, packet)
            return True
        except (httpx.HTTPError, ValueError) as exc:
            self.on_camera_status(view, 'error', str(exc)[:300])
            return False

    async def poll_status(self):
        response = await self.http.get(f'{self.url}/api/cameras')
        response.raise_for_status()
        status = response.json()
        if not isinstance(status, dict) or not isinstance(status.get('rosbridge_connected'), bool):
            raise ValueError('FastAPI 카메라 상태 응답 형식 오류')
        self.connected, self.error = True, ''
        connected = status['rosbridge_connected']
        video_connected = status.get('video_connected', connected)
        if not isinstance(video_connected, bool):
            raise ValueError('FastAPI 영상 연결 상태 형식 오류')
        if self.video_connected and not video_connected:
            self._generation += 1
            self.frame_ids.clear()
            self.on_disconnect()
        self.rosbridge_connected = connected
        self.video_connected = video_connected
        cameras = status.get('cameras', {})
        if not isinstance(cameras, dict):
            raise ValueError('FastAPI 카메라 목록 형식 오류')
        self.transports = {view: cameras.get(camera, {}).get('transport', 'ros_topic')
                           for view, camera in self.cameras.items()}

    async def poll_once(self):
        await self.poll_status()
        if self.video_connected:
            await asyncio.gather(*(self.fetch_camera(view, camera) for view, camera in self.cameras.items()))

    async def read_camera(self, view, camera):
        while True:
            started = time.monotonic()
            received = False
            if self.connected and self.video_connected:
                received = await self.fetch_camera(view, camera)
            direct = self.transports.get(view) == 'direct_udp'
            # 직접 영상은 새 프레임 알림을 기다리므로 FPS 지연을 추가하지 않는다.
            delay = 0. if direct and received else max(.005, 1./self.fps-(time.monotonic()-started))
            await asyncio.sleep(delay)

    async def run(self):
        readers = [asyncio.create_task(self.read_camera(view, camera)) for view, camera in self.cameras.items()]
        try:
            while True:
                started = time.monotonic()
                try:
                    await self.poll_status()
                except (httpx.HTTPError, ValueError) as exc:
                    message = str(exc)[:300]
                    if message != self.error:
                        self.logger.warning('FastAPI 연결 실패: %s', message)
                    if self.connected:
                        self._generation += 1
                        self.on_disconnect()
                    self.connected = self.rosbridge_connected = self.video_connected = False
                    self.error = message
                    self.frame_ids.clear()
                await asyncio.sleep(max(.01, 1./self.fps-(time.monotonic()-started)))
        finally:
            for reader in readers:
                reader.cancel()
            await asyncio.gather(*readers, return_exceptions=True)

    async def publish_result(self, result):
        try:
            response = await self.http.post(f'{self.url}/api/hands/observations', json=result)
            response.raise_for_status()
            self.result_error = ''
            return True
        except httpx.HTTPError as exc:
            message = str(exc)[:300]
            if message != self.result_error:
                self.logger.warning('FastAPI 손 결과 전달 실패: %s', message)
            self.result_error = message
            return False

    async def close(self):
        await self.http.aclose()
