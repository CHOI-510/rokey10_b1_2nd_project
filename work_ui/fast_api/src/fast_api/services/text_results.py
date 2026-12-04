"""비동기 문장 결과를 text_id와 원문으로 짝지어 기다린다."""
import asyncio
import time
from collections import OrderedDict

OUTCOMES = {"EXECUTED", "CONFIRM", "REJECTED", "UNRECOGNIZED", "PARSE_ERROR", "IGNORED"}


class TextResults:
    def __init__(self):
        self.recent = OrderedDict()
        self.pending = {}

    def receive(self, message):
        text_id = message.get("text_id")
        if (message.get("source") != "ui" or not isinstance(text_id, str) or not text_id
                or not isinstance(message.get("text"), str) or message.get("result") not in OUTCOMES):
            return
        # 결과가 서비스 접수 응답보다 먼저 와도 놓치지 않는다. 보관은 2분·최대 256건이다.
        self.recent[text_id] = (time.monotonic(), dict(message))
        self.recent.move_to_end(text_id)
        self._prune()
        pending = self.pending.get(text_id)
        if pending:
            text, future = pending
            if text == message["text"] and not future.done():
                future.set_result(dict(message))

    def _prune(self):
        cutoff = time.monotonic() - 120
        while self.recent:
            first = next(iter(self.recent))
            if len(self.recent) <= 256 and self.recent[first][0] >= cutoff:
                break
            self.recent.popitem(last=False)

    async def wait(self, text_id, text, timeout=12.0):
        self._prune()
        cached = self.recent.get(text_id)
        if cached and cached[1]["text"] == text:
            return cached[1]
        future = asyncio.get_running_loop().create_future()
        self.pending[text_id] = (text, future)
        try:
            async with asyncio.timeout(timeout):
                return await future
        except TimeoutError:
            return None
        finally:
            self.pending.pop(text_id, None)
