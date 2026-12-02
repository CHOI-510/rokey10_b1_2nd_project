# STATUS: DONE | 관제
"""로봇이 보내는 RobotState 로 '지금 새 동작을 시작해도 되는지' 판단한다. 모르면 안 된다고 본다.
받은 시각이 아니라 로봇에서 상태를 읽은 시각(stamp)을 본다. 로봇 PC 와 관제 PC 의 시계가 같아야 한다."""
import threading
import time

from work_common.stamps import to_ns
from work_common.types import SAFETY_HALT, Origin, RobotGrip, RobotMotion, RobotSafety

FUTURE_NS = 200_000_000            # 이보다 미래의 stamp 는 시계가 안 맞는 것으로 본다


def stamp_ns(msg):
    return to_ns(msg.stamp)


def unknown_safety(msg):
    """실제 로봇인데 안전 상태(비상정지 등)를 모른다 -> 움직이면 안 된다. fake 는 Motion.safety 가 없어도 된다."""
    return msg.origin == Origin.REAL.value and msg.safety != RobotSafety.NORMAL.value


class RobotMonitor:
    def __init__(self, max_age_s=1.0, clock=time.time_ns):
        self.max_age_ns, self.clock = int(max_age_s * 1e9), clock
        self._lock = threading.Lock()
        self._last = {}                    # origin -> (받은 시각 ns, RobotState)
        self.moved_at = 0                  # 마지막으로 STOPPED 가 아닌 상태를 측정한 시각 (자세 기억을 버릴 때 씀)

    def update(self, msg):
        with self._lock:
            self._last[msg.origin] = (self.clock(), msg)
            if msg.motion != RobotMotion.STOPPED.value:
                self.moved_at = max(self.moved_at, stamp_ns(msg))

    def _read(self, after=0):
        """(RobotState 또는 None, 쓸 수 없는 이유)"""
        now = self.clock()
        with self._lock:
            recent = [v for v in self._last.values() if now - v[0] <= self.max_age_ns]
        if len(recent) > 1:
            return None, 'FAKE 로봇과 REAL 로봇이 같이 실행 중이에요'
        if not recent:
            return None, '로봇 상태를 받지 못했어요'
        received, msg = recent[0]
        measured = stamp_ns(msg)
        if measured > now + FUTURE_NS:
            return None, '로봇과 관제의 시계가 맞지 않아요'
        if now - measured > self.max_age_ns or min(received, measured) <= after:
            return None, '새로 측정한 로봇 상태를 기다리고 있어요'
        return msg, ''

    def read(self, after=0):
        """(믿을 수 있는 RobotState 또는 None, 이유). preflight 가 control_id 까지 본다."""
        return self._read(after)

    def summary(self):
        """(origin, motion, grip). 믿을 수 없으면 ('', UNKNOWN, UNKNOWN)."""
        m, _ = self._read()
        return (m.origin, m.motion, m.grip) if m else ('', RobotMotion.UNKNOWN.value, RobotGrip.UNKNOWN.value)

    def problem(self, after=0, holding=False):
        """새 동작을 시작할 수 없는 이유 ('' 이면 가능). after(ns) 이후에 측정하고 받은 상태만 믿는다.
        holding=True: 공구를 쥔 채 이어서 하는 동작 (정리 2단계 HAND -> HOOK). 그리퍼가 HOLDING 이어야 한다."""
        m, problem = self._read(after)
        if problem:
            return problem
        if m.motion != RobotMotion.STOPPED.value:
            return f'로봇이 멈춘 상태가 아니에요 ({m.motion})'
        if holding and m.grip != RobotGrip.HOLDING.value:
            return f'그리퍼가 공구를 쥔 상태가 아니에요 ({m.grip})'
        if not holding and m.grip != RobotGrip.EMPTY.value:
            return f'그리퍼가 빈 상태가 아니에요 ({m.grip})'
        if m.safety in SAFETY_HALT:
            return f'로봇이 {m.safety} 상태예요 ({m.safety_detail})'
        if unknown_safety(m):
            return f'실제 로봇의 안전 상태를 읽지 못했어요 ({m.safety or "비어 있음"})'
        return ''

    def unsafe(self):
        """움직이는 중이거나 공구를 쥐고 있는 것이 확실한 경우."""
        _, motion, grip = self.summary()
        return motion == RobotMotion.MOVING.value or grip == RobotGrip.HOLDING.value
