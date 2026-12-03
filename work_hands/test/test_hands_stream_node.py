"""FastAPI 입력을 사용하는 손 검출기의 관측 반환·표시만 검증한다."""
import asyncio
import logging
import time
from types import SimpleNamespace as NS

import cv2
import numpy as np
import pytest

from work_hands.camera_input import CameraFrame
from work_hands.hand_detector import HandDetection
from work_hands.runtime import HandsApplication
from work_hands.settings import StreamSettings


class Api:
    connected = True
    rosbridge_connected = True
    video_connected = True
    transports = {}
    result_error = ''

    def __init__(self): self.results=[]
    async def publish_result(self, result):
        self.results.append(result)
        return True
    async def close(self): pass


def hand():
    points = np.array([(40.,90.)]*21)
    for mcp,pip,tip,x in ((5,6,8,25),(9,10,12,35),(13,14,16,45),(17,18,20,55)):
        points[mcp],points[pip],points[tip]=(x,65),(x,45),(x,20)
    return HandDetection(40.,70.,True,.9,'Right',points,100.)


def packet(view):
    now=time.monotonic()
    jpeg=cv2.imencode('.jpg',np.zeros((100,200,3),np.uint8))[1].tobytes()
    return CameraFrame(view,jpeg,dict(sec=0,nanosec=0),'1',now,now,now+3.)


@pytest.fixture
def app():
    settings=StreamSettings(cameras={v:v for v in ('top_view','side_view','robot_view')},detector={},show_preview=False)
    value=HandsApplication(settings,detector=NS(ready=True,detect_all=lambda _: [hand()]),
                           preview=NS(poll=lambda:None,show=lambda _:None),logger=logging.getLogger('test'))
    asyncio.run(value.api.close())
    value.api=Api()
    return value


def test_three_views_share_fastapi_and_results_are_returned(app):
    async def run():
        for view in app.views: app.receive_frame(view,packet(view))
        for _ in app.views: await app.tick()
        assert app.last_result['decision']=='recognized'
        assert set(app.last_result['cameras'])==set(app.views)
        assert set(app.last_result['hands'][0]['views'])==set(app.views)
        assert app.api.results
    asyncio.run(run())


def test_missing_model_keeps_raw_preview_and_reports_model_error(app):
    async def run():
        app.detector.ready=False
        app.detector.reason='MediaPipe 없음'
        app.receive_frame('side_view',packet('side_view'))
        await app.tick()
        assert app.last_result['recognition_state']=='model_error'
        assert app.last_result['cameras']['side_view']['video_available']
    asyncio.run(run())


def test_api_failure_is_separate_from_upstream_rosbridge(app):
    async def run():
        app.api.connected=False
        await app.tick()
        assert app.last_result['recognition_state']=='api_error'
        app.api.connected=True
        app.api.rosbridge_connected=False
        app.api.video_connected=False
        await app.tick()
        assert app.last_result['recognition_state']=='bridge_error'
    asyncio.run(run())


def test_disconnect_clears_detection_cache(app):
    async def run():
        app.receive_frame('robot_view',packet('robot_view'))
        await app.tick()
        app.disconnected()
        assert not app.images and not app.pending and not app.fusion.observations
    asyncio.run(run())
