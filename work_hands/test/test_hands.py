import os

import cv2
import numpy as np
import pytest
import yaml
from work_common.config import Config
from work_common.openai_client import LlmUnavailable
from work_hands.hand_point import Hand, TableMap, check_hand, find_hand, load_table_maps

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def jpeg(w=640, h=480):
    return cv2.imencode('.jpg', np.full((h, w, 3), 128, np.uint8))[1].tobytes()


class Det:
    ready = True

    def __init__(self, hand):
        self.hand = hand

    def detect(self, _bgr):
        return self.hand


class Ask:
    def __init__(self, ready=True, fail=False):
        self.ready, self.fail, self.calls = ready, fail, 0

    def palm_open(self, _jpeg):
        self.calls += 1
        if self.fail:
            raise LlmUnavailable('fake')
        return self.ready, '이유'


def test_config_is_valid():
    with open(os.path.join(ROOT, 'config', 'hands.yaml'), encoding='utf-8') as f:
        c = yaml.safe_load(f)
    assert 0 < c['min_confidence'] <= 1 and isinstance(c['llm_confirm'], bool)


def test_no_hand_is_not_an_error():
    r = find_hand(jpeg(), Det(None), 0.6)
    assert not r.found and r.reason


def test_low_confidence_is_not_found():
    r = find_hand(jpeg(), Det(Hand(100, 100, True, 0.3)), 0.6)
    assert not r.found and r.confidence == pytest.approx(0.3)


def test_found_without_calibration_has_no_point():
    r = find_hand(jpeg(), Det(Hand(100, 200, True, 0.9)), 0.6)
    assert r.found and r.palm_open and r.pixel_uv == (100, 200) and r.point_mm is None


def test_table_map_gives_table_height():
    H = [[2.0, 0, 10], [0, 2.0, -5], [0, 0, 1]]
    r = find_hand(jpeg(), Det(Hand(100, 200, True, 0.9)), 0.6, TableMap(H, 12.5))
    assert list(r.point_mm) == pytest.approx([210.0, 395.0, 12.5])


@pytest.mark.parametrize('hand', [
    Hand(700, 10, True, 0.9), Hand(-1, 10, True, 0.9), Hand(10, 10, True, 1.5), Hand(float('nan'), 10, True, 0.9),
    Hand(10, 10, 'yes', 0.9), Hand(True, 10, True, 0.9), (10, 10, True, 0.9)])
def test_bad_detector_output_is_rejected(hand):
    with pytest.raises(ValueError):
        check_hand(hand, 640, 480)


def test_bad_photo_is_rejected():
    with pytest.raises(ValueError):
        find_hand(b'not jpeg', Det(None), 0.6)


def test_confirm_only_when_palm_open():
    ask = Ask(ready=False)
    assert not find_hand(jpeg(), Det(Hand(10, 10, True, 0.9)), 0.6, confirm=ask).palm_open      # GPT 가 아니라면 아님
    assert not find_hand(jpeg(), Det(Hand(10, 10, False, 0.9)), 0.6, confirm=ask).palm_open
    assert ask.calls == 1                                                                      # 주먹이면 묻지 않음
    with pytest.raises(LlmUnavailable):
        find_hand(jpeg(), Det(Hand(10, 10, True, 0.9)), 0.6, confirm=Ask(fail=True))


def test_table_maps_follow_cameras_yaml(tmp_path):
    cfg = Config()
    (tmp_path / 'calib').mkdir()
    for name in os.listdir(cfg.dir):
        if name.endswith('.yaml'):
            with open(os.path.join(cfg.dir, name), encoding='utf-8') as f:
                (tmp_path / name).write_text(f.read(), encoding='utf-8')
    cams = yaml.safe_load((tmp_path / 'cameras.yaml').read_text(encoding='utf-8'))
    cams['cameras']['top_view']['table_z_mm'] = 5.0
    (tmp_path / 'cameras.yaml').write_text(yaml.safe_dump(cams, allow_unicode=True), encoding='utf-8')
    assert load_table_maps(Config(str(tmp_path))) == {}                     # 보정 파일 없음 -> 좌표 없이
    (tmp_path / 'calib' / 'top_view_homography.yaml').write_text('H: [[1,0,0],[0,1,0],[0,0,1]]\n')
    maps = load_table_maps(Config(str(tmp_path)))
    assert list(maps) == ['top_view'] and list(maps['top_view'].point(3, 4)) == [3, 4, 5.0]


def test_template_detector_is_not_ready():
    from work_hands.hand_detector import HandDetector
    assert HandDetector().ready is False
