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

    configure = config

    def state(self, s):
        self.states.append(s)


@pytest.fixture
def gui():                                             # 창을 띄우지 않고 로직만
    g = ag.AdminGui.__new__(ag.AdminGui)
    g.errors, g.alerts, g.replies_seen, g.after = [], [], [], []
    g.inbox, g.root = queue.Queue(), NS(after=lambda ms, f: g.after.append(f))
    g.node = NS(get_logger=lambda: NS(error=g.errors.append), estop=lambda: None)
    g.state_, g.state, g.info = None, Widget(), Widget()
    g.mode_label, g.say, g._show_task = Widget(), Widget(), lambda *_: None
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


def test_live_camera_swaps_with_thumbnail_and_detection_updates_independently(gui):
    selected = ['robot_view']
    now = time.monotonic()
    camera_names = [name for name, _ in ag.VIEWS]
    frame = NS(header=NS(stamp=NS(sec=1200, nanosec=0)))
    received = {(name, 'raw'): (NS(name=name), now) for name in camera_names}
    received['top_view', 'detection'] = (frame, now)
    received['side_view', 'raw'] = (NS(name='side_view'), now - 3.0)
    gui.node.take_frame = lambda key: received.pop(key, None)
    live, raw, detections = [], [[], []], []
    gui.live_tile = NS(draw=lambda *args: live.append(args))
    gui.live_title = Widget()
    gui.raw_tiles = [NS(draw=lambda *args, index=index: raw[index].append(args)) for index in range(2)]
    gui.thumbnail_titles = [Widget(), Widget()]
    gui.detection_tile = NS(draw=lambda *args: detections.append(args))
    gui.detection_title, gui.video_info = Widget(), Widget()
    gui.view = NS(get=lambda: selected[0], set=lambda view: selected.__setitem__(0, view))
    gui.preview_frames = {}

    gui._draw_video()
    assert live[-1][0] == 'robot_view' and live[-1][1][0].name == 'robot_view'
    assert raw[0][-1][0] == 'top_view' and raw[0][-1][1][0].name == 'top_view'
    assert raw[1][-1] == ('side_view', None)
    assert detections[-1] == ('top_view', (frame, now))
    gui._select_thumbnail(0)
    assert live[-1][0] == 'top_view' and raw[0][-1][0] == 'robot_view'
    assert detections[-1] == ('top_view', (frame, now))


def test_wider_window_allocates_width_to_sidebar_at_fixed_height():
    assert ag.camera_column_width(1100, 650) == ag.camera_column_width(1600, 650)
    assert ag.camera_column_width(1100, 850) > ag.camera_column_width(1100, 650)


def test_operator_layout_with_real_tk_widgets():
    try:
        root = ag.tk.Tk()
    except ag.tk.TclError as exc:
        pytest.skip(str(exc))

    node = NS(preview=True, cfg=NS(tools={}), take_frame=lambda key: None)
    try:
        app = ag.AdminGui(root, node, queue.Queue())
        def settle_layout():
            # A mapped X11 window can deliver its configure event after update() returns.
            deadline = time.monotonic() + 0.20
            while time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)

        root.geometry('1100x720')
        settle_layout()
        camera_width = app.video_card.winfo_width()
        tabs = app.log.master.master
        sidebar_width = app.task_card.winfo_width()
        assert app.live_tile.frame.winfo_height() > app.raw_tiles[0].frame.winfo_height()
        assert app.task_card.winfo_y() < app.detection_card.winfo_y() < tabs.master.master.winfo_y()
        assert abs(app.live_tile.frame.winfo_width() / app.live_tile.frame.winfo_height()
                   - ag.CAMERA_ASPECT) < 0.03

        root.geometry('1350x720')
        settle_layout()
        assert app.video_card.winfo_width() == camera_width
        assert app.task_card.winfo_width() > sidebar_width
        tabs.select(app.log.master)
        root.update()
        assert app.log.cget('wrap') == 'char'
        app._on_event(NS(job_id='', node='test', stage='VISION', level='INFO', msg='긴 로그 ' * 100))
        root.update()
        assert app.log.get('1.0', 'end-1c').count('긴 로그') == 100
        assert int(app.log.count('1.0', 'end-1c', 'displaylines')[0]) > 1
        root.geometry('720x520')
        tabs.select(app.operation_canvas.master)
        settle_layout()
        canvas = app.operation_canvas
        canvas.yview_moveto(1)
        root.update()
        last = app.buttons['CONFIRM_STEP']
        button_end = last.master.winfo_y() + last.winfo_y() + last.winfo_height()
        assert canvas.yview()[1] == 1.0
        assert button_end <= canvas.canvasy(canvas.winfo_height())
    finally:
        root.destroy()
