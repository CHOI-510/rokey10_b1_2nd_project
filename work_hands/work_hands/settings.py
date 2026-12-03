"""손 검출기 자체 설정. 관제 토픽/rosbridge/OpenAI 설정은 FastAPI와 UI가 관리한다."""
import argparse
from dataclasses import dataclass
import math
import os
from pathlib import Path
from urllib.parse import urlparse

import yaml

CAMERA_NAMES = {'top_view': 'TOP VIEW', 'side_view': 'SIDE VIEW', 'robot_view': 'ROBOT GRIPPER'}


@dataclass
class StreamSettings:
    cameras: dict
    detector: dict
    fastapi_url: str = 'http://127.0.0.1:8000'
    max_fps: float = 45.
    camera_fps: float = 15.
    timeout_s: float = 3.
    request_timeout_s: float = 1.5
    max_skew_s: float = .5
    min_confidence: float = .6
    target_hand: str = 'Any'
    mirrored_views: tuple = ()
    show_preview: bool = True


def load_settings(argv=None):
    parser = argparse.ArgumentParser(description='FastAPI 카메라 공유를 활용한 OpenCV/MediaPipe 손 검출')
    parser.add_argument('--ros-args', action='store_true', help='기존 -p 형식만 호환하며 ROS에 직접 연결하지 않음')
    parser.add_argument('-p', '--param', action='append', default=[])
    args = parser.parse_args(argv)
    path = Path(__file__).resolve().parents[1]/'config'/'hands.yaml'
    if not path.is_file():
        from ament_index_python.packages import get_package_share_directory
        path = Path(get_package_share_directory('work_hands'))/'config'/'hands.yaml'
    with path.open(encoding='utf-8') as f:
        config = yaml.safe_load(f)
    stream = config.get('stream', {})
    defaults = dict(fastapi_url=os.getenv('FASTAPI_URL', 'http://127.0.0.1:8000'),
                    view_ids=stream.get('views', list(CAMERA_NAMES)), view_id='',
                    max_fps=stream.get('max_fps', 45.), camera_fps=stream.get('camera_fps', 15.),
                    frame_timeout_s=stream.get('frame_timeout_s', 3.), request_timeout_s=1.5,
                    max_skew_s=stream.get('max_skew_s', .5), min_confidence=config['min_confidence'],
                    target_hand=stream.get('target_hand', 'Any'), mirrored_views=stream.get('mirrored_views', []),
                    show_preview=True, **config['detector'])
    values = dict(defaults)
    seen = set()
    for item in args.param:
        key, sep, raw = item.partition(':=')
        if key in ('rosbridge_url', 'camera_mode', 'topic_format', 'llm_enabled', 'audio_mode'):
            parser.error(f'{key}는 work_hands에서 관리하지 않습니다. FastAPI/UI 쪽 설정을 사용하세요')
        if not sep or key not in defaults or key in seen:
            parser.error(f'잘못된 파라미터: {key}')
        values[key] = yaml.safe_load(raw)
        seen.add(key)
    views = [values['view_id']] if values['view_id'] else values['view_ids']
    if not isinstance(views, list) or not views or any(not isinstance(v, str) or v not in CAMERA_NAMES for v in views) or len(set(views)) != len(views):
        parser.error('view_ids는 top_view/side_view/robot_view 중 중복 없는 목록이어야 함')
    if not isinstance(values['mirrored_views'], list) or any(v not in CAMERA_NAMES for v in values['mirrored_views']):
        parser.error('mirrored_views의 카메라 이름을 확인하세요')
    parsed = urlparse(str(values['fastapi_url']))
    if parsed.scheme not in ('http', 'https') or not parsed.netloc or parsed.query or parsed.fragment:
        parser.error('fastapi_url은 http:// 또는 https:// 서버 주소여야 함')
    for key in ('max_fps', 'camera_fps', 'frame_timeout_s', 'request_timeout_s', 'max_skew_s'):
        value = values[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            parser.error(f'{key}는 유한한 양수여야 함')
    for key in ('show_preview', 'input_is_mirrored'):
        if not isinstance(values[key], bool):
            parser.error(f'{key}는 true/false여야 함')
    for key in ('min_confidence', 'min_detection_confidence'):
        value = values[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            parser.error(f'{key}는 0~1이어야 함')
    if isinstance(values['num_hands'], bool) or not isinstance(values['num_hands'], int) or values['num_hands'] <= 0:
        parser.error('num_hands는 양의 정수여야 함')
    return StreamSettings(cameras={view: CAMERA_NAMES[view] for view in views},
                          detector={key: values[key] for key in config['detector']},
                          fastapi_url=values['fastapi_url'], max_fps=values['max_fps'], camera_fps=values['camera_fps'],
                          timeout_s=values['frame_timeout_s'], request_timeout_s=values['request_timeout_s'],
                          max_skew_s=values['max_skew_s'], min_confidence=values['min_confidence'],
                          target_hand=values['target_hand'], mirrored_views=tuple(values['mirrored_views']),
                          show_preview=values['show_preview'])
