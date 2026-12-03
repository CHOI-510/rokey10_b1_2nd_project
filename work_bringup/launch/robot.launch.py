"""
robot.launch.py — 두산 M0609 + RG2 로봇 bringup (work_project)
================================================================
관리: 관제(정쓰). 출처: 1차 프로젝트 box_bringup/launch/robot.launch.py (github.com/CHOI-510/rokey10_b1_1st_project) 그대로.
m0609_rg2_bringup/launch/bringup.launch.py(수업 패키지)와 같은 노드를 띄우되 두 가지만 다르다. (원본 패키지는 고치지 않는다)

  1. gripper_driver (기본 false): OnRobot RG2 드라이버(OnRobotRGControllerServer)를 띄우지 않는다.
     로봇 노드(DsrMotion)는 RG2 를 Modbus 로 직접 쓰는데 Compute Box 는 동시 접속이 1개라
     드라이버가 떠 있으면 로봇 노드가 그리퍼를 못 잡는다. 손가락 관절은 joint_state_publisher 가 0 으로 채워서
     move_group 의 로봇 상태도 빠짐없이 채워진다.
  2. rviz (기본 false)
  3. dsr_controller2 로거는 WARN 이상만 (로봇 노드의 0.1 초 상태 읽기마다 찍히는 INFO 를 숨김)
  4. robot_description 은 work_bringup/urdf/m0609_rg2_driver.urdf.xacro (팔 + 두산 ros2_control 은 dsr_description2 원본,
     RG2 · 브라켓은 m0609_rg2_bringup/urdf 매크로). 수업 패키지 판마다 xacro/ 폴더가 있기도 없기도 해서
     (공용 노트북 판에는 없음) m0609_rg2_bringup/xacro/my_m0609_rg2.urdf.xacro 에 기대지 않는다.
     RG2 · 카메라 매크로 파일이 없으면 그 부분만 빼고 팔만 띄운다 (두산 제어에는 팔 관절만 필요).

수업 패키지의 bringup_camera.launch.py 는 real 모드에서 OnRobot 드라이버와 realsense2_camera_node 를 띄워
그리퍼(Modbus)와 손목 카메라(cobot_camera robot_view)를 뺏으므로 쓰지 않는다.

사용 (보통은 system.launch.py 가 robot:=true 일 때 이걸 포함해서 띄운다)
  ros2 launch work_bringup robot.launch.py mode:=virtual          # 에뮬레이터
  ros2 launch work_bringup robot.launch.py mode:=real             # 실제 로봇 (host 192.168.1.100)
  host·port 는 mode 에 맞춰 기본값이 정해진다 (virtual 127.0.0.1 / real 192.168.1.100, 12345)
================================================================
"""
import os

from ament_index_python.packages import PackageNotFoundError, get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, LogInfo, RegisterEventHandler
from launch.conditions import IfCondition
from launch.event_handlers import OnProcessExit
from launch.substitutions import (Command, FindExecutable, LaunchConfiguration, PathJoinSubstitution,
                                  PythonExpression)
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare

REAL_HOST = '192.168.1.100'
VIRTUAL_HOST = '127.0.0.1'


def share_of(pkg):
    try:
        return get_package_share_directory(pkg)
    except PackageNotFoundError:
        return None


def gripper_model():
    """(m0609_rg2_bringup share 또는 None, rg2, camera, 안내). 매크로 파일이 실제로 있을 때만 켠다."""
    share = share_of('m0609_rg2_bringup')
    if share is None:
        return None, False, False, 'm0609_rg2_bringup 없음 -> 팔만 (가상 그리퍼 노드 · RViz 설정도 없음)'
    rg2 = (os.path.isfile(os.path.join(share, 'urdf', 'onrobot_rg2_model_macro.xacro'))
           and share_of('onrobot_rg_description') is not None)
    camera = rg2 and (os.path.isfile(os.path.join(share, 'urdf', 'realsense_bracket.urdf.xacro'))
                      and share_of('realsense2_description') is not None)
    if camera:
        note = 'RG2 + 손목 브라켓/카메라'
    elif rg2:
        note = 'RG2 (브라켓 파일 또는 realsense2_description 없음 -> 카메라 모델 뺌)'
    else:
        note = 'RG2 매크로(m0609_rg2_bringup/urdf, onrobot_rg_description) 없음 -> 팔만'
    return share, rg2, camera, note


def generate_launch_description():
    mode = LaunchConfiguration('mode')
    host = LaunchConfiguration('host')
    port = LaunchConfiguration('port')

    args = [
        DeclareLaunchArgument('mode', default_value='virtual', choices=['virtual', 'real'],
                              description='virtual (에뮬레이터) | real (실제 로봇)'),
        DeclareLaunchArgument('host', description='로봇 IP (기본: real 192.168.1.100 / virtual 127.0.0.1)',
                              default_value=PythonExpression(
                                  ["'", REAL_HOST, "' if '", mode, "' == 'real' else '", VIRTUAL_HOST, "'"])),
        DeclareLaunchArgument('port', default_value='12345'),
        DeclareLaunchArgument('gripper_driver', default_value='false',
                              description='OnRobot 드라이버 (true면 파트의 Modbus 그리퍼 접속과 충돌)'),
        DeclareLaunchArgument('rviz', default_value='false'),
    ]

    is_virtual = IfCondition(PythonExpression(["'", mode, "' == 'virtual'"]))
    real_and_driver = IfCondition(PythonExpression(
        ["'", mode, "' == 'real' and '", LaunchConfiguration('gripper_driver'), "'.lower() == 'true'"]))

    share, rg2, camera, note = gripper_model()
    xacro_file = os.path.join(get_package_share_directory('work_bringup'), 'urdf', 'm0609_rg2_driver.urdf.xacro')
    rviz_config = os.path.join(share, 'rviz', 'default.rviz') if share else ''

    robot_description = ParameterValue(Command([
        FindExecutable(name='xacro'), ' ', xacro_file,
        ' name:=dsr01', ' host:=', host, ' port:=', port, ' mode:=', mode,
        ' model:=m0609', ' update_rate:=100',
        f' rg2:={str(rg2).lower()}', f' camera:={str(camera).lower()}',
    ]), value_type=str)

    # [virtual] 이전 에뮬레이터 컨테이너 정리 → 에뮬레이터 실행 (원본과 같음)
    emulator_cleanup = ExecuteProcess(
        cmd=['bash', '-c', 'docker rm -f dsr01_emulator 2>/dev/null || true'],
        condition=is_virtual, output='log')
    run_emulator = Node(
        package='dsr_bringup2', executable='run_emulator', namespace='dsr01',
        parameters=[{'name': 'dsr01'}, {'host': host}, {'port': port}, {'mode': mode},
                    {'model': 'm0609'}, {'gripper': 'none'}, {'mobile': 'none'}],
        condition=is_virtual, output='screen')
    start_emulator = RegisterEventHandler(OnProcessExit(target_action=emulator_cleanup, on_exit=[run_emulator]))

    control_node = Node(
        package='controller_manager', executable='ros2_control_node', namespace='dsr01',
        parameters=[{'robot_description': robot_description}, {'update_rate': 100},
                    PathJoinSubstitution([FindPackageShare('dsr_controller2'), 'config', 'dsr_controller2.yaml'])],
        # 로봇 노드가 0.1 초마다 상태를 읽을 때마다 'get_robot_state_cb() called ...' 가 INFO 로 찍혀 로그가 묻힌다.
        # 이 로거만 WARN 이상 (컨트롤러 알람 level 2 이상은 그대로 보임)
        ros_arguments=['--log-level', 'dsr_controller2:=warn'],
        output='both')
    jsb_spawner = Node(
        package='controller_manager', executable='spawner', namespace='dsr01',
        arguments=['joint_state_broadcaster', '-c', 'controller_manager'])
    controller_spawner = Node(
        package='controller_manager', executable='spawner', namespace='dsr01',
        arguments=['dsr_controller2', '-c', 'controller_manager'])
    delay_controller = RegisterEventHandler(OnProcessExit(target_action=jsb_spawner, on_exit=[controller_spawner]))

    # [virtual] 가상 그리퍼 서비스 (원본과 같음. 로봇 노드는 Modbus 직접이라 쓰지 않음)
    has_script = share is not None and os.path.isfile(
        os.path.join(os.path.dirname(os.path.dirname(share)), 'lib', 'm0609_rg2_bringup', 'gripper_virtual_node.py'))
    gripper_virtual = Node(
        package='m0609_rg2_bringup', executable='gripper_virtual_node.py', namespace='dsr01',
        name='gripper_virtual_node', condition=is_virtual, output='screen') if has_script else None

    # [real + gripper_driver:=true만] OnRobot 드라이버 + 폭 → 관절 변환 (기본은 끔)
    onrobot_driver = Node(
        package='onrobot_rg_control', executable='OnRobotRGControllerServer', namespace='dsr01',
        name='OnRobotRGControllerServer', output='screen',
        parameters=[{'/onrobot/control': 'modbus', '/onrobot/ip': '192.168.1.1', '/onrobot/port': 502,
                     '/onrobot/changer_addr': 65, '/onrobot/gripper': 'rg2', '/onrobot/offset': 5}],
        remappings=[('/joint_states', '/onrobot_joint_states')],
        condition=real_and_driver)
    gripper_joint_state = Node(
        package='m0609_rg2_bringup', executable='gripper_joint_state_publisher.py', namespace='dsr01',
        name='gripper_joint_state_publisher', condition=real_and_driver, output='screen') if share else None

    joint_state_publisher = Node(
        package='joint_state_publisher', executable='joint_state_publisher', namespace='dsr01',
        name='joint_state_publisher', parameters=[{'source_list': ['joint_states', 'gripper_joint_states']}])
    robot_state_publisher = Node(
        package='robot_state_publisher', executable='robot_state_publisher', namespace='dsr01',
        name='robot_state_publisher', output='both', parameters=[{'robot_description': robot_description}])
    static_tf = Node(
        package='tf2_ros', executable='static_transform_publisher', namespace='dsr01',
        name='static_transform_publisher', output='log',
        arguments=['0.0', '0.0', '0.0', '0.0', '0.0', '0.0', 'world', 'base_link'])
    rviz = Node(
        package='rviz2', executable='rviz2', namespace='dsr01', name='rviz2', output='log',
        arguments=['-d', rviz_config] if rviz_config else [], condition=IfCondition(LaunchConfiguration('rviz')))

    actions = [
        LogInfo(msg=f'[work] 두산 bringup: {note}'),
        emulator_cleanup, start_emulator, gripper_virtual,
        control_node, jsb_spawner, delay_controller,
        onrobot_driver, gripper_joint_state,
        joint_state_publisher, robot_state_publisher, static_tf, rviz,
    ]
    return LaunchDescription(args + [x for x in actions if x is not None])
