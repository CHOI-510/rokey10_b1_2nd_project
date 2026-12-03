"""실제 FastAPI 공유 캐시와 손 검출 실행기의 왕복 계약을 검증한다."""
import asyncio
import base64
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import cv2
import httpx
import numpy as np
import pytest

pytest.importorskip('fastapi')
pytest.importorskip('fast_api')
from fast_api.main import app
from fast_api.integrations.rosbridge import RosbridgeClient

from work_hands.hand_detector import HandDetection
from work_hands.runtime import HandsApplication
from work_hands.settings import StreamSettings


def test_fastapi_cache_to_detection_to_ui_context():
    async def run():
        with patch.dict(os.environ, {'HANDS_AUDIO_MODE':'none','CAMERA_TRANSPORT':'topic'}), patch.object(RosbridgeClient,'start',new_callable=AsyncMock):
            async with app.router.lifespan_context(app):
                bridge=app.state.rosbridge
                bridge.connected=True
                bridge._socket=AsyncMock()
                bridge.publish=AsyncMock(return_value=True)
                jpeg=cv2.imencode('.jpg',np.zeros((100,200,3),np.uint8))[1].tobytes()
                camera_names={'top_view':'TOP VIEW','side_view':'SIDE VIEW','robot_view':'ROBOT GRIPPER'}
                for name in camera_names.values():
                    app.state.camera_service.receive_frame(name,dict(format='jpeg',data=base64.b64encode(jpeg).decode()))
                points=np.array([(40.,90.)]*21)
                for mcp,pip,tip,x in ((5,6,8,25),(9,10,12,35),(13,14,16,45),(17,18,20,55)):
                    points[mcp],points[pip],points[tip]=(x,65),(x,45),(x,20)
                hand=HandDetection(40.,70.,True,.9,'Right',points,100.)
                worker=HandsApplication(StreamSettings(cameras=camera_names,detector={},fastapi_url='http://test',show_preview=False),
                                        detector=SimpleNamespace(ready=True,detect_all=lambda _: [hand]),
                                        preview=SimpleNamespace(poll=lambda:None,show=lambda _:None))
                await worker.api.close()
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as http:
                    worker.api.http=http
                    await worker.api.poll_once()
                    for _ in camera_names:
                        worker.last_published=float('-inf')
                        await worker.tick()
                    status=(await http.get('/api/hands')).json()
                    assert status['available'], worker.api.result_error
                    result=status['observation']
                    assert result['recognition_state']=='recognized'
                    assert set(result['hands'][0]['views'])==set(camera_names)
                    assert len(bridge._subscriptions)==3
                    assert not hasattr(worker,'bridge')
    asyncio.run(run())
