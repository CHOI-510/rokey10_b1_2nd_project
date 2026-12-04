# STATUS: COMMON | 관제 | Enum
"""공통 Enum. 메시지에는 .value 문자열로 들어간다."""
from enum import Enum


class StrEnum(str, Enum):
    def __str__(self):
        return self.value


class ControlState(StrEnum):
    CHECKING = 'CHECKING'      # 시작 점검(preflight) 중
    READY = 'READY'
    BUSY = 'BUSY'
    WAIT_WORKER = 'WAIT_WORKER'
    STOPPED = 'STOPPED'


class Session(StrEnum):
    IDLE = 'IDLE'
    ASSEMBLY = 'ASSEMBLY'


class Command(StrEnum):
    START_ASSEMBLY = 'START_ASSEMBLY'
    END_ASSEMBLY = 'END_ASSEMBLY'    # 조립 그만하기 (항상 되묻고, 네면 정리 시작)
    DONE = 'DONE'
    REQUEST_TOOL = 'REQUEST_TOOL'
    NEXT_GUIDE = 'NEXT_GUIDE'
    TIDY = 'TIDY'
    CANCEL = 'CANCEL'
    STOP = 'STOP'
    RESUME = 'RESUME'
    HOME = 'HOME'                    # 홈 자세로 (작업이 없고 그리퍼가 비었을 때)
    RELEASE_GRIPPER = 'RELEASE_GRIPPER'   # 그리퍼만 열기 (멈춰 있을 때도. 쥔 공구는 떨어진다)
    TEXT = 'TEXT'          # 문장 -> 관제가 해석
    YES = 'YES'            # 되물은 것에 대한 답
    NO = 'NO'
    CONFIRM_STEP = 'CONFIRM_STEP'    # 관제 화면에서만
    PREFLIGHT = 'PREFLIGHT'          # 점검 다시 하기 (로봇은 움직이지 않음)


class JobKind(StrEnum):
    FETCH = 'FETCH'
    INSPECT = 'INSPECT'
    FASTEN = 'FASTEN'      # 옵션
    TIDY = 'TIDY'          # 작업대 스캔 -> STOW 여러 개로 분해
    STOW = 'STOW'
    HOME = 'HOME'


class JobReply(StrEnum):
    QUEUED = 'queued'
    STARTED = 'started'
    DUPLICATE = 'duplicate'
    REJECTED = 'rejected'
    DONE = 'done'
    PARSING = 'parsing'


class TextOutcome(StrEnum):
    """TextResult.result: 문장(TEXT) 하나를 해석한 결과."""
    EXECUTED = 'EXECUTED'          # 해석한 명령을 실행·접수함
    CONFIRM = 'CONFIRM'            # 되물음 (confirm_question)
    REJECTED = 'REJECTED'          # 명령은 알아들었지만 관제가 거절 (reason)
    UNRECOGNIZED = 'UNRECOGNIZED'  # 명령을 못 찾음 -> 화면은 일반 대화로 넘겨도 됨
    PARSE_ERROR = 'PARSE_ERROR'    # 해석기(work_voice) 응답 없음
    IGNORED = 'IGNORED'            # STOP 이 끼었거나 그 사이 질문이 바뀌어 버림


UNRECOGNIZED_COMMAND = 'unrecognized_command'   # TextResult.reason (UI 일반 대화 전환 기준)


class ToolLocation(StrEnum):
    SLOT = 'SLOT'
    HANDED = 'HANDED'
    FLOOR = 'FLOOR'
    UNKNOWN = 'UNKNOWN'


class Origin(StrEnum):
    FAKE = 'FAKE'
    REAL = 'REAL'


class RobotMotion(StrEnum):
    MOVING = 'MOVING'
    STOPPED = 'STOPPED'
    UNKNOWN = 'UNKNOWN'


class RobotSafety(StrEnum):
    """로봇 컨트롤러의 안전 상태 (RobotState.safety). 펜던트 비상정지는 여기로 알아차린다."""
    NORMAL = 'NORMAL'
    EMERGENCY_STOP = 'EMERGENCY_STOP'      # 펜던트·하드웨어 비상정지 버튼
    SAFETY_STOP = 'SAFETY_STOP'            # 보호 정지 (충돌 감지, 토크 초과 등)
    SAFE_OFF = 'SAFE_OFF'                  # 서보 꺼짐 (비상정지를 푼 뒤 등). 사람이 RESUME 하면 서보만 다시 켠다
    NOT_READY = 'NOT_READY'                # 초기화 중, 티칭 모드 등
    UNKNOWN = 'UNKNOWN'                    # 읽을 수 없음 (Motion.safety 미구현 포함)


# 이 상태면 관제는 멈추고(STOPPED) 로봇은 goal 을 받지 않는다
SAFETY_HALT = (RobotSafety.EMERGENCY_STOP, RobotSafety.SAFETY_STOP, RobotSafety.SAFE_OFF, RobotSafety.NOT_READY)


class RobotGrip(StrEnum):
    EMPTY = 'EMPTY'
    HOLDING = 'HOLDING'
    UNKNOWN = 'UNKNOWN'


class Verdict(StrEnum):
    PASS = 'PASS'
    FAIL = 'FAIL'
    UNSURE = 'UNSURE'      # 사진으로 알 수 없음. 통과시키지 않는다


VERDICT_MANUAL = 'MANUAL'  # 사람이 관제 화면에서 확인하고 통과시킨 것 (판단 결과로는 받지 않으므로 Verdict 밖에 둔다)


class Level(StrEnum):
    """preflight 항목 결과"""
    OK = 'OK'
    WARN = 'WARN'
    FAIL = 'FAIL'


class PreflightState(StrEnum):
    NONE = ''
    CHECKING = 'CHECKING'
    PASSED = 'PASSED'
    FAILED = 'FAILED'


class Outcome(StrEnum):
    PASS = 'PASS'
    FAIL = 'FAIL'
    HOLD = 'HOLD'


# 작을수록 먼저. STOP 은 큐를 거치지 않고 즉시 처리. 우선순위는 여기 한 곳에만 둔다.
PRIORITY = {
    JobKind.HOME: 1,
    JobKind.FETCH: 1,
    JobKind.INSPECT: 2,
    JobKind.FASTEN: 2,
    JobKind.TIDY: 3,
    JobKind.STOW: 3,
}
