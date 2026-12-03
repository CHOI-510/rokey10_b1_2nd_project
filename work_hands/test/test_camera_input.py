import base64

import pytest

from work_hands.camera_input import parse_frame


def message(stamp=None):
    return dict(format='jpeg', data=base64.b64encode(b'\xff\xd8data\xff\xd9').decode(),
                header=dict(stamp=stamp or dict(sec=100, nanosec=0), frame_id='camera'))


def test_frame_lifetime_preserves_source_age():
    packet = parse_frame('top', message(), 1.5, now=10., wall_now=101.)
    assert packet.captured_at == 9. and packet.valid_until == 10.5
    assert packet.frame_id == 'camera'


def test_zero_stamp_uses_receipt_time():
    packet = parse_frame('top', message(dict(sec=0, nanosec=0)), 1.5, now=10., wall_now=1000.)
    assert packet.captured_at == 10. and packet.valid_until == 11.5


@pytest.mark.parametrize('stamp', [dict(sec=90, nanosec=0), dict(sec=110, nanosec=0),
                                   dict(sec='100', nanosec=0), dict(sec=100, nanosec=1_000_000_000)])
def test_invalid_or_expired_source_stamp(stamp):
    with pytest.raises(ValueError):
        parse_frame('top', message(stamp), 1.5, now=10., wall_now=100.)


@pytest.mark.parametrize('data', ['broken', '', 123, base64.b64encode(b'not a jpeg').decode()])
def test_malformed_jpeg(data):
    msg = message()
    msg['data'] = data
    with pytest.raises(ValueError):
        parse_frame('top', msg, 1.5, now=10., wall_now=100.)


def test_old_source_can_be_kept_for_preview_but_not_for_judgment():
    packet = parse_frame('top', message(), 1.5, now=10., wall_now=105., allow_stale_preview=True)
    assert packet.source_error and packet.valid_until < 10.
    assert packet.source_age_s == 5.
    assert packet.received_at == 10.
