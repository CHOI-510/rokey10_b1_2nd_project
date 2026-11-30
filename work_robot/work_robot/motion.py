# STATUS: DONE | 관제 | 로봇 기본 동작의 공통 틀 (교체하지 않음). 실제 제어는 dsr_motion_template.py
"""robot_node 는 여기 있는 함수만 부른다. 좌표는 전부 posx [mm, deg, ZYZ], base 기준, 설정한 TCP 기준.

꼭 지킬 것
- stop() 은 동작 함수가 실행 중일 때 다른 스레드에서 불린다 -> 동작과 별도 경로로 바로 멈춰야 한다
- 동작 함수는 시작할 때 self.check_abort() 를 부른다 (STOP 뒤에 다음 동작이 시작되지 않게)
- state() 는 5Hz 로 불린다 -> 막히지 않아야 하고, 실제 상태를 읽어야 한다. 모르면 UNKNOWN
  세 번째 값은 장비에서 상태를 읽은 순간의 time.monotonic(). 저장해 둔 값을 주면 저장할 때의 시각을 준다
- 실패는 MotionError(단계, 설명, 에러코드) 로 알린다"""
import threading
import time

from work_common.errors import ErrorCode
from work_common.types import RobotGrip, RobotMotion


class MotionError(Exception):
    def __init__(self, stage, message, code=ErrorCode.MOTION_FAILED):
        super().__init__(f'{stage}: {message}')
        self.stage, self.message, self.code = stage, message, code


class Motion:
    def __init__(self):
        self.abort = threading.Event()         # STOP 이 오면 켜지고, 새 goal 을 받을 때 꺼진다

    def check_abort(self):
        if self.abort.is_set():
            raise MotionError('', 'aborted', ErrorCode.CANCELLED)

    # 상태 · 정지
    def state(self): return RobotMotion.UNKNOWN, RobotGrip.UNKNOWN, time.monotonic()
    def stop(self): raise NotImplementedError('stop')
    def current_posx(self): raise NotImplementedError('current_posx')
    # 이동
    def move_to(self, posx): raise NotImplementedError('move_to')
    # 그리퍼
    def grip(self, command_mm, force_n): raise NotImplementedError('grip')
    def grip_width(self): raise NotImplementedError('grip_width')
    # 집기 (grip 직전까지) / 들기 / 놓기. target 은 GraspTarget 또는 None (후크는 default_grasp_posx 사용)
    def approach_hook(self, hook, target): raise NotImplementedError('approach_hook')
    def leave_hook(self, hook): raise NotImplementedError('leave_hook')
    def approach_table(self, target): raise NotImplementedError('approach_table')
    def lift(self): raise NotImplementedError('lift')
    def place_tray(self, posx): raise NotImplementedError('place_tray')
    def hang(self, hook): raise NotImplementedError('hang')
    def release(self): raise NotImplementedError('release')
    def retreat(self): raise NotImplementedError('retreat')
