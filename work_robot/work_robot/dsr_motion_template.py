# STATUS: TEMPLATE | 로봇 | 팀원 코드로 교체할 파일
"""DSR M0609 + RG2 제어. motion.py 의 Motion 함수를 모두 구현한다 (지킬 것도 motion.py 참고).
교체할 때는 robot_node.py 의 import 한 줄만 바꾼다.
참고 구현: core_project/core_robot/core_robot/real_fasten.py (DSR), cobot2/robot_control/robot_control/onrobot.py (RG2)"""
from .motion import Motion


class DsrMotion(Motion):
    """TODO(로봇 담당): DR_init 설정, DSR_ROBOT2 import, RG2 연결.
    연결 전에는 state() 가 UNKNOWN 이라 관제가 동작을 보내지 않는다.
    self_check() 도 구현한다 (관제 시작 점검): DSR 서비스·RG2 응답, 쓸 자세가 있는지. 움직이지 않는다.
    safety() 는 펜던트 비상정지를 알리는 곳이다: return dsr_safety(get_robot_state()) (motion.py 의 표 사용).
    recover_safe_off() 는 SAFE_OFF 일 때만 set_robot_control(3) 으로 서보를 켠다 (robot_node 가 상태를 다시 확인한다).
    approach_hook·leave_hook·hang 은 후크 기본 공구 기준 자세(default_grasp_posx)를
    tool['loop_to_grasp_mm'] 로 보정한다 (control.yaml tidy.any_hook: true 일 때 다른 공구가 걸릴 수 있음)."""

    def __init__(self, node, cfg):
        super().__init__()
        self.node, self.cfg = node, cfg
