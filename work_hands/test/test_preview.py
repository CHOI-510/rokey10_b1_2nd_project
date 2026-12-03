import cv2
import numpy as np
import pytest

from work_hands.hand_point import Hand
from work_hands.preview import PreviewWindow, draw_hand


def test_detection_overlay():
    frame = np.zeros((100, 100, 3), np.uint8)
    points = np.array([(10 + i * 3, 10 + i * 3) for i in range(21)])
    draw_hand(frame, Hand(40., 40., True, .9), points)
    assert frame.any()
    assert frame[40, 40].any()


def test_preview_displays_waiting_and_video(monkeypatch):
    monkeypatch.setenv('DISPLAY', ':0')
    images = []
    monkeypatch.setattr(cv2, 'namedWindow', lambda *args: None)
    monkeypatch.setattr(cv2, 'imshow', lambda title, image: images.append(image.copy()))
    monkeypatch.setattr(cv2, 'waitKey', lambda _: ord('q'))
    monkeypatch.setattr(cv2, 'destroyWindow', lambda _: None)
    preview = PreviewWindow()
    preview.status('robot_view', 'waiting')
    assert images[0].any()
    frame = np.full((100, 100, 3), 127, np.uint8)
    preview.show(frame)
    assert np.array_equal(images[-1], frame)
    with pytest.raises(KeyboardInterrupt):
        preview.poll()
    preview.close()
    assert not preview.opened


def test_no_display_disables_window(monkeypatch):
    monkeypatch.delenv('DISPLAY', raising=False)
    monkeypatch.delenv('WAYLAND_DISPLAY', raising=False)
    preview = PreviewWindow()
    assert not preview.enabled and preview.reason
