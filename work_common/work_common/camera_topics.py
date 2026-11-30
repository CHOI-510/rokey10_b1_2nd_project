# STATUS: COMMON | 관제 | 카메라 모드별 토픽
"""camera_mode 에 따라 비전과 관제 모니터가 구독할 토픽을 정한다. 둘은 같은 영상을 본다.
  real : 이 PC 에 연결된 카메라 (launch 가 cobot_camera 실행). 비전은 raw, 관제 모니터는 compressed
  topic: 다른 PC 나 따로 실행한 cobot_camera 의 ROS 토픽 (topic_format 으로 raw / compressed 선택)
  udp  : 다른 PC 의 H.264 UDP (launch 가 udp_camera 실행). 컬러만 있고 Depth 와 촬영 시각이 없다
udp 는 토픽 이름을 나눠서, 같은 도메인에 원본 토픽이 있어도 섞이지 않게 한다."""

CAMERA_MODES = ('real', 'udp', 'topic')
TOPIC_FORMATS = ('raw', 'compressed')


def udp_topic(view):
    return f'/camera_udp/{view}/image_raw'


def camera_topics(cameras, mode, topic_format='raw'):
    """cameras.yaml 의 cameras 를 복사해서 실제로 구독할 토픽으로 바꾼다.
    transport: 비전이 받을 형식, preview: 관제 모니터가 받을 (토픽, 형식)"""
    if mode not in CAMERA_MODES or topic_format not in TOPIC_FORMATS:
        raise ValueError(f'camera_mode={mode!r} {CAMERA_MODES}, topic_format={topic_format!r} {TOPIC_FORMATS}')
    out = {}
    for view, c in cameras.items():
        c = dict(c, transport='raw')
        if mode == 'udp':
            c.update(color=udp_topic(view), compressed=udp_topic(view) + '/compressed', depth=None, camera_info=None)
        if mode == 'topic' and topic_format == 'compressed':
            c.update(transport='compressed', color=c['compressed'],
                     depth=c['depth'] + '/compressedDepth' if c.get('depth') else None)
        raw_preview = mode == 'topic' and topic_format == 'raw'
        c['preview'] = (c['color'], 'raw') if raw_preview else (c['compressed'], 'compressed')
        out[view] = c
    return out
