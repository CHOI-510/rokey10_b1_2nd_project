# STATUS: COMMON | 관제 | 토픽·서비스 이름
"""토픽·서비스·Action 이름. 코드에 문자열을 직접 쓰지 말고 여기서만 가져다 쓴다.
카메라 토픽은 config/cameras.yaml 에서 읽는다."""

# topics
CONTROL_STATUS = '/work/control_status'
EVENT_LOG = '/work/event_log'
TASK_RESULT = '/work/task_result'
ANNOUNCE = '/work/announce'
ROBOT_STATE = '/work/robot/state'
CONTROL_HEARTBEAT = '/work/control/heartbeat'

# services
JOB_COMMAND = '/work/job_command'
EMERGENCY_STOP = '/work/emergency_stop'
INSPECT_BOARD = '/work/vision/inspect_board'
LOCATE_TOOLS = '/work/vision/locate_tools'
CAPTURE_IMAGE = '/work/vision/capture_image'
PARSE_COMMAND = '/work/voice/parse_command'
JUDGE_ASSEMBLY = '/work/assembly/judge'

# actions
MOVE_TO = '/work/robot/move_to'
PICK_PLACE = '/work/robot/pick_place'
