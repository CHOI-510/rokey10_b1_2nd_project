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
