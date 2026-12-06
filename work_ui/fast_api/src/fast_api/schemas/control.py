"""관제 명령의 공개 HTTP 계약과 대상 검증을 한곳에 둔다."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Command = Literal[
    "REQUEST_TOOL", "TIDY", "START_ASSEMBLY", "END_ASSEMBLY", "DONE",
    "NEXT_GUIDE", "CANCEL", "STOP", "RESUME", "PREFLIGHT", "TEXT",
    "YES", "NO", "CONFIRM_STEP",
]
TOOLS = {"screwdriver", "hammer", "wrench", "cutter"}


class ControlCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: Command
    item_id: str = Field(default="", max_length=100)
    text: str = Field(default="", max_length=4000)
    request_id: UUID

    @model_validator(mode="after")
    def validate_target(self):
        if self.command == "REQUEST_TOOL" and self.item_id not in TOOLS:
            raise ValueError("등록된 공구 ID가 필요합니다")
        if self.command == "CANCEL" and self.item_id and self.item_id not in TOOLS:
            raise ValueError("취소 대상은 등록된 공구 ID 또는 빈 값이어야 합니다")
        if self.command not in {"REQUEST_TOOL", "CANCEL", "CONFIRM_STEP"} and self.item_id:
            raise ValueError("이 명령에는 item_id를 지정할 수 없습니다")
        if self.command == "TEXT" and not self.text.strip():
            raise ValueError("해석할 문장이 필요합니다")
        return self
