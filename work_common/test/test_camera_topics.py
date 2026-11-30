import pytest
from work_common.camera_topics import camera_topics
from work_common.config import Config

CAMS = Config().cameras


def test_real_and_raw_topic_use_the_same_vision_topics():
    for mode in ('real', 'topic'):
        c = camera_topics(CAMS, mode)['robot_view']
        assert (c['color'], c['transport']) == ('/camera/robot_view/image_raw', 'raw')
        assert c['depth'] == '/camera/robot_depth/image_raw'
    assert camera_topics(CAMS, 'real')['top_view']['preview'][1] == 'compressed'
    assert camera_topics(CAMS, 'topic')['top_view']['preview'] == ('/camera/top_view/image_raw', 'raw')


def test_compressed_topic_keeps_depth():
    c = camera_topics(CAMS, 'topic', 'compressed')['robot_view']
    assert c['transport'] == 'compressed' and c['color'].endswith('/compressed')
    assert c['depth'] == '/camera/robot_depth/image_raw/compressedDepth'
    assert c['preview'] == (c['color'], 'compressed')


def test_udp_is_separate_and_has_no_depth():
    for view, c in camera_topics(CAMS, 'udp', 'compressed').items():
        assert c['color'] == f'/camera_udp/{view}/image_raw' and c['transport'] == 'raw'
        assert c['depth'] is None and c['camera_info'] is None and c['preview'][0].startswith('/camera_udp/')
    assert CAMS['robot_view']['depth']               # 원래 설정은 바뀌지 않는다
    assert set(Config().load('cameras')['udp']['views']) == set(CAMS)


@pytest.mark.parametrize('mode, fmt', [('usb', 'raw'), ('topic', 'jpeg')])
def test_bad_values(mode, fmt):
    with pytest.raises(ValueError):
        camera_topics(CAMS, mode, fmt)


def test_vision_timeout_covers_udp_wait():
    cfg = Config()
    cams = cfg.load('cameras')
    assert cfg.control['timeouts_s']['service'] > cams['udp']['settle_s'] + cams['frame_timeout_s'] + 2.0
