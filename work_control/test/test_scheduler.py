from work_common.types import JobKind, JobReply
from work_control.scheduler import Job, Scheduler


def test_priority_and_interrupt():
    s = Scheduler()
    assert s.submit(Job(JobKind.STOW, 'hammer')) == JobReply.STARTED
    s.submit(Job(JobKind.STOW, 'wrench'))
    assert s.next().item == 'hammer'            # STOW hammer 실행 중
    s.submit(Job(JobKind.FETCH, 'screwdriver'))  # 끼어들기
    s.finish()
    assert s.next().kind == JobKind.FETCH       # STOW 하나 끝나자마자 FETCH 먼저
    s.finish()
    assert s.next().item == 'wrench'


def test_duplicate_and_fetch_replaces_stow():
    s = Scheduler()
    s.submit(Job(JobKind.STOW, 'hammer'))
    s.submit(Job(JobKind.STOW, 'cutter'))
    assert s.submit(Job(JobKind.STOW, 'cutter')) == JobReply.DUPLICATE
    s.submit(Job(JobKind.FETCH, 'hammer'))       # 걸 예정이던 망치를 달라고 함
    _, q = s.snapshot()
    assert [(j.kind, j.item) for j in q] == [(JobKind.FETCH, 'hammer'), (JobKind.STOW, 'cutter')]


def test_cancel():
    s = Scheduler()
    s.submit(Job(JobKind.FETCH, 'a'))
    s.submit(Job(JobKind.FETCH, 'b'))
    assert s.cancel('a') == 1
    assert s.cancel() == 1
