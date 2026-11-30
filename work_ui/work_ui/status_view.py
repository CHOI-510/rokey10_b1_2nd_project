# STATUS: DONE | 관제 | 통신 (교체하지 않음). 화면은 screen_template.py
"""작업자 UI 노드. control_status 를 화면에 주고, 명령은 관제로만 보낸다.
통신은 뒤 스레드, 화면은 main 스레드에서 돈다 (GUI 도구는 대부분 main 스레드가 필요).
화면 코드에서 예외가 나도 통신은 계속한다. 상태가 끊기면 화면에 알려서 옛 상태를 지금 상태로 착각하지 않게 한다."""
import time

import rclpy
from work_common import names
from work_common.node_base import WorkNode, spin_in_thread
from work_common.qos import STATUS_QOS
from work_interfaces.msg import ControlStatus
from work_interfaces.srv import EmergencyStop, JobCommand

from .screen_template import Screen          # <- 팀원 코드로 교체할 곳

STALE_S = 2.0                                # 관제 상태는 0.5초마다 온다
STOP_REPLY_S = 2.0
STOP_FAILED = 'STOP 이 관제에 전달됐는지 확인하지 못했어요. 물리 비상정지를 누르세요.'


class StatusView(WorkNode):
    def __init__(self):
        super().__init__('work_status_view')
        self.job_cli = self.create_client(JobCommand, names.JOB_COMMAND)
        self.stop_cli = self.create_client(EmergencyStop, names.EMERGENCY_STOP)
        self.connected, self.last_status, self.stop_deadline, self.last_error = None, 0.0, 0.0, ''
        self.screen = Screen(self)
        self.create_subscription(ControlStatus, names.CONTROL_STATUS, self.on_status, STATUS_QOS)
        self.create_timer(0.5, self.check)

    def _screen(self, call, *args):
        try:
            call(*args)
        except Exception as e:
            if repr(e) != self.last_error:     # 같은 오류는 한 번만 기록
                self.last_error = repr(e)
                self.event(f'화면 오류: {e!r}', 'ERROR', 'UI')

    def on_status(self, status):
        self.connected, self.last_status = True, time.monotonic()
        self._screen(self.screen.show, status)

    def check(self):
        now = time.monotonic()
        if self.connected is not False and now - self.last_status > STALE_S:
            self.connected = False
            self._screen(self.screen.show, None)
        if self.stop_deadline and now > self.stop_deadline:
            self._stop_failed()

    def command(self, command, item_id='', text=''):
        """관제에 명령을 보낸다. 관제가 없으면 False. 결과는 control_status 로 온다."""
        if not self.job_cli.service_is_ready():
            return False
        self.job_cli.call_async(JobCommand.Request(command=command, item_id=item_id, source='ui', text=text))
        return True

    def stop(self):
        """관제에 STOP 을 보낸다. 보내지 못했거나 2초 안에 응답이 없으면 screen.notice() 로 알린다."""
        if not self.stop_cli.service_is_ready():
            self._stop_failed()
            return False
        self.stop_deadline = time.monotonic() + STOP_REPLY_S
        self.stop_cli.call_async(EmergencyStop.Request(source='ui', reason='button')).add_done_callback(self._on_stop)
        return True

    def _on_stop(self, future):
        try:
            accepted = future.result().accepted
        except Exception:
            accepted = False
        if accepted:
            self.stop_deadline = 0.0
        else:
            self._stop_failed()

    def _stop_failed(self):
        self.stop_deadline = 0.0
        self._screen(self.screen.notice, STOP_FAILED)


def main():
    rclpy.init()
    node = StatusView()
    close = spin_in_thread(node)
    try:
        node.screen.run(rclpy.ok)
    except KeyboardInterrupt:
        pass
    finally:
        close()
