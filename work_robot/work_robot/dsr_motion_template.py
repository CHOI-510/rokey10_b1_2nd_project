# STATUS: TEMPLATE | 로봇 | 팀원 코드로 교체할 파일
"""DSR M0609 + RG2 제어. motion.py 의 Motion 함수를 모두 구현한다 (지킬 것도 motion.py 참고).
교체할 때는 robot_node.py 의 import 한 줄만 바꾼다.
참고 구현: core_project/core_robot/core_robot/real_fasten.py (DSR), cobot2/robot_control/robot_control/onrobot.py (RG2)"""
from .motion import Motion


class DsrMotion(Motion):
    """TODO(로봇 담당): DR_init 설정, DSR_ROBOT2 import, RG2 연결.
    연결 전에는 state() 가 UNKNOWN 이라 관제가 동작을 보내지 않는다."""

    def __init__(self, node, cfg):
        super().__init__()
        self.node, self.cfg = node, cfg
