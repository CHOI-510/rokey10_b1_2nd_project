"""패키지에 포함된 카메라 기본 설정을 읽는다. 명시적인 운영 환경변수는 유지한다."""
from importlib.resources import files
import os


def load_camera_defaults():
    config = files('fast_api').joinpath('config', 'camera-transport.env')
    for raw in config.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        name, separator, value = line.partition('=')
        name, value = name.strip(), value.strip()
        if not separator or name != 'CAMERA_TRANSPORT' or value not in ('auto', 'topic', 'direct'):
            raise ValueError('패키지 카메라 기본 설정 형식 오류')
        os.environ.setdefault(name, value)
