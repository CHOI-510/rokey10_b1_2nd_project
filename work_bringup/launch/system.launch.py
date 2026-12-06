"""전체 실행. 예) ros2 launch work_bringup system.launch.py mode:=real camera_mode:=udp
인자와 설명은 아래 ARGS 한 곳에 있다 (ros2 launch work_bringup system.launch.py --show-args).
vision / robot / assembly 가 auto 면 mode 에 따른다 (fake -> fake 노드로 대신, real -> 실제 노드).
false 면 실행하지 않는다 (fake 모드는 fake 로 대신, real 모드는 다른 PC 등에서 따로 실행).
bringup / moveit 이 auto 면 실제 로봇 노드(robot)를 따른다: 두산 드라이버(robot.launch.py, OnRobot 드라이버 없이)와
move_group(moveit.launch.py, 계획 전용)을 같이 띄워 launch 하나로 끝낸다. 로봇을 다른 곳에서 이미 켰으면 bringup:=false.
모르는 인자나 잘못된 값이 있으면 아무것도 실행하지 않는다 (오타가 조용히 무시되지 않게)."""
import os
import subprocess

from ament_index_python.packages import PackageNotFoundError, get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, LogInfo, OpaqueFunction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue

BOOL, AUTO = ('true', 'false'), ('auto', 'true', 'false')
ARGS = {    # 이름: (기본값, 쓸 수 있는 값 (None 이면 자유), 설명)
    'mode': ('fake', ('fake', 'real'), '전체 모드'),
    'vision': ('auto', AUTO, '실제 비전'),
    'robot': ('auto', AUTO, '실제 로봇'),
    'assembly': ('auto', AUTO, '실제 조립 판단 서비스'),
    'handoff': ('false', BOOL, '손 전달 활성화; false이면 기본 설정에서 FETCH HOLD'),
    'handoff_hand': ('false', BOOL, '탑뷰 손 검출 work_hand를 여기서 실행'),
    'handoff_model': ('', None, 'MediaPipe hand_landmarker.task 경로 (빈 값이면 WORK_HAND_MODEL)'),
    'handoff_python': ('', None, 'work_hand 가상환경 Python 경로'),
    'assembly_judge_backend': ('smolvlm2', ('smolvlm2', 'yolo', 'gpt4o'), '관제 조립 완료 판정 백엔드'),
    'assembly_judge_model': ('', None, 'SmolVLM2 어댑터 또는 YOLO 모델 경로 (빈 값이면 백엔드 기본 경로)'),
    'assembly_judge_python': ('', None, '완료 판정 모델 가상환경 Python 경로 (선택)'),
    'assembly_monitor': ('false', BOOL, '1~5단계 조립 상태 관측'),
    'assembly_stage_backend': ('yolo', ('yolo', 'smolvlm2'), '조립 상태 모델'),
    'assembly_stage_model': ('', None, 'YOLO 가중치 또는 SmolVLM2 어댑터 절대 경로'),
    'assembly_stage_topic': ('/camera/robot_view/image_raw', None, '조립 상태 카메라 토픽'),
    'assembly_stage_format': ('raw', ('raw', 'compressed'), '조립 상태 카메라 형식'),
    'assembly_stage_roi': ('[0.0, 0.0, 1.0, 1.0]', None, '조립 상태 ROI [left, top, right, bottom]'),
    'assembly_stage_python': ('', None, '조립 상태 모델 가상환경 Python 경로 (선택)'),
    'bringup': ('auto', AUTO, '두산 로봇 드라이버 (robot.launch.py, OnRobot 드라이버 없이). auto: 실제 로봇일 때'),
    'robot_mode': ('real', ('real', 'virtual'), 'bringup 대상: real 실제 로봇 / virtual 두산 에뮬레이터'),
    'robot_host': ('default', None, 'bringup 로봇 IP (default: real 192.168.1.100 / virtual 127.0.0.1)'),
    'moveit': ('auto', AUTO, 'MoveIt move_group (로봇 큰 이동 경로 계획 전용). auto: 실제 로봇일 때'),
    'voice': ('true', BOOL, '음성 (문장 해석 + TTS)'),
    'voice_input': ('none', ('none', 'mic'), 'mic: 마이크 사용 (keyboard 는 별도 터미널에서 voice_node 실행)'),
    'use_llm': ('false', BOOL, 'fake 모드에서도 문장 해석에 OpenAI 사용'),
    'camera_mode': ('topic', ('real', 'udp', 'topic'), '카메라 영상을 받는 방법'),
    'topic_format': ('raw', ('raw', 'compressed'), 'camera_mode:=topic 에서 받을 형식 (무선은 compressed 권장)'),
    'udp_port': ('5000', None, 'camera_mode:=udp 시작 포트 (top, side, robot 순서로 +0, +1, +2)'),
    'camera_config': ('default', None, 'camera_mode:=real 의 cobot_camera 설정 파일'),
    'vision_python': ('', None, '비전 모델 가상환경 Python 경로 (선택)'),
    'vision_device': ('0', None, '비전 추론 장치 (GPU 번호 또는 cpu)'),
    'tool_model': ('none', None, '공구 모델 (.pt)'),
    'hang_model': ('none', None, '걸기 모델 (.pt): 손목 카메라용 ring(공구 고리)·pin(타공판 걸쇠)'),
    'scenario': ('normal', None, 'fake 시나리오'),
    'config_dir': ('default', None, '설정 폴더'),
    'db': ('true', BOOL, '결과 저장'),
    'gui': ('true', BOOL, '관제 모니터'),
    'vision_preview': ('true', BOOL, '관제 모니터용 YOLO 검출 프레임 발행'),
    'rosbridge': ('true', BOOL, '웹 작업자 화면용 rosbridge WebSocket (rosbridge_server 필요, 없으면 건너뜀)'),
    'rosbridge_port': ('9090', None, 'rosbridge WebSocket 포트'),
}

# 웹 작업자 화면이 rosbridge 로 쓸 수 있는 것만 연다. rosbridge 에는 인증이 없으므로 로봇 Action·heartbeat·비전 등은 막는다.
# 이름은 work_common/names.py 와 같아야 한다 (test_launch 가 확인)
WEB_TOPICS = ['/work/control_status', '/work/announce', '/work/event_log', '/work/text_result']  # text_result: 채팅 문장 해석 결과
WEB_SERVICES = ['/work/job_command', '/work/emergency_stop']
# 웹 작업자 화면 카메라 (구독만). 압축 컬러 영상만 연다: raw 는 WebSocket 으로 보내기엔 너무 크고, depth 는 화면에 필요 없다.
# 패턴으로 열어서 cameras.yaml 에 카메라를 더해도 고칠 필요가 없다 (cobot_camera 의 /camera/<view>/image_raw/compressed).
WEB_CAMERA_TOPICS = ['/camera/*/image_raw/compressed']


def parse_roi(text):
    """'[l, t, r, b]' 또는 'l,t,r,b' -> [float x4] (0~1, l<r, t<b). 잘못되면 None."""
    try:
        roi = [float(v) for v in text.strip().strip('[]').split(',')]
    except ValueError:
        return None
    if len(roi) != 4 or not (0 <= roi[0] < roi[2] <= 1 and 0 <= roi[1] < roi[3] <= 1):
        return None
    return roi


def read_args(given):
    """실행 인자를 검사한다. 반환: {이름: 값} (true / false 는 bool). 잘못되면 ValueError."""
    unknown = sorted(set(given) - set(ARGS))
    problems = [f'모르는 인자: {", ".join(unknown)} (쓸 수 있는 인자: {", ".join(ARGS)})'] if unknown else []
    a = {}
    for name, (default, choices, _) in ARGS.items():
        value = given.get(name, default)
        a[name] = value.lower() if choices else value
        if choices and a[name] not in choices:
            problems.append(f'{name}:={value} 는 쓸 수 없음 (가능: {", ".join(choices)})')
    if not a['udp_port'].isdigit() or not 1 <= int(a['udp_port']) <= 65533:
        problems.append(f'udp_port:={a["udp_port"]} 는 1~65533 이어야 함')
    if not a['robot_host'] or any(c.isspace() for c in a['robot_host']):
        problems.append(f'robot_host:={a["robot_host"]!r} 는 쓸 수 없음')
    if not a['rosbridge_port'].isdigit() or not 1 <= int(a['rosbridge_port']) <= 65535:
        problems.append(f'rosbridge_port:={a["rosbridge_port"]} 는 1~65535 이어야 함')
    if a['assembly_monitor'] == 'true' and not os.path.exists(os.path.expanduser(a['assembly_stage_model'])):
        problems.append('assembly_stage_model에 존재하는 모델 경로를 지정해야 함')
    roi = parse_roi(a['assembly_stage_roi'])
    if roi is None:
        problems.append(f'assembly_stage_roi:={a["assembly_stage_roi"]} 는 [left, top, right, bottom] (0~1) 이어야 함')
    if problems:
        raise ValueError('실행 인자 오류\n- ' + '\n- '.join(problems))
    a['assembly_stage_roi'] = roi              # 노드에는 float 4개 리스트로 넘긴다
    for name in ('vision', 'robot', 'assembly'):
        if a[name] == 'auto':
            a[name] = 'true' if a['mode'] == 'real' else 'false'
    for name in ('bringup', 'moveit'):          # 실제 로봇 노드가 있을 때만 (fake_world 는 둘 다 안 씀)
        if a[name] == 'auto':
            a[name] = a['robot']
    return {k: v == 'true' if ARGS[k][1] in (BOOL, AUTO) else v for k, v in a.items()}


def camera_actions(a):
    if a['camera_mode'] == 'udp':
        return [Node(package='work_vision', executable='udp_camera', output='screen',
                     parameters=[{'config_dir': a['config_dir'], 'udp_port': int(a['udp_port'])}])]
    if a['camera_mode'] == 'topic':
        return []
    try:
        share = get_package_share_directory('cobot_camera')
    except PackageNotFoundError as e:
        raise RuntimeError('camera_mode:=real 에는 cobot_camera 패키지가 필요함 (빌드 후 source)') from e
    config = a['camera_config']
    if config == 'default':
        config = os.path.join(get_package_share_directory('work_bringup'), 'config', 'cobot_camera.yaml')
    if not os.path.isfile(config):
        raise RuntimeError(f'camera_config 파일이 없음: {config}')
    return [IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(share, 'launch', 'camera_bringup.launch.py')),
        launch_arguments={'config': config, 'enable_ros': 'true', 'enable_udp': 'false',
                          'enable_compressed': 'true', 'enable_compressed_color': 'true'}.items())]


MOVEIT_PACKAGES = ('moveit_ros_move_group', 'm0609_gz', 'dsr_moveit_config_m0609', 'm0609_rg2_bringup',
                   'realsense2_description')


def bringup_actions(a):
    """두산 드라이버 + 관절 상태 (/dsr01/joint_states). 로봇 노드 · move_group 이 둘 다 여기에 기댄다."""
    if not a['bringup']:
        return []
    for pkg in ('dsr_description2', 'dsr_controller2', 'dsr_bringup2'):      # 두산 드라이버는 꼭 있어야 함
        try:
            get_package_share_directory(pkg)
        except PackageNotFoundError as e:
            raise RuntimeError(f'bringup 에는 doosan-robot2 의 {pkg} 가 필요함 '
                               '(빌드 후 install/setup.bash source). 로봇을 따로 켰으면 bringup:=false') from e
    args = {'mode': a['robot_mode']}
    if a['robot_host'] != 'default':
        args['host'] = a['robot_host']
    path = os.path.join(get_package_share_directory('work_bringup'), 'launch', 'robot.launch.py')
    return [IncludeLaunchDescription(PythonLaunchDescriptionSource(path), launch_arguments=args.items())]


def moveit_actions(a):
    """로봇 노드가 쓰는 move_group. 패키지가 없으면 알리고 건너뛴다: robot.yaml moveit.required: true 면
    로봇 노드의 시작 점검이 'MoveIt 없음' 으로 READY 를 막으므로 조용히 지나가지 않는다."""
    if not a['moveit']:
        return []
    missing = []
    for pkg in MOVEIT_PACKAGES:
        try:
            get_package_share_directory(pkg)
        except PackageNotFoundError:
            missing.append(pkg)
    if missing:
        return [LogInfo(msg=f'[work] MoveIt 패키지가 없어 move_group 을 띄우지 않음: {", ".join(missing)} '
                            '(로봇 시작 점검에서 MoveIt 없음으로 막힘. 끄려면 moveit:=false)')]
    path = os.path.join(get_package_share_directory('work_bringup'), 'launch', 'moveit.launch.py')
    return [IncludeLaunchDescription(PythonLaunchDescriptionSource(path))]


def gripper_driver_running():
    """OnRobot ROS 드라이버가 떠 있나. Compute Box 는 동시 접속 1개라 떠 있으면 로봇 노드가 RG2 를 못 잡는다.
    수업 bringup(m0609_rg2_bringup bringup*.launch.py real) 을 켜면 같이 뜬다."""
    try:
        return subprocess.run(['pgrep', '-f', 'OnRobotRGControllerServer'], capture_output=True, timeout=2).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def gripper_warning(a):
    if a['robot'] and gripper_driver_running():
        return [LogInfo(msg='[work] 경고: OnRobot 드라이버(OnRobotRGControllerServer)가 떠 있음 -> 로봇 노드가 RG2 에 '
                            '접속 못 함. pkill -f OnRobotRGControllerServer 후 다시 실행 (수업 bringup 대신 bringup:=true)')]
    return []


def rosbridge_globs():
    """rosbridge·rosapi 의 허용 목록. 값은 "['/a', '/b']" 모양의 문자열이어야 한다 (rosbridge 가 직접 나눈다)."""
    def glob(names):
        return '[' + ', '.join(f"'{n}'" for n in names) + ']'
    return {'topics_glob': glob(WEB_TOPICS + WEB_CAMERA_TOPICS), 'services_glob': glob(WEB_SERVICES),
            'params_glob': glob(['__none__'])}            # 비우면 "전부 허용": 노드 파라미터는 못 바꾸게


def rosbridge_actions(a):
    """웹 작업자 화면(work_ui)용. 없어도 관제·로봇은 돌아가야 하므로 패키지가 없으면 알리고 건너뛴다.
    rosbridge 의 XML launch 를 쓰면 목록 문자열이 YAML 배열로 바뀌어 노드가 죽으므로, 노드를 직접 띄우고 문자열로 못 박는다."""
    if not a['rosbridge']:
        return []
    try:
        get_package_share_directory('rosbridge_server')
        get_package_share_directory('rosapi')
    except PackageNotFoundError:
        return [LogInfo(msg='[work] rosbridge_server 가 없어 웹 작업자 화면을 쓸 수 없음 '
                            '(sudo apt install ros-jazzy-rosbridge-suite). 나머지는 그대로 실행')]
    globs = {k: ParameterValue(v, value_type=str) for k, v in rosbridge_globs().items()}
    return [Node(package='rosbridge_server', executable='rosbridge_websocket', name='rosbridge_websocket',
                 output='screen', parameters=[{'port': int(a['rosbridge_port']), **globs}]),
            Node(package='rosapi', executable='rosapi_node', name='rosapi', output='screen', parameters=[globs])]


def build(a):
    base = {'mode': a['mode'], 'config_dir': a['config_dir']}
    real = {'mode': 'real', 'config_dir': a['config_dir']}
    camera = {'camera_mode': a['camera_mode'], 'topic_format': a['topic_format']}

    def node(package, executable, *params):
        merged = {k: v for p in params for k, v in p.items()}
        return Node(package=package, executable=executable, output='screen', parameters=[merged])

    out = (gripper_warning(a) + bringup_actions(a) + moveit_actions(a) + camera_actions(a) + rosbridge_actions(a)
           + [node('work_control', 'control_node', base, {'handoff_enabled': a['handoff']})])
    if a['handoff_hand']:
        hand_params = {'config_dir': '' if a['config_dir'] == 'default' else a['config_dir']}
        if a['handoff_model']:
            hand_params['model_path'] = a['handoff_model']
        out.append(Node(package='work_hand', executable='work_hand', output='screen',
                        prefix=a['handoff_python'] or None, parameters=[hand_params]))
    if a['vision']:
        out.append(Node(package='work_vision', executable='vision_node', output='screen',
                        prefix=a['vision_python'] or None, parameters=[{
                            **real, **camera, 'tool_model': a['tool_model'], 'hang_model': a['hang_model'],
                            'vision_preview': a['vision_preview'],
                            'device': ParameterValue(a['vision_device'], value_type=str),
                        }]))
    if a['robot']:
        out.append(node('work_robot', 'robot_node', real))
    if a['assembly_monitor']:
        out.append(Node(package='work_assembly', executable='assembly_stage_node', output='screen',
                        prefix=a['assembly_stage_python'] or None, parameters=[{
                            'backend': a['assembly_stage_backend'], 'model_path': a['assembly_stage_model'],
                            'camera_topic': a['assembly_stage_topic'], 'source': a['assembly_stage_format'],
                            'roi': a['assembly_stage_roi'],
                        }]))
    if a['assembly']:
        out.append(Node(package='work_assembly', executable='assembly_node', output='screen',
                        prefix=a['assembly_judge_python'] or None, parameters=[{
                            **real, 'judge_backend': a['assembly_judge_backend'],
                            'judge_model': a['assembly_judge_model'],
                        }]))
    fake_hand = a['handoff'] and not a['handoff_hand']
    if a['mode'] == 'fake' and (fake_hand or not (a['vision'] and a['robot'] and a['assembly'])):
        out.append(node('work_fake', 'fake_world', base, {
            'scenario': a['scenario'], 'provide_vision': not a['vision'],
            'provide_robot': not a['robot'], 'provide_judge': not a['assembly'],
            'handoff_enabled': a['handoff'], 'provide_hand_xy': fake_hand}))
    if a['voice']:
        out += [node('work_voice', 'voice_node', base, {'input_mode': a['voice_input'],
                                                        'use_llm_in_fake': a['use_llm']}),
                node('work_voice', 'tts_node', base)]
    if a['db']:
        out.append(node('work_database', 'db_node', base))
    if a['gui']:
        out.append(node('work_control', 'admin_gui', base, camera))
    return out


def summary(a):
    off = 'fake' if a['mode'] == 'fake' else '실행 안 함'
    parts = '  '.join(f'{p}={"실제" if a[p] else off}' for p in ('vision', 'robot', 'assembly'))
    robot = (f'bringup={a["robot_mode"] if a["bringup"] else "끔"}  moveit={"켬" if a["moveit"] else "끔"}  ')
    return f'[work] mode={a["mode"]}  {parts}  {robot}voice={"켬" if a["voice"] else "끔"}  camera={a["camera_mode"]}'


def system_actions(given):
    a = read_args(given)
    return [LogInfo(msg=summary(a)), *build(a)]


def setup(context):
    return system_actions(dict(context.launch_configurations))


def declare_system_arguments(defaults=None):
    defaults = defaults or {}
    return [
        DeclareLaunchArgument(name, default_value=defaults.get(name, default),
                              description=text + (f' ({" | ".join(choices)})' if choices else ''))
        for name, (default, choices, text) in ARGS.items()
    ]


def generate_launch_description():
    return LaunchDescription([*declare_system_arguments(), OpaqueFunction(function=setup)])
