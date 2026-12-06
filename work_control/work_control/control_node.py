# STATUS: DONE | 관제
"""관제 노드.
- JobCommand 서비스: 모든 명령의 입구. 큐에 넣고 '즉시' 응답 (로봇이 움직이는 중에도 받음)
- TEXT: 음성·UI 의 문장. 정지 말은 바로 STOP, 나머지는 ParseCommand 로 해석해서 실행하거나 되묻는다 (YES / NO)
  응답은 바로 reply=parsing, job_id=text_id. 해석이 끝나면 /work/text_result 로 결과(같은 text_id)를 보낸다
- 문장은 말한 순서대로 하나씩 해석한다. CONFIRM_STEP 은 관제 화면(source=admin)에서만 받는다
- 작업 스레드: 큐에서 하나씩 꺼내 task 실행 (Action 하나는 끊지 않음)
- STOP: 새 작업 차단 + 진행 중 Action 취소 요청 (취소 요청이 곧 로봇 정지는 아님)
- 로봇 동작이 실패하거나 결과가 불확실해도 STOPPED 로 멈춘다 (공구를 쥐고 있을 수 있음)
- 켜지면 시작 점검(preflight)부터 한다. 필수 항목이 통과하면 READY (control.yaml startup.auto_ready),
  실패하면 이유와 함께 STOPPED. 점검 실패로 멈췄을 때 RESUME 하면 점검을 다시 한다. PREFLIGHT 명령으로 언제든 다시 점검
- 생존 신호(heartbeat)를 보낸다. 끊기거나 ID 가 바뀌면 로봇 노드가 스스로 멈춘다
- 비상정지는 세 곳: 관제 모니터·작업자 화면(·음성·CLI)의 STOP, 티치 펜던트 버튼(RobotState.safety 로 알아차림).
  펜던트 쪽은 바로 STOPPED + 안내. 풀고 나서 RESUME 하면 SAFE_OFF 인 서보만 다시 켜고(움직이지 않음) 시작 점검을 다시 한다
- RESUME: 보낸 Action 이 모두 끝났고, RobotState 로 정지 + 빈 그리퍼가 확인된 뒤에만.
  중단된 작업은 다시 하지 않고 남은 큐만 실행
- /work/control_status, /work/task_result, /work/announce 발행"""
import queue
import threading
import time
import uuid
from dataclasses import dataclass

import rclpy
from builtin_interfaces.msg import Time
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup, ReentrantCallbackGroup
from std_msgs.msg import String
from work_common import names
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.qos import EVENT_QOS, HEARTBEAT_QOS, STATUS_QOS
from work_common.types import (SAFETY_HALT, UNRECOGNIZED_COMMAND, VERDICT_MANUAL, Command, ControlState, JobKind,
                               JobReply, Level, Outcome, PreflightState, RobotSafety, TextOutcome, Verdict)
from work_interfaces.action import HandOff, MoveTo, PickPlace
from work_interfaces.msg import ControlStatus, HookState, JobInfo, RobotState, TaskResult, TextResult, ToolState
from work_interfaces.srv import (CaptureImage, CheckVision, EmergencyStop, InspectBoard, JobCommand,
                                 JudgeAssembly, LocateHand, LocateHandDepth, LocateHang, LocateTools,
                                 ParseCommand, RecoverRobot, ReleaseGripper, SelfCheck,
                                 CaptureHandFrame, LocatePalmMask, MeasureHandFrame)

from .clients import CallError, Clients
from .preflight import Preflight, failed, passed
from .robot_monitor import RobotMonitor
from .scheduler import Job, Scheduler
from .startup import config_problems
from .tasks import assembly, fetch, tidy
from .tasks.assembly import AssemblySession
from .tasks.base import TaskContext, TaskEnd, run_home
from .world import World

RUNNERS = {           # 조립 중에 공구를 건네거나 정리하면 끝나고 조립 촬영 자세로 돌아간다
    JobKind.FETCH: assembly.returning_to_view(fetch.run),
    JobKind.TIDY: assembly.returning_to_view(tidy.run_tidy),
    JobKind.STOW: assembly.returning_to_view(tidy.run_stow),
    JobKind.INSPECT: assembly.run_inspect,
    JobKind.FASTEN: assembly.run_fasten,
    JobKind.HOME: run_home,
}


HEARTBEAT_S = 0.1
START_REASON = '시작 점검 중'

QUESTIONS = {
    Command.START_ASSEMBLY: '조립을 시작할까요?', Command.DONE: '다 하셨나요? 확인해 볼까요?',
    Command.REQUEST_TOOL: '{tool} 가져다 드릴까요?', Command.NEXT_GUIDE: '지금 할 일을 알려드릴까요?',
    Command.TIDY: '공구를 정리할까요?', Command.CANCEL: '{tool} 작업을 취소할까요?',
    Command.RESUME: '작업을 재개할까요?', Command.PREFLIGHT: '점검을 다시 할까요?',
}
# 로봇을 움직이는 명령은 문장으로 오면 확신이 높아도 항상 되묻는다 (버튼은 관제 화면이 확인 창을 띄운다)
ALWAYS_ASK = {
    Command.HOME: '로봇을 홈 위치로 이동할까요?',
    Command.RELEASE_GRIPPER: '그리퍼를 열까요? 잡고 있는 공구가 있으면 떨어져요.',
}

END_QUESTION = '조립을 그만하시겠어요? 그만하시면 정리를 시작할게요.'

# 로봇 컨트롤러 안전 상태가 바뀌었을 때 할 말 (펜던트 비상정지 등)
SAFETY_SAY = {
    RobotSafety.EMERGENCY_STOP: '로봇 비상정지 버튼이 눌렸어요. 주변을 확인하고 버튼을 푼 뒤 재개라고 말해 주세요.',
    RobotSafety.SAFETY_STOP: '로봇이 보호 정지했어요. 부딪힌 곳이 없는지 보고 펜던트에서 해제한 뒤 재개라고 말해 주세요.',
    RobotSafety.SAFE_OFF: '로봇 서보가 꺼져 있어요. 주변을 확인하고 재개라고 말하면 서보를 켜고 다시 점검할게요.',
    RobotSafety.NOT_READY: '로봇이 준비 상태가 아니에요. 펜던트를 확인해 주세요.',
}
# 재개를 받지 않는 안전 상태 (SAFE_OFF 는 재개 때 서보를 켠다)
SAFETY_NO_RESUME = {RobotSafety.EMERGENCY_STOP: '로봇 비상정지 버튼이 눌려 있어요',
                    RobotSafety.SAFETY_STOP: '로봇이 보호 정지 상태예요. 펜던트에서 해제해 주세요',
                    RobotSafety.NOT_READY: '로봇이 준비 상태가 아니에요'}


@dataclass
class Pending:
    """되물은 명령. 시간이 지나거나 그 사이 STOP·조립 단계 변화가 있으면 무효."""
    question: str
    request: JobCommand.Request
    state: tuple
    expires: float


class ControlNode(WorkNode):
    def __init__(self):
        super().__init__('work_control')
        problems = config_problems(self.cfg)
        if problems:
            raise ValueError('설정 오류:\n- ' + '\n- '.join(problems))
        ctl = self.cfg.control
        self.handoff_enabled = self.declare_parameter('handoff_enabled', False).value
        self.sched = Scheduler()                # 우선순위는 work_common/types.PRIORITY 한 곳
        self.world = World(self.cfg.tools.keys(), self.cfg.hooks)
        self.session = AssemblySession()
        self.stopped = False
        self.stop_seq = 0              # STOP 마다 증가. 작업은 시작할 때의 번호와 비교 (바로 RESUME 해도 중단됨)
        self.last_reason = ''
        self.last_announce = ''
        self.lock = threading.RLock()  # STOP·세션·작업 꺼내기를 묶는 lock. 잡은 채로 기다리지 말 것
        self.hold_reason = ''
        self.pending = None
        self.texts = queue.Queue(maxsize=5)
        self.text_seq = 0              # TEXT 마다 증가 -> text_id
        self.at_pose = None            # (자세 이름, 도착 posx, 도착 시각) 같은 자세로 다시 보내지 않기 위해
        self.checking = False          # preflight 실행 중
        self.blocked_by_preflight = False   # 점검 실패(또는 시작 직후)로 멈춘 것 -> RESUME 하면 다시 점검
        self.preflight_items, self.preflight_state = [], PreflightState.NONE.value
        self._preflight_request = None
        self.robot_safety, self.safety_blocked = '', False   # RobotState.safety, 그 때문에 멈췄는지
        self.releasing = False                                # 그리퍼 열기 서비스 응답을 기다리는 중

        def clock():
            return self.get_clock().now().nanoseconds
        self.robot = RobotMonitor(ctl['timeouts_s']['robot_state'], clock)

        cmd_group = MutuallyExclusiveCallbackGroup()
        io_group = ReentrantCallbackGroup()
        self.io = Clients(self, io_group, ctl['timeouts_s']['service_discovery'],
                          gate=self.lock, clock=clock)
        for srv, name in [(InspectBoard, names.INSPECT_BOARD), (LocateTools, names.LOCATE_TOOLS),
                          (LocateHang, names.LOCATE_HANG),
                          (CaptureImage, names.CAPTURE_IMAGE),
                          (JudgeAssembly, names.JUDGE_ASSEMBLY), (ParseCommand, names.PARSE_COMMAND),
                          (CheckVision, names.CHECK_VISION), (SelfCheck, names.CHECK_ROBOT),
                          (SelfCheck, names.CHECK_ASSEMBLY), (RecoverRobot, names.RECOVER_ROBOT),
                          (ReleaseGripper, names.RELEASE_GRIPPER)]:
            self.io.add_service(srv, name)
        for act, name in [(MoveTo, names.MOVE_TO), (PickPlace, names.PICK_PLACE)]:
            self.io.add_action(act, name)
        if self.handoff_enabled:
            self.io.add_service(LocateHand, names.LOCATE_HAND_XY)
            self.io.add_service(LocateHandDepth, names.LOCATE_HAND_DEPTH)
            if self.mode == 'real':
                self.io.add_service(CaptureHandFrame, names.CAPTURE_HAND_FRAME)
                self.io.add_service(LocatePalmMask, names.LOCATE_PALM_MASK)
                self.io.add_service(MeasureHandFrame, names.MEASURE_HAND_FRAME)
            self.io.add_action(HandOff, names.HANDOFF)

        self.create_subscription(RobotState, names.ROBOT_STATE, self._on_robot_state, EVENT_QOS,
                                 callback_group=io_group)
        self.status_pub = self.create_publisher(ControlStatus, names.CONTROL_STATUS, STATUS_QOS)
        self.result_pub = self.create_publisher(TaskResult, names.TASK_RESULT, EVENT_QOS)
        self.announce_pub = self.create_publisher(String, names.ANNOUNCE, EVENT_QOS)
        self.text_pub = self.create_publisher(TextResult, names.TEXT_RESULT, EVENT_QOS)
        self.create_service(JobCommand, names.JOB_COMMAND, self.on_command, callback_group=cmd_group)
        self.create_service(EmergencyStop, names.EMERGENCY_STOP, self.on_estop, callback_group=cmd_group)
        self.create_timer(1.0 / ctl.get('status_rate_hz', 2.0), self.publish_status, callback_group=io_group)

        self.control_id = uuid.uuid4().hex      # 켜질 때마다 새로 만든다 -> 로봇이 재시작을 알 수 있다
        self._start_stopped()
        self.closing = threading.Event()
        self._worker = threading.Thread(target=self.worker, daemon=True)
        self._worker.start()
        self._text_worker = threading.Thread(target=self.text_worker, daemon=True)
        self._text_worker.start()
        self.heartbeat_pub = self.create_publisher(String, names.CONTROL_HEARTBEAT, HEARTBEAT_QOS)
        self.create_timer(HEARTBEAT_S, self.heartbeat, callback_group=MutuallyExclusiveCallbackGroup())
        self.event(f'control ready (mode={self.mode})')

    def _start_stopped(self):
        """새 작업을 막은 채로 시작 점검을 예약한다. 이전 관제가 보낸 동작이 남아 있을 수 있으므로
        로봇 상태는 지금 이후에 측정한 것만 믿는다. 점검을 통과하면 worker 가 READY 로 바꾼다."""
        self.stopped, self.hold_reason, self.io.settled_at = True, START_REASON, self.io.clock()
        self.blocked_by_preflight, self._preflight_request = True, 'startup'

    def on_shutdown(self):
        self.closing.set()
        try:
            self._block('관제 종료')          # 기다리던 작업을 끝내고 남은 goal 취소를 시도한다
        except Exception:                     # 통신이 이미 끊겼으면 로봇 노드가 heartbeat 로 알아채고 멈춘다
            pass
        for thread in (self._worker, self._text_worker):
            thread.join(timeout=2.0)

    def heartbeat(self):
        """명령을 처리할 수 있을 때만 보낸다. 작업 스레드가 죽었거나 lock 이 풀리지 않으면 신호를 끊는다."""
        if not self._worker.is_alive() or not self.lock.acquire(timeout=0.2):
            return
        self.lock.release()
        self.heartbeat_pub.publish(String(data=self.control_id))

    # ------------------------------------------------------------ commands
    def on_command(self, req, res):
        with self.lock:
            return self._on_command(req, res)

    def _on_command(self, req, res):
        try:
            cmd = Command(req.command)
        except ValueError:
            return self._reply(res, False, JobReply.REJECTED, reason=f'unknown command {req.command}')
        self.event(f'{req.source}: {cmd.value} {req.item_id} {req.text}'.strip(), stage='COMMAND')

        if cmd == Command.STOP:
            return self._stop(res, req.source)
        if cmd == Command.TEXT:
            return self._text(res, req)
        if cmd in (Command.YES, Command.NO):
            return self._answer(res, cmd)
        self.pending = None            # 다른 명령이 오면 되물은 것은 취소
        if cmd == Command.PREFLIGHT:
            return self._preflight_command(res)
        if self.checking and self.blocked_by_preflight:
            self.announce('시작 점검 중이에요. 잠시만요.')
            return self._reply(res, False, JobReply.REJECTED, reason='checking')
        if cmd == Command.RESUME:
            return self._resume(res)
        if cmd == Command.RELEASE_GRIPPER:          # 멈춘 뒤 공구를 쥔 채면 재개도 안 되므로 멈춰 있어도 받는다
            return self._release_gripper(res, req.source)
        if self.stopped:
            self.announce('지금은 멈춰 있어요. 확인한 뒤 재개라고 말해 주세요.')
            return self._reply(res, False, JobReply.REJECTED, reason='stopped')

        if cmd == Command.HOME:
            problem = self._home_problem()
            if problem:
                self.announce(problem)
                return self._reply(res, False, JobReply.REJECTED, reason=problem)
            return self._submit(res, Job(JobKind.HOME, 'home', req.source), '홈 위치로 이동할게요.')
        if cmd == Command.REQUEST_TOOL:
            tool = self.cfg.tool_by_word(req.item_id)
            if not tool:
                self.announce('어떤 공구인지 모르겠어요.')
                return self._reply(res, False, JobReply.REJECTED, reason=f'unknown tool {req.item_id}')
            return self._submit(res, Job(JobKind.FETCH, tool, req.source, {'handoff': self.handoff_enabled}),
                                f'{self.cfg.tool_name(tool)} 드릴게요.')
        if cmd == Command.TIDY:
            return self._submit(res, Job(JobKind.TIDY, 'user', req.source, {'round': 0}), '정리할게요.')
        if cmd == Command.START_ASSEMBLY:
            return self._start_assembly(res, req.source)
        if cmd == Command.DONE:
            if not self.session.active:
                self.announce('지금은 조립 중이 아니에요. 조립 시작이라고 말해 주세요.')
                return self._reply(res, False, JobReply.REJECTED, reason='no assembly session')
            if not self.session.waiting:
                self.announce('지금 확인 중이에요. 잠시만요.')
                return self._reply(res, False, JobReply.REJECTED, reason='not waiting for worker')
            s = self.session
            self._submit(res, self._inspect_job(s, req.source), '확인해 볼게요.' if s.started else '시작 상태 다시 볼게요.')
            if res.accepted:                  # 등록된 뒤에만 대기 해제
                s.waiting = False
                self.publish_status()
            return res
        if cmd == Command.NEXT_GUIDE:
            if not self.session.active:
                self.announce('지금은 조립 중이 아니에요.')
                return self._reply(res, True, JobReply.DONE)
            if not self.session.started:
                self.announce(f'{self.session.guide(self.cfg.recipe)} 준비되면 다 했어라고 말해 주세요.')
                return self._reply(res, True, JobReply.DONE)
            self.announce(f'{self.session.step + 1}단계: {self.session.guide(self.cfg.recipe)}')
            return self._reply(res, True, JobReply.DONE)
        if cmd == Command.CANCEL:
            return self._cancel(res, req.item_id.strip())
        if cmd == Command.CONFIRM_STEP:
            return self._confirm_step(res, req)
        if cmd == Command.END_ASSEMBLY:
            return self._ask_end(res, req)
        return self._reply(res, False, JobReply.REJECTED, reason='unhandled')

    # ------------------------------------------------------------ 문장 명령
    def _text(self, res, req):
        if self.cfg.is_stop(req.text):
            return self._stop(res, req.source)
        if not req.text.strip():
            return self._reply(res, False, JobReply.REJECTED, reason='empty text')
        self.text_seq += 1
        text_id = f'text-{self.control_id[:6]}-{self.text_seq}'   # 관제가 재시작해도 겹치지 않게
        try:                           # 해석(LLM)을 기다리는 동안에도 STOP 을 받아야 하므로 따로 실행한다
            self.texts.put_nowait((req.text, req.source, self.stop_seq, self._valid_pending(), text_id))
        except queue.Full:
            self.announce('앞에 하신 말을 처리하고 있어요. 잠시 후 다시 말해 주세요.')
            return self._reply(res, False, JobReply.REJECTED, reason='too many texts')
        return self._reply(res, True, JobReply.PARSING, text_id)

    def text_worker(self):
        while rclpy.ok() and not self.closing.is_set():
            try:
                self._interpret(*self.texts.get(timeout=0.5))
            except queue.Empty:
                pass
            except Exception as e:     # 문장 하나가 잘못돼도 다음 문장은 처리한다
                if rclpy.ok():
                    self.get_logger().error(f'text error: {e!r}')

    def _text_result(self, text_id, source, text, result, reason='', p=None, job_id=''):
        """문장 하나의 해석 결과를 /work/text_result 로 (화면이 text_id 로 짝을 맞춘다)."""
        m = TextResult(stamp=self.now_msg(), text_id=text_id, source=source, text=text, result=result.value,
                       reason=reason, job_id=job_id)
        if p is not None:
            m.command, m.item_id, m.method = p.command, p.item_id, p.method
        self.text_pub.publish(m)
        self.event(f'문장 결과 {result.value}: {text} {reason}'.strip(), stage='PARSE')

    def _interpret(self, text, source, seq, asked=None, text_id=''):
        """seq, asked: 말했을 때의 STOP 번호와 그때 묻고 있던 질문. 끝날 때 결과를 한 번 보낸다."""
        def done(result, reason='', p=None, job_id=''):
            self._text_result(text_id, source, text, result, reason, p, job_id)
        try:
            p = self.io.call(names.PARSE_COMMAND, ParseCommand.Request(text=text),
                             self.cfg.control['timeouts_s']['llm'], lambda: self.stop_seq != seq)
        except CallError as e:
            if self.stop_seq != seq:
                self.event(f'STOP 전에 한 말 -> 무시: {text}', 'WARN', 'PARSE')
                return done(TextOutcome.IGNORED, 'stopped')
            self.event(f'문장 해석 실패: {e}', 'WARN', 'PARSE')
            self.announce('지금은 말을 해석할 수 없어요. 버튼을 사용해 주세요.')
            return done(TextOutcome.PARSE_ERROR, 'parser_unavailable')
        with self.lock:
            if not p.success or p.command in (Command.TEXT.value, Command.CONFIRM_STEP.value):
                self.announce('잘 못 알아들었어요. 다시 말해 주세요.')
                return done(TextOutcome.UNRECOGNIZED, UNRECOGNIZED_COMMAND, p)
            if p.command in (Command.YES.value, Command.NO.value) and self._valid_pending() is not asked:
                self.announce('그 사이 질문이 바뀌었어요. 다시 대답해 주세요.')
                return done(TextOutcome.IGNORED, 'question_changed', p)
            if self.stop_seq != seq and p.command != Command.STOP.value:
                self.event(f'STOP 전에 한 말 -> 무시: {text}', 'WARN', 'PARSE')
                return done(TextOutcome.IGNORED, 'stopped', p)
            req = JobCommand.Request(command=p.command, item_id=p.item_id, source=source, text=text)
            question = self._question(p)
            if question:
                self.pending = Pending(question, req, self._confirm_state(),
                                       time.monotonic() + self.cfg.control['timeouts_s']['confirm'])
                self.announce(question)
                self.publish_status()
                return done(TextOutcome.CONFIRM, '', p)
            r = self._on_command(req, JobCommand.Response())
            if r.accepted:
                return done(TextOutcome.EXECUTED, r.reason, p, r.job_id)
            done(TextOutcome.REJECTED, r.reason or r.reply, p)

    def _question(self, p):
        """바로 실행하면 안 되는 명령이면 되물을 말, 아니면 ''."""
        if p.command in ALWAYS_ASK:
            return ALWAYS_ASK[Command(p.command)]
        if p.command == Command.START_ASSEMBLY.value and self.session.active:
            return '조립을 처음부터 다시 할까요?'
        if p.command == Command.CANCEL.value and not p.item_id:
            return '대기 작업을 모두 취소할까요?'
        if p.needs_confirmation and p.command in QUESTIONS:
            return QUESTIONS[p.command].format(tool=self.cfg.tool_name(p.item_id) if p.item_id else '')
        return ''

    def _confirm_state(self):
        return self.stop_seq, id(self.session), self.session.step, self.session.waiting

    def _valid_pending(self):
        p = self.pending
        return p if p and time.monotonic() < p.expires and p.state == self._confirm_state() else None

    def _answer(self, res, cmd):
        pending, self.pending = self._valid_pending(), None
        if pending is None:
            return self._reply(res, False, JobReply.REJECTED, reason='nothing to confirm')
        if cmd == Command.YES:
            if pending.request.command == Command.END_ASSEMBLY.value:
                return self._end_assembly(res, pending.request.source)
            return self._on_command(pending.request, res)
        self.announce('알겠어요. 하지 않을게요.')
        self.publish_status()
        return self._reply(res, True, JobReply.DONE)

    # ------------------------------------------------------------ 명령 처리
    def _inspect_job(self, session, source):
        return Job(JobKind.INSPECT, session.step_id(self.cfg.recipe), source, {'session': session})

    def _can_confirm_step(self):
        s = self.session
        return s.active and s.waiting and s.attempts >= self.cfg.control['assembly']['max_attempts']

    def _confirm_step(self, res, req):
        """사람이 조립 상태를 보고 통과시킨다. 화면에서 보던 단계와 지금 단계가 같을 때만."""
        s, step_id = self.session, self.session.step_id(self.cfg.recipe)
        if req.source != 'admin' or not self._can_confirm_step() or req.item_id != step_id:
            return self._reply(res, False, JobReply.REJECTED, reason='CONFIRM_STEP not allowed')
        s.verdict = VERDICT_MANUAL
        reason = f'manual_confirm: {assembly.advance(self.cfg, self.sched, self.announce, s)}'
        self.event(f'{step_id} 사람이 확인하고 통과', 'WARN', 'JUDGE')
        self._publish_result(Job(JobKind.INSPECT, step_id, req.source), Outcome.PASS, reason, 0.0)
        self.publish_status()
        return self._reply(res, True, JobReply.DONE, reason=reason)

    def _start_assembly(self, res, source):
        if failed(self.preflight_items, 'assembly'):
            detail = next(i.detail for i in self.preflight_items if i.name == 'assembly')
            self.announce('조립 확인 기능이 준비되지 않아서 조립을 시작할 수 없어요. 관제 화면에서 점검 결과를 확인해 주세요.')
            return self._reply(res, False, JobReply.REJECTED, reason=f'assembly not ready: {detail}')
        cur, _ = self.sched.snapshot()
        if cur and cur.kind == JobKind.INSPECT:
            self.announce('지금 확인 중이에요. 끝나면 다시 말해 주세요.')
            return self._reply(res, False, JobReply.REJECTED, reason='inspection running')
        old, new = self.session, AssemblySession()
        new.active = True
        # 이전 세션의 대기 작업(검사, 자동 공구 전달 등)은 새 세션에서 실행하지 않는다
        self.sched.take(lambda j: j.kind == JobKind.INSPECT or j.payload.get('session') is old)
        self.session = new             # 작업 스레드도 같은 lock 으로 작업을 꺼내므로 등록과 교체가 한 번에 보인다
        return self._submit(res, self._inspect_job(new, source),
                            '처음부터 다시 할게요. 상태 먼저 볼게요.' if old.active else '조립 시작할게요. 상태 먼저 볼게요.')

    def _ask_end(self, res, req):
        """조립 그만하기는 어디서 왔든(음성·버튼·CLI) 되묻는다. 답(YES)은 _answer 가 받는다."""
        if not self.session.active:
            self.announce('지금은 조립 중이 아니에요.')
            return self._reply(res, False, JobReply.REJECTED, reason='no assembly session')
        self.pending = Pending(END_QUESTION, req, self._confirm_state(),
                               time.monotonic() + self.cfg.control['timeouts_s']['confirm'])
        self.announce(END_QUESTION)
        self.publish_status()
        return self._reply(res, True, JobReply.DONE, reason='confirm')

    def _end_assembly(self, res, source):
        """조립 세션을 끝내고 정리를 등록한다. 세션의 대기 작업(검사, 자동 공구 전달)은 지운다.
        작업자가 직접 요청한 공구 전달은 남긴다. 확인(INSPECT) 중이면 끝난 뒤에 다시 말하게 한다."""
        s = self.session
        if not s.active:
            return self._reply(res, False, JobReply.REJECTED, reason='no assembly session')
        cur, _ = self.sched.snapshot()
        if cur and cur.kind == JobKind.INSPECT:
            self.announce('지금 확인 중이에요. 끝나면 다시 말해 주세요.')
            return self._reply(res, False, JobReply.REJECTED, reason='inspection running')
        self.sched.take(lambda j: j.kind in (JobKind.INSPECT, JobKind.FASTEN) or j.payload.get('session') is s)
        self.session = AssemblySession()
        self.event(f'조립 종료 ({source}, {s.step_id(self.cfg.recipe)} 에서)', 'WARN', 'ASSEMBLY')
        return self._submit(res, Job(JobKind.TIDY, 'after_assembly', source, {'round': 0}),
                            '조립을 마칠게요. 공구 정리할게요.')

    def _cancel(self, res, word):
        """word 가 비면 전체 취소. 모르는 공구 이름이면 아무것도 취소하지 않는다."""
        tool = self.cfg.tool_by_word(word) if word else ''
        if word and not tool:
            self.announce('어떤 공구를 취소할지 모르겠어요.')
            return self._reply(res, False, JobReply.REJECTED, reason=f'unknown tool {word}')
        taken = self.sched.take(lambda j: not tool or j.item == tool)
        for job in taken:
            self._release_inspect(job)
        self.announce('취소했어요.' if taken else '취소할 대기 작업이 없어요.')
        self.publish_status()
        return self._reply(res, True, JobReply.DONE, reason=f'cancelled {len(taken)}')

    def _release_inspect(self, job):
        """검사가 끝까지 못 갔으면 (실패·취소·STOP) 같은 단계에서 DONE 을 다시 받는다."""
        s = self.session
        if job.kind == JobKind.INSPECT and job.payload.get('session') is s and s.active:
            s.waiting = True

    def _count_attempt(self, job, outcome):
        """통과하지 못한 검사를 센다. 사람이 확인해야 할 횟수가 되면 True."""
        s = self.session
        if job.kind != JobKind.INSPECT or job.payload.get('session') is not s or not s.active:
            return False
        s.attempts = min(s.attempts + 1, 255)
        s.verdict = Verdict.FAIL.value if outcome == Outcome.FAIL else Verdict.UNSURE.value
        return s.attempts == self.cfg.control['assembly']['max_attempts']

    def _submit(self, res, job, say):
        reply = self.sched.submit(job)
        if reply == JobReply.DUPLICATE:
            self.announce('이미 준비 중이에요.')
        elif reply == JobReply.QUEUED:
            self.announce(f'{say} 하던 것 끝나고 할게요.')
        else:
            self.announce(say)
        self.publish_status()
        return self._reply(res, reply != JobReply.DUPLICATE, reply, job.job_id)

    @staticmethod
    def _reply(res, accepted, reply, job_id='', reason=''):
        res.accepted, res.reply, res.job_id, res.reason = accepted, reply.value, job_id, reason
        return res

    def _block(self, reason, by_preflight=False):
        """새 작업·goal 을 막고, 진행 중이거나 응답을 기다리는 goal 에 취소를 요청한다.
        by_preflight: 점검 실패로 멈춤 -> RESUME 하면 점검을 다시 한다. 그 밖의 이유는 사람이 확인하고 RESUME.
        점검을 통과하기 전에 STOP 해도 '다시 점검' 은 남는다 (통과해야만 풀린다)."""
        with self.lock:
            self.stopped = True
            self.stop_seq += 1
            self.last_reason = self.hold_reason = reason
            self.blocked_by_preflight = self.blocked_by_preflight or by_preflight
            self.at_pose = None            # 로봇이 어디 있는지 다시 확인하기 전에는 믿지 않는다
        self.io.cancel_pending()

    def _stop(self, res, source):
        self._block(f'STOP from {source}')
        self.event(f'STOP from {source}', 'WARN', 'STOP')
        self.announce('정지를 요청했어요. 로봇이 멈췄는지 확인한 뒤 재개라고 말해 주세요.')
        self.publish_status()
        return self._reply(res, True, JobReply.DONE)

    def _resume_problem(self):
        if self.io.pending() or self.sched.snapshot()[0]:
            return '로봇 동작이 끝났는지 아직 확인하지 못했어요'
        return self.robot.problem(self.io.settled_at)

    # ------------------------------------------------------------ 로봇 안전 상태 (펜던트 비상정지)
    def _on_robot_state(self, msg):
        self.robot.update(msg)
        self._watch_safety(msg.safety or RobotSafety.UNKNOWN.value, msg.safety_detail)

    def _watch_safety(self, code, detail):
        """컨트롤러 안전 상태가 바뀌면: 멈춰야 하는 상태면 STOPPED + 안내, 정상으로 돌아오면 알림.
        통과해야 일을 받는 점검(시작·재개) 중이면 점검이 판단한다 (켜지는 중인 로봇에 매번 멈추지 않게)."""
        with self.lock:
            if code == self.robot_safety:
                return
            prev, self.robot_safety = self.robot_safety, code
            halt = code in SAFETY_HALT
            if halt and not (self.checking and self.blocked_by_preflight):
                self._block(f'로봇 {code} ({detail})', by_preflight=True)
                self.safety_blocked = True
                say = SAFETY_SAY[RobotSafety(code)]
            elif code == RobotSafety.NORMAL and self.safety_blocked:
                self.safety_blocked = False      # 재개하면서 서보를 켠 경우는 점검이 이어서 안내한다
                waiting = self.stopped and not (self.checking or self._preflight_request)
                say = '로봇이 정상 상태로 돌아왔어요. 확인한 뒤 재개라고 말해 주세요.' if waiting else ''
            else:
                say = ''
        if halt or prev in SAFETY_HALT:
            self.event(f'로봇 안전 상태 {prev or "-"} -> {code} ({detail})', 'ERROR' if halt else 'INFO', 'SAFETY')
        if say:
            self.announce(say)
            self.publish_status()

    def _safety_problem(self):
        """재개를 받지 않는 로봇 안전 상태면 그 이유."""
        try:
            return SAFETY_NO_RESUME.get(RobotSafety(self.robot_safety), '')
        except ValueError:
            return ''

    def _recover_robot(self, aborted):
        """사람이 RESUME 했고 로봇이 SAFE_OFF 면 서보만 다시 켠다 (움직이지 않음). 그 뒤 점검이 확인한다."""
        try:
            res = self.io.call(names.RECOVER_ROBOT, RecoverRobot.Request(),
                               self.cfg.control['timeouts_s']['service'], aborted)
        except CallError as e:
            self.event(f'서보 켜기 요청 실패: {e}', 'ERROR', 'SAFETY')
            return
        self.event(f'서보 켜기: {res.message} ({res.safety})', 'INFO' if res.success else 'WARN', 'SAFETY')
        end = time.monotonic() + 2.0           # 점검이 옛 SAFE_OFF 상태를 보지 않게 새 RobotState 를 기다린다
        while res.success and self.robot_safety != RobotSafety.NORMAL and time.monotonic() < end and not aborted():
            self.closing.wait(0.1)

    def _home_problem(self):
        current, waiting = self.sched.snapshot()
        if current or waiting or self.checking or self._preflight_request or self.releasing:
            return '진행 중인 작업이나 점검이 끝난 뒤 홈 이동을 요청해 주세요.'
        if not self.cfg.poses.get('home') or not self.io.ready(names.MOVE_TO):
            return '홈 자세 또는 로봇 이동 연결을 확인해 주세요.'
        return self._resume_problem()

    # ------------------------------------------------------------ 그리퍼 열기 (팔은 움직이지 않음)
    def _release_problem(self):
        if self.releasing:
            return '그리퍼를 여는 중이에요.'
        current, waiting = self.sched.snapshot()
        if current or self.io.pending():
            return '로봇이 작업 중이에요. 멈춘 뒤에 그리퍼를 열어 주세요.'
        if waiting and not self.stopped:           # 곧 시작할 작업과 겹치지 않게
            return '대기 중인 작업이 있어요. 취소하거나 멈춘 뒤에 그리퍼를 열어 주세요.'
        safety = self._safety_problem()
        if safety:
            return f'지금은 그리퍼를 열 수 없어요. {safety}.'
        if not self.io.ready(names.RELEASE_GRIPPER):
            return '로봇 그리퍼 연결을 확인해 주세요.'
        return ''

    def _release_gripper(self, res, source):
        problem = self._release_problem()
        if problem:
            self.announce(problem)
            return self._reply(res, False, JobReply.REJECTED, reason=problem)
        self.releasing = True
        self.event(f'{source}: 그리퍼 열기', 'WARN', 'GRIPPER')
        self.announce('그리퍼를 열게요.')
        self._spawn(self._release_worker)          # 서비스 응답을 기다리는 동안에도 STOP 을 받아야 한다 (lock 밖에서)
        return self._reply(res, True, JobReply.STARTED)

    def _spawn(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def _release_worker(self):
        try:
            r = self.io.call(names.RELEASE_GRIPPER, ReleaseGripper.Request(job_id='release_gripper'),
                             self.cfg.control['timeouts_s']['service'])
            ok, message = r.success, f'{r.message} ({r.grip})'
        except CallError as e:
            ok, message = False, str(e)
        with self.lock:
            self.releasing = False
            self.at_pose = None                     # 그리퍼가 바뀌었으니 다음 이동은 다시 확인한다
            self.event(f'그리퍼 열기: {message}', 'INFO' if ok else 'ERROR', 'GRIPPER')
            self.announce('그리퍼를 열었어요.' if ok else '그리퍼를 열지 못했어요. 관제 화면을 확인해 주세요.')
            self.publish_status()

    def _resume(self, res):
        if not self.stopped:
            self.announce('지금은 멈춘 상태가 아니에요.')
            return self._reply(res, False, JobReply.REJECTED, reason='not stopped')
        safety = self._safety_problem()
        if safety:                         # 펜던트에서 풀기 전에는 재개하지 않는다
            self.announce(f'아직 재개할 수 없어요. {safety}.')
            return self._reply(res, False, JobReply.REJECTED, reason=safety)
        if self.blocked_by_preflight:      # 점검 실패·안전 정지로 멈춤 -> 다시 점검해서 통과하면 READY
            return self._preflight_command(res, 'resume')
        problem = self._resume_problem()
        if problem:
            self.announce(f'아직 재개할 수 없어요. {problem}.')
            return self._reply(res, False, JobReply.REJECTED, reason=problem)
        self.stopped, self.hold_reason, self.at_pose = False, '', None
        self.announce('다시 시작할게요.')
        self.publish_status()
        return self._reply(res, True, JobReply.DONE)

    def _preflight_command(self, res, trigger='manual'):
        if self.checking or self._preflight_request:
            return self._reply(res, False, JobReply.DUPLICATE, reason='already checking')
        self._preflight_request = trigger
        busy = self.sched.snapshot()[0] is not None
        servo = trigger == 'resume' and self.robot_safety == RobotSafety.SAFE_OFF
        self.announce('하던 작업이 끝나면 점검할게요.' if busy else
                      '로봇 서보를 다시 켜고 점검할게요. 로봇은 움직이지 않아요.' if servo else
                      '점검할게요. 로봇은 움직이지 않아요.')
        self.publish_status()
        return self._reply(res, True, JobReply.QUEUED if busy else JobReply.STARTED, reason='preflight')

    def _run_preflight(self, trigger):
        """worker 스레드에서 실행. 시작 직후에는 다른 노드가 뜰 때까지 startup.wait_s 동안 다시 해 본다."""
        with self.lock:
            seq = self.stop_seq

        def aborted():
            return self.closing.is_set() or self.stop_seq != seq
        startup = self.cfg.control.get('startup') or {}
        if trigger == 'resume' and self.robot_safety == RobotSafety.SAFE_OFF:
            self._recover_robot(aborted)
        wait_s = startup.get('wait_s', 0.0) if trigger == 'startup' else 0.0
        end, told = time.monotonic() + wait_s, False
        while True:
            items = Preflight(self, aborted).run()
            ok = passed(items)
            if ok or aborted() or time.monotonic() >= end:
                break
            if not told:                                 # 조용히 기다리면 멈춘 것처럼 보인다
                waiting = ', '.join(i.name for i in items if i.required and i.level == Level.FAIL.value)
                self.event(f'다른 노드를 기다리는 중 (최대 {wait_s:.0f}초): {waiting}', stage='PREFLIGHT')
                told = True
            self.preflight_items = items                 # 기다리는 동안에도 화면에 보인다
            self.publish_status()
            self.closing.wait(1.0)
        say = self._finish_preflight(trigger, items, ok, aborted(), startup.get('auto_ready', True))
        for i in items:
            self.event(f'{i.name}: {i.level} {i.detail}', 'INFO' if i.level == Level.OK.value else 'WARN', 'PREFLIGHT')
        self._publish_result(Job(JobKind.INSPECT, 'preflight', trigger), Outcome.PASS if ok else Outcome.HOLD,
                             '; '.join(f'{i.name}={i.level}' for i in items), 0.0, kind='PREFLIGHT')
        if say:
            self.announce(say)
        self.publish_status()

    def _finish_preflight(self, trigger, items, ok, aborted, auto_ready):
        with self.lock:
            self.checking, self.preflight_items = False, items
            self.preflight_state = (PreflightState.PASSED if ok else PreflightState.FAILED).value
            if aborted:                    # 점검 중 STOP: STOP 이유가 남는다
                return ''
            fails = [f'{i.name}: {i.detail}' for i in items if i.required and i.level == Level.FAIL.value]
            extra = ' 조립 확인은 지금 쓸 수 없어요.' if failed(items, 'assembly') else ''
            if not ok:
                self._block('점검 실패 - ' + ' / '.join(fails), by_preflight=True)
                return f'점검에서 문제가 있어요. {fails[0]}. 고친 뒤 재개라고 말해 주세요.{extra}'
            if not self.blocked_by_preflight:
                return f'점검을 통과했어요.{extra}'
            self.blocked_by_preflight = False
            if trigger == 'startup' and not auto_ready:
                self.hold_reason = '점검 통과: 로봇과 작업대를 확인한 뒤 재개하세요'
                return f'점검을 통과했어요. 확인한 뒤 재개라고 말해 주세요.{extra}'
            self.stopped, self.hold_reason, self.at_pose = False, '', None
            return f'점검을 통과했어요. 준비됐어요.{extra}'

    def on_estop(self, req, res):
        self._stop(JobCommand.Response(), req.source or 'estop')
        res.accepted = True
        return res

    # ------------------------------------------------------------ worker
    def worker(self):
        while rclpy.ok() and not self.closing.is_set():
            try:
                self._worker_step()
            except Exception as e:      # 어떤 경우에도 작업 스레드는 살아 있어야 함
                if not rclpy.ok():
                    return
                self.get_logger().error(f'worker error: {e!r}')
                self._block(f'worker error: {e!r}')     # 상태를 모르므로 다음 작업을 시작하지 않는다
                job = self.sched.finish()
                if job:
                    self._release_inspect(job)
                time.sleep(0.5)

    def _worker_step(self):
        with self.lock:                 # STOP·세션 교체와 겹치지 않게 작업과 STOP 번호를 같이 잡는다
            check, self._preflight_request = self._preflight_request, None
            if check:
                self.checking, self.preflight_state = True, PreflightState.CHECKING.value
            job = None if self.stopped or check else self.sched.next()
            seq = self.stop_seq
        if check:
            self.publish_status()
            self._run_preflight(check)
            return
        if not job:
            time.sleep(0.05)
            return
        self.publish_status()
        t0 = time.monotonic()
        ctx = TaskContext(self, job, aborted=lambda: self.stopped or self.stop_seq != seq)
        pause = need_person = False
        try:
            outcome, reason = RUNNERS[job.kind](ctx)
        except TaskEnd as e:
            outcome, reason, pause = e.outcome, e.reason, e.pause
        except CallError as e:
            outcome, reason, pause = Outcome.HOLD, str(e), e.motion
        except Exception as e:  # task 버그가 관제를 죽이지 않게. 로봇 상태를 모르므로 큐는 멈춘다
            outcome, reason, pause = Outcome.HOLD, f'internal: {e!r}', True
            self.get_logger().error(f'task crashed: {e!r}')
        with self.lock:
            stopped = ctx.aborted()     # 사람이 STOP 을 누른 경우 (안내는 STOP 때 이미 함)
            if outcome != Outcome.PASS:
                if stopped:
                    reason = f'stopped ({reason})'
                elif pause:
                    self._block(reason)
                else:
                    need_person = self._count_attempt(job, outcome)
                self._release_inspect(job)
            self.sched.finish()
            self.last_reason = reason
        if outcome != Outcome.PASS and not stopped:
            if pause and ErrorCode.ROBOT_SAFETY_STOP.name in reason:
                pass                    # 펜던트 비상정지 등: 안전 상태를 본 쪽(_watch_safety)이 알맞게 안내한다
            elif pause:
                self.announce('로봇 작업에 문제가 생겨서 멈췄어요. 그리퍼와 공구를 확인한 뒤 재개해 주세요.', job.job_id)
            elif not ctx.said:
                self.announce(assembly.RETRY if job.kind == JobKind.INSPECT
                              else '작업을 하지 못했어요. 관제 화면에서 이유를 확인해 주세요.', job.job_id)
            if need_person:
                self.announce('여러 번 통과하지 못했어요. 관제 담당자에게 확인을 요청해 주세요.', job.job_id)
        self._publish_result(job, outcome, reason, time.monotonic() - t0)
        level = 'INFO' if outcome == Outcome.PASS else 'WARN'
        self.event(f'{job.kind.value} {job.item} -> {outcome.value} ({reason})', level, 'RESULT', job.job_id)
        self.publish_status()

    # ------------------------------------------------------------ outputs
    def _publish_result(self, job, outcome, reason, duration_s, kind=''):
        self.result_pub.publish(TaskResult(
            stamp=self.now_msg(), job_id=job.job_id, kind=kind or job.kind.value, item_id=job.item,
            source=job.source, outcome=outcome.value, reason=reason, duration_s=float(duration_s)))

    def announce(self, text, job_id=''):
        self.last_announce = text
        self.announce_pub.publish(String(data=text))
        self.event(f'say: {text}', stage='ANNOUNCE', job_id=job_id)

    def state(self):
        cur, _ = self.sched.snapshot()
        if self.checking and self.blocked_by_preflight:    # 통과해야 일을 받는 점검 (시작·실패 뒤 재개)
            return ControlState.CHECKING                  # READY 에서 한 PREFLIGHT 는 READY 그대로 (preflight_state 로 표시)
        if self.stopped:
            return ControlState.STOPPED
        if cur:
            return ControlState.BUSY
        if self.session.active and self.session.waiting:
            return ControlState.WAIT_WORKER
        return ControlState.READY

    def _resume_ready(self):
        if not self.stopped or self.checking or self._safety_problem():
            return False
        return self.blocked_by_preflight or not self._resume_problem()

    def allowed(self, state):
        answers = [Command.YES, Command.NO] if self._valid_pending() else []
        check = [] if self.checking or self._preflight_request else [Command.PREFLIGHT]
        if state == ControlState.CHECKING:
            return [Command.TEXT.value, Command.STOP.value]
        if state == ControlState.STOPPED:
            release = [] if self._release_problem() else [Command.RELEASE_GRIPPER]
            return [c.value for c in [Command.TEXT, *answers, *check, *release]
                    + ([Command.RESUME] if self._resume_ready() else [])]
        cmds = [Command.TEXT, *answers, Command.REQUEST_TOOL, Command.TIDY, Command.CANCEL, Command.STOP, *check]
        if not self._home_problem():
            cmds.append(Command.HOME)
        if not self._release_problem():
            cmds.append(Command.RELEASE_GRIPPER)
        if not failed(self.preflight_items, 'assembly'):
            cmds.append(Command.START_ASSEMBLY)      # 세션 중이면 처음부터 다시
        if self.session.active:
            cmds += [Command.NEXT_GUIDE, Command.END_ASSEMBLY]
            if self.session.waiting:
                cmds.append(Command.DONE)
            if self._can_confirm_step():
                cmds.append(Command.CONFIRM_STEP)
        return [c.value for c in cmds]

    @staticmethod
    def _info(job, state):
        return JobInfo(job_id=job.job_id, kind=job.kind.value, item_id=job.item, source=job.source,
                       state=state, priority=int(job.priority))

    def publish_status(self):
        cur, queue = self.sched.snapshot()
        st = self.state()
        pending = self._valid_pending()
        origin, motion, grip = self.robot.summary()
        msg = ControlStatus(
            stamp=self.now_msg(), mode=self.mode, state=st.value,
            session=self.session.session.value, step=self.session.step + (1 if self.session.active else 0),
            total_steps=len(self.cfg.recipe['steps']), step_id=self.session.step_id(self.cfg.recipe),
            last_verdict=self.session.verdict, attempts=self.session.attempts, has_current_job=cur is not None,
            queue=[self._info(j, 'QUEUED') for j in queue],
            allowed_commands=self.allowed(st), last_reason=self.last_reason,
            last_announce=self.last_announce, hold_reason=self.hold_reason,
            resume_ready=self._resume_ready(),
            confirm_question=pending.question if pending else '',
            robot_origin=origin, robot_motion=motion, robot_grip=grip, robot_safety=self.robot_safety,
            preflight_state=self.preflight_state, preflight=list(self.preflight_items),
            parts_missing=self.io.missing())
        if cur:
            msg.current_job = self._info(cur, 'RUNNING')
        with self.world.lock:
            msg.tools = [ToolState(tool_id=t, location=r.location.value, hook_id=r.hook_id,
                                   last_seen=Time(sec=int(r.last_seen), nanosec=int(r.last_seen % 1 * 1e9)))
                         for t, r in self.world.tools.items()]
            msg.hooks = [HookState(hook_id=h, occupied=self.world.occupied[h], class_id=c)
                         for h, c in self.world.hooks.items()]
        self.status_pub.publish(msg)


def main():
    run_node(ControlNode, threads=6)
