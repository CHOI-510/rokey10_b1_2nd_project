import pytest

pytest.importorskip('rclpy')
from types import SimpleNamespace as NS  # noqa: E402

from work_interfaces.msg import ControlStatus  # noqa: E402
from work_ui.status_view import STOP_FAILED, Screen, StatusView  # noqa: E402


def test_connected_screen_follows_contract():
    assert callable(Screen.show) and callable(Screen.run) and callable(Screen.notice)
    if Screen.__module__.endswith('_template'):
        shown = []
        screen = Screen(NS(get_logger=lambda: NS(info=shown.append, warning=shown.append, error=shown.append)))
        screen.show(ControlStatus(state='READY', step_id='step1'))
        screen.show(None)
        screen.notice('알림')
        screen.run(lambda: False)
        assert 'step1' in shown[0] and '끊김' in shown[1] and shown[2] == '알림'


class Future:
    def __init__(self, result=None):
        self.value = result

    def result(self):
        if self.value is None:
            raise RuntimeError('lost')
        return self.value

    def add_done_callback(self, cb):
        self.cb = cb


@pytest.fixture
def view():
    v = StatusView.__new__(StatusView)                 # ROS 통신 없이 로직만
    v.sent, v.future, v.shown, v.notices, v.events = [], Future(), [], [], []
    cli = NS(service_is_ready=lambda: v.ready, call_async=lambda r: (v.sent.append(r), v.future)[1])
    v.ready, v.job_cli, v.stop_cli = True, cli, cli
    v.connected, v.last_status, v.stop_deadline, v.last_error = None, 0.0, 0.0, ''
    v.screen = NS(show=v.shown.append, notice=v.notices.append)
    v.event = lambda *a, **k: v.events.append(a)
    return v


def test_commands_go_to_control_as_ui(view):
    assert view.command('TEXT', text='망치 줘') and view.stop()
    assert [r.source for r in view.sent] == ['ui', 'ui']
    view.ready = False
    assert not view.command('DONE') and not view.stop() and view.notices == [STOP_FAILED]


def test_disconnect_is_shown_once_and_recovers(view):
    view.check()
    view.check()
    assert view.shown == [None]
    view.on_status('status')
    view.check()
    view.last_status -= 10
    view.check()
    assert view.shown == [None, 'status', None]


def test_screen_error_does_not_stop_node(view):
    def broken(_):
        raise RuntimeError('boom')
    view.screen = NS(show=broken, notice=broken)
    for _ in range(3):
        view.on_status('status')
    assert view.connected and len(view.events) == 1


def test_stop_without_reply_warns(view):
    view.stop()
    view.check()
    assert view.notices == []
    view.stop_deadline -= 10
    view.check()
    assert view.notices == [STOP_FAILED]
    view._on_stop(Future())                            # 응답 오류
    assert len(view.notices) == 2
    view.stop()
    view._on_stop(Future(NS(accepted=True)))
    assert view.stop_deadline == 0.0 and len(view.notices) == 2
