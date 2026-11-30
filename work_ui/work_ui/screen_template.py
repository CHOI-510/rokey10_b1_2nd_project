# STATUS: TEMPLATE | UI | 팀원 코드로 교체할 파일
"""작업자 화면. 지금은 터미널 표시. 교체할 때는 status_view.py 의 import 한 줄만 바꾼다.
- 명령은 node.command(...), 정지는 node.stop() 만 쓴다
- 버튼은 status.allowed_commands 로 켜고 끈다. STOP 은 항상 누를 수 있게 한다
- status.confirm_question 이 있으면 네(YES) / 아니요(NO) 를 보여준다
- CONFIRM_STEP 은 관제 화면 전용이라 여기에 두지 않는다
- state: CHECKING(시작 점검 중, 로봇은 안 움직임) / READY / BUSY / WAIT_WORKER / STOPPED.
  STOPPED 면 hold_reason(왜 멈췄는지, 점검 실패 이유 포함)을 크게 보여주고, resume_ready 일 때 재개 버튼을 켠다
- 점검 항목별 결과(preflight)는 관제 화면에 자세히 있다. 여기서는 FAIL 항목만 보여줘도 된다
- robot_safety 가 NORMAL 이 아니면 (EMERGENCY_STOP 등: 펜던트 비상정지) 빨갛게 크게 보여준다"""
import time


class Screen:
    def __init__(self, node):
        self.node, self.last = node, ''

    def show(self, s):
        """ControlStatus 를 받을 때마다 통신 스레드에서 불린다 (GUI 는 값만 저장하고 화면 스레드에서 그릴 것).
        s 가 None 이면 관제 연결이 끊긴 것: "연결 끊김"을 크게 보여주고 STOP 을 뺀 버튼을 끈다."""
        if s is None:
            self.last = ''
            self.node.get_logger().warning('관제 연결 끊김 (아래 상태는 옛날 값)')
            return
        cur = f'{s.current_job.kind}:{s.current_job.item_id}' if s.has_current_job else '-'
        jobs = ', '.join(f'{j.kind}:{j.item_id}' for j in s.queue) or '-'
        tools = ' '.join(f'{t.tool_id}={t.location}{"@" + t.hook_id if t.hook_id else ""}' for t in s.tools)
        line = (f'[{s.state}] session={s.session} step={s.step}/{s.total_steps} {s.step_id or "-"} '
                f'판단={s.last_verdict or "-"}({s.attempts}) | now={cur} | queue={jobs}\n   tools: {tools}\n'
                f'   allowed={s.allowed_commands} | last={s.last_reason}\n'
                f'   robot={s.robot_origin or "-"}/{s.robot_motion}/{s.robot_grip}/안전 {s.robot_safety or "-"} '
                f'hold={s.hold_reason or "-"} '
                f'resume_ready={s.resume_ready} question={s.confirm_question or "-"}\n'
                f'   preflight={s.preflight_state or "-"} '
                + ' '.join(f'{c.name}={c.level}' for c in s.preflight))
        if line != self.last:
            self.last = line
            self.node.get_logger().info('\n' + line)

    def notice(self, text):
        """꼭 봐야 하는 알림 (예: STOP 이 전달되지 않음). 눈에 띄게 보여준다."""
        self.node.get_logger().error(text)

    def run(self, running):
        """main 스레드에서 불린다 (GUI 라면 여기서 mainloop). running() 이 False 가 되면 끝낸다."""
        while running():
            time.sleep(0.2)
