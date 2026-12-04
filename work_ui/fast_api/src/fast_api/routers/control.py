"""작업자 화면의 관제 상태 조회·명령·정지 API다."""
from fastapi import APIRouter, Request
from fast_api.schemas.control import ControlCommand

router = APIRouter(prefix="/api", tags=["control"])


@router.get("/status")
async def status(request: Request):
    return request.app.state.control_service.snapshot()


@router.post("/command")
async def command(body: ControlCommand, request: Request):
    # 지속적인 중복 방지는 Next.js의 MongoDB 전송 기록에서 담당한다.
    return await request.app.state.control_service.command(body.command, body.item_id, body.text)


@router.post("/stop")
async def stop(request: Request):
    return await request.app.state.control_service.stop()
