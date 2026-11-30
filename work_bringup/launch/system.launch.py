"""전체 실행. 예) ros2 launch work_bringup system.launch.py mode:=real camera_mode:=udp

mode        fake | real      fake: 실제로 켜지 않은 파트를 fake 로 대신. real: fake 를 쓰지 않음
vision robot assembly        true: 실제 노드 실행
            true | false     false: 실행하지 않음 (fake 모드는 fake 로 대신, real 모드는 다른 PC 등에서 따로 실행)
                             안 쓰면 mode 에 따름 (fake -> false, real -> true)
voice       true | false     voice_node(문장 해석·마이크) + tts_node (fake 없음, 기본 true)
camera_mode real | udp | topic
            real : 이 PC 에 연결된 카메라 (cobot_camera 를 같이 실행)
            udp  : 다른 PC 가 보내는 H.264 UDP 를 받음 (컬러만. 손목 Depth 좌표는 못 씀)
            topic: 이미 나오는 ROS 토픽을 받음 (기본값. 카메라를 실행하지 않음)
모르는 인자나 잘못된 값이 있으면 아무것도 실행하지 않는다 (오타가 조용히 무시되지 않게)."""
import os

from ament_index_python.packages import PackageNotFoundError, get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, LogInfo, OpaqueFunction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch_ros.actions import Node

BOOL, AUTO = ('true', 'false'), ('auto', 'true', 'false')
ARGS = {    # 이름: (기본값, 쓸 수 있는 값 (None 이면 자유), 설명)
    'mode': ('fake', ('fake', 'real'), '전체 모드'),
    'vision': ('auto', AUTO, '실제 비전'),
    'robot': ('auto', AUTO, '실제 로봇'),
    'assembly': ('auto', AUTO, '실제 조립 판단 (GPT-4o, API 비용 발생)'),
    'voice': ('true', BOOL, '음성 (문장 해석 + TTS)'),
    'voice_input': ('none', ('none', 'mic'), 'mic: 마이크 사용 (keyboard 는 별도 터미널에서 voice_node 실행)'),
    'use_llm': ('false', BOOL, 'fake 모드에서도 문장 해석에 OpenAI 사용'),
    'camera_mode': ('topic', ('real', 'udp', 'topic'), '카메라 영상을 받는 방법'),
    'topic_format': ('raw', ('raw', 'compressed'), 'camera_mode:=topic 에서 받을 형식 (무선은 compressed 권장)'),
    'udp_port': ('5000', None, 'camera_mode:=udp 시작 포트 (top, side, robot 순서로 +0, +1, +2)'),
    'camera_config': ('default', None, 'camera_mode:=real 의 cobot_camera 설정 파일'),
    'tool_model': ('none', None, '공구 모델 (.pt)'),
    'scenario': ('normal', None, 'fake 시나리오'),
    'config_dir': ('default', None, '설정 폴더'),
    'db': ('true', BOOL, '결과 저장'),
    'gui': ('true', BOOL, '관제 모니터'),
    'status_view': ('false', BOOL, '작업자 화면'),
}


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


def build(a):
    base = {'mode': a['mode'], 'config_dir': a['config_dir']}
    real = {'mode': 'real', 'config_dir': a['config_dir']}
    camera = {'camera_mode': a['camera_mode'], 'topic_format': a['topic_format']}

    def node(package, executable, *params):
        merged = {k: v for p in params for k, v in p.items()}
        return Node(package=package, executable=executable, output='screen', parameters=[merged])

    out = camera_actions(a) + [node('work_control', 'control_node', base)]
    if a['vision']:
        out.append(node('work_vision', 'vision_node', real, camera, {'tool_model': a['tool_model']}))
    if a['robot']:
        out.append(node('work_robot', 'robot_node', real))
    if a['assembly']:
        out.append(node('work_assembly', 'assembly_node', real))
    if a['mode'] == 'fake' and not (a['vision'] and a['robot'] and a['assembly']):
        out.append(node('work_fake', 'fake_world', base, {
            'scenario': a['scenario'], 'provide_vision': not a['vision'],
            'provide_robot': not a['robot'], 'provide_judge': not a['assembly']}))
    if a['voice']:
        out += [node('work_voice', 'voice_node', base, {'input_mode': a['voice_input'],
                                                        'use_llm_in_fake': a['use_llm']}),
                node('work_voice', 'tts_node', base)]
    if a['db']:
        out.append(node('work_database', 'db_node', base))
    if a['status_view']:
        out.append(node('work_ui', 'status_view', base))
    if a['gui']:
        out.append(node('work_control', 'admin_gui', base, camera))
    return out


def summary(a):
    off = 'fake' if a['mode'] == 'fake' else '실행 안 함'
    parts = '  '.join(f'{p}={"실제" if a[p] else off}' for p in ('vision', 'robot', 'assembly'))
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
