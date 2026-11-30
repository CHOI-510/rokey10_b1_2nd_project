# STATUS: DONE | 관제
"""관제가 들고 있는 세계 상태 (공구 위치, 후크 점유).
진실은 비전 관측이고, 여기 값은 '마지막으로 본 것' + '어디부터 찾을지' 힌트로만 쓴다."""
import threading
import time
from dataclasses import dataclass

from work_common.types import ToolLocation


@dataclass
class ToolRecord:
    location: ToolLocation = ToolLocation.UNKNOWN
    hook_id: str = ''
    last_seen: float = 0.0


class World:
    def __init__(self, tool_ids, hook_ids):
        self.lock = threading.RLock()
        self.tools = {t: ToolRecord() for t in tool_ids}
        self.hooks = {h: '' for h in hook_ids}       # hook_id -> class_id ('' = 비었거나 종류를 모름)
        self.occupied = {h: False for h in hook_ids}  # 점유 여부는 종류와 따로 (종류를 몰라도 빈 후크가 아님)

    def set_tool(self, tool, location, hook_id=''):
        with self.lock:
            rec = self.tools.setdefault(tool, ToolRecord())
            rec.location, rec.hook_id, rec.last_seen = location, hook_id, time.time()
            if location != ToolLocation.SLOT:
                for h, c in self.hooks.items():
                    if c == tool:
                        self.hooks[h], self.occupied[h] = '', False

    def update_board(self, hooks):
        """InspectBoard 결과 반영. hooks: [(hook_id, occupied, class_id)]"""
        with self.lock:
            seen = set()
            for hook_id, occupied, class_id in hooks:
                self.hooks[hook_id] = class_id if occupied else ''
                self.occupied[hook_id] = bool(occupied)
                if occupied and class_id in self.tools:
                    self.set_tool(class_id, ToolLocation.SLOT, hook_id)
                    seen.add(class_id)
            for tool, rec in self.tools.items():   # 보드에서 사라진 공구
                if rec.location == ToolLocation.SLOT and tool not in seen:
                    rec.location, rec.hook_id = ToolLocation.UNKNOWN, ''

    def location(self, tool):
        with self.lock:
            return self.tools.get(tool, ToolRecord()).location

    def search_order(self, tool):
        """마지막 기록 기준으로 어디부터 찾을지."""
        return ['table', 'board'] if self.location(tool) == ToolLocation.FLOOR else ['board', 'table']

    def empty_hooks(self):
        with self.lock:
            return [h for h, occ in self.occupied.items() if not occ]
