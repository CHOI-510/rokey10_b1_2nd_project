"""기존 FastAPI의 최신 JPEG를 조회한다. ROS나 UDP 수신기를 추가하지 않는다."""
import math
import time
from http.client import HTTPException
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import cv2
import numpy as np

CAMERAS = {'side_view': 'SIDE VIEW', 'robot_view': 'ROBOT GRIPPER'}
MAX_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class CameraFrame:
    view: str
    image: object = None
    captured_at: float = 0.
    status: str = 'unavailable'
    reason: str = ''


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CameraClient:
    def __init__(self, url, timeout_s=.4, max_age_s=1.5):
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.query or parsed.fragment:
            raise ValueError('fastapi_url은 쿼리 없는 HTTP(S) 주소여야 합니다')
        self.url = url.rstrip('/')
        self.timeout_s = timeout_s
        self.max_age_s = max_age_s

    def fetch(self, view):
        started = time.monotonic()
        try:
            # 환경변수 프록시를 통하지 않고 명시한 기존 영상 서버에만 연결한다.
            opener = build_opener(ProxyHandler({}), NoRedirect())
            request = Request(f'{self.url}/api/cameras/{quote(CAMERAS[view], safe="")}/frame',
                              headers={'Cache-Control': 'no-cache'})
            with opener.open(request, timeout=self.timeout_s) as response:
                if response.status != 200 or response.headers.get_content_type() != 'image/jpeg':
                    raise ValueError('정상 JPEG 응답이 아닙니다')
                age = float(response.headers.get('X-Camera-Age-S', 'nan'))
                if not math.isfinite(age) or age < 0:
                    raise ValueError('프레임 유효 시간 정보가 없습니다')
                chunks, size = [], 0
                while True:
                    if time.monotonic()-started > self.timeout_s:
                        raise TimeoutError('영상 조회 시간 초과')
                    chunk = response.read(min(65536, MAX_BYTES+1-size))
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ValueError('영상 크기 제한 초과')
                    chunks.append(chunk)
                jpeg = b''.join(chunks)
            if age+time.monotonic()-started > self.max_age_s:
                return CameraFrame(view, status='stale', reason='오래된 영상')
            if not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9'):
                raise ValueError('손상된 JPEG')
            image = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8),
                                 cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
            if image is None:
                raise ValueError('JPEG 디코딩 실패')
            return CameraFrame(view, image, started-age, 'ok')
        except (HTTPError, URLError, HTTPException, OSError, ValueError, cv2.error) as error:
            return CameraFrame(view, reason=str(error)[:160])
