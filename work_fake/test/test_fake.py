import threading

import pytest

pytest.importorskip('rclpy')
from builtin_interfaces.msg import Time  # noqa: E402
from rclpy.serialization import deserialize_message, serialize_message  # noqa: E402
from work_common.config import Config  # noqa: E402
from work_fake.fake_world import FakeWorld  # noqa: E402
from work_interfaces.srv import CaptureImage, InspectBoard, JudgeAssembly, LocateTools  # noqa: E402


@pytest.fixture
def world():
    w = FakeWorld.__new__(FakeWorld)                   # ROS 통신 없이 로직만
    w.cfg, w.lock, w.scenario = Config(), threading.RLock(), 'normal'
    w.hooks, w.table, w.tray, w.pose = {'H01': 'hammer'}, {'cutter': (1.0, 2.0)}, [], ''
    w.capture_count, w.no_frame_once, w.judge_once = 0, False, True
    w.event, w.now_msg = (lambda *a, **k: None), Time
    return w


def ask(callback, srv, **kw):
    res = callback(srv.Request(**kw), srv.Response())
    return deserialize_message(serialize_message(res), srv.Response)      # 실제로 보낼 수 있는 응답인지


@pytest.mark.parametrize('view', ['top_view', 'side_view', 'robot_view'])
def test_every_service_supports_every_camera(world, view):
    assert ask(world.inspect_board, InspectBoard, view_id=view).hooks
    assert ask(world.locate, LocateTools, view_id=view, has_capture_posx=True).targets[0].class_id == 'cutter'
    assert bytes(ask(world.capture_image, CaptureImage, view_id=view).image.data[:2]) == b'\xff\xd8'
    assert not ask(world.capture_image, CaptureImage, view_id='no_view').success


def test_wrist_camera_sees_where_the_robot_is(world):
    assert not ask(world.locate, LocateTools, view_id='robot_view').success     # 촬영 자세 필요
    world.pose = 'board_H01'
    r = ask(world.locate, LocateTools, view_id='robot_view', has_capture_posx=True)
    assert [t.class_id for t in r.targets] == ['hammer']


@pytest.mark.parametrize('scenario, step, expected', [
    ('normal', 'start', (True, 'PASS')), ('judge_unsure', 'step1', (True, 'UNSURE')),
    ('judge_fail', 'step2', (True, 'FAIL')), ('judge_error', 'step1', (False, ''))])
def test_judge_scenarios(world, scenario, step, expected):
    world.scenario = scenario
    r = ask(world.judge, JudgeAssembly, step_id=step)
    assert (r.success, r.verdict) == expected and r.origin == 'FAKE'
