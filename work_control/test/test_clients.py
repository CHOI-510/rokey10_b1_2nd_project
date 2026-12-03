import threading

import pytest

pytest.importorskip('rclpy')
from action_msgs.msg import GoalStatus  # noqa: E402
from work_common.errors import ErrorCode  # noqa: E402
from work_control import clients  # noqa: E402
from work_control.clients import CallError, Clients  # noqa: E402


class Fut:
    def __init__(self):
        self.value, self.ready, self.cbs = None, False, []

    def add_done_callback(self, cb):
        if self.ready:
            cb(self)
        else:
            self.cbs.append(cb)

    def set(self, value):
        self.value, self.ready = value, True
        for cb in self.cbs:
            cb(self)

    def result(self):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class Response:
    def __init__(self, status):
        self.status, self.result = status, 'result'


class Handle:
    def __init__(self, accepted=True):
        self.accepted, self.cancels, self.fut = accepted, 0, Fut()

    def get_result_async(self):
        return self.fut

    def cancel_goal_async(self):
        self.cancels += 1


class Server:
    def __init__(self):
        self.sent, self.fut = 0, Fut()

    def wait_for_server(self, timeout_sec):
        return True

    def send_goal_async(self, goal, feedback_callback=None):
        self.sent += 1
        return self.fut


def _setup():
    io, server = Clients(None, None), Server()
    io._act['act'] = server
    return io, server


def test_no_goal_after_stop():
    io, server = _setup()
    with pytest.raises(CallError) as e:
        io.run('act', None, 1.0, abort=lambda: True)
    assert e.value.code == ErrorCode.STOPPED and not e.value.motion
    assert server.sent == 0 and io.pending() == []


def test_late_accept_is_cancelled_and_tracked_until_finished(monkeypatch):
    monkeypatch.setattr(clients, 'ACCEPT_TIMEOUT_S', 0.1)
    io, server = _setup()
    with pytest.raises(CallError) as e:
        io.run('act', None, 1.0)
    assert e.value.code == ErrorCode.TIMEOUT and e.value.motion
    assert io.pending() == ['act']             # 수락 여부를 모름 -> 미확인
    handle = Handle()
    server.fut.set(handle)                     # 포기한 뒤에 수락됨
    assert handle.cancels == 1 and io.pending() == ['act']
    handle.fut.set(Response(GoalStatus.STATUS_CANCELED))
    assert io.pending() == []


def test_cancel_request_is_not_completion():
    io, server = _setup()
    handle = Handle()
    server.fut.set(handle)
    with pytest.raises(CallError) as e:
        io.run('act', None, 0.1)
    assert e.value.motion and handle.cancels == 1 and io.pending() == ['act']
    io.cancel_pending()
    assert handle.cancels == 2 and io.pending() == ['act']


@pytest.mark.parametrize('value', [Response(GoalStatus.STATUS_UNKNOWN), RuntimeError('lost')])
def test_unknown_result_stays_pending(value):
    io, server = _setup()
    handle = Handle()
    server.fut.set(handle)
    handle.fut.set(value)
    with pytest.raises(CallError) as e:
        io.run('act', None, 1.0)
    assert e.value.motion and io.pending() == ['act']


def test_reject_and_success_are_settled():
    io, server = _setup()
    server.fut.set(Handle(accepted=False))
    with pytest.raises(CallError) as e:
        io.run('act', None, 1.0)
    assert e.value.code == ErrorCode.ROBOT_BUSY and e.value.motion and io.pending() == []
    io, server = _setup()
    handle = Handle()
    server.fut.set(handle)
    threading.Timer(0.05, lambda: handle.fut.set(Response(GoalStatus.STATUS_SUCCEEDED))).start()
    assert io.run('act', None, 1.0) == 'result' and io.pending() == []


class LogNode:
    def __init__(self):
        self.events = []

    def event(self, msg, level='INFO', stage='', job_id=''):
        self.events.append((level, stage, job_id, msg))


def test_calls_are_logged_with_result_and_time():
    """파트에 보낸 요청 -> 결과를 한 줄씩 (stage CALL). 실패는 WARN + 에러 코드."""
    from work_interfaces.action import MoveTo
    log = LogNode()
    io, server = Clients(log, None), Server()
    io._act['/work/robot/move_to'] = server
    handle = Handle()
    server.fut.set(handle)
    result = MoveTo.Result(success=False, error_code=int(ErrorCode.MOTION_FAILED), message='PTP 막힘')
    handle.fut.set(Response(GoalStatus.STATUS_SUCCEEDED))
    handle.fut.value.result = result
    goal = MoveTo.Goal(pose_name='home', job_id='j3')
    assert io.run('/work/robot/move_to', goal, 1.0) is result
    (l1, s1, j1, sent), (l2, s2, j2, done) = log.events
    assert (l1, s1, j1) == ('INFO', 'CALL', 'j3') and sent.startswith('-> robot/move_to') and 'pose_name=home' in sent
    assert (l2, s2) == ('WARN', 'CALL') and "<- robot/move_to FAIL MOTION_FAILED 'PTP 막힘'" in done
    log.events.clear()
    with pytest.raises(CallError):
        io.run('/work/robot/move_to', goal, 1.0, abort=lambda: True)
    assert log.events[-1][0] == 'WARN' and 'STOPPED' in log.events[-1][3]


def test_summary_skips_big_and_empty_fields():
    from work_control.clients import summary

    class Msg:
        def get_fields_and_field_types(self):
            return {'view_id': 'string', 'note': 'string', 'data': 'uint8[]', 'stamp': 'x', 'posx': 'double[]'}
        view_id, note, data, stamp, posx = 'top_view', '', bytes(5000), 1, [1.0, 2.25]
    assert summary(Msg()) == 'view_id=top_view data=<5000 bytes> posx=[1.0, 2.2]'


def test_summary_handles_numpy_array_fields():
    """고정 길이 배열 필드(float64[3] 등)는 rclpy 에서 numpy 배열이다. 요약이 예외를 내면 작업이 멈춘다 (2026-12-03 fake)."""
    import numpy as np
    from work_control.clients import summary

    class Msg:
        def get_fields_and_field_types(self):
            return {'pose_name': 'string', 'has_point': 'boolean', 'point_mm': 'double[3]', 'empty': 'double[]'}
        pose_name, has_point, point_mm, empty = 'view_assembly', False, np.array([1.0, 2.0, 3.0]), np.array([])
    assert summary(Msg()) == 'pose_name=view_assembly point_mm=[1.0, 2.0, 3.0]'


def test_log_failure_never_breaks_a_call():
    class Broken:
        def get_fields_and_field_types(self):
            raise RuntimeError('x')
    log = LogNode()
    io = Clients(log, None)
    io._sent('/work/robot/move_to', Broken())               # 예외 없이 지나감
    io._done('/work/robot/move_to', Broken(), Broken(), 0.0)
