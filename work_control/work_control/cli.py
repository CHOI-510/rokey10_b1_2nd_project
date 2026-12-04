# STATUS: DONE | 관제
"""관제 CLI. 음성·UI 없이도 시연 전체를 진행할 수 있어야 한다.
ros2 run work_control cli request 드라이버
ros2 run work_control cli start | end | done | guide | tidy | stop | resume | home | release | cancel [공구]
ros2 run work_control cli check               # 시작 점검 다시 (로봇은 움직이지 않음)
ros2 run work_control cli status              # 지금 상태와 점검 결과
ros2 run work_control cli say 드라이버 줘     # 음성처럼 문장으로 (되물으면 yes / no)"""
import sys
import time

import rclpy
from work_common import names
from work_common.qos import STATUS_QOS
from work_interfaces.msg import ControlStatus
from work_interfaces.srv import JobCommand

ALIAS = {'request': 'REQUEST_TOOL', 'start': 'START_ASSEMBLY', 'end': 'END_ASSEMBLY', 'done': 'DONE', 'guide': 'NEXT_GUIDE',
         'tidy': 'TIDY', 'stop': 'STOP', 'resume': 'RESUME', 'cancel': 'CANCEL', 'check': 'PREFLIGHT',
         'say': 'TEXT', 'yes': 'YES', 'no': 'NO', 'home': 'HOME', 'release': 'RELEASE_GRIPPER'}


def describe(s):
    """ControlStatus -> 사람이 읽는 몇 줄 (터미널에서 점검 결과를 볼 때)."""
    lines = [f'state={s.state} session={s.session} step={s.step_id or "-"} hold={s.hold_reason or "-"}',
             f'robot={s.robot_origin or "-"}/{s.robot_motion}/{s.robot_grip} resume_ready={s.resume_ready}',
             f'preflight={s.preflight_state or "-"}']
    mark = {'OK': 'o', 'WARN': '!', 'FAIL': 'X'}
    lines += [f'  [{mark.get(c.level, "?")}] {c.name}{" (필수)" if c.required else ""}: {c.detail}' for c in s.preflight]
    if s.parts_missing:
        lines.append('응답 없음: ' + ', '.join(s.parts_missing))
    return '\n'.join(lines)


def status(node, timeout=3.0):
    got = []
    node.create_subscription(ControlStatus, names.CONTROL_STATUS, got.append, STATUS_QOS)
    end = time.monotonic() + timeout
    while not got and time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.1)
    print(describe(got[-1]) if got else 'work_control 상태를 받지 못했습니다.')


def main():
    args = sys.argv[1:]
    if not args or args[0] not in [*ALIAS, 'status']:
        print(__doc__)
        return
    rclpy.init()
    node = rclpy.create_node('work_cli')
    if args[0] == 'status':
        status(node)
        node.destroy_node()
        rclpy.shutdown()
        return
    cli = node.create_client(JobCommand, names.JOB_COMMAND)
    if not cli.wait_for_service(timeout_sec=3.0):
        print('work_control 이 실행 중이 아닙니다.')
        node.destroy_node()
        rclpy.shutdown()
        return
    command, rest = ALIAS[args[0]], ' '.join(args[1:])
    req = JobCommand.Request(command=command, source='cli', **{'text' if command == 'TEXT' else 'item_id': rest})
    fut = cli.call_async(req)
    rclpy.spin_until_future_complete(node, fut, timeout_sec=5.0)
    r = fut.result()
    print(f'accepted={r.accepted} reply={r.reply} job={r.job_id} {r.reason}' if r else 'timeout')
    node.destroy_node()
    rclpy.shutdown()
