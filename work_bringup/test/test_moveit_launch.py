"""moveit.launch.py: 로봇 코드(work_robot/moveit_planner.py)가 기대하는 move_group 설정인지."""
import importlib.util
import os
import sys

import pytest

pytest.importorskip('launch_ros')
pytest.importorskip('yaml')
HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, '..', 'launch', 'moveit.launch.py')
OWN = os.path.join(HERE, '..', 'config', 'moveit')


@pytest.fixture(scope='module')
def launch_file():
    spec = importlib.util.spec_from_file_location('moveit_launch', PATH)
    module = importlib.util.module_from_spec(spec)
    old, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = old
    return module


@pytest.fixture
def params(launch_file, monkeypatch, tmp_path):
    """두산 설정은 모양만 같은 가짜 (실제 파일은 dsr_moveit_config_m0609/config)."""
    files = {
        'kinematics.yaml': 'manipulator: {kinematics_solver: kdl_kinematics_plugin/KDLKinematicsPlugin}\n',
        'pilz_cartesian_limits.yaml': 'cartesian_limits: {max_trans_vel: 1.0, max_trans_acc: 2.25, '
                                      'max_trans_dec: -5.0, max_rot_vel: 1.57}\n',
        'pilz_industrial_motion_planner_planning.yaml': 'planning_plugins: [pilz_industrial_motion_planner/CommandPlanner]\n'
                                                        'capabilities: x\n',
        'ompl_planning.yaml': 'planning_plugins: [ompl_interface/OMPLPlanner]\n',
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    seen = []
    monkeypatch.setattr(launch_file, '_xacro', lambda path, mappings: seen.append(mappings) or os.path.relpath(path, '/m'))
    params = launch_file.moveit_parameters(OWN, '/m', str(tmp_path))
    params['_mappings'] = seen
    return params


def test_plan_only_real_time(params):
    assert params['allow_trajectory_execution'] is False                   # 실행은 DSR movej/movesj
    assert params['use_sim_time'] is False                                 # 실물에는 /clock 이 없다
    assert not any('controller' in k for k in params)


def test_pipelines_robot_code_uses(params):
    assert set(params['planning_pipelines']) == {'ompl', 'pilz_industrial_motion_planner'}   # PTP 먼저, 막히면 OMPL
    assert 'capabilities' not in params['pilz_industrial_motion_planner']
    assert 'default_planning_response_adapters/DisplayMotionPath' in params['pilz_industrial_motion_planner']['response_adapters']
    assert 'cartesian_limits' in params['robot_description_planning']      # Pilz 필수
    assert list(params['robot_description_kinematics']) == ['manipulator']


def test_model_is_m0609_gz_with_gripper_and_camera(params):
    """모델은 복사하지 않고 m0609_gz 패키지를 참조한다 (RG2 + 손목 브라켓 · 카메라)."""
    assert params['robot_description'] == 'urdf/m0609.urdf.xacro'
    assert params['robot_description_semantic'] == 'config/m0609.srdf.xacro'
    assert params['_mappings'] == [{'rg2': 'true', 'camera': 'true'}] * 2


def test_joint_limits_match_robot_code(params):
    """dsr_motion.py JOINT_LIMIT_DEG = (360, 360, 135, 360, 360, 360) 와 같아야 한다 (J3 135 = 실제 컨트롤러 범위, 알람 1207)."""
    import math
    lim = params['robot_description_planning']['joint_limits']
    for i, deg in enumerate((360, 360, 135, 360, 360, 360), start=1):
        j = lim[f'joint_{i}']
        assert j['has_position_limits'] and math.isclose(math.degrees(j['max_position']), deg, abs_tol=0.01)
        assert math.isclose(j['min_position'], -j['max_position'])
        assert j['has_acceleration_limits']                               # Pilz 는 가속도 한계 필요


def test_rviz_starts_with_pilz_ptp(launch_file):
    """RViz 가 처음부터 로봇 코드와 같은 Pilz PTP 를 고르게 (planner ID '' 로 보내면 Pilz 가 거절)."""
    d = launch_file.rviz_planner_defaults()
    assert d['move_group/planning_pipelines/pilz_industrial_motion_planner.default_planner_config'] == 'PTP'
    rviz = open(os.path.join(OWN, 'moveit.rviz'), encoding='utf-8').read()
    assert rviz.count('Move Group Namespace: /dsr01') == 2             # 앞 / 필수 (없으면 /dsr01/dsr01/...)
