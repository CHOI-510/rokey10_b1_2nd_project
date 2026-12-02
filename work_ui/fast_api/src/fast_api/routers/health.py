from typing import Annotated

from fastapi import APIRouter, Depends

from fast_api.integrations.rosbridge import RosbridgeClient
from fast_api.routers.dependencies import get_rosbridge
from fast_api.schemas.health import HealthStatus

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthStatus)
async def health(rosbridge: Annotated[RosbridgeClient, Depends(get_rosbridge)]):
    return HealthStatus(ok=True, rosbridge_connected=rosbridge.connected)
