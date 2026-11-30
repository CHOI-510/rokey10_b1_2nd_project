# STATUS: COMMON | 관제 | 로봇 쪽에서 관제 연결 감시
"""로봇 노드(실제·fake)가 동작 중에 관제가 살아 있는지 확인한다.
관제는 켜질 때마다 새 ID 를 만들어 신호로 보낸다. 신호가 끊기거나 ID 가 바뀌면(관제 재시작, 관제 2개) 멈춰야 한다."""
import threading
import time


class ControlWatch:
    def __init__(self, timeout_s, clock=time.monotonic):
        self.timeout_s, self.clock = timeout_s, clock
        self._lock = threading.Lock()
        self._id, self._at = '', None          # 마지막 신호
        self._owner, self._changed = '', False  # 지금 동작을 시작할 때의 관제

    def beat(self, control_id):
        with self._lock:
            self._id, self._at = control_id, self.clock()
            if control_id != self._owner:
                self._changed = True           # 원래 ID 가 다시 와도 이 동작 동안은 유지

    def _lost(self):
        return self._at is None or self.clock() - self._at > self.timeout_s

    def heard(self):
        """지금 듣고 있는 관제 ID (끊겼으면 ''). RobotState.control_id 로 돌려줘서 관제가 양방향 연결을 확인한다."""
        with self._lock:
            return '' if self._lost() else self._id

    def start(self):
        """동작을 시작할 때. 시작할 수 없는 이유 ('' 이면 가능)."""
        with self._lock:
            if self._lost():
                return '관제 신호가 없음'
            self._owner, self._changed = self._id, False
            return ''

    def problem(self):
        """동작 중에. 멈춰야 하는 이유 ('' 이면 정상)."""
        with self._lock:
            if self._lost():
                return '관제 연결이 끊김'
            return '관제가 바뀌거나 다시 시작됨' if self._changed else ''
