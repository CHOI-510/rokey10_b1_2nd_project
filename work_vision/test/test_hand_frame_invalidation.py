"""A failed newer observation must invalidate earlier stable XYZ."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import numpy as np
import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time
from work_common.errors import ErrorCode
from work_interfaces.srv import CaptureHandFrame, LocateHandDepth
from work_vision.cameras import FrameError
from work_vision.hand_frames import HandFrames, SavedFrame


def fixture():
    def missing(*args):
        raise FrameError(ErrorCode.NO_DEPTH, 'aligned depth missing')
    cfg = NS(load=lambda _: {'table': {'grasp_dz_mm': 24.}},
             cameras={'top_view': {'table_z_mm': 27.2}})
    node = NS(cfg=cfg, settle_s=.2, frame_timeout_s=1.5, event=Mock(),
              get_clock=lambda: NS(now=lambda: NS(nanoseconds=2_000_000_000)),
              hub=NS(wait=missing))
    service = HandFrames(node)
    point = np.array([410., -76., 70.])
    pose = [333., -76., 194., 164., 180., -106.]
    stamp = Time(sec=1, nanosec=800_000_000)
    service.session = {'key': ('job', 'robot_view', 1_000_000_000),
                       'samples': [(ns, point.copy()) for ns in (1_200_000_000, 1_500_000_000, 1_800_000_000)],
                       'pose': np.array(pose), 'xy': point[:2], 'stamp': stamp,
                       'reason': 'UNSTABLE_PALM', 'last_capture': 1_800_000_000}
    request = LocateHandDepth.Request(job_id='job', view_id='robot_view', xy_mm=point[:2].tolist(), capture_posx=pose)
    return service, request


def test_fresh_stable_sequence_can_finalize_once():
    service, request = fixture()
    assert service.locate(request, LocateHandDepth.Response()).success
    assert not service.locate(request, LocateHandDepth.Response()).success


def test_new_capture_failure_invalidates_stable_sequence():
    service, request = fixture()
    capture = CaptureHandFrame.Request(job_id='job', view_id='robot_view',
                                       settled_at_ns=1_000_000_000, after_ns=1_800_000_000)
    result = service.capture(capture, CaptureHandFrame.Response())
    assert not result.success and result.error_code == ErrorCode.NO_DEPTH
    assert not service.session['samples']
    final = service.locate(request, LocateHandDepth.Response())
    assert not final.success and final.error_code == ErrorCode.NO_DEPTH
    assert 'INSUFFICIENT_DEPTH: aligned depth missing' in final.reason


def test_abandoned_pending_frame_cannot_finalize_old_point():
    service, request = fixture()
    service.pending = SavedFrame('job', 'robot_view', 'token', None, 0.)
    final = service.locate(request, LocateHandDepth.Response())
    assert not final.success and final.error_code == ErrorCode.NO_DEPTH
    assert 'last capture not measured' in final.reason
