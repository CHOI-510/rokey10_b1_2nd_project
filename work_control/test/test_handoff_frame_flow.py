"""Controller sequence regression using generated ROS messages and mocked services."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import Header
from work_common import names
from work_common.errors import ErrorCode
from work_interfaces.action import HandOff
from work_interfaces.msg import GraspTarget
from work_control.clients import CallError
from work_control.tasks import hand_frames as hf
from work_control.tasks.base import TaskEnd, hold
from work_control.tasks.handoff import deliver


class ScriptedContext:
    def __init__(self, monkeypatch, failure=None):
        self.now = 0.
        self.failure = failure
        self.cfg = NS(control={})
        monkeypatch.delenv("WORK_RL_SAMPLES", raising=False)
        self.t = {'service': 8., 'handoff_depth': 8.}
        self.job = NS(job_id='J-test')
        self.io = NS(settled_at=1_000_000_000, clock=lambda: 1_000_000_000 + int(self.now*1e9),
                     ready=lambda _: True, call=self.call)
        self.aborted = lambda: False
        self.origins = set()
        self.world = Mock()
        self.event = Mock()
        self.announce = Mock()
        self.check_stop = Mock()
        self.actions = []
        self.services = []
        self.count = 0
        self.xyz = [410., -76., 70.]
        self.pose = [333., -76., 194., 164., 180., -106.]
        monkeypatch.setattr(hf, 'time', NS(monotonic=lambda: self.now))

    def _need_real(self, origin, what):
        assert origin == 'REAL', what

    def locate_hand_xy(self):
        return self.xyz[:2]

    def locate_hand_depth(self, xy, pose):
        return hf.locate_hand_depth_real(self, xy, pose, hold)

    def handoff_action(self, goal, holding=False):
        self.actions.append(goal.phase)
        return NS(reached_posx=self.pose, success=True, received=goal.phase == HandOff.Goal.TRANSFER)

    @staticmethod
    def response(**kwargs):
        return NS(**({'success': True, 'origin': 'REAL', 'error_code': ErrorCode.OK, 'reason': ''} | kwargs))

    def call(self, name, request, timeout, abort):
        assert timeout > 0 and not abort()
        self.services.append(name)
        self.now += .12
        if name == names.CAPTURE_HAND_FRAME:
            if self.failure == 'capture':
                return self.response(success=False, error_code=ErrorCode.NO_DEPTH,
                                     reason='INSUFFICIENT_DEPTH: aligned depth missing')
            self.count += 1
            ns = self.io.clock()
            self.stamp = Time(sec=ns//10**9, nanosec=ns%10**9)
            self.token = str(self.count)
            return self.response(frame_token=self.token, image=CompressedImage(header=Header(stamp=self.stamp), format='png', data=b'PNG'))
        if name == names.LOCATE_PALM_MASK:
            if self.failure == 'timeout':
                raise CallError(ErrorCode.TIMEOUT, name)
            if self.failure == 'expired_once' and self.count == 1:
                return self.response(success=False, error_code=ErrorCode.STALE_FRAME, reason='expired')
            return self.response(frame_token=self.token, stamp=self.stamp,
                                 palm_status=1, center_uv=[100.,100.],
                                 palm_landmarks_uv=[100.,125.,75.,95.,90.,80.,110.,85.,125.,115.], palm_masks=[])
        if name == names.MEASURE_HAND_FRAME:
            assert list(request.xy_mm) == self.xyz[:2] and list(request.capture_posx) == self.pose
            assert list(request.palm_landmarks_uv) == [100.,125.,75.,95.,90.,80.,110.,85.,125.,115.]
            valid = self.failure != 'occluded'
            return self.response(stamp=self.stamp, point_mm=self.xyz, valid=valid,
                                 stable=valid and self.count >= (4 if self.failure == 'expired_once' else 3),
                                 reason='' if valid else 'PALM_OCCLUDED')
        assert name == names.LOCATE_HAND_DEPTH
        if self.failure in ('capture', 'occluded'):
            return self.response(success=False, error_code=ErrorCode.NO_DEPTH,
                                 reason='PALM_OCCLUDED' if self.failure == 'occluded' else 'INSUFFICIENT_DEPTH')
        # The real ROS action requires an actual builtin_interfaces/Time.
        return self.response(stamp=Time(sec=self.stamp.sec, nanosec=self.stamp.nanosec), point_mm=self.xyz)


def test_stable_sequence_finalizes_then_transfers(monkeypatch):
    ctx = ScriptedContext(monkeypatch)
    deliver(ctx, 'hammer', 'TABLE', GraspTarget(), '')
    assert ctx.actions == [HandOff.Goal.PICK_HOME, HandOff.Goal.APPROACH, HandOff.Goal.TRANSFER]
    assert ctx.services == [names.CAPTURE_HAND_FRAME, names.LOCATE_PALM_MASK, names.MEASURE_HAND_FRAME]*3 + [names.LOCATE_HAND_DEPTH]


def test_expired_frame_retries_then_uses_three_new_samples(monkeypatch):
    ctx = ScriptedContext(monkeypatch, 'expired_once')
    deliver(ctx, 'hammer', 'TABLE', GraspTarget(), '')
    assert ctx.count == 4
    assert ctx.actions[-1] == HandOff.Goal.TRANSFER


@pytest.mark.parametrize('failure,reason', [('capture','INSUFFICIENT_DEPTH'), ('occluded','PALM_OCCLUDED'), ('timeout','TIMEOUT')])
def test_failure_never_transfers(monkeypatch, failure, reason):
    ctx = ScriptedContext(monkeypatch, failure)
    with pytest.raises(TaskEnd, match=reason) as caught:
        deliver(ctx, 'hammer', 'TABLE', GraspTarget(), '')
    assert caught.value.pause
    assert ctx.actions == [HandOff.Goal.PICK_HOME, HandOff.Goal.APPROACH]
    if failure == 'timeout':
        assert names.LOCATE_HAND_DEPTH not in ctx.services
    else:
        assert ctx.services[-1] == names.LOCATE_HAND_DEPTH
