# STATUS: COMMON | 관제 | 에러 코드
"""공통 에러 코드. 모든 서비스·Action 응답의 error_code 는 이 값만 쓴다."""
from enum import IntEnum


class ErrorCode(IntEnum):
    OK = 0
    NOT_IMPLEMENTED = 1
    INVALID_REQUEST = 2
    INTERNAL = 3

    # vision 10~
    VIEW_NOT_SUPPORTED = 10
    NOT_FOUND = 11
    LOW_CONFIDENCE = 12
    STALE_FRAME = 13
    NO_FRAME = 14
    NO_DEPTH = 15
    NO_CALIBRATION = 16

    # robot 20~
    ROBOT_BUSY = 20
    GRASP_FAILED = 21
    HANG_FAILED = 22
    MOTION_FAILED = 23
    UNKNOWN_POSE = 24
    GRIP_TOO_WIDE = 25

    # control 30~
    STOPPED = 30
    TIMEOUT = 31
    NO_SERVER = 32
    CANCELLED = 33
    CONTROL_LOST = 34      # 동작 중 관제 연결이 끊기거나 관제가 다시 시작됨

    # language 40~
    LLM_UNAVAILABLE = 40
    INVALID_COMMAND = 41
