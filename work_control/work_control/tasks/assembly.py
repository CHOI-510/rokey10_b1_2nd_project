# STATUS: DONE | 관제 | TODO(옵션): run_fasten
"""조립 진행. 단계를 넘기는 결정은 여기(관제)에서만 한다.
START_ASSEMBLY -> 시작 상태 확인 -> 1단계 안내 + 공구 전달 -> 작업자 조립
DONE -> INSPECT: 촬영 자세로 이동 -> 비전 사진 1장 -> work_assembly(GPT-4o) 판단
  PASS   : 다음 단계 안내 (마지막이면 종료)
  FAIL   : 고칠 점 안내, 같은 단계
  UNSURE : 다시 확인, 같은 단계 (촬영·API 실패도 같다. 다른 방법으로 대신 통과시키지 않는다)
max_attempts 번 연속으로 통과하지 못하면 관제 화면에서 사람이 확인하고 넘길 수 있다 (CONFIRM_STEP).
조립 중에는 로봇이 조립 촬영 자세(views.assembly)에서 지켜본다. 공구 건네기·정리를 하면 끝나고 그 자세로 돌아간다
(control.yaml assembly.stay_in_view). END_ASSEMBLY(되묻고 네) 면 세션을 끝내고 정리한다 (control_node)."""
from work_common.recipe import step_ids
from work_common.types import JobKind, Outcome, Session, Verdict

from ..scheduler import Job
from .base import TaskEnd

RETRY = '확인하지 못했어요. 다시 다 했어라고 말해 주세요.'


class AssemblySession:
    def __init__(self):
        self.active = False
        self.started = False       # 시작 상태 확인을 통과했는지
        self.step = 0              # 진행 중인 단계 (0-based)
        self.waiting = False       # 작업자 차례
        self.attempts = 0          # 이 단계에서 연속으로 통과하지 못한 횟수
        self.verdict = ''          # 마지막 판단

    @property
    def session(self):
        return Session.ASSEMBLY if self.active else Session.IDLE

    def step_id(self, recipe):
        if not self.active:
            return ''
        return step_ids(recipe)[self.step + 1 if self.started else 0]

    def guide(self, recipe):
        return (recipe['steps'][self.step] if self.started else recipe['start'])['guide']


def run_inspect(ctx):
    s, recipe = ctx.job.payload['session'], ctx.cfg.recipe     # 작업이 등록된 세션만 바꾼다
    r = ctx.judge(recipe['product'], s.step_id(recipe), ctx.capture('assembly'))
    with ctx.commit():             # STOP 뒤에 온 판단은 여기서 버려진다
        s.verdict = r.verdict
        if r.verdict == Verdict.PASS.value:
            return Outcome.PASS, advance(ctx.cfg, ctx.sched, ctx.announce, s)
        s.waiting = True
        if r.verdict == Verdict.FAIL.value:
            ctx.announce(r.advice or f'아직 완료되지 않았어요. {s.guide(recipe)}')
            return Outcome.FAIL, f'{s.step_id(recipe)}: {r.advice}'
        ctx.announce(f'{r.advice} {RETRY}'.strip())
        return Outcome.HOLD, f'{s.step_id(recipe)}: unsure'


def advance(cfg, sched, announce, s):
    """지금 단계를 끝내고 다음으로 넘어간다. 관제 lock 을 잡고 부른다."""
    steps, acfg = cfg.recipe['steps'], cfg.control['assembly']
    done, s.attempts = s.step_id(cfg.recipe), 0
    if s.started:
        s.step += 1
    s.started = True
    if s.step >= len(steps):
        s.active, s.waiting = False, False
        announce('조립이 모두 끝났어요. 수고하셨어요.')
        if acfg['auto_tidy_after']:
            sched.submit(Job(JobKind.TIDY, 'after_assembly', 'system', {'round': 0}))
        return 'assembly_complete'
    step = steps[s.step]
    announce(f"{s.step + 1}단계예요. {step['guide']}")
    if acfg['auto_fetch_tools']:
        for tool in step.get('tools', []):
            sched.submit(Job(JobKind.FETCH, tool, 'system', {'session': s}))
    if step.get('actor') == 'robot':
        sched.submit(Job(JobKind.FASTEN, step['id'], 'system', {'session': s}))
    s.waiting = True
    return f'{done}_done'


def back_to_view(ctx):
    """조립 중이고 다음 작업이 없으면 조립 촬영 자세로 돌아간다. 다음 작업이 있으면 그것부터 (마지막 작업이 돌아간다)."""
    if not ctx.cfg.control['assembly'].get('stay_in_view', True) or not ctx.node.session.active or ctx.aborted():
        return
    _, waiting = ctx.sched.snapshot()
    if waiting:
        return
    try:
        ctx.look('assembly')
    except TaskEnd as e:
        if e.pause:                    # 로봇 동작 문제는 그대로 멈춘다
            raise
        ctx.event(f'조립 촬영 자세로 돌아가지 못함: {e.reason}', 'WARN')


def returning_to_view(run):
    """작업(공구 건네기·정리)이 끝나면 성공이든 못 찾았든 조립 촬영 자세로 돌아간다. 로봇 문제(pause)면 움직이지 않는다."""
    def wrapped(ctx):
        try:
            result = run(ctx)
        except TaskEnd as e:
            if not e.pause:
                back_to_view(ctx)
            raise
        back_to_view(ctx)
        return result
    return wrapped


def run_fasten(ctx):
    # 옵션: 코어 프로젝트 real_fasten 을 가져와 Fasten Action 으로 붙일 자리
    ctx.announce('로봇 체결은 아직 준비 중이에요. 직접 체결해 주세요.')
    return Outcome.HOLD, 'fasten_not_implemented'
