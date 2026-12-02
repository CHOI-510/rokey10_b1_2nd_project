# STATUS: DONE | 관제
"""작업 스레드에서 서비스·Action 을 '동기처럼' 부르는 도우미.
executor 는 MultiThreadedExecutor 로 돌고, 작업은 별도 스레드에서 실행된다.
- 보낸 goal 은 '끝난 것이 확인될 때까지' 추적한다 (취소 요청 != 종료). 남아 있으면 관제는 재개하지 않는다.
- STOP 확인과 goal 전송은 gate lock 안에서 같이 한다 -> STOP 뒤에 새 goal 이 나가지 않는다.
- 응답 대기를 포기한 뒤 늦게 수락된 goal 은 수락되는 즉시 취소한다.
- 파트에 보내는 요청과 받은 결과를 한 줄씩 남긴다 (stage=CALL, 콘솔 + LogEvent):
    [CALL] -> robot/move_to pose_name=home point_mm=[0.0, 0.0, 0.0] (job=j3)
    [CALL] <- robot/move_to OK 4.2s reached_posx=[541.0, -36.8, 353.5, 2.3, 91.0, 90.2] motion_started=True (job=j3)
    [CALL] <- vision/locate_tools FAIL NO_DEPTH 'robot_view depth 없음' 0.3s (job=j3)"""
import threading
import time

from action_msgs.msg import GoalStatus
from rclpy.action import ActionClient
from work_common.errors import ErrorCode

ACCEPT_TIMEOUT_S = 5.0
SUMMARY_MAX = 200            # 로그 한 줄에 넣을 요청·결과 요약 길이
SKIP_FIELDS = ('stamp', 'header', 'origin', 'job_id')   # job_id 는 로그 끝에 (job=..) 로 붙는다


def _short(v):
    """메시지 필드 값 하나를 짧게. 영상·긴 배열은 길이만."""
    if isinstance(v, bool) or v is None:
        return str(v)
    if isinstance(v, float):
        return f'{v:.1f}'
    if isinstance(v, (int, str)):
        return repr(v) if isinstance(v, str) and (' ' in v or not v) else str(v)
    if isinstance(v, (bytes, bytearray)):
        return f'<{len(v)} bytes>'
    if hasattr(v, 'get_fields_and_field_types'):
        return summary(v, 80) or type(v).__name__
    try:
        seq = list(v)
    except TypeError:
        return type(v).__name__
    if len(seq) <= 6 and all(isinstance(x, (int, float)) for x in seq):
        return '[' + ', '.join(_short(float(x)) if isinstance(x, float) else str(x) for x in seq) + ']'
    if seq and all(hasattr(x, 'get_fields_and_field_types') for x in seq[:3]) and len(seq) <= 3:
        return '[' + '; '.join(summary(x, 60) for x in seq) + ']'
    return f'<{len(seq)}개>'


def _empty(v):
    """None · False · '' · 길이 0. 고정 길이 배열 필드는 numpy 배열이라 'v in (...)' 로 비교하면 안 된다."""
    if v is None or v is False:
        return True
    if isinstance(v, (str, bytes, bytearray)):
        return len(v) == 0
    if hasattr(v, 'get_fields_and_field_types'):
        return False
    return hasattr(v, '__len__') and len(v) == 0


def _name(name):
    """'/work/robot/check' -> 'robot/check' (파트마다 check 가 있어 마지막 두 마디)."""
    return '/'.join(name.strip('/').split('/')[-2:])


def summary(msg, limit=SUMMARY_MAX):
    """ROS 메시지 -> 'a=1 b=[..]' (비어 있는 값 · 시각은 뺌). 메시지가 아니면 ''."""
    try:
        fields = msg.get_fields_and_field_types()
    except AttributeError:
        return ''
    parts = []
    for name in fields:
        if name in SKIP_FIELDS or name in ('success', 'error_code', 'reason', 'message'):   # 결과는 outcome 이
            continue
        try:
            v = getattr(msg, name, None)
            if _empty(v):                  # 꺼진 플래그 · 빈 값은 뺌
                continue
            parts.append(f'{name}={_short(v)}')
        except Exception:                  # noqa: BLE001  로그 때문에 호출이 실패하면 안 됨
            parts.append(f'{name}=?')
    text = ' '.join(parts)
    return text if len(text) <= limit else text[:limit - 1] + '…'


def outcome(result):
    """결과 메시지의 success · error_code · reason(Action 은 message) -> ('OK' 또는 "FAIL 코드 '이유'", 로그 수준)."""
    ok = getattr(result, 'success', True)
    if ok:
        return 'OK', 'INFO'
    code = getattr(result, 'error_code', 0)
    try:
        code = ErrorCode(int(code)).name
    except (ValueError, TypeError):
        pass
    reason = getattr(result, 'reason', '') or getattr(result, 'message', '')
    return f'FAIL {code}' + (f" '{reason}'" if reason else ''), 'WARN'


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

    # ------------------------------------------------------------ 로그
    def _log(self, text, level='INFO', request=None):
        node = self.node
        if node is None:
            return
        job = str(getattr(request, 'job_id', '') or '')
        try:
            if hasattr(node, 'event'):
                node.event(text, level, 'CALL', job)
            elif level == 'WARN':
                node.get_logger().warning(text)
            else:
                node.get_logger().info(text)
        except Exception:                  # noqa: BLE001  로그 때문에 호출이 실패하면 안 됨
            pass

    # 로그 줄을 만들다 생긴 예외는 삼킨다: 로그 때문에 작업이 실패하면 안 된다 (call · run 안에서 불림)
    def _sent(self, name, request):
        try:
            self._log(f'-> {_name(name)} {summary(request)}'.rstrip(), request=request)
        except Exception:                  # noqa: BLE001
            pass

    def _done(self, name, request, result, t0):
        try:
            text, level = outcome(result)
            self._log(f'<- {_name(name)} {text} {time.monotonic() - t0:.1f}s {summary(result)}'.rstrip(), level, request)
        except Exception:                  # noqa: BLE001
            pass

    def _failed(self, name, request, err, t0):
        try:
            self._log(f'<- {_name(name)} {err.code.name} \'{err.reason}\' {time.monotonic() - t0:.1f}s', 'WARN', request)
        except Exception:                  # noqa: BLE001
            pass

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
        t0 = time.monotonic()
        try:
            result = self._call(name, request, timeout, abort)
        except CallError as e:
            self._failed(name, request, e, t0)
            raise
        self._done(name, request, result, t0)
        return result

    def _call(self, name, request, timeout, abort):
        if abort():
            raise CallError(ErrorCode.STOPPED, name)
        cli = self._srv[name]
        if not cli.wait_for_service(timeout_sec=self.discovery_timeout):
            raise CallError(ErrorCode.NO_SERVER, f'no service {name}')
        self._sent(name, request)
        fut, ev = cli.call_async(request), threading.Event()
        fut.add_done_callback(lambda _f: ev.set())
        state = self._wait(ev, timeout, abort)
        if state != 'done':
            fut.cancel()
            raise CallError(ErrorCode.STOPPED if state == 'abort' else ErrorCode.TIMEOUT, name)
        return fut.result()

    def run(self, name, goal, timeout, feedback=None, abort=lambda: False):
        t0 = time.monotonic()
        try:
            result = self._run(name, goal, timeout, feedback, abort)
        except CallError as e:
            self._failed(name, goal, e, t0)
            raise
        self._done(name, goal, result, t0)
        return result

    def _run(self, name, goal, timeout, feedback, abort):
        ac = self._act[name]
        if not ac.wait_for_server(timeout_sec=self.discovery_timeout):
            raise CallError(ErrorCode.NO_SERVER, f'no action {name}')
        tracked = TrackedGoal(name, self._settled)
        with self.gate:
            if abort():
                raise CallError(ErrorCode.STOPPED, name)
            with self._pending_lock:
                self._pending.add(tracked)
            self._sent(name, goal)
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
