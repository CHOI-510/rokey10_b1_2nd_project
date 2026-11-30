import queue
import time
from types import SimpleNamespace as NS

import pytest

pytest.importorskip('rclpy')
pytest.importorskip('tkinter')
from work_control import admin_gui as ag  # noqa: E402
from work_interfaces.msg import ControlStatus  # noqa: E402


class Widget:
    def __init__(self):
        self.options, self.states = {}, []

    def config(self, **kw):
        self.options.update(kw)

    def state(self, s):
        self.states.append(s)


@pytest.fixture
def gui():                                             # 창을 띄우지 않고 로직만
    g = ag.AdminGui.__new__(ag.AdminGui)
    g.errors, g.alerts, g.replies_seen, g.after = [], [], [], []
    g.inbox, g.root = queue.Queue(), NS(after=lambda ms, f: g.after.append(f))
    g.node = NS(get_logger=lambda: NS(error=g.errors.append), estop=lambda: None)
    g.state_, g.state, g.info = None, Widget(), Widget()
    g.buttons = {'TIDY': Widget()}
    g.last_status, g.connected, g.stop_deadline = time.monotonic(), True, 0.0
    g._show_alert, g._on_reply = g.alerts.append, g.replies_seen.append
    return g


def test_display_error_does_not_stop_updates(gui):
    def broken(_):
        raise RuntimeError('boom')
    gui._on_event = broken
    gui.inbox.put(('event', None))
    gui.inbox.put(('reply', '다음'))
    gui._poll()
    assert len(gui.errors) == 1 and gui.replies_seen == ['다음'] and len(gui.after) == 1


def test_stale_status_is_shown_as_disconnected(gui):
    gui._check_connection()
    assert gui.connected
    gui.last_status -= 10
    gui._check_connection()
    assert not gui.connected and gui.state.options['text'] == '연결 끊김'
    assert gui.buttons['TIDY'].states == [['disabled']]


def test_stop_without_reply_warns(gui):
    gui._stop()
    gui._check_connection()
    assert gui.alerts == []
    gui.stop_deadline = time.monotonic() - 1
    gui._check_connection()
    assert gui.alerts == [ag.STOP_FAILED]
    gui._on_stop(True)
    assert gui.alerts[-1] == ''


def test_stop_result_is_reported_when_service_fails():
    box = queue.Queue()
    node = NS(inbox=box, _async=lambda *a: None, stop_cli=None)
    ag.AdminNode.estop(node)

    def fail():
        raise RuntimeError('lost')
    ag.AdminNode._on_estop(node, NS(result=fail))
    ag.AdminNode._on_estop(node, NS(result=lambda: NS(accepted=True)))
    assert [box.get() for _ in range(3)] == [('stop', False), ('stop', False), ('stop', True)]


def test_status_message_has_fields_used_by_gui():
    s = ControlStatus()
    assert hasattr(s, 'step_id') and hasattr(s, 'last_verdict') and hasattr(s, 'hold_reason')
