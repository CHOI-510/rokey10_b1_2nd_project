"""관제 상태를 기준으로 명령을 검증하고 기존 공유 WebSocket으로 전달한다."""
import time
from websockets.exceptions import ConnectionClosed
from fast_api.integrations.rosbridge import RosbridgeClient
from fast_api.services.text_results import TextResults

# 공구 요청·정리는 즉시 이동이 아니라 관제 대기열 접수다. 실행 여부와 시점은 관제가 판단한다.
QUEUE_COMMANDS = {"REQUEST_TOOL", "TIDY"}
MOTION_COMMANDS = {"REQUEST_TOOL", "TIDY", "START_ASSEMBLY", "END_ASSEMBLY", "DONE"}


def rejected(reason):
    return {"accepted": False, "reply": "rejected", "job_id": "", "reason": reason}


class ControlService:
    def __init__(self, bridge: RosbridgeClient):
        self.bridge = bridge
        self.status = None
        self.received_at = None
        self.announce = {"seq": 0, "text": ""}
        self.text_results = TextResults()

    async def start(self):
        await self.bridge.subscribe("/work/control_status", "work_interfaces/msg/ControlStatus", self.receive)
        await self.bridge.subscribe("/work/announce", "std_msgs/msg/String", self.receive_announce)
        await self.bridge.subscribe("/work/text_result", "work_interfaces/msg/TextResult", self.text_results.receive,
                                    queue_length=100)

    def receive(self, message):
        self.status = dict(message)
        self.received_at = time.monotonic()

    def receive_announce(self, message):
        self.announce = {"seq": self.announce["seq"] + 1, "text": str(message.get("data", ""))}

    def snapshot(self):
        age = None if self.received_at is None else max(0, time.monotonic() - self.received_at)
        return {"status": self.status, "age_s": age, "connected": self.bridge.connected and age is not None and age <= 2,
                "announce": self.announce}

    async def command(self, command, item_id, text):
        if command == "STOP":
            return await self.stop()
        if command == "CONFIRM_STEP":
            return rejected("admin_only")
        state = self.snapshot()
        if not state["connected"]:
            return rejected("disconnected")
        if command not in (state["status"].get("allowed_commands") or []):
            return rejected("command_not_allowed")
        # 상태값을 기다리는 중에도 관제가 허용한 작업은 대기열로 전달한다.
        # UI에서 robot_safety를 다시 해석해 관제의 접수 결정을 덮어쓰지 않는다.
        if command in QUEUE_COMMANDS and state["status"].get("state") in {"STOPPED", "CHECKING"}:
            return rejected("command_not_allowed")
        if command in MOTION_COMMANDS - QUEUE_COMMANDS and state["status"].get("robot_safety") != "NORMAL":
            return rejected("robot_not_safe")
        reply = await self._call("/work/job_command", {"command": command, "item_id": item_id, "text": text, "source": "ui"})
        if command != "TEXT" or not reply["accepted"] or reply["reply"] != "parsing":
            return reply
        text_id = reply["job_id"]
        if not text_id:
            return {**reply, "accepted": False, "reply": "unknown", "reason": "text_result_missing"}
        result = await self.text_results.wait(text_id, text)
        if result is None:
            return {**reply, "accepted": False, "reply": "unknown", "reason": "text_result_timeout"}
        outcome = result["result"]
        reasons = {"UNRECOGNIZED": "unrecognized_command", "PARSE_ERROR": "parser_unavailable", "IGNORED": "text_ignored"}
        return {"accepted": outcome in {"EXECUTED", "CONFIRM"},
                "reply": "done" if outcome in {"EXECUTED", "CONFIRM"} else "rejected",
                "job_id": str(result.get("job_id", "")), "text_id": text_id,
                "reason": "confirm" if outcome == "CONFIRM" else reasons.get(outcome, str(result.get("reason", ""))),
                "text_result": outcome, "command": str(result.get("command", ""))}

    async def stop(self):
        # 상태가 오래됐거나 정지 중이어도 STOP은 항상 관제로 전송을 시도한다.
        return await self._call("/work/emergency_stop", {"source": "ui", "reason": "button"})

    async def _call(self, service, args):
        try:
            result = await self.bridge.call_service(service, args, timeout=1.5)
            if type(result.get("accepted")) is not bool:
                raise ValueError("관제 응답 형식 오류")
            return {"accepted": result["accepted"], "reply": str(result.get("reply", "")),
                    "job_id": str(result.get("job_id", "")), "reason": str(result.get("reason", ""))}
        except (TimeoutError, ConnectionError, OSError, ValueError, ConnectionClosed):
            return {"accepted": False, "reply": "unknown", "job_id": "", "reason": "acknowledgement_unknown"}
