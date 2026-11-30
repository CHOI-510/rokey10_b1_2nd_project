# STATUS: COMMON | 관제 | ROS 시각 변환
"""builtin_interfaces/Time -> 정수 ns. 카메라 프레임과 RobotState 가 같은 함수를 쓴다."""


def to_ns(stamp):
    return stamp.sec * 1_000_000_000 + stamp.nanosec
