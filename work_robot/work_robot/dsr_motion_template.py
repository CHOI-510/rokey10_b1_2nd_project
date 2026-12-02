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
    꺼내기: 관제가 먼저 MoveTo('board')(후크 위치 y, z + x = board.view_x_mm, 노드가 계산)로 보내고 비전이 손목 depth 로 잡을 점을 잰다.
      approach_board(target, tool) -> grip -> leave_board. target.point_mm 은 그 3D 잡을 점. 카메라는 다루지 않는다.
    정리(걸기)는 두 번에 나눠 온다: to_hang_view(tool, posx) -> 관제가 LocateHang -> hang(tool, ring_mm, pin_mm).
      posx 는 robot_node 가 후크 좌표 + robot.yaml hang_view 로 계산한다. hang 은 (pin - ring) 만큼 보정해서 MoveIt 으로 건다."""

    def __init__(self, node, cfg):
        super().__init__()
        self.node, self.cfg = node, cfg
