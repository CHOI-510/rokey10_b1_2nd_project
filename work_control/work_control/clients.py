# STATUS: DONE | 관제
"""작업 스레드에서 서비스·Action 을 '동기처럼' 부르는 도우미.
executor 는 MultiThreadedExecutor 로 돌고, 작업은 별도 스레드에서 실행된다.
- 보낸 goal 은 '끝난 것이 확인될 때까지' 추적한다 (취소 요청 != 종료). 남아 있으면 관제는 재개하지 않는다.
- STOP 확인과 goal 전송은 gate lock 안에서 같이 한다 -> STOP 뒤에 새 goal 이 나가지 않는다.
- 응답 대기를 포기한 뒤 늦게 수락된 goal 은 수락되는 즉시 취소한다."""
import threading
import time

from action_msgs.msg import GoalStatus
from rclpy.action import ActionClient
from work_common.errors import ErrorCode

ACCEPT_TIMEOUT_S = 5.0
FINISHED = (GoalStatus.STATUS_SUCCEEDED, GoalStatus.STATUS_CANCELED, GoalStatus.STATUS_ABORTED)


class CallError(Exception):
    """motion=True: goal 을 보낸 뒤의 실패 -> 로봇이 움직였거나 아직 움직이는 중일 수 있음."""

    def __init__(self, code, reason, motion=False):
        super().__init__(f'{ErrorCode(code).name}: {reason}')
        self.code, self.reason, self.motion = ErrorCode(code), reason, motion


class TrackedGoal:
    """보낸 goal 하나. 거절되거나 종료 결과를 받을 때만 settled (확인 못 하면 계속 미확인으로 남음)."""

    def __init__(self, name, on_settled):
        self.name, self._on_settled = name, on_settled
        self._lock = threading.Lock()
        self._handle, self._cancel = None, False
        self.accepted = None               # None: 응답 없음/알 수 없음
        self.response = None               # 종료 결과 (확인된 경우만)
        self.responded, self.returned = threading.Event(), threading.Event()

    def on_response(self, fut):
        try:
            handle = fut.result()
        except Exception:                  # 수락 여부를 모름 -> settled 하지 않음
            self.responded.set()
            return
        if not handle.accepted:
            self.accepted = False
            self._on_settled(self)
            self.responded.set()
            return
        with self._lock:
            self._handle, cancel = handle, self._cancel
        self.accepted = True
        handle.get_result_async().add_done_callback(self._on_result)
        if cancel:
            handle.cancel_goal_async()
        self.responded.set()

    def _on_result(self, fut):
        try:
            response = fut.result()
            if response.status in FINISHED:
                self.response = response
                self._on_settled(self)
        except Exception:                  # 결과를 모름 -> settled 하지 않음
            pass
        self.returned.set()

    def cancel(self):
        with self._lock:
            self._cancel, handle = True, self._handle
        if handle is not None:
            handle.cancel_goal_async()


class Clients:
    def __init__(self, node, group, discovery_timeout=2.0, gate=None, clock=time.time_ns):
        self.node, self.group = node, group
        self.discovery_timeout = discovery_timeout
        self.gate = gate or threading.RLock()      # 관제의 STOP lock 과 같은 것
        self._srv, self._act = {}, {}
        self._pending, self._pending_lock = set(), threading.Lock()
        self.clock = clock                 # RobotMonitor 와 같은 시계 (ns)
        self.settled_at = 0                # 마지막 goal 이 끝난 시각. 로봇 상태는 이후에 측정한 것만 믿는다

    def add_service(self, srv_type, name):
        self._srv[name] = self.node.create_client(srv_type, name, callback_group=self.group)

    def add_action(self, act_type, name):
        self._act[name] = ActionClient(self.node, act_type, name, callback_group=self.group)

    # ------------------------------------------------------------ 연결 상태 (preflight·화면 표시)
    def ready(self, name):
        """그 서비스·Action 서버가 지금 응답할 수 있는지 (기다리지 않음)."""
        if name in self._srv:
            return self._srv[name].service_is_ready()
        return name in self._act and self._act[name].server_is_ready()

    def missing(self):
        return sorted(n for n in [*self._srv, *self._act] if not self.ready(n))

    # ------------------------------------------------------------ goal 추적
    def _settled(self, goal):
        with self._pending_lock:
            self._pending.discard(goal)
            self.settled_at = self.clock()

    def pending(self):
        """아직 종료가 확인되지 않은 Action 이름들."""
        with self._pending_lock:
            return sorted(g.name for g in self._pending)

    def cancel_pending(self):
        with self._pending_lock:
            goals = list(self._pending)
        for g in goals:
            g.cancel()

    # ------------------------------------------------------------ 호출
    @staticmethod
    def _wait(event, timeout, abort):
        end = time.monotonic() + timeout
        while not event.wait(0.05):
            if abort():
                return 'abort'
            if time.monotonic() > end:
                return 'timeout'
        return 'done'

    def call(self, name, request, timeout, abort=lambda: False):
        if abort():
            raise CallError(ErrorCode.STOPPED, name)
        cli = self._srv[name]
        if not cli.wait_for_service(timeout_sec=self.discovery_timeout):
            raise CallError(ErrorCode.NO_SERVER, f'no service {name}')
        fut, ev = cli.call_async(request), threading.Event()
        fut.add_done_callback(lambda _f: ev.set())
        state = self._wait(ev, timeout, abort)
        if state != 'done':
            fut.cancel()
            raise CallError(ErrorCode.STOPPED if state == 'abort' else ErrorCode.TIMEOUT, name)
        return fut.result()

    def run(self, name, goal, timeout, feedback=None, abort=lambda: False):
        ac = self._act[name]
        if not ac.wait_for_server(timeout_sec=self.discovery_timeout):
            raise CallError(ErrorCode.NO_SERVER, f'no action {name}')
        tracked = TrackedGoal(name, self._settled)
        with self.gate:
            if abort():
                raise CallError(ErrorCode.STOPPED, name)
            with self._pending_lock:
                self._pending.add(tracked)
            fut = ac.send_goal_async(goal, feedback_callback=feedback)
        fut.add_done_callback(tracked.on_response)

        self._wait_goal(tracked, tracked.responded, ACCEPT_TIMEOUT_S, abort, 'goal 응답 없음')
        if tracked.accepted is False:
            raise CallError(ErrorCode.ROBOT_BUSY, f'{name} goal rejected', motion=True)
        if tracked.accepted is None:
            raise CallError(ErrorCode.INTERNAL, f'{name} goal 수락 여부를 알 수 없음', motion=True)
        self._wait_goal(tracked, tracked.returned, timeout, abort, '결과 없음')
        if tracked.response is None:
            raise CallError(ErrorCode.INTERNAL, f'{name} 종료를 확인하지 못함', motion=True)
        return tracked.response.result

    def _wait_goal(self, tracked, event, timeout, abort, what):
        state = self._wait(event, timeout, abort)
        if state != 'done':
            tracked.cancel()               # 아직 수락 전이면 수락되는 순간 취소된다
            code = ErrorCode.STOPPED if state == 'abort' else ErrorCode.TIMEOUT
            raise CallError(code, f'{tracked.name} {what}', motion=True)
