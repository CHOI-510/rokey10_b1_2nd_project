import importlib.util
import os
import sys

import pytest

pytest.importorskip('launch_ros')
PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'launch', 'system.launch.py')


@pytest.fixture(scope='module')
def launch_file():
    spec = importlib.util.spec_from_file_location('system_launch', PATH)
    module = importlib.util.module_from_spec(spec)
    old, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = old
    return module


def nodes(m, **given):
    """실행될 노드 이름들. 카메라는 장치를 열지 않게 topic / udp 만 시험한다."""
    made = []

    class Node:
        def __init__(self, executable, parameters, **_):
            self.executable, self.params = executable, parameters[0]
            made.append(self)
    original, m.Node = m.Node, Node
    try:
        m.build(m.read_args({'gui': 'false', 'db': 'false', 'rosbridge': 'false',
                                'bringup': 'false', 'moveit': 'false', **given}))
    finally:
        m.Node = original
    return {n.executable: n.params for n in made}


PARTS = {'vision': 'vision_node', 'robot': 'robot_node', 'assembly': 'assembly_node', 'hands': 'hands_node'}
AUTO_PARTS = ('vision', 'robot', 'assembly')      # mode 를 따르는 파트. hands 는 실험 기능이라 기본 false


def test_fake_and_real_defaults(launch_file):
    fake, real = nodes(launch_file), nodes(launch_file, mode='real')
    assert 'fake_world' in fake and not set(PARTS.values()) & set(fake)
    assert 'fake_world' not in real and {PARTS[p] for p in AUTO_PARTS} <= set(real) and 'hands_node' not in real
    assert fake['control_node']['mode'] == 'fake' and real['control_node']['mode'] == 'real'


@pytest.mark.parametrize('part', PARTS)
def test_each_part_is_either_real_or_fake(launch_file, part):
    n = nodes(launch_file, **{part: 'true'})
    provide = {'vision': 'provide_vision', 'robot': 'provide_robot', 'assembly': 'provide_judge',
               'hands': 'provide_hands'}
    for p, executable in PARTS.items():
        assert (executable in n) is (p == part) and n['fake_world'][provide[p]] is (p != part)
    off = nodes(launch_file, mode='real', **{part: 'false'})
    assert PARTS[part] not in off and 'fake_world' not in off      # real 모드는 fake 로 대신하지 않는다


def test_all_real_parts_need_no_fake_world(launch_file):
    assert 'fake_world' not in nodes(launch_file, vision='true', robot='true', assembly='true', hands='true')
    only_hands = nodes(launch_file, vision='true', robot='true', assembly='true')   # 손 찾기만 fake 가 대신
    assert only_hands['fake_world']['provide_hands'] and not only_hands['fake_world']['provide_judge']


def test_hands_is_off_unless_asked(launch_file):
    assert 'hands_node' not in nodes(launch_file, mode='real')
    assert 'hands_node' in nodes(launch_file, mode='real', hands='true')
    with pytest.raises(ValueError):
        launch_file.read_args({'hands': 'auto'})


def test_voice_switch(launch_file):
    assert {'voice_node', 'tts_node'} <= set(nodes(launch_file))
    assert not {'voice_node', 'tts_node'} & set(nodes(launch_file, voice='False'))


def test_handoff_can_use_a_local_or_fake_hand(launch_file):
    assert not nodes(launch_file)['control_node']['handoff_enabled']
    fake = nodes(launch_file, handoff='true')
    assert fake['control_node']['handoff_enabled'] and fake['fake_world']['provide_hand_xy']
    local = nodes(launch_file, handoff='true', handoff_hand='true', handoff_model='/models/hand.task')
    assert local['work_hand']['model_path'] == '/models/hand.task'
    assert not local['fake_world']['provide_hand_xy']
    remote = nodes(launch_file, mode='real', handoff='true')
    assert 'work_hand' not in remote and 'fake_world' not in remote


def test_camera_mode_reaches_vision_and_gui(launch_file):
    n = nodes(launch_file, mode='real', camera_mode='udp', udp_port='6000', gui='true')
    assert n['udp_camera']['udp_port'] == 6000
    assert n['vision_node']['camera_mode'] == n['admin_gui']['camera_mode'] == 'udp'
    n = nodes(launch_file, vision='true', topic_format='compressed')
    assert 'udp_camera' not in n and n['vision_node']['topic_format'] == 'compressed'


def test_assembly_monitor_roi(launch_file, tmp_path):
    model = tmp_path / 'm.pt'
    model.write_bytes(b'')
    n = nodes(launch_file, assembly_monitor='true', assembly_stage_model=str(model))
    assert n['assembly_stage_node']['roi'] == [0.0, 0.0, 1.0, 1.0]            # 문자열이 아니라 float 리스트
    n = nodes(launch_file, assembly_monitor='true', assembly_stage_model=str(model),
              assembly_stage_roi='0.2, 0.15, 0.8, 0.85')
    assert n['assembly_stage_node']['roi'] == [0.2, 0.15, 0.8, 0.85]
    for bad in ('[0, 0, 1]', '[0.5, 0, 0.2, 1]', 'abc', '[0, 0, 1.5, 1]'):
        with pytest.raises(ValueError) as e:
            launch_file.read_args({'assembly_stage_roi': bad})
        assert 'assembly_stage_roi' in str(e.value)


def test_models_reach_vision(launch_file):
    n = nodes(launch_file, vision='true')
    assert n['vision_node']['tool_model'] == n['vision_node']['hang_model'] == 'none'     # 안 주면 none (노드는 뜸)
    n = nodes(launch_file, vision='true', tool_model='/m/tool.pt', hang_model='/m/hang.pt')
    assert n['vision_node']['tool_model'] == '/m/tool.pt' and n['vision_node']['hang_model'] == '/m/hang.pt'


@pytest.mark.parametrize('given', [
    {'asembly': 'true'}, {'hand': 'true'}, {'hands': 'yes'},
    {'fake_robot': 'false'}, {'mode': 'Real2'}, {'vision': 'yes'}, {'camera_mode': 'usb'},
    {'topic_format': 'jpeg'}, {'udp_port': 'abc'}, {'udp_port': '65534'}, {'voice': 'auto'},
    {'status_view': 'true'}, {'rosbridge_port': '0'}, {'moveit': 'yes'}, {'bringup': 'maybe'},
    {'robot_mode': 'emulator'}, {'robot_host': '192.168.1.100 x'}])
def test_wrong_arguments_are_reported(launch_file, given):
    with pytest.raises(ValueError) as e:
        launch_file.read_args(given)
    assert list(given)[0] in str(e.value)


def test_rosbridge_opens_only_web_names(launch_file):
    from work_common import names
    assert launch_file.WEB_TOPICS == [names.CONTROL_STATUS, names.ANNOUNCE, names.EVENT_LOG, names.TEXT_RESULT]
    assert launch_file.WEB_SERVICES == [names.JOB_COMMAND, names.EMERGENCY_STOP]
    g = launch_file.rosbridge_globs()
    assert all(isinstance(v, str) and v.startswith('[') for v in g.values())    # 문자열이어야 rosbridge 가 받는다
    assert "'/work/job_command'" in g['services_glob'] and '/work/robot' not in g['services_glob'] + g['topics_glob']
    assert "'/work/text_result'" in g['topics_glob']                                      # 채팅 해석 결과 (UI 일반 대화 전환)
    assert launch_file.WEB_CAMERA_TOPICS == ['/camera/*/image_raw/compressed']               # 웹 카메라: 압축 컬러만
    assert "'/camera/*/image_raw/compressed'" in g['topics_glob'] and 'Depth' not in g['topics_glob']
    assert g['params_glob'] not in ('', '[]')                                    # 비우면 전부 허용


def test_rosbridge_nodes_and_port(launch_file, monkeypatch):
    monkeypatch.setattr(launch_file, 'get_package_share_directory', lambda pkg: '/opt/ros/jazzy/share/' + pkg)
    n = nodes(launch_file, rosbridge='true', rosbridge_port='9191')
    assert n['rosbridge_websocket']['port'] == 9191 and 'topics_glob' in n['rosapi_node']
    assert launch_file.rosbridge_actions(launch_file.read_args({'rosbridge': 'false'})) == []


def test_missing_rosbridge_does_not_stop_launch(launch_file, monkeypatch):
    def missing(pkg):
        raise launch_file.PackageNotFoundError(pkg)
    monkeypatch.setattr(launch_file, 'get_package_share_directory', missing)
    [info] = launch_file.rosbridge_actions(launch_file.read_args({}))
    assert isinstance(info, launch_file.LogInfo)


@pytest.mark.parametrize('name', ['bringup', 'moveit'])
def test_bringup_and_moveit_follow_real_robot(launch_file, name):
    def on(**given):
        return launch_file.read_args(given)[name]
    assert not on() and on(mode='real') and on(robot='true')               # fake_world 는 둘 다 안 씀
    assert not on(mode='real', robot='false')                              # 로봇 노드를 다른 PC 에서 띄우면 그쪽에서
    assert not on(mode='real', **{name: 'false'}) and on(**{name: 'true'})


def _shares(launch_file, monkeypatch, tmp_path, missing=()):
    def share(pkg):
        if pkg in missing:
            raise launch_file.PackageNotFoundError(pkg)
        return str(tmp_path / pkg)
    monkeypatch.setattr(launch_file, 'get_package_share_directory', share)


def test_bringup_is_our_robot_launch_with_mode_and_host(launch_file, monkeypatch, tmp_path):
    _shares(launch_file, monkeypatch, tmp_path)
    [inc] = launch_file.bringup_actions(launch_file.read_args({'robot': 'true', 'robot_mode': 'virtual'}))
    assert isinstance(inc, launch_file.IncludeLaunchDescription)
    a = launch_file.read_args({'robot': 'true', 'robot_host': '192.168.1.100'})
    assert launch_file.bringup_actions(launch_file.read_args({'robot': 'true', 'bringup': 'false'})) == []
    _shares(launch_file, monkeypatch, tmp_path, missing=('m0609_rg2_bringup',))   # 수업 패키지 없어도 두산 드라이버는 뜬다
    [inc] = launch_file.bringup_actions(a)
    _shares(launch_file, monkeypatch, tmp_path, missing=('dsr_controller2',))
    with pytest.raises(RuntimeError, match='bringup:=false'):               # 두산 드라이버 없이 조용히 넘어가지 않는다
        launch_file.bringup_actions(a)


def test_driver_description_uses_only_files_that_exist(monkeypatch, tmp_path):
    """공용 노트북 수업 패키지에는 xacro/ 폴더가 없다: 드라이버 모델은 work_bringup/urdf 것을 쓰고,
    RG2 · 카메라는 매크로 파일과 그 의존 패키지가 실제로 있을 때만 켠다."""
    import importlib.util
    import os
    path = os.path.join(os.path.dirname(__file__), '..', 'launch', 'robot.launch.py')
    spec = importlib.util.spec_from_file_location('robot_launch', path)
    rl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rl)
    have = {'m0609_rg2_bringup', 'onrobot_rg_description', 'realsense2_description'}

    def share(pkg):
        if pkg not in have:
            raise rl.PackageNotFoundError(pkg)
        return str(tmp_path / pkg)
    monkeypatch.setattr(rl, 'get_package_share_directory', share)
    urdf = tmp_path / 'm0609_rg2_bringup' / 'urdf'
    urdf.mkdir(parents=True)
    assert rl.gripper_model()[1:3] == (False, False)                       # 매크로 파일 없음 -> 팔만
    (urdf / 'onrobot_rg2_model_macro.xacro').write_text('')
    assert rl.gripper_model()[1:3] == (True, False)
    (urdf / 'realsense_bracket.urdf.xacro').write_text('')
    assert rl.gripper_model()[1:3] == (True, True)
    have.discard('realsense2_description')
    assert rl.gripper_model()[1:3] == (True, False)
    have.discard('m0609_rg2_bringup')
    assert rl.gripper_model()[0] is None and rl.gripper_model()[1:3] == (False, False)
    assert os.path.isfile(os.path.join(os.path.dirname(path), '..', 'urdf', 'm0609_rg2_driver.urdf.xacro'))


def test_missing_moveit_is_reported_and_skipped(launch_file, monkeypatch, tmp_path):
    _shares(launch_file, monkeypatch, tmp_path)
    [inc] = launch_file.moveit_actions(launch_file.read_args({'robot': 'true'}))
    assert isinstance(inc, launch_file.IncludeLaunchDescription)
    _shares(launch_file, monkeypatch, tmp_path, missing=('realsense2_description',))
    [info] = launch_file.moveit_actions(launch_file.read_args({'robot': 'true'}))
    assert isinstance(info, launch_file.LogInfo)                           # 로봇 시작 점검이 막으므로 알리고 건너뜀


def test_gripper_driver_warning(launch_file, monkeypatch):
    monkeypatch.setattr(launch_file, 'gripper_driver_running', lambda: True)
    assert len(launch_file.gripper_warning(launch_file.read_args({'robot': 'true'}))) == 1
    assert launch_file.gripper_warning(launch_file.read_args({})) == []     # fake 로봇이면 상관없음
    monkeypatch.setattr(launch_file, 'gripper_driver_running', lambda: False)
    assert launch_file.gripper_warning(launch_file.read_args({'robot': 'true'})) == []


def test_assembly_judge_uses_smolvlm2_by_default(launch_file):
    n = nodes(launch_file, mode='real')
    assert n['assembly_node']['judge_backend'] == 'smolvlm2'
    assert n['assembly_node']['judge_model'] == ''
    assert 'assembly_stage_node' not in n


@pytest.mark.parametrize('backend', ['smolvlm2', 'yolo', 'gpt4o'])
def test_assembly_judge_backend_and_model_are_forwarded(launch_file, backend):
    n = nodes(launch_file, assembly='true', assembly_judge_backend=backend,
              assembly_judge_model='/tmp/test-model')
    assert n['assembly_node']['judge_backend'] == backend
    assert n['assembly_node']['judge_model'] == '/tmp/test-model'
    assert not n['fake_world']['provide_judge']
