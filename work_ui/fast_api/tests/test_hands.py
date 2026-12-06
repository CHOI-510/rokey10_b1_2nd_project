"""공유 카메라/rosbridge 객체와 손 결과 API 계약을 확인한다."""
import base64
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from fast_api.integrations.rosbridge import RosbridgeClient, RosbridgeSettings
from fast_api.main import app
from fast_api.schemas.hands import HandObservation
from fast_api.services.hands_service import HandsService


def observation(state='recognized'):
    camera = dict(status='ok',found=True,hand_count=1,
                  hands=[dict(handedness='Right',gesture='open',confidence=.9,pixel_uv=[10.,20.],palm_open=True)])
    if state == 'hand_not_found':
        camera = dict(status='ok',found=False,hand_count=0,hands=[])
    elif state == 'model_error':
        camera = dict(status='detector_error',found=None,hands=None)
    elif state == 'camera_waiting':
        camera = dict(status='waiting',found=None,hands=None)
    return dict(decision='recognized' if state == 'recognized' else 'unknown', recognition_state=state,
                detector_ready=state != 'model_error', valid_for_s=1.,
                hands=[dict(handedness='Right', gesture='open', views=['robot_view'])] if state == 'recognized' else [],
                cameras={'robot_view':camera})



class HandsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # 개발자의 실제 DB 설정을 읽거나 연결하지 않는다.
        settings = patch("fast_api.services.event_log_service.mongo_settings", return_value=("", ""))
        settings.start()
        self.addCleanup(settings.stop)

    async def test_result_api_reuses_existing_bridge_and_expires(self):
        with patch.dict(os.environ, {'HANDS_AUDIO_MODE':'none','CAMERA_TRANSPORT':'topic'}), patch.object(RosbridgeClient,'start',new_callable=AsyncMock):
            async with app.router.lifespan_context(app):
                bridge=app.state.rosbridge
                bridge.connected=True
                bridge._socket=AsyncMock()
                bridge.publish=AsyncMock(return_value=True)
                async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as http:
                    self.assertFalse((await http.get('/api/hands')).json()['available'])
                    response=await http.post('/api/hands/observations',json=observation())
                    self.assertEqual(response.status_code,202,response.text)
                    status=(await http.get('/api/hands')).json()
                    self.assertTrue(status['available'])
                    self.assertEqual(status['observation']['hands'][0]['handedness'],'Right')
                    self.assertIs(app.state.hands_service.rosbridge,bridge)
                    self.assertEqual(len(bridge._subscriptions),5)
                    app.state.hands_service.clock=lambda: app.state.hands_service.valid_until+1
                    status=(await http.get('/api/hands')).json()
                    self.assertFalse(status['available'])
                    self.assertIsNone(status['observation'])

    async def test_camera_metadata_does_not_create_extra_subscriptions(self):
        with patch.dict(os.environ,{'HANDS_AUDIO_MODE':'none','CAMERA_TRANSPORT':'topic'}),patch.object(RosbridgeClient,'start',new_callable=AsyncMock):
            async with app.router.lifespan_context(app):
                bridge,service=app.state.rosbridge,app.state.camera_service
                bridge.connected=True
                bridge._socket=AsyncMock()
                message=dict(format='jpeg',data=base64.b64encode(b'\xff\xd8data\xff\xd9').decode())
                service.receive_frame('ROBOT GRIPPER',message)
                async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as http:
                    first=await http.get('/api/cameras/ROBOT%20GRIPPER/frame')
                    second=await http.get('/api/cameras/ROBOT%20GRIPPER/frame')
                    self.assertEqual(first.headers['x-camera-frame-id'],second.headers['x-camera-frame-id'])
                    self.assertGreaterEqual(float(first.headers['x-camera-age-s']),0.)
                    service.receive_frame('ROBOT GRIPPER',message)
                    third=await http.get('/api/cameras/ROBOT%20GRIPPER/frame')
                    self.assertNotEqual(first.headers['x-camera-frame-id'],third.headers['x-camera-frame-id'])
                    self.assertEqual(len(bridge._subscriptions),5)

    async def test_fault_and_hand_not_found_voice_stay_separate(self):
        for state,expected in [('model_error','Python'),('camera_waiting','카메라'),('hand_not_found','손이 인식되지')]:
            clock=[0.]
            spoken=[]
            bridge=SimpleNamespace(connected=True,publish=AsyncMock(return_value=True))
            with patch.dict(os.environ,{'HANDS_AUDIO_MODE':'local'}):
                service=HandsService(bridge,speaker=SimpleNamespace(say=spoken.append,close=lambda:None),clock=lambda:clock[0])
            await service.accept(HandObservation(**observation(state)))
            clock[0]=6.
            await service.accept(HandObservation(**observation(state)))
            self.assertEqual(len(spoken),1)
            self.assertIn(expected,spoken[0])
            if state != 'hand_not_found': self.assertNotIn('손이 인식되지',spoken[0])
            await service.accept(HandObservation(**observation(state)))
            self.assertEqual(len(spoken),1)

    async def test_shared_rosbridge_publish_advertises_once(self):
        bridge=RosbridgeClient(RosbridgeSettings())
        socket=SimpleNamespace(send=AsyncMock())
        bridge.connected=True
        bridge._socket=socket
        await bridge.publish('/work/announce','std_msgs/msg/String',{'data':'안내'})
        await bridge.publish('/work/announce','std_msgs/msg/String',{'data':'재안내'})
        sent=[json.loads(call.args[0]) for call in socket.send.await_args_list]
        self.assertEqual([message['op'] for message in sent],['advertise','publish','publish'])
        bridge.connected=False
        self.assertFalse(await bridge.publish('/work/announce','std_msgs/msg/String',{'data':'오래된 안내'}))

    def test_inconsistent_detection_is_rejected(self):
        data=observation()
        data['hands']=[]
        with self.assertRaises(ValidationError): HandObservation(**data)

    async def test_direct_video_and_llm_observations_survive_rosbridge_disconnect(self):
        from dataclasses import replace
        from fast_api.integrations.wired_network import WiredLink
        with patch.dict(os.environ,{'HANDS_AUDIO_MODE':'none','CAMERA_TRANSPORT':'topic'}),patch.object(RosbridgeClient,'start',new_callable=AsyncMock):
            async with app.router.lifespan_context(app):
                bridge,service=app.state.rosbridge,app.state.camera_service
                bridge.connected=False
                service.settings=replace(service.settings,transport='auto')
                service.direct_source=SimpleNamespace(link=WiredLink('enp0','192.168.1.20'),errors={},close=AsyncMock())
                service.receive_direct_frame('ROBOT GRIPPER',b'\xff\xd8data\xff\xd9')
                async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as http:
                    cameras=(await http.get('/api/cameras')).json()
                    self.assertTrue(cameras['video_connected'])
                    self.assertFalse(cameras['rosbridge_connected'])
                    frame=await http.get('/api/cameras/ROBOT%20GRIPPER/frame')
                    self.assertEqual(frame.status_code,200)
                    self.assertEqual(frame.headers['x-camera-transport'],'direct_udp')
                    data=observation()
                    data['cameras']['robot_view']['transport']='direct_udp'
                    self.assertEqual((await http.post('/api/hands/observations',json=data)).status_code,202)
                    self.assertTrue((await http.get('/api/hands')).json()['available'])

    async def test_long_poll_returns_204_without_invalidating_current_frame(self):
        import asyncio
        with patch.dict(os.environ,{'HANDS_AUDIO_MODE':'none','CAMERA_TRANSPORT':'topic'}),patch.object(RosbridgeClient,'start',new_callable=AsyncMock):
            async with app.router.lifespan_context(app):
                bridge,service=app.state.rosbridge,app.state.camera_service
                bridge.connected=True
                bridge._socket=AsyncMock()
                message=dict(format='jpeg',data=base64.b64encode(b'\xff\xd8frame\xff\xd9').decode())
                service.receive_frame('TOP VIEW',message)
                async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as http:
                    first=await http.get('/api/cameras/TOP%20VIEW/frame')
                    frame_id=first.headers['x-camera-frame-id']
                    unchanged=await http.get('/api/cameras/TOP%20VIEW/frame',params=dict(after_id=frame_id,wait_ms=5))
                    self.assertEqual(unchanged.status_code,204)
                    waiting=asyncio.create_task(http.get('/api/cameras/TOP%20VIEW/frame',params=dict(after_id=frame_id,wait_ms=500)))
                    await asyncio.sleep(.01)
                    service.receive_frame('TOP VIEW',message)
                    changed=await waiting
                    self.assertEqual(changed.status_code,200)
                    self.assertNotEqual(changed.headers['x-camera-frame-id'],frame_id)
                    self.assertGreater(float(changed.headers['x-camera-wait-s']),0.)
