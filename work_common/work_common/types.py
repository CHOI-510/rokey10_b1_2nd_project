# STATUS: COMMON | 관제 | Enum
"""공통 Enum. 메시지에는 .value 문자열로 들어간다."""
from enum import Enum


class StrEnum(str, Enum):
    def __str__(self):
        return self.value


class ControlState(StrEnum):
    READY = 'READY'
    BUSY = 'BUSY'
    WAIT_WORKER = 'WAIT_WORKER'
    STOPPED = 'STOPPED'


class Session(StrEnum):
    IDLE = 'IDLE'
    ASSEMBLY = 'ASSEMBLY'


class Command(StrEnum):
    START_ASSEMBLY = 'START_ASSEMBLY'
    DONE = 'DONE'
    REQUEST_TOOL = 'REQUEST_TOOL'
    NEXT_GUIDE = 'NEXT_GUIDE'
    TIDY = 'TIDY'
    CANCEL = 'CANCEL'
    STOP = 'STOP'
    RESUME = 'RESUME'
    TEXT = 'TEXT'          # 문장 -> 관제가 해석
    YES = 'YES'            # 되물은 것에 대한 답
    NO = 'NO'
    CONFIRM_STEP = 'CONFIRM_STEP'    # 관제 화면에서만


class JobKind(StrEnum):
    FETCH = 'FETCH'
    INSPECT = 'INSPECT'
    FASTEN = 'FASTEN'      # 옵션
    TIDY = 'TIDY'          # 작업대 스캔 -> STOW 여러 개로 분해
    STOW = 'STOW'


class JobReply(StrEnum):
    QUEUED = 'queued'
    STARTED = 'started'
    DUPLICATE = 'duplicate'
    REJECTED = 'rejected'
    DONE = 'done'
    PARSING = 'parsing'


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


class RobotGrip(StrEnum):
    EMPTY = 'EMPTY'
    HOLDING = 'HOLDING'
    UNKNOWN = 'UNKNOWN'


class Verdict(StrEnum):
    PASS = 'PASS'
    FAIL = 'FAIL'
    UNSURE = 'UNSURE'      # 사진으로 알 수 없음. 통과시키지 않는다


class Outcome(StrEnum):
    PASS = 'PASS'
    FAIL = 'FAIL'
    HOLD = 'HOLD'


# 작을수록 먼저. STOP 은 큐를 거치지 않고 즉시 처리.
PRIORITY = {
    JobKind.FETCH: 1,
    JobKind.INSPECT: 2,
    JobKind.FASTEN: 2,
    JobKind.TIDY: 3,
    JobKind.STOW: 3,
}
