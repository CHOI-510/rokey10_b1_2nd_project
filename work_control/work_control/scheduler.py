# STATUS: DONE | 관제
"""로봇 작업 큐. ROS 의존 없음 (단위 테스트 가능).
규칙
- 로봇 Action 하나는 끊지 않는다. 작업과 작업 사이에서만 우선순위로 끼워넣는다.
- TIDY 는 실행되면 STOW 여러 개로 분해되어 낮은 우선순위로 다시 들어온다.
  -> STOW 하나가 끝날 때마다 FETCH 가 먼저 끼어들 수 있다.
- 같은 (kind, item) 은 중복 등록하지 않는다.
- FETCH(x) 가 들어오면 대기 중인 STOW(x) 는 지운다 (걸지 말고 바로 건넨다)."""
import itertools
import threading
import time
from dataclasses import dataclass, field

from work_common.types import JobKind, JobReply, PRIORITY

_ids = itertools.count(1)


@dataclass
class Job:
    kind: JobKind
    item: str = ''
    source: str = 'system'
    payload: dict = field(default_factory=dict)
    priority: int = 9
    created: float = field(default_factory=time.monotonic)
    job_id: str = field(default_factory=lambda: f'J{next(_ids):04d}')

    def same_as(self, other):
        return self.kind == other.kind and self.item == other.item


class Scheduler:
    def __init__(self, priority=None):
        self.priority = {JobKind(k): v for k, v in (priority or {}).items()} or dict(PRIORITY)
        self.queue = []
        self.current = None
        self.lock = threading.RLock()

    def submit(self, job):
        with self.lock:
            job.priority = self.priority.get(job.kind, 9)
            if (self.current and self.current.same_as(job)) or any(j.same_as(job) for j in self.queue):
                return JobReply.DUPLICATE
            if job.kind == JobKind.FETCH:
                self.queue = [j for j in self.queue
                              if not (j.kind == JobKind.STOW and j.item == job.item)]
            self.queue.append(job)
            self.queue.sort(key=lambda j: (j.priority, j.created))
            return JobReply.QUEUED if (self.current or len(self.queue) > 1) else JobReply.STARTED

    def next(self):
        with self.lock:
            if self.current or not self.queue:
                return None
            self.current = self.queue.pop(0)
            return self.current

    def finish(self):
        with self.lock:
            done, self.current = self.current, None
            return done

    def cancel(self, item=''):
        """대기 중인 작업만 지운다. item 이 비면 전부. 지운 개수 반환."""
        return len(self.take(lambda j: not item or j.item == item))

    def take(self, match):
        """조건에 맞는 대기 작업을 큐에서 빼서 돌려준다."""
        with self.lock:
            taken = [j for j in self.queue if match(j)]
            self.queue = [j for j in self.queue if not match(j)]
            return taken

    def pending_items(self, kind):
        with self.lock:
            return [j.item for j in self.queue if j.kind == kind]

    def snapshot(self):
        with self.lock:
            return self.current, list(self.queue)
