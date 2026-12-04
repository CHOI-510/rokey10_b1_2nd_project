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
    # 11, 12 는 비워 둠 (예전 NOT_FOUND, LOW_CONFIDENCE)
    STALE_FRAME = 13
    NO_FRAME = 14
    NO_DEPTH = 15
    NO_CALIBRATION = 16
    HANG_NOT_SEEN = 17     # 걸기 직전 손목 카메라에 고리(ring) 또는 걸쇠(pin)가 안 보임

    # robot 20~
    ROBOT_BUSY = 20
    GRASP_FAILED = 21
    HANG_FAILED = 22
    MOTION_FAILED = 23
    UNKNOWN_POSE = 24
    # 25 는 비워 둠 (예전 GRIP_TOO_WIDE)
    ROBOT_SAFETY_STOP = 26  # 펜던트 비상정지·보호 정지 등으로 로봇 컨트롤러가 멈춤
    ROBOT_SETUP_FAILED = 27  # TCP·툴 무게를 robot.yaml 값으로 걸지 못함 (움직이기 전에 거절)
    HANDOFF_RETRY_READY = 28  # 하강 실패 뒤 공구를 쥔 채 HOME 복귀 확인

    # control 30~
    STOPPED = 30
    TIMEOUT = 31
    NO_SERVER = 32
    CANCELLED = 33
    CONTROL_LOST = 34      # 동작 중 관제 연결이 끊기거나 관제가 다시 시작됨

    # language 40~
    LLM_UNAVAILABLE = 40
    INVALID_COMMAND = 41
