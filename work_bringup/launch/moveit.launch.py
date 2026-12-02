"""
moveit.launch.py — 로봇 노드(DsrMotion)가 큰 이동 경로를 계획하는 move_group (계획 전용)
================================================================
관리: 관제(정쓰). 로봇 코드 work_robot/moveit_planner.py 가 쓰는 것:
  /<namespace>/move_action, /<namespace>/apply_planning_scene, 그룹 manipulator, 계획 기준 frame world,
  Pilz PTP(pipeline pilz_industrial_motion_planner) -> 막히면 OMPL, 쥔 공구 상자를 tool0 에 붙임.
그래서 여기서는
  - /dsr01 네임스페이스로 띄운다 -> 관절 상태는 /dsr01/joint_states (robot.launch.py 또는 두산 bringup)
  - 계획만 한다: 궤적 실행(allow_trajectory_execution)과 컨트롤러 설정이 없다. 실행은 DSR movej/movesj
    (ros2_control 궤적 실행은 실물에서 끊겨 안전 모드로 갔었음, 2026-11-30)
  - 모델: m0609_gz 패키지 (github.com/CHOI-510/m0609-rg2-simulation, src/ 에 clone) 의
          urdf/m0609.urdf.xacro, config/m0609.srdf.xacro 를 rg2:=true camera:=true 로 읽는다
          (M0609 + RG2 + 손목 브라켓 · D435. 안의 Gazebo · ros2_control 부분은 MoveIt 이 쓰지 않음)
  - 관절 한계: config/moveit/joint_limits.yaml (로봇 코드 JOINT_LIMIT_DEG 와 같게, 팀 것)
  - kinematics · OMPL · Pilz 설정은 두산 dsr_moveit_config_m0609 그대로
  - use_sim_time false (실물 · 에뮬레이터에는 /clock 이 없다)

사용 (보통은 system.launch.py 가 robot:=true 일 때 포함한다)
  ros2 launch work_bringup moveit.launch.py                # move_group 만
  ros2 launch work_bringup moveit.launch.py rviz:=true     # RViz 로 모델 · 계획 확인 (관절 상태는 bringup 이 줌)
  ros2 launch work_bringup moveit.launch.py rviz:=true fake_joint_states:=true
      # 로봇 · 에뮬레이터 없이 모델만 볼 때: 모든 관절 0 을 /dsr01/joint_states 로 낸다.
      # 계획 전용이라 RViz 의 Execute 는 아무것도 움직이지 않는다 (실행은 로봇 노드가 DSR movej/movesj 로).
      # 확인할 것: Plan -> 'Motion plan was computed successfully' + 궤적 애니메이션
      # use_sim_time false 라 관절 상태가 없으면 RViz 'Current State' 로 계획이 안 된다. bringup 과 같이 쓰지 말 것
필요 패키지: moveit_ros_move_group, moveit_planners_ompl, pilz_industrial_motion_planner, xacro,
  m0609_gz, dsr_description2, dsr_moveit_config_m0609, m0609_rg2_bringup, onrobot_rg_description, realsense2_description
================================================================
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch_ros.actions import Node

GROUP = 'manipulator'
PIPELINES = ['ompl', 'pilz_industrial_motion_planner']     # 로봇 코드가 pipeline_id 를 직접 고른다
MODEL_ARGS = {'rg2': 'true', 'camera': 'true'}             # m0609_gz 모델: RG2 + 손목 브라켓 · 카메라


def _yaml(path):
    import yaml
    with open(path, encoding='utf-8') as f:
        return yaml.safe_load(f)


def _xacro(path, mappings):
    import xacro
    return xacro.process_file(path, mappings=mappings).toxml()


def moveit_parameters(own_config, model_share, doosan_config):
    """move_group 파라미터 (dict). own_config = work_bringup/config/moveit, model_share = m0609_gz share,
    doosan_config = dsr_moveit_config_m0609/config"""
    kinematics = _yaml(os.path.join(doosan_config, 'kinematics.yaml'))
    planning = _yaml(os.path.join(own_config, 'joint_limits.yaml'))
    planning.update(_yaml(os.path.join(doosan_config, 'pilz_cartesian_limits.yaml')))   # Pilz 는 cartesian_limits 필요
    pilz = _yaml(os.path.join(doosan_config, 'pilz_industrial_motion_planner_planning.yaml'))
    pilz.pop('capabilities', None)                     # 시퀀스 기능은 안 씀 (로봇 코드는 move_action 만)
    # 두산 Pilz 설정에는 응답 어댑터가 없어 계획 결과가 RViz(display_planned_path)로 안 간다. 검증 + 표시만 더한다
    # (시간 재배치는 안 함: Pilz 가 이미 시간을 붙여 주고, 로봇 코드는 경유 관절값만 쓴다)
    pilz.setdefault('response_adapters', ['default_planning_response_adapters/ValidateSolution',
                                          'default_planning_response_adapters/DisplayMotionPath'])
    return {
        'use_sim_time': False,
        'robot_description': _xacro(os.path.join(model_share, 'urdf', 'm0609.urdf.xacro'), MODEL_ARGS),
        'robot_description_semantic': _xacro(os.path.join(model_share, 'config', 'm0609.srdf.xacro'), MODEL_ARGS),
        'robot_description_kinematics': {GROUP: kinematics[GROUP]},
        'robot_description_planning': planning,
        'planning_pipelines': PIPELINES,
        'default_planning_pipeline': 'ompl',
        'ompl': _yaml(os.path.join(doosan_config, 'ompl_planning.yaml')),
        'pilz_industrial_motion_planner': pilz,
        'allow_trajectory_execution': False,           # 계획 전용
        'publish_robot_description_semantic': True,
        'publish_planning_scene': True,
        'publish_geometry_updates': True,
        'publish_state_updates': True,
        'publish_transforms_updates': True,
    }


def rviz_planner_defaults(pipeline='pilz_industrial_motion_planner', planner='PTP'):
    """RViz MotionPlanning 이 처음 고를 플래너 (로봇 코드와 같은 Pilz PTP).
    없으면 RViz 가 플래너 '' 로 보내 Pilz 가 "planner ID '' does not exist" 로 거절한다.
    이름은 moveit2 jazzy move_group_interface.cpp getDefaultPlannerId 그대로:
      'move_group/planning_pipelines/<pipeline>[.<group>].default_planner_config'
    라이브러리 기본값(RViz: <Move Group Namespace> + 'default_planning_pipeline')은 이름이 '/dsr01default_...' 가 되어
    넣지 않는다. RViz 는 목록 첫 라이브러리를 고르는데 지금까지 Pilz 였다 (OMPL 이 골라져도 플래너 '' 로 계획됨)."""
    base = f'move_group/planning_pipelines/{pipeline}'
    return {'move_group.default_planning_pipeline': pipeline,
            f'{base}.default_planner_config': planner,
            f'{base}.{GROUP}.default_planner_config': planner}


def setup(context):
    ns = context.launch_configurations['namespace']
    own = os.path.join(get_package_share_directory('work_bringup'), 'config', 'moveit')
    doosan = os.path.join(get_package_share_directory('dsr_moveit_config_m0609'), 'config')
    params = moveit_parameters(own, get_package_share_directory('m0609_gz'), doosan)
    out = [Node(package='moveit_ros_move_group', executable='move_group', namespace=ns, output='screen',
                parameters=[params])]
    if context.launch_configurations['fake_joint_states'].lower() == 'true':
        # Jazzy joint_state_publisher 는 모델을 robot_description '토픽' 으로 받는다 -> robot_state_publisher 가 낸다 (TF 도)
        out += [Node(package='robot_state_publisher', executable='robot_state_publisher', namespace=ns, output='log',
                     parameters=[{'robot_description': params['robot_description']}]),
                Node(package='joint_state_publisher', executable='joint_state_publisher', namespace=ns, output='log')]
    if context.launch_configurations['rviz'].lower() == 'true':
        out.append(Node(package='rviz2', executable='rviz2', namespace=ns, output='log',
                        arguments=['-d', os.path.join(own, 'moveit.rviz')],   # Move Group Namespace /dsr01
                        parameters=[{k: params[k] for k in ('robot_description', 'robot_description_semantic',
                                                            'robot_description_kinematics')},
                                    rviz_planner_defaults()]))
    return out


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('namespace', default_value='dsr01', description='robot.yaml robot.namespace 와 같게'),
        DeclareLaunchArgument('rviz', default_value='false', description='RViz 로 모델 · 계획 확인'),
        DeclareLaunchArgument('fake_joint_states', default_value='false',
                              description='로봇 없이 확인할 때 관절 0 을 /<namespace>/joint_states 로 (bringup 과 같이 쓰지 말 것)'),
        OpaqueFunction(function=setup)])
