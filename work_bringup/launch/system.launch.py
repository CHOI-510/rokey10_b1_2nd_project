"""전체 실행. 예) ros2 launch work_bringup system.launch.py mode:=real camera_mode:=udp
인자와 설명은 아래 ARGS 한 곳에 있다 (ros2 launch work_bringup system.launch.py --show-args).
vision / robot / assembly 가 auto 면 mode 에 따른다 (fake -> fake 노드로 대신, real -> 실제 노드).
hands 는 실험 기능이라 기본 false (fake 모드는 fake 로 대신, real 모드는 실행하지 않음). 쓸 때만 hands:=true.
false 면 실행하지 않는다 (fake 모드는 fake 로 대신, real 모드는 다른 PC 등에서 따로 실행).
모르는 인자나 잘못된 값이 있으면 아무것도 실행하지 않는다 (오타가 조용히 무시되지 않게)."""
import os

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
    'assembly': ('auto', AUTO, '실제 조립 판단 (GPT-4o, API 비용 발생)'),
    'hands': ('false', BOOL, '실제 손 찾기 (실험 기능. OpenCV, hands.yaml llm_confirm 이면 GPT-4o 비용)'),
    'voice': ('true', BOOL, '음성 (문장 해석 + TTS)'),
    'voice_input': ('none', ('none', 'mic'), 'mic: 마이크 사용 (keyboard 는 별도 터미널에서 voice_node 실행)'),
    'use_llm': ('false', BOOL, 'fake 모드에서도 문장 해석에 OpenAI 사용'),
    'camera_mode': ('topic', ('real', 'udp', 'topic'), '카메라 영상을 받는 방법'),
    'topic_format': ('raw', ('raw', 'compressed'), 'camera_mode:=topic 에서 받을 형식 (무선은 compressed 권장)'),
    'udp_port': ('5000', None, 'camera_mode:=udp 시작 포트 (top, side, robot 순서로 +0, +1, +2)'),
    'camera_config': ('default', None, 'camera_mode:=real 의 cobot_camera 설정 파일'),
    'tool_model': ('none', None, '공구 모델 (.pt)'),
    'hang_model': ('none', None, '걸기 모델 (.pt): 손목 카메라용 ring(공구 고리)·pin(타공판 걸쇠)'),
    'scenario': ('normal', None, 'fake 시나리오'),
    'config_dir': ('default', None, '설정 폴더'),
    'db': ('true', BOOL, '결과 저장'),
    'gui': ('true', BOOL, '관제 모니터'),
    'rosbridge': ('true', BOOL, '웹 작업자 화면용 rosbridge WebSocket (rosbridge_server 필요, 없으면 건너뜀)'),
    'rosbridge_port': ('9090', None, 'rosbridge WebSocket 포트'),
}

# 웹 작업자 화면이 rosbridge 로 쓸 수 있는 것만 연다. rosbridge 에는 인증이 없으므로 로봇 Action·heartbeat·비전 등은 막는다.
# 이름은 work_common/names.py 와 같아야 한다 (test_launch 가 확인)
WEB_TOPICS = ['/work/control_status', '/work/announce', '/work/event_log']
WEB_SERVICES = ['/work/job_command', '/work/emergency_stop']
# 웹 작업자 화면 카메라 (구독만). 압축 컬러 영상만 연다: raw 는 WebSocket 으로 보내기엔 너무 크고, depth 는 화면에 필요 없다.
# 패턴으로 열어서 cameras.yaml 에 카메라를 더해도 고칠 필요가 없다 (cobot_camera 의 /camera/<view>/image_raw/compressed).
WEB_CAMERA_TOPICS = ['/camera/*/image_raw/compressed']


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
    if not a['rosbridge_port'].isdigit() or not 1 <= int(a['rosbridge_port']) <= 65535:
        problems.append(f'rosbridge_port:={a["rosbridge_port"]} 는 1~65535 이어야 함')
    if problems:
        raise ValueError('실행 인자 오류\n- ' + '\n- '.join(problems))
    for name in ('vision', 'robot', 'assembly'):
        if a[name] == 'auto':
            a[name] = 'true' if a['mode'] == 'real' else 'false'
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

    out = camera_actions(a) + rosbridge_actions(a) + [node('work_control', 'control_node', base)]
    if a['vision']:
        out.append(node('work_vision', 'vision_node', real, camera, {'tool_model': a['tool_model'], 'hang_model': a['hang_model']}))
    if a['robot']:
        out.append(node('work_robot', 'robot_node', real))
    if a['assembly']:
        out.append(node('work_assembly', 'assembly_node', real))
    if a['hands']:
        out.append(node('work_hands', 'hands_node', real))
    if a['mode'] == 'fake' and not (a['vision'] and a['robot'] and a['assembly'] and a['hands']):
        out.append(node('work_fake', 'fake_world', base, {
            'scenario': a['scenario'], 'provide_vision': not a['vision'],
            'provide_robot': not a['robot'], 'provide_judge': not a['assembly'], 'provide_hands': not a['hands']}))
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
    parts = '  '.join(f'{p}={"실제" if a[p] else off}' for p in ('vision', 'robot', 'assembly', 'hands'))
    return f'[work] mode={a["mode"]}  {parts}  voice={"켬" if a["voice"] else "끔"}  camera={a["camera_mode"]}'


def setup(context):
    a = read_args(dict(context.launch_configurations))
    return [LogInfo(msg=summary(a)), *build(a)]


def generate_launch_description():
    return LaunchDescription([
        *[DeclareLaunchArgument(name, default_value=default,
                                description=text + (f' ({" | ".join(choices)})' if choices else ''))
          for name, (default, choices, text) in ARGS.items()],
        OpaqueFunction(function=setup)])
