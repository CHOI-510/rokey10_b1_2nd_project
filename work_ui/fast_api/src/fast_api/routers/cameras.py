from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from fast_api.routers.dependencies import get_camera_service
from fast_api.schemas.camera import CameraStatus
from fast_api.services.camera_service import CameraService

router = APIRouter(prefix="/api/cameras", tags=["cameras"])
CameraDependency = Annotated[CameraService, Depends(get_camera_service)]


@router.get("", response_model=CameraStatus)
async def camera_status(response: Response, service: CameraDependency):
    response.headers["Cache-Control"] = "no-store"
    return service.get_status()


@router.get("/{camera}/frame", response_class=Response,
            responses={200: {"content": {"image/jpeg": {}}}, 404: {}, 503: {}})
async def camera_frame(camera: str, service: CameraDependency):
    camera = camera.upper()
    if camera not in service.settings.topics:
        raise HTTPException(404, "Unknown camera")
    jpeg = service.get_frame(camera)
    if jpeg is None:
        raise HTTPException(503, "Camera signal unavailable",
                            headers={"Cache-Control": "no-store", "Retry-After": "1"})
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
