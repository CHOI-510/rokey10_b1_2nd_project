"""작업자 화면의 관제 조회·공구 요청·정지 API다."""
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api", tags=["control"])


class ToolCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: Literal["REQUEST_TOOL"]
    item_id: Literal["screwdriver", "hammer", "wrench", "cutter"]
    text: str = Field(default="", max_length=4000)
    request_id: UUID


@router.get("/status")
async def status(request: Request):
    return request.app.state.control_service.snapshot()


@router.post("/command")
async def command(body: ToolCommand, request: Request):
    # 지속적인 중복 방지는 Next.js의 MongoDB 전송 기록에서 담당한다.
    return await request.app.state.control_service.command(body.command, body.item_id, body.text)


@router.post("/stop")
async def stop(request: Request):
    return await request.app.state.control_service.stop()
