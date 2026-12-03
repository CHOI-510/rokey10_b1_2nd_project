"""유선 직접 영상과 토픽 자동 복귀를 실제 카메라 없이 검증한다."""
import base64
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fast_api.integrations.direct_udp import JpegStreamParser, WiredUdpSource, pipeline_command
from fast_api.integrations.rosbridge import RosbridgeClient, RosbridgeSettings
from fast_api.integrations.wired_network import WiredLink, wired_link_from_addresses
from fast_api.services.camera_service import CameraService, CameraSettings, VIEWS

JPEG = b'\xff\xd8direct-frame\xff\xd9'


class NetworkTests(unittest.TestCase):
    def test_only_physical_linked_ethernet_is_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            addresses=[]
            for name,ip,physical,wireless,carrier in [
                ('docker0','172.17.0.1',False,False,'1'),
                ('wlo1','172.24.3.152',True,True,'1'),
                ('enp0','192.168.1.20',True,False,'1')]:
                path=root/name
                path.mkdir()
                (path/'carrier').write_text(carrier)
                if physical: (path/'device').mkdir()
                if wireless: (path/'wireless').mkdir()
                addresses.append(dict(ifname=name,addr_info=[dict(family='inet',scope='global',local=ip)]))
            self.assertEqual(wired_link_from_addresses(addresses,sys_root=root),WiredLink('enp0','192.168.1.20'))
            (root/'enp0'/'carrier').write_text('0')
            self.assertIsNone(wired_link_from_addresses(addresses,sys_root=root))

    def test_jpeg_pipe_boundaries_and_memory_limit(self):
        parser=JpegStreamParser()
        self.assertEqual(parser.feed(b'junk'+JPEG[:1]),[])
        self.assertEqual(parser.feed(JPEG[1:]+JPEG),[JPEG,JPEG])
        with patch('fast_api.integrations.direct_udp.MAX_JPEG',64):
            self.assertEqual(parser.feed(b'\xff\xd8'+b'x'*100),[])
            self.assertLessEqual(len(parser.buffer),64)
            self.assertEqual(parser.feed(JPEG),[JPEG])

    def test_receiver_binds_wired_address_and_does_not_share_ports(self):
        command=pipeline_command('192.168.1.20',5002)
        self.assertIn('address=192.168.1.20',command)
        self.assertIn('reuse=false',command)
        self.assertNotIn('videorate',command)
        self.assertFalse(any('max-rate=' in item for item in command))
        self.assertNotIn('video/x-raw,framerate=15/1',command)
        self.assertNotIn('ros2',command)


class CameraTransportTests(unittest.IsolatedAsyncioTestCase):
    def service(self,mode='auto'):
        bridge=RosbridgeClient(RosbridgeSettings())
        bridge.connected=True
        bridge._socket=SimpleNamespace(send=AsyncMock())
        direct=SimpleNamespace(link=WiredLink('enp0','192.168.1.20'),errors={},start=AsyncMock(),close=AsyncMock())
        settings=CameraSettings({camera:f'/camera/{view}/image_raw/compressed' for camera,view in VIEWS.items()},transport=mode)
        return bridge,CameraService(bridge,settings,direct_source=direct),direct

    async def test_wired_frame_unsubscribes_topic_and_link_loss_restores_it(self):
        bridge,service,direct=self.service()
        await service.start()
        try:
            self.assertEqual(len(bridge._subscriptions),3)
            for camera in VIEWS: service.receive_direct_frame(camera,JPEG)
            await service.sync_topic_subscriptions()
            self.assertEqual(len(bridge._subscriptions),0)
            self.assertTrue(all(service.selected_transport(camera)=='direct_udp' for camera in VIEWS))
            first_id=service.get_frame_info('TOP VIEW')[1]
            direct.link=None
            service._clear_direct()
            await service.sync_topic_subscriptions()
            self.assertEqual(len(bridge._subscriptions),3)
            service.receive_frame('TOP VIEW',dict(format='jpeg',data=base64.b64encode(JPEG).decode()))
            self.assertEqual(service.get_frame('TOP VIEW'),JPEG)
            self.assertNotEqual(first_id,service.get_frame_info('TOP VIEW')[1])
            self.assertEqual(service.selected_transport('TOP VIEW'),'ros_topic')
        finally: await service.close()

    async def test_direct_camera_does_not_require_control_rosbridge(self):
        bridge,service,direct=self.service()
        await service.start()
        try:
            service.receive_direct_frame('ROBOT GRIPPER',JPEG)
            bridge.connected=False
            service._clear_topics()
            self.assertEqual(service.get_frame('ROBOT GRIPPER'),JPEG)
            self.assertTrue(service.get_status()['video_connected'])
            self.assertFalse(service.get_status()['rosbridge_connected'])
        finally: await service.close()

    async def test_wire_present_without_direct_stream_keeps_topic(self):
        bridge,service,direct=self.service()
        await service.start()
        try:
            self.assertEqual(len(bridge._subscriptions),3)
            self.assertEqual(service.selected_transport('TOP VIEW'),'ros_topic')
            service.receive_frame('TOP VIEW',dict(format='jpeg',data=base64.b64encode(JPEG).decode()))
            self.assertEqual(service.get_frame('TOP VIEW'),JPEG)
        finally: await service.close()

    async def test_direct_receiver_processes_stop_on_unplug(self):
        links=[WiredLink('enp0','192.168.1.20'),None]
        made=[]
        class Receiver:
            def __init__(self,*args):
                self.closed=False
                made.append(self)
            async def start(self): pass
            async def close(self): self.closed=True
        source=WiredUdpSource({camera:5000+i for i,camera in enumerate(VIEWS)},Mock(),Mock(),
                               probe=lambda _:links.pop(0),receiver_factory=Receiver)
        with patch('fast_api.integrations.direct_udp.shutil.which',return_value='/usr/bin/gst-launch-1.0'):
            await source.refresh()
            self.assertEqual(len(made),3)
            await source.refresh()
            self.assertTrue(all(receiver.closed for receiver in made))
            self.assertIsNone(source.link)

    async def test_expired_or_failed_direct_stream_returns_to_topic(self):
        import time
        bridge,service,direct=self.service()
        await service.start()
        try:
            service.receive_direct_frame('TOP VIEW',JPEG)
            await service.sync_topic_subscriptions()
            self.assertEqual(len(bridge._subscriptions),2)
            service._direct_frames['TOP VIEW']=(JPEG,time.monotonic()-10.)
            await service.sync_topic_subscriptions()
            self.assertEqual(len(bridge._subscriptions),3)
            self.assertEqual(service.selected_transport('TOP VIEW'),'ros_topic')
            service.receive_direct_frame('TOP VIEW',JPEG)
            direct.errors['TOP VIEW']='포트 수신 오류'
            await service.sync_topic_subscriptions()
            self.assertEqual(len(bridge._subscriptions),3)
        finally: await service.close()

    async def test_waiter_receives_new_direct_frame_immediately(self):
        import asyncio
        bridge,service,direct=self.service()
        await service.start()
        try:
            service.receive_direct_frame('TOP VIEW',JPEG)
            first_id=service.get_frame_info('TOP VIEW')[1]
            waiting=asyncio.create_task(service.wait_frame_info('TOP VIEW',first_id,.5))
            await asyncio.sleep(0)
            self.assertFalse(waiting.done())
            service.receive_direct_frame('TOP VIEW',JPEG)
            frame=await asyncio.wait_for(waiting,.5)
            self.assertNotEqual(frame[1],first_id)
            self.assertIsNone(await service.wait_frame_info('TOP VIEW',frame[1],.01))
            self.assertIsNone(service.get_status()['cameras']['TOP VIEW']['fps_limit'])
        finally: await service.close()
