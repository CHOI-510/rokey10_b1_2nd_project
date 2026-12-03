import asyncio
import time

import cv2
import httpx
import numpy as np

from work_hands.api_client import FastApiCameraClient

JPEG = cv2.imencode('.jpg', np.zeros((100, 120, 3), np.uint8))[1].tobytes()


def test_shared_api_frames_are_not_turned_into_fresh_duplicate_captures():
    async def run():
        frames, statuses = [], []
        async def handler(request):
            if request.url.path == '/api/cameras':
                return httpx.Response(200, json=dict(rosbridge_connected=True))
            return httpx.Response(200, content=JPEG,
                                  headers={'X-Camera-Frame-Id':'12','X-Camera-Age-S':'0.1'})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = FastApiCameraClient('http://api', {'top_view':'TOP VIEW'},
                                         lambda *args: frames.append(args), lambda *args: statuses.append(args),
                                         lambda: None, client=http)
            await client.poll_once()
            await client.poll_once()
            assert client.connected and client.rosbridge_connected
            assert len(frames) == 1 and frames[0][1].frame_id == '12'
            assert frames[0][1].captured_at < time.monotonic()
            assert not statuses
    asyncio.run(run())


def test_api_unavailable_and_metadata_failure_are_not_hand_not_found():
    async def run():
        statuses = []
        async def handler(request):
            if request.url.path == '/api/cameras':
                return httpx.Response(200, json=dict(rosbridge_connected=True))
            return httpx.Response(200, content=JPEG)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = FastApiCameraClient('http://api', {'top_view':'TOP VIEW'}, lambda *args: None,
                                         lambda *args: statuses.append(args), lambda: None, client=http)
            await client.poll_once()
            assert statuses[0][1] == 'error'
            assert 'FastAPI' in statuses[0][2]
    asyncio.run(run())


def test_result_is_sent_only_to_fastapi_not_rosbridge():
    async def run():
        requests = []
        async def handler(request):
            requests.append((request.method, request.url.path))
            return httpx.Response(202, json=dict(accepted=True))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = FastApiCameraClient('http://api', {}, lambda *args: None, lambda *args: None, lambda: None, client=http)
            assert await client.publish_result(dict(decision='unknown'))
        assert requests == [('POST','/api/hands/observations')]
    asyncio.run(run())


def test_direct_video_is_read_when_rosbridge_control_is_disconnected():
    async def run():
        frames=[]
        async def handler(request):
            if request.url.path=='/api/cameras':
                return httpx.Response(200,json=dict(rosbridge_connected=False,video_connected=True,
                    cameras={'TOP VIEW':dict(transport='direct_udp')}))
            return httpx.Response(200,content=JPEG,headers={
                'X-Camera-Frame-Id':'20','X-Camera-Age-S':'0.1','X-Camera-Transport':'direct_udp'})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client=FastApiCameraClient('http://api',{'top_view':'TOP VIEW'},lambda *args:frames.append(args),
                                       lambda *args:None,lambda:None,client=http)
            await client.poll_once()
            assert client.video_connected and not client.rosbridge_connected
            assert len(frames)==1 and frames[0][1].transport=='direct_udp'
    asyncio.run(run())


def test_direct_long_poll_does_not_misreport_unchanged_frame_as_error():
    async def run():
        statuses=[]
        async def handler(request):
            assert request.url.params['after_id']=='12'
            assert request.url.params['wait_ms']=='500'
            return httpx.Response(204,headers={'X-Camera-Transport':'direct_udp'})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client=FastApiCameraClient('http://api',{'top_view':'TOP VIEW'},lambda *args:None,
                                       lambda *args:statuses.append(args),lambda:None,client=http)
            client.transports['top_view']='direct_udp'
            client.frame_ids['top_view']='12'
            assert not await client.fetch_camera('top_view','TOP VIEW')
            assert not statuses
    asyncio.run(run())


def test_long_poll_wait_is_not_treated_as_old_capture_age():
    async def run():
        frames=[]
        async def handler(request):
            await asyncio.sleep(.1)
            return httpx.Response(200,content=JPEG,headers={'X-Camera-Transport':'direct_udp',
                'X-Camera-Frame-Id':'2','X-Camera-Age-S':'0.01','X-Camera-Wait-S':'0.1'})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client=FastApiCameraClient('http://api',{'top_view':'TOP VIEW'},lambda *args:frames.append(args),
                                       lambda *args:None,lambda:None,client=http)
            assert await client.fetch_camera('top_view','TOP VIEW')
            assert frames[0][1].source_age_s < .08
    asyncio.run(run())


def test_slow_camera_does_not_block_another_direct_camera():
    async def run():
        reached=asyncio.Event()
        stop=asyncio.Event()
        count=[0]
        async def handler(request):
            if request.url.path=='/api/cameras':
                return httpx.Response(200,json=dict(rosbridge_connected=False,video_connected=True,
                    cameras={name:dict(transport='direct_udp') for name in ('TOP VIEW','ROBOT GRIPPER')}))
            if 'TOP' in request.url.path:
                await stop.wait()
            count[0]+=1
            await asyncio.sleep(.001)
            return httpx.Response(200,content=JPEG,headers={'X-Camera-Transport':'direct_udp',
                'X-Camera-Frame-Id':str(count[0]),'X-Camera-Age-S':'0'})
        def received(view,packet):
            if view=='robot_view' and count[0]>=3: reached.set()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client=FastApiCameraClient('http://api',{'top_view':'TOP VIEW','robot_view':'ROBOT GRIPPER'},
                                       received,lambda *args:None,lambda:None,client=http)
            task=asyncio.create_task(client.run())
            try:
                await asyncio.wait_for(reached.wait(),1.)
                assert not stop.is_set()
            finally:
                task.cancel()
                try: await task
                except asyncio.CancelledError: pass
    asyncio.run(run())
