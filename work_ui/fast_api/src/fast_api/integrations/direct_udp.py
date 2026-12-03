"""기존 H.264/RTP 송신을 유선 IPv4로 직접 수신한다. ROS 토픽을 만들지 않는다."""
import asyncio
import ipaddress
import logging
import shutil

from fast_api.integrations.wired_network import detect_wired_link

logger = logging.getLogger(__name__)
MAX_JPEG = 2 * 1024 * 1024


class JpegStreamParser:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        frames = []
        while self.buffer:
            start = self.buffer.find(b'\xff\xd8')
            if start < 0:
                self.buffer[:] = self.buffer[-1:]
                break
            if start:
                del self.buffer[:start]
            end = self.buffer.find(b'\xff\xd9', 2)
            if end < 0:
                if len(self.buffer) > MAX_JPEG:
                    del self.buffer[:-1]
                break
            end += 2
            if end <= MAX_JPEG:
                frames.append(bytes(self.buffer[:end]))
            del self.buffer[:end]
        return frames


def pipeline_command(address, port):
    address = str(ipaddress.IPv4Address(address))
    if not 1 <= int(port) <= 65535:
        raise ValueError('UDP 포트 설정 오류')
    return ['gst-launch-1.0', '-q', 'udpsrc', f'address={address}', f'port={int(port)}',
            'reuse=false', 'auto-multicast=false', 'buffer-size=2097152',
            'caps=application/x-rtp,media=video,clock-rate=90000,encoding-name=H264,payload=96',
            '!', 'rtpjitterbuffer', 'latency=60', 'drop-on-latency=true',
            '!', 'rtph264depay', 'wait-for-keyframe=true',
            '!', 'avdec_h264', 'output-corrupt=false', 'max-threads=1',
            '!', 'videoconvert',
            '!', 'video/x-raw,format=I420', '!', 'jpegenc', 'quality=80',
            '!', 'fdsink', 'fd=1', 'sync=false']


class UdpReceiver:
    def __init__(self, address, port, on_frame, on_error):
        self.command = pipeline_command(address, port)
        self.on_frame, self.on_error = on_frame, on_error
        self.task = None

    async def start(self):
        self.task = asyncio.create_task(self.run())

    async def run(self):
        while True:
            process, stderr_task = None, None
            error_text = bytearray()
            try:
                process = await asyncio.create_subprocess_exec(*self.command, stdout=asyncio.subprocess.PIPE,
                                                               stderr=asyncio.subprocess.PIPE)
                async def read_errors():
                    while chunk := await process.stderr.read(4096):
                        error_text.extend(chunk)
                        del error_text[:-1000]
                stderr_task = asyncio.create_task(read_errors())
                parser = JpegStreamParser()
                while chunk := await process.stdout.read(65536):
                    for jpeg in parser.feed(chunk):
                        self.on_frame(jpeg)
                await process.wait()
                await stderr_task
                self.on_error(error_text.decode(errors='replace')[-500:] or 'UDP 수신 프로세스 종료')
            except asyncio.CancelledError:
                raise
            except (OSError, ValueError) as exc:
                self.on_error(str(exc)[:500])
            finally:
                if process is not None and process.returncode is None:
                    try:
                        process.terminate()
                    except ProcessLookupError:
                        pass
                    try:
                        await asyncio.wait_for(process.wait(), 2)
                    except asyncio.TimeoutError:
                        process.kill()
                        await process.wait()
                if stderr_task is not None:
                    stderr_task.cancel()
                    try:
                        await stderr_task
                    except asyncio.CancelledError:
                        pass
            await asyncio.sleep(2.)

    async def close(self):
        if self.task is not None:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
            self.task = None


class WiredUdpSource:
    def __init__(self, ports, on_frame, on_link_change, interface='', probe=detect_wired_link, receiver_factory=UdpReceiver):
        self.ports = ports
        self.on_frame, self.on_link_change = on_frame, on_link_change
        self.interface, self.probe, self.receiver_factory = interface, probe, receiver_factory
        self.link = None
        self.errors = {}
        self.receivers = []
        self.task = None

    async def start(self):
        self.task = asyncio.create_task(self.run())

    def error(self, camera, message):
        if self.errors.get(camera) != message:
            logger.warning('%s 직접 UDP 수신: %s', camera, message)
        self.errors[camera] = message

    async def refresh(self):
        network_error = None
        try:
            link = await asyncio.to_thread(self.probe, self.interface)
            self.errors.pop('network', None)
        except (OSError, ValueError, RuntimeError) as exc:
            network_error = str(exc)[:300]
            self.errors['network'] = network_error
            link = None
        if link == self.link:
            return
        await self.stop_receivers()
        self.link = link
        self.errors.clear()
        if network_error:
            self.errors['network'] = network_error
        self.on_link_change()
        if link is None:
            return
        if shutil.which('gst-launch-1.0') is None:
            self.errors['decoder'] = 'gst-launch-1.0 없음. GStreamer 설치 필요'
            return
        logger.info('유선 UDP 수신 후보: %s (%s)', link.interface, link.address)
        for camera, port in self.ports.items():
            def received(jpeg, camera=camera):
                self.errors.pop(camera, None)
                self.on_frame(camera, jpeg)
            receiver = self.receiver_factory(link.address, port, received,
                                               lambda message, camera=camera: self.error(camera, message))
            self.receivers.append(receiver)
            await receiver.start()

    async def run(self):
        try:
            while True:
                await self.refresh()
                await asyncio.sleep(1.)
        finally:
            await self.stop_receivers()
            self.link = None
            self.on_link_change()

    async def stop_receivers(self):
        for receiver in self.receivers:
            await receiver.close()
        self.receivers.clear()

    async def close(self):
        if self.task is not None:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
            self.task = None
        await self.stop_receivers()
        self.link = None
        self.on_link_change()
