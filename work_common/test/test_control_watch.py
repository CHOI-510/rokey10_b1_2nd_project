from work_common.control_watch import ControlWatch


def make():
    now = [10.0]
    return ControlWatch(1.0, clock=lambda: now[0]), now


def test_needs_fresh_heartbeat_to_start():
    w, now = make()
    assert w.start()
    w.beat('A')
    assert w.start() == '' and w.problem() == ''
    now[0] += 1.1
    assert w.start() and '끊김' in w.problem()


def test_quick_restart_is_detected_without_any_gap():
    w, now = make()
    w.beat('A')
    assert w.start() == ''
    now[0] += 0.1
    w.beat('B')
    assert '다시 시작' in w.problem()
    w.beat('A')                            # 관제 2개가 번갈아 보내도 이 동작 동안은 유지
    assert w.problem()
    assert w.start() == '' and w.problem() == ''


def test_same_control_keeps_running():
    w, now = make()
    w.beat('A')
    w.start()
    for _ in range(20):
        now[0] += 0.5
        w.beat('A')
        assert w.problem() == ''
