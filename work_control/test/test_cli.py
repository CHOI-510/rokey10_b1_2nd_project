import pytest

pytest.importorskip('rclpy')
from work_control import cli  # noqa: E402
from work_interfaces.msg import ControlStatus, PreflightItem  # noqa: E402


def test_status_text_shows_failed_check():
    s = ControlStatus(state='STOPPED', hold_reason='점검 실패', preflight_state='FAILED', parts_missing=['/work/robot/move_to'])
    s.preflight = [PreflightItem(name='robot', level='FAIL', required=True, detail='RobotState 없음'),
                   PreflightItem(name='voice', level='WARN', required=False, detail='해석 서비스 없음')]
    text = cli.describe(s)
    assert '[X] robot (필수): RobotState 없음' in text and '[!] voice' in text and '/work/robot/move_to' in text
    assert cli.ALIAS['check'] == 'PREFLIGHT'
