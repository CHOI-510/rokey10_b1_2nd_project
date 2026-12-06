# STATUS: COMMON | 관제 | 토픽·서비스 이름
"""토픽·서비스·Action 이름. 코드에 문자열을 직접 쓰지 말고 여기서만 가져다 쓴다.
카메라 토픽은 config/cameras.yaml 에서 읽는다."""

# topics
CONTROL_STATUS = '/work/control_status'
EVENT_LOG = '/work/event_log'
TASK_RESULT = '/work/task_result'
ANNOUNCE = '/work/announce'
TEXT_RESULT = '/work/text_result'      # JobCommand(TEXT) 해석 결과 (text_id 로 짝 맞춤)
ROBOT_STATE = '/work/robot/state'
CONTROL_HEARTBEAT = '/work/control/heartbeat'

# services
JOB_COMMAND = '/work/job_command'
EMERGENCY_STOP = '/work/emergency_stop'
INSPECT_BOARD = '/work/vision/inspect_board'
LOCATE_TOOLS = '/work/vision/locate_tools'
LOCATE_HANG = '/work/vision/locate_hang'      # 걸기 직전 손목 카메라: 고리(ring)·걸쇠(pin)
CAPTURE_IMAGE = '/work/vision/capture_image'
PARSE_COMMAND = '/work/voice/parse_command'
JUDGE_ASSEMBLY = '/work/assembly/judge'
ASSEMBLY_STAGE = '/work/assembly/stage'
LOCATE_HAND = '/work/hands/locate'           # 작업자 손 찾기 (실험 기능, launch hands:=true)
LOCATE_HAND_XY = '/work/hand/locate'
LOCATE_HAND_DEPTH = '/work/vision/locate_hand_depth'
CAPTURE_HAND_FRAME = '/work/vision/capture_hand_frame'
LOCATE_PALM_MASK = '/work/hand/locate_palm_mask'
MEASURE_HAND_FRAME = '/work/vision/measure_hand_frame'
HANDOFF = '/work/robot/handoff'


def vision_preview_topic(view):
    return f'/work/vision/preview/{view}/compressed'


# preflight (로봇을 움직이지 않는 점검)
CHECK_VISION = '/work/vision/check'
CHECK_ROBOT = '/work/robot/check'
CHECK_ASSEMBLY = '/work/assembly/check'
CHECK_HANDS = '/work/hands/check'
RECOVER_ROBOT = '/work/robot/recover'     # SAFE_OFF 서보 다시 켜기 (움직이지 않음)
RELEASE_GRIPPER = '/work/robot/release_gripper'   # 그리퍼만 열기 (팔은 움직이지 않음)

# actions
MOVE_TO = '/work/robot/move_to'
PICK_PLACE = '/work/robot/pick_place'
