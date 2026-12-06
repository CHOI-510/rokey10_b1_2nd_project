# STATUS: DONE | 관제 | 로봇 기본 동작의 공통 틀 (교체하지 않음). 실제 제어는 dsr_motion_template.py
"""robot_node 는 여기 있는 함수만 부른다. 좌표는 전부 posx [mm, deg, ZYZ], base 기준, 설정한 TCP 기준.

꼭 지킬 것
- stop() 은 동작 함수가 실행 중일 때 다른 스레드에서 불린다 -> 동작과 별도 경로로 바로 멈춰야 한다
- 동작 함수는 시작할 때 self.check_abort() 를 부른다 (STOP 뒤에 다음 동작이 시작되지 않게)
- state() 는 5Hz 로 불린다 -> 막히지 않아야 하고, 실제 상태를 읽어야 한다. 모르면 UNKNOWN
  세 번째 값은 장비에서 상태를 읽은 순간의 time.monotonic(). 저장해 둔 값을 주면 저장할 때의 시각을 준다
- 실패는 MotionError(단계, 설명, 에러코드) 로 알린다
- tool 은 tools.yaml 의 공구 항목(dict) + 'id' + 'grip'(robot.yaml grip.<공구>: width_mm·open_mm·command_mm·force_n)
- approach_board·approach_table 은 다가가기 전에 그리퍼를 tool['grip']['open_mm'] 로 벌린다 (공구 폭 + 30)
- 후크 앞 자세는 티칭하지 않는다. 꺼낼 때는 비전이 공구 앞에서 손목 depth 로 잰 잡을 점(target.point_mm, base 3D),
  걸 때는 robot_node 가 후크 위치(board.yaml) + robot.yaml hang_view 로 계산한 자세를 받는다. 걸 때 고리 위치는 LocateHang 의 ring_mm
- safety() 는 5Hz 로 불린다 (state() 처럼 막히지 않게). 펜던트 비상정지를 관제가 알아차리는 유일한 길이다
- 노드가 미리 검사할 수 없는, 여기서 계산한 TCP 자세(꺼내기 접근점·걸기 자세 등)는 움직이기 전에
  self.check_pose(이름, posx) 로 작업영역을 검사한다 (밖이면 MotionError). 노드가 robot.yaml workspace_mm 으로 연결해 준다"""
import threading
import time

from work_common.errors import ErrorCode
from work_common.types import RobotGrip, RobotMotion, RobotSafety

# 두산 컨트롤러 상태 (DSR_ROBOT2.get_robot_state() / dsr_msgs2 GetRobotState.robot_state)
DSR_STATE = {
    0: 'INITIALIZING', 1: 'STANDBY', 2: 'MOVING', 3: 'SAFE_OFF', 4: 'TEACHING',
    5: 'SAFE_STOP', 6: 'EMERGENCY_STOP', 7: 'HOMMING', 8: 'RECOVERY',
    9: 'SAFE_STOP2', 10: 'SAFE_OFF2', 15: 'NOT_READY',
}


def dsr_safety(state):
    """두산 상태 번호 -> (RobotSafety, 상태 이름). DsrMotion.safety() 에서 그대로 쓰면 된다.
    서보만 다시 켤 수 있는 것은 SAFE_OFF(3) 하나다 (1차 프로젝트 safe_off_recovery 와 같은 기준)."""
    name = DSR_STATE.get(state, f'STATE_{state}')
    if state in (1, 2):
        return RobotSafety.NORMAL, name
    if state == 6:
        return RobotSafety.EMERGENCY_STOP, name
    if state == 3:
        return RobotSafety.SAFE_OFF, name
    if state in (5, 9, 10):
        return RobotSafety.SAFETY_STOP, name
    if state in DSR_STATE:
        return RobotSafety.NOT_READY, name
    return RobotSafety.UNKNOWN, name


class MotionError(Exception):
    def __init__(self, stage, message, code=ErrorCode.MOTION_FAILED):
        super().__init__(f'{stage}: {message}')
        self.stage, self.message, self.code = stage, message, code


class HandoffDescentError(MotionError):
    """손 전달 하강 실패 (외력 못 읽음 · 목표 전 정지). 공구를 쥔 채 HOME 복귀 후 재시도할 수 있는 경우만."""


class Motion:
    def __init__(self):
        self.abort = threading.Event()         # STOP 이 오면 켜지고, 새 goal 을 받을 때 꺼진다

    def check_pose(self, name, posx):
        """계산한 TCP 자세의 작업영역 검사. robot_node 가 실제 검사로 바꿔 끼운다."""
        return list(posx)

    def check_abort(self):
        if self.abort.is_set():
            raise MotionError('', '중단됨 (정지 요청)', ErrorCode.CANCELLED)

    # 상태 · 정지
    def state(self): return RobotMotion.UNKNOWN, RobotGrip.UNKNOWN, time.monotonic()
    def stop(self): raise NotImplementedError('stop')
    def current_posx(self): raise NotImplementedError('current_posx')
    # 이동
    def move_to(self, posx): raise NotImplementedError('move_to')
    # poses.yaml 에 {joints: [...]} 로 적힌 자세 (관절값 deg 그대로, 역기구학 없이)
    def move_joints(self, name, joints): raise NotImplementedError('move_joints')
    # 손 건네기 (HandOff): 직선 이동, 외력을 보며 내려가기
    def move_line(self, stage, name, pose, vel=None, acc=None): raise NotImplementedError('move_line')
    def descend_until_contact(self, stage, name, target, vel_mm_s, contact_n):
        raise NotImplementedError('descend_until_contact')
    # 그리퍼
    def grip(self, command_mm, force_n): raise NotImplementedError('grip')
    def grip_width(self): raise NotImplementedError('grip_width')
    # 집기 (grip 직전까지) / 들기 / 놓기. target 은 GraspTarget
    # approach_board: 잡을 점(target.point_mm, 비전이 손목 depth 로 잼) 앞 robot.yaml board.approach_mm 에서 +x 로 들어간다.
    #                 그리퍼는 다가가기 전 tool['grip']['open_mm']. 카메라는 쓰지 않는다 (지금 자세는 MoveTo('board') 의 depth 측정 위치)
    # leave_board: board.lift_mm 들어 올려 고리를 후크에서 빼고 앞(-x)으로 나온다
    def approach_board(self, target, tool): raise NotImplementedError('approach_board')
    def leave_board(self, target, tool): raise NotImplementedError('leave_board')
    def approach_table(self, target, tool): raise NotImplementedError('approach_table')
    def lift(self): raise NotImplementedError('lift')
    def place_tray(self, posx, tool): raise NotImplementedError('place_tray')
    # 정리 2단계 (공구를 쥔 채). ring_mm/pin_mm: LocateHang 이 같은 프레임에서 잰 고리·걸쇠 중심 (base, mm)
    # to_hang_view: 들어 올린 뒤 촬영 자세(posx, robot_node 가 후크 좌표로 계산)로. 쥔 공구가 부딪히지 않게 경로를 잡는다
    # hang: (pin - ring) 만큼 보정한 자세로 고리를 걸쇠에 건다. 계산·MoveIt 계획은 여기서 한다
    def to_hang_view(self, tool, posx): raise NotImplementedError('to_hang_view')
    def hang(self, tool, ring_mm, pin_mm): raise NotImplementedError('hang')
    def release(self): raise NotImplementedError('release')
    def retreat(self): raise NotImplementedError('retreat')

    # 안전 상태 (펜던트 비상정지 등). 반환: (RobotSafety, 컨트롤러 상태 이름). 보통 dsr_safety(get_robot_state())
    def safety(self): return RobotSafety.UNKNOWN, 'Motion.safety 미구현'
    # SAFE_OFF 일 때 서보만 다시 켠다 (움직이지 않음). 보통 set_robot_control(3) = CONTROL_RESET_SAFET_OFF
    def recover_safe_off(self): raise NotImplementedError('recover_safe_off')

    # TCP · 툴 무게 확인 (움직이지 않음). robot_node 가 goal 마다 움직이기 전에, SAFE_OFF 복구 뒤에 부른다.
    # 컨트롤러에 걸린 TCP · 툴이 robot.yaml 값과 같으면 '' 를, 다르면 다시 걸고 알릴 문장을 돌려준다.
    # 다시 걸지 못하면 MotionError('SETUP', ..., ErrorCode.ROBOT_SETUP_FAILED) -> 그 goal 은 움직이지 않고 실패
    # (TCP 가 풀리면 플랜지 기준으로 움직여 20 cm 아래로 박고, 비전 손목 좌표도 TCP 기준이라 같이 틀어진다)
    def ensure_tool(self): return ''

    # 점검 (preflight). 로봇을 움직이지 않는다. 반환: (문제 목록, 알림 목록)
    def self_check(self): return ['DsrMotion 이 연결되지 않음 (dsr_motion_template)'], []
