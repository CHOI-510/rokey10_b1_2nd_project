from types import SimpleNamespace as NS

import pytest

pytest.importorskip('rclpy')
from work_common.errors import ErrorCode  # noqa: E402
from work_common.node_base import WorkNode  # noqa: E402
from work_interfaces.srv import InspectBoard, JobCommand  # noqa: E402


@pytest.mark.parametrize('srv', [InspectBoard, JobCommand])
def test_service_exception_becomes_failure_response(srv):
    def broken(req, res):
        if hasattr(res, 'success'):
            res.success = True                 # 일부만 채운 뒤 실패해도 success 로 나가지 않는다
        raise IndexError('boom')
    res = WorkNode._guard(NS(event=lambda *a, **k: None), srv, broken)(srv.Request(), srv.Response())
    assert not getattr(res, 'success', False) and not getattr(res, 'accepted', False) and 'boom' in res.reason
    if hasattr(res, 'error_code'):
        assert res.error_code == ErrorCode.INTERNAL


def test_callback_error_does_not_stop_background_spin(monkeypatch):
    import threading

    from work_common import node_base as nb
    calls, errors, enough = [], [], threading.Event()

    class Executor:
        def add_node(self, node): pass
        def shutdown(self): calls.append('shutdown')

        def spin_once(self, timeout_sec):
            calls.append('spin')
            if len(calls) >= 3:
                enough.set()
                threading.Event().wait(0.01)
            raise RuntimeError('boom')
    monkeypatch.setattr(nb, 'SingleThreadedExecutor', Executor)
    monkeypatch.setattr(nb, 'rclpy', NS(ok=lambda: True, try_shutdown=lambda: None))
    node = NS(get_logger=lambda: NS(error=errors.append), destroy_node=lambda: calls.append('destroy'))
    monkeypatch.setattr(nb, 'ignore_sigint', lambda: None)     # 테스트 중 Ctrl-C 는 그대로
    close = nb.spin_in_thread(node)
    assert enough.wait(2.0)
    close()
    assert len(errors) >= 2 and calls[-2:] == ['shutdown', 'destroy']


def test_node_is_destroyed_after_threads_and_callbacks():
    from work_common.node_base import _close
    order = []

    def failing():
        order.append('threads')
        raise RuntimeError('boom')                     # 종료 처리가 실패해도 나머지는 한다
    node = NS(on_shutdown=failing, get_name=lambda: 'n', destroy_node=lambda: order.append('destroy'))
    _close(node, NS(shutdown=lambda: order.append('callbacks')))
    assert order == ['threads', 'callbacks', 'destroy']
