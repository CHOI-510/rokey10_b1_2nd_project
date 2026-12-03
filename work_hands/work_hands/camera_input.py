"""rosbridge CompressedImage 검증 및 카메라별 최신 프레임 캐시."""
import base64
import binascii
from dataclasses import dataclass
import math
import time


MAX_IMAGE_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class CameraFrame:
    view: str
    jpeg: bytes
    stamp: dict
    frame_id: str
    received_at: float
    captured_at: float
    valid_until: float
    source_age_s: float = 0.
    source_error: str = ''
    transport: str = 'ros_topic'


def parse_frame(view, message, timeout_s, now=None, wall_now=None, allow_stale_preview=False):
    now = time.monotonic() if now is None else now
    wall_now = time.time() if wall_now is None else wall_now
    fmt, data = str(message.get('format', '')).lower(), message.get('data')
    if not any(kind in fmt for kind in ('jpeg', 'jpg')):
        raise ValueError('JPEG CompressedImage 만 지원')
    if not isinstance(data, str) or len(data) > (MAX_IMAGE_BYTES + 2) // 3 * 4:
        raise ValueError('base64 영상 크기/형식 오류')
    try:
        jpeg = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError('base64 영상 해독 실패') from exc
    if len(jpeg) > MAX_IMAGE_BYTES or not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9'):
        raise ValueError('JPEG 영상 형식 오류')
    header = message.get('header') or {}
    stamp = header.get('stamp') or {}
    sec, nanosec = stamp.get('sec', stamp.get('secs', 0)), stamp.get('nanosec', stamp.get('nsecs', 0))
    if isinstance(sec, bool) or not isinstance(sec, int) or isinstance(nanosec, bool) or not isinstance(nanosec, int) or not 0 <= nanosec < 1_000_000_000:
        raise ValueError('촬영 시각 형식 오류')
    source_time = sec + nanosec / 1e9
    age = wall_now - source_time if source_time else 0.
    source_error = ''
    if not math.isfinite(age) or abs(age) > timeout_s:
        source_error = f'촬영 시각 만료 또는 카메라와 시계 불일치 (age={age:.2f}s)'
        if not allow_stale_preview:
            raise ValueError(source_error)
    captured_at = now - max(0., age)
    return CameraFrame(view, jpeg, dict(sec=sec, nanosec=nanosec), str(header.get('frame_id', '')),
                       now, captured_at, min(now, captured_at) + timeout_s, age, source_error)
