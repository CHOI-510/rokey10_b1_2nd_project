# STATUS: COMMON | 관제 | QoS
"""공통 QoS. 카메라는 cobot_camera 가 BEST_EFFORT 로 발행하므로 반드시 CAMERA_QOS 로 구독."""
from rclpy.qos import (DurabilityPolicy, HistoryPolicy, QoSProfile,
                       ReliabilityPolicy, qos_profile_sensor_data)

CAMERA_QOS = qos_profile_sensor_data

# 늦게 붙은 UI 도 마지막 상태를 받도록 transient_local
STATUS_QOS = QoSProfile(depth=1, history=HistoryPolicy.KEEP_LAST,
                        reliability=ReliabilityPolicy.RELIABLE,
                        durability=DurabilityPolicy.TRANSIENT_LOCAL)

EVENT_QOS = QoSProfile(depth=100, history=HistoryPolicy.KEEP_LAST,
                       reliability=ReliabilityPolicy.RELIABLE)

# 관제 생존 신호: 늦게 도착한 옛 신호가 쌓이지 않게 최신 것만, 재전송 없이
HEARTBEAT_QOS = QoSProfile(depth=1, history=HistoryPolicy.KEEP_LAST,
                           reliability=ReliabilityPolicy.BEST_EFFORT)
