import numpy as np
import pytest

from work_hands.multiview import MultiViewFusion, UnknownAlert, classify_gesture


def pose(folded=False):
    points = np.array([(100., 180.)] * 21)
    for mcp, pip, tip, x in ((5, 6, 8, 70), (9, 10, 12, 90), (13, 14, 16, 110), (17, 18, 20, 130)):
        points[mcp], points[pip], points[tip] = (x, 130), (x, 90), (x, 150 if folded else 40)
    return points


@pytest.mark.parametrize('folded,expected', [(False, 'open'), (True, 'closed')])
def test_gesture(folded, expected):
    assert classify_gesture(pose(folded)) == expected


def test_partial_pose_and_degenerate_pose_are_unknown():
    points = pose()
    points[8] = [70, 150]
    assert classify_gesture(points) == 'unknown'
    assert classify_gesture(np.zeros((21, 2))) == 'unknown'
    assert classify_gesture(np.full((21, 2), np.nan)) == 'unknown'


def observation(gesture='open', side='Left'):
    return dict(status='ok', found=True, hands=[dict(handedness=side, gesture=gesture)], hand_count=1)


def test_valid_camera_wins_over_missing_and_unknown():
    fusion = MultiViewFusion(['top', 'side', 'robot'])
    fusion.update('top', observation(), 10., 12.)
    fusion.update('side', observation('unknown'), 10., 12.)
    assert fusion.evaluate(10.1)['decision'] == 'recognized'
    assert fusion.evaluate(12.1)['decision'] == 'unknown'


def test_same_hand_conflict_is_unknown_but_different_hands_not_merged():
    fusion = MultiViewFusion(['top', 'side'])
    fusion.update('top', observation('open'), 10., 12.)
    fusion.update('side', observation('closed'), 10., 12.)
    assert fusion.evaluate(10.1)['decision'] == 'unknown'
    fusion.update('side', observation('closed', 'Right'), 10., 12.)
    assert fusion.evaluate(10.1)['decision'] == 'recognized'
    assert len(fusion.evaluate(10.1)['hands']) == 2


def test_unsynchronized_camera_does_not_vote():
    fusion = MultiViewFusion(['top', 'side'], max_skew_s=.5)
    fusion.update('top', observation('open'), 10., 15.)
    fusion.update('side', observation('closed'), 11., 15.)
    result = fusion.evaluate(11.1)
    assert result['cameras']['top']['status'] == 'unsynced'
    assert result['hands'][0]['gesture'] == 'closed'


def test_target_hand_filter():
    fusion = MultiViewFusion(['top'], target_hand='Right')
    fusion.update('top', observation('open', 'Left'), 10., 12.)
    assert fusion.evaluate(10.1)['decision'] == 'unknown'


def test_alert_delay_cooldown_and_recovery():
    alert = UnknownAlert(0., delay_s=2., cooldown_s=10., startup_grace_s=5.)
    assert not alert.due(False, 0.)
    assert not alert.due(False, 4.)
    assert alert.due(False, 5.)
    assert not alert.due(False, 6.)
    assert not alert.due(True, 7.)
    assert not alert.due(False, 14.)
    assert not alert.due(False, 15.)  # 새 판단 불가 상태의 2초 지연
    assert alert.due(False, 16.)
