"""손 검출 결과 저장/조회. 카메라·로봇을 시작하거나 제어하지 않는다."""
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from fast_api.schemas.hands import HandObservation
from fast_api.services.hands_service import HandsService

router = APIRouter(prefix='/api/hands', tags=['hands'])


async def get_hands_service(request: Request) -> HandsService:
    return request.app.state.hands_service


@router.post('/observations', status_code=202)
async def receive_observation(observation: HandObservation, service: Annotated[HandsService, Depends(get_hands_service)]):
    await service.accept(observation)
    return {'accepted': True}


@router.get('')
async def hands_status(response: Response, service: Annotated[HandsService, Depends(get_hands_service)]):
    response.headers['Cache-Control'] = 'no-store'
    return service.get_status()
