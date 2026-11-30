# STATUS: DONE | 관제
"""관제 CLI. 음성·UI 없이도 시연 전체를 진행할 수 있어야 한다.
ros2 run work_control cli request 드라이버
ros2 run work_control cli start | done | guide | tidy | stop | resume | cancel [공구]
ros2 run work_control cli say 드라이버 줘     # 음성처럼 문장으로 (되물으면 yes / no)"""
import sys

import rclpy
from work_common import names
from work_interfaces.srv import JobCommand

ALIAS = {'request': 'REQUEST_TOOL', 'start': 'START_ASSEMBLY', 'done': 'DONE', 'guide': 'NEXT_GUIDE',
         'tidy': 'TIDY', 'stop': 'STOP', 'resume': 'RESUME', 'cancel': 'CANCEL',
         'say': 'TEXT', 'yes': 'YES', 'no': 'NO'}


def main():
    args = sys.argv[1:]
    if not args or args[0] not in ALIAS:
        print(__doc__)
        return
    rclpy.init()
    node = rclpy.create_node('work_cli')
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
