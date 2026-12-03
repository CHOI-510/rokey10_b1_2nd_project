from types import SimpleNamespace as NS

import cv2
import numpy as np
import pytest

from work_hands.stream import LatestFrame, decode_frame


@pytest.mark.parametrize('encoding', ['bgr8', 'rgb8'])
def test_raw_with_row_padding(encoding):
    msg = NS(encoding=encoding, height=2, width=1, step=4,
             data=bytes([10, 20, 30, 255, 40, 50, 60, 255]))
    image = decode_frame(msg)
    expected = [[10, 20, 30], [40, 50, 60]]
    if encoding == 'rgb8':
        expected = [row[::-1] for row in expected]
    assert image[:, 0].tolist() == expected


@pytest.mark.parametrize('changes', [dict(encoding='16UC1'), dict(step=2), dict(data=b''), dict(width=0)])
def test_invalid_raw(changes):
    fields = dict(encoding='bgr8', height=1, width=1, step=3, data=bytes([1, 2, 3]))
    fields.update(changes)
    with pytest.raises(ValueError):
        decode_frame(NS(**fields))


def test_compressed():
    image = np.full((40, 60, 3), 128, np.uint8)
    jpg = cv2.imencode('.jpg', image)[1].tobytes()
    assert decode_frame(NS(data=jpg), compressed=True).shape == image.shape
    with pytest.raises(ValueError):
        decode_frame(NS(data=b'broken'), compressed=True)


def test_latest_overwrites_and_does_not_repeat():
    clock = [1.0]
    frames = LatestFrame(1.5, lambda: clock[0])
    assert frames.take() == ('waiting', None)
    frames.put('old')
    frames.put('latest')
    assert frames.take() == ('frame', 'latest')
    assert frames.take() == ('idle', None)
    frames.put('will expire')
    clock[0] = 3.0
    assert frames.take() == ('stale', None)
    frames.put('reconnected')
    assert frames.take() == ('frame', 'reconnected')
