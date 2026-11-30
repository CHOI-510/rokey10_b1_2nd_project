# STATUS: COMMON | 관제 | 모든 노드의 베이스 클래스와 실행 함수
"""모든 work_* 노드의 공통 베이스.
- 화면이 main 스레드를 쓰는 노드는 run_node 대신 spin_in_thread
- 파라미터: mode(fake|real), config_dir
- self.cfg : config 로더
- self.event(): /work/event_log 발행 + 콘솔 로그
- /work/* 서비스에서 예외가 나면 노드를 죽이지 않고 success=False 로 응답
- main 은 run_node(노드클래스, 스레드수) 한 줄"""
import signal
import threading

import rclpy
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor, SingleThreadedExecutor
from rclpy.node import Node
from work_interfaces.msg import LogEvent

from . import names
from .config import Config
from .errors import ErrorCode
from .qos import EVENT_QOS


class WorkNode(Node):
    def __init__(self, name, **kwargs):
        super().__init__(name, **kwargs)
        self.mode = self.declare_parameter('mode', 'fake').value
        self.cfg = Config(self.declare_parameter('config_dir', '').value)
        self._event_pub = self.create_publisher(LogEvent, names.EVENT_LOG, EVENT_QOS)

    def create_service(self, srv_type, srv_name, callback, **kwargs):
        if srv_name.startswith('/work/'):
            callback = self._guard(srv_type, callback)
        return super().create_service(srv_type, srv_name, callback, **kwargs)

    def _guard(self, srv_type, callback):
        def guarded(req, res):
            try:
                return callback(req, res)
            except Exception as e:
                self.event(f'{srv_type.__name__} 처리 실패: {e!r}', 'ERROR', 'SERVICE')
                res = srv_type.Response()          # 일부만 채워진 응답은 버린다 (success 기본값 False)
                for field, value in (('error_code', int(ErrorCode.INTERNAL)), ('reason', repr(e))):
                    if hasattr(res, field):
                        setattr(res, field, value)
                return res
        return guarded

    def on_shutdown(self):
        """노드를 지우기 전에 불린다. 직접 만든 스레드를 여기서 끝낸다 (통신은 이미 끊겼을 수 있다)."""

    def now_msg(self):
        return self.get_clock().now().to_msg()

    def event(self, msg, level='INFO', stage='', job_id=''):
        ev = LogEvent(stamp=self.now_msg(), node=self.get_name(), job_id=job_id,
                      level=level, stage=stage, msg=msg)
        self._event_pub.publish(ev)
        text = f'[{stage or "-"}] {msg}' + (f' (job={job_id})' if job_id else '')
        # rclpy 는 '같은 코드 줄'에서 로그 심각도가 바뀌면 ValueError 를 낸다 -> 레벨마다 다른 줄에서 호출
        if level == 'ERROR':
            self.get_logger().error(text)
        elif level == 'WARN':
            self.get_logger().warning(text)
        else:
            self.get_logger().info(text)


def run_node(factory, threads=1):
    """노드를 만들어 종료될 때까지 실행한다 (Ctrl-C 포함 정상 종료 처리)."""
    rclpy.init()
    node = executor = None
    try:
        node = factory()
        executor = MultiThreadedExecutor(threads) if threads > 1 else SingleThreadedExecutor()
        executor.add_node(node)
        executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except Exception:
        if rclpy.ok():             # 종료 중에 생긴 통신 오류만 무시한다
            raise
    finally:
        ignore_sigint()
        if node is not None:
            _close(node, executor)
        rclpy.try_shutdown()


def ignore_sigint():
    """정리하는 몇 초 동안 추가 Ctrl-C 를 무시한다 (launch 는 Ctrl-C 한 번에 신호를 두 번 보낸다)."""
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGINT, signal.SIG_IGN)


def _close(node, executor):
    """스레드와 콜백이 끝난 뒤에 노드를 지운다 (쓰는 중에 지우면 프로세스가 비정상 종료된다)."""
    try:
        node.on_shutdown()
    except Exception as e:
        print(f'{node.get_name()} 종료 처리 오류: {e!r}')
    if executor is not None:
        closer = threading.Thread(target=executor.shutdown, daemon=True)
        closer.start()
        closer.join(timeout=3.0)
        if closer.is_alive():      # 아직 도는 콜백이 있으면 지우지 않고 프로세스 종료에 맡긴다
            return
    node.destroy_node()


def spin_in_thread(node):
    """통신을 뒤 스레드에서 돌린다. 콜백에서 예외가 나도 통신은 계속된다. 반환: 끝낼 때 부를 함수."""
    executor, stop = SingleThreadedExecutor(), threading.Event()
    executor.add_node(node)

    def loop():
        while not stop.is_set() and rclpy.ok():
            try:
                executor.spin_once(timeout_sec=0.2)
            except ExternalShutdownException:
                return
            except Exception as e:
                if stop.is_set() or not rclpy.ok():
                    return
                node.get_logger().error(f'통신 콜백 오류: {e!r}')
    thread = threading.Thread(target=loop, daemon=True)
    thread.start()

    def close():
        ignore_sigint()
        stop.set()
        thread.join(timeout=2.0)
        executor.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()
    return close
