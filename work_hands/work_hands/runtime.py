"""FastAPI가 제공한 영상의 손 검출·표시·결과 반환만 조정한다. ROS/LLM/음성은 UI가 담당한다."""
import asyncio
import logging
import sys
import time

import cv2

from .api_client import FastApiCameraClient
from .dashboard import make_dashboard
from .frame_processing import process_frame
from .hand_detector import HandDetector
from .multiview import MultiViewFusion
from .notices import NOTICE_TEXTS, recognition_state
from .preview import PreviewWindow
from .settings import load_settings


class HandsApplication:
    def __init__(self, settings, detector=None, preview=None, logger=None):
        self.settings = settings
        self.logger = logger or logging.getLogger('work_hands')
        self.views = list(settings.cameras)
        self.detector = detector or HandDetector(**settings.detector)
        self.preview = preview or PreviewWindow(settings.show_preview)
        self.fusion = MultiViewFusion(self.views, settings.max_skew_s, settings.target_hand)
        self.api = FastApiCameraClient(settings.fastapi_url, settings.cameras, self.receive_frame,
                                       self.receive_camera_status, self.disconnected, settings.camera_fps,
                                       settings.request_timeout_s, settings.timeout_s, logger=self.logger)
        self.pending, self.images, self.image_deadlines = {}, {}, {}
        self.frame_ready = asyncio.Event()
        self.next_view, self.generation = 0, 0
        self.last_published, self.last_state = float('-inf'), None
        self.last_result = None
        self.logger.info('Python=%s FastAPI=%s', sys.executable, settings.fastapi_url)
        if not self.detector.ready:
            self.logger.error(self.detector.reason)
        if getattr(self.preview, 'reason', ''):
            self.logger.warning(self.preview.reason)

    def receive_frame(self, view, packet):
        self.pending[view] = packet
        self.frame_ready.set()

    def receive_camera_status(self, view, status, reason):
        self.pending.pop(view, None)
        now = time.monotonic()
        self.fusion.update(view, dict(status=status, reason=reason, found=None, hands=None), now, now)

    def disconnected(self):
        self.generation += 1
        self.pending.clear()
        self.images.clear()
        self.image_deadlines.clear()
        self.fusion.observations.clear()

    async def process_next_frame(self):
        for offset in range(len(self.views)):
            index = (self.next_view + offset) % len(self.views)
            view = self.views[index]
            packet = self.pending.pop(view, None)
            if packet is None:
                continue
            self.next_view = (index + 1) % len(self.views)
            generation = self.generation
            try:
                if time.monotonic() > packet.received_at + self.settings.timeout_s:
                    raise ValueError('API 수신 영상 만료')
                data, image = await asyncio.to_thread(process_frame, packet, self.detector,
                                                      self.settings.min_confidence, view in self.settings.mirrored_views)
                if generation != self.generation:
                    return
                if data['status'] == 'ok' and time.monotonic() > packet.valid_until:
                    data.update(status='stale', reason='추론 완료 시점의 영상 만료', found=None, hands=None, hand_count=None)
                self.images[view] = image
                self.image_deadlines[view] = packet.received_at + self.settings.timeout_s
            except (ValueError, RuntimeError, cv2.error) as exc:
                data = dict(status='error', reason=str(exc), found=None, hands=None)
            if generation == self.generation:
                self.fusion.update(view, data, packet.captured_at, packet.valid_until)
            return

    async def tick(self):
        self.preview.poll()
        await self.process_next_frame()
        now = time.monotonic()
        result = self.fusion.evaluate(now)
        state = recognition_state(result, self.detector.ready, self.api.video_connected,
                                  api_connected=self.api.connected)
        result.update(recognition_state=state, recognition_message=NOTICE_TEXTS[state],
                      detector_ready=self.detector.ready,
                      detector_error='' if self.detector.ready else self.detector.reason,
                      api_connected=self.api.connected, rosbridge_connected=self.api.rosbridge_connected,
                      video_connected=self.api.video_connected)
        for view, data in result['cameras'].items():
            data.setdefault('transport', self.api.transports.get(view, 'ros_topic'))
            data['video_available'] = view in self.images and now <= self.image_deadlines.get(view, 0.)
        valid = [observation['valid_until'] for view, observation in self.fusion.observations.items()
                 if result['cameras'][view]['status'] == 'ok']
        result['valid_for_s'] = min(3., max(0., min(valid)-now)) if valid else 3.
        if state != self.last_state:
            self.logger.info('[%s] %s', state, NOTICE_TEXTS[state])
            self.last_state = state
        self.last_result = result
        self.preview.show(make_dashboard(self.views, self.images, result))
        if now - self.last_published >= .2:
            await self.api.publish_result(result)
            self.last_published = now

    async def run(self):
        task = asyncio.create_task(self.api.run())
        try:
            while True:
                started = time.monotonic()
                await self.tick()
                direct = any(transport == 'direct_udp' for transport in self.api.transports.values())
                if direct:
                    if not self.pending:
                        self.frame_ready.clear()
                        try:
                            await asyncio.wait_for(self.frame_ready.wait(), .05)
                        except asyncio.TimeoutError:
                            pass
                    else:
                        await asyncio.sleep(0)
                else:
                    await asyncio.sleep(max(.001, 1./self.settings.max_fps-(time.monotonic()-started)))
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            await self.api.close()
            self.detector.close()
            self.preview.close()


def main(args=None):
    logging.basicConfig(level=logging.INFO, format='[%(levelname)s] %(name)s: %(message)s')
    try:
        asyncio.run(HandsApplication(load_settings(args)).run())
    except KeyboardInterrupt:
        pass
