"""임의의 루프백 포트에서 실제 H.264/RTP → JPEG 디코딩을 검증한다."""
import asyncio
import shutil
import socket
import unittest

from fast_api.integrations.direct_udp import UdpReceiver


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('gst-launch-1.0'),'FFmpeg/GStreamer 없음')
class DirectUdpRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_h264_rtp_decodes_to_jpeg_without_ros(self):
        ready=asyncio.Event()
        frames,errors=[],[]
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        def received(jpeg):
            frames.append(jpeg)
            ready.set()
        receiver=UdpReceiver('127.0.0.1',port,received,errors.append)
        sender=None
        await receiver.start()
        try:
            sender=await asyncio.create_subprocess_exec('ffmpeg','-hide_banner','-loglevel','error',
                '-re','-f','lavfi','-i','color=c=blue:s=160x120:r=60','-frames:v','60',
                '-threads','1','-filter_threads','1',
                '-pix_fmt','yuv420p','-c:v','libx264','-preset','ultrafast','-tune','zerolatency',
                '-g','1','-x264-params','repeat-headers=1','-an','-f','rtp','-payload_type','96',
                f'rtp://127.0.0.1:{port}?pkt_size=1200',stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE)
            try:
                await asyncio.wait_for(ready.wait(),6.)
            except asyncio.TimeoutError:
                if sender.returncode is not None:
                    _,failed=await sender.communicate()
                    self.fail(f'수신 실패: decoder={errors}, sender={failed.decode()}')
                raise
            _,stderr=await asyncio.wait_for(sender.communicate(),4.)
            self.assertEqual(sender.returncode,0,stderr.decode())
            self.assertTrue(frames[0].startswith(b'\xff\xd8') and frames[0].endswith(b'\xff\xd9'))
            await asyncio.sleep(.15)
            self.assertGreater(len(frames[0]),100)
            self.assertGreater(len(frames),20,'직접 입력이 15FPS로 제한됨')
        finally:
            if sender is not None and sender.returncode is None:
                sender.terminate()
                await sender.wait()
            await receiver.close()
