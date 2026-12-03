"""모델/카메라 없이 검출 결과 변환과 실패 경로를 검증한다."""
import sys
from types import SimpleNamespace as NS

import numpy as np
import pytest

from work_hands.hand_detector import HandDetector


def landmarks(scale=1.0, folded=False):
    points = [(0.5, 0.9)] * 21
    for mcp, pip, tip, x in ((5, 6, 8, .35), (9, 10, 12, .45), (13, 14, 16, .55), (17, 18, 20, .65)):
        points[mcp] = (x, .65)
        points[pip] = (x, .45)
        points[tip] = (x, .75 if folded else .2)
    return [NS(x=x * scale, y=y * scale) for x, y in points]


@pytest.fixture
def backend(monkeypatch, tmp_path):
    result = NS(hand_landmarks=[], handedness=[])
    calls = NS(image=None, options=None, closed=False)
    def detect(image):
        calls.image = image
        return result
    def create(options):
        calls.options = options
        return NS(detect=detect, close=lambda: setattr(calls, 'closed', True))
    mp = NS(tasks=NS(BaseOptions=lambda **kw: NS(**kw), vision=NS(
        HandLandmarkerOptions=lambda **kw: NS(**kw), RunningMode=NS(IMAGE='IMAGE'),
        HandLandmarker=NS(create_from_options=create))),
        Image=lambda **kw: NS(**kw), ImageFormat=NS(SRGB='SRGB'))
    monkeypatch.setitem(sys.modules, 'mediapipe', mp)
    model = tmp_path / 'hand.task'
    model.touch()
    detector = HandDetector(str(model))
    assert detector.ready
    yield detector, result, calls
    detector.close()


def test_missing_dependency(monkeypatch):
    monkeypatch.setitem(sys.modules, 'mediapipe', None)
    detector = HandDetector()
    assert not detector.ready and 'MediaPipe' in detector.reason


def test_missing_model(backend, monkeypatch):
    monkeypatch.delenv('WORK_HAND_MODEL', raising=False)
    detector = HandDetector('/no/such/hand.task')
    assert not detector.ready and 'WORK_HAND_MODEL' in detector.reason


def test_no_hand_and_bgr_to_rgb(backend):
    detector, _, calls = backend
    bgr = np.full((100, 200, 3), (10, 20, 30), dtype=np.uint8)
    assert detector.detect(bgr) is None
    assert calls.image.data[0, 0].tolist() == [30, 20, 10]
    assert calls.options.running_mode == 'IMAGE'


@pytest.mark.parametrize('folded', [False, True])
def test_largest_hand_center_and_pose(backend, folded):
    detector, result, _ = backend
    result.hand_landmarks = [landmarks(.5), landmarks(folded=folded)]
    result.handedness = [[NS(score=.99)], [NS(score=.85)]]
    hand = detector.detect(np.zeros((100, 200, 3), dtype=np.uint8))
    assert (hand.u, hand.v) == pytest.approx((100, 70))
    assert hand.palm_open is (not folded)
    assert hand.confidence == .85


@pytest.mark.parametrize('image', [None, np.zeros((0, 2, 3), np.uint8), np.zeros((10, 10)), np.zeros((10, 10, 4), np.uint8)])
def test_invalid_image(backend, image):
    with pytest.raises(ValueError, match='BGR'):
        backend[0].detect(image)


def test_outside_image_is_ignored(backend):
    detector, result, _ = backend
    result.hand_landmarks = [[NS(x=2., y=2.)] * 21]
    result.handedness = [[NS(score=.9)]]
    assert detector.detect(np.zeros((100, 200, 3), np.uint8)) is None


def test_close_is_idempotent(backend):
    detector, _, calls = backend
    detector.close()
    detector.close()
    assert calls.closed and not detector.ready
    with pytest.raises(ValueError):
        detector.detect(np.zeros((10, 10, 3), np.uint8))


@pytest.mark.parametrize('mirrored, expected', [(False, ['Left', 'Right']), (True, ['Right', 'Left'])])
def test_both_hands_and_subject_handedness(backend, mirrored, expected):
    detector, result, calls = backend
    detector.input_is_mirrored = mirrored
    result.hand_landmarks = [landmarks(), landmarks(.5)]
    result.handedness = [[NS(score=.9, category_name='Left')], [NS(score=.8, category_name='Right')]]
    hands = detector.detect_all(np.zeros((100, 200, 3), np.uint8))
    assert calls.options.num_hands == 2
    assert len(hands) == 2
    assert [h.handedness for h in hands] == expected
    assert [h.confidence for h in hands] == [.9, .8]
    assert hands[0].landmarks.shape == (21, 2)
    assert hands[0].landmarks[0].tolist() == [100., 90.]
    assert hands[1].landmarks[0].tolist() == [50., 45.]
    # 단일 손 서비스는 기존대로 가장 큰 손 하나를 준다.
    primary = detector.detect(np.zeros((100, 200, 3), np.uint8))
    assert primary.handedness == expected[0]
    assert np.array_equal(detector.last_landmarks, primary.landmarks)


def test_unknown_handedness_is_not_guessed(backend):
    detector, result, _ = backend
    result.hand_landmarks = [landmarks()]
    result.handedness = [[NS(score=.9, category_name='Other')]]
    assert detector.detect_all(np.zeros((100, 200, 3), np.uint8))[0].handedness == 'Unknown'
    result.hand_landmarks = []
    result.handedness = []
    assert detector.detect_all(np.zeros((100, 200, 3), np.uint8)) == []
