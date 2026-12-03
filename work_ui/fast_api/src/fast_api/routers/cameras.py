import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response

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
            responses={200: {"content": {"image/jpeg": {}}}, 204: {}, 404: {}, 503: {}})
async def camera_frame(camera: str, service: CameraDependency,
                       after_id: Annotated[int | None, Query(ge=0)] = None,
                       wait_ms: Annotated[int, Query(ge=0, le=1000)] = 0):
    camera = camera.upper()
    if camera not in service.settings.topics:
        raise HTTPException(404, "Unknown camera")
    started = time.monotonic()
    frame = await service.wait_frame_info(camera, after_id, wait_ms/1000)
    waited = time.monotonic()-started
    if frame is None and after_id is not None and service.get_frame_info(camera) is not None:
        return Response(status_code=204, headers={'Cache-Control':'no-store',
            'X-Camera-Transport':service.selected_transport(camera), 'X-Camera-Wait-S':f'{waited:.6f}'})
    if frame is None:
        raise HTTPException(503, "Camera signal unavailable",
                            headers={"Cache-Control": "no-store", "Retry-After": "1"})
    jpeg, frame_id, age = frame
    return Response(jpeg, media_type="image/jpeg", headers={
        "Cache-Control": "no-store", "X-Camera-Frame-Id": str(frame_id),
        "X-Camera-Age-S": f"{age:.6f}",
        "X-Camera-Transport": service.selected_transport(camera),
        "X-Camera-Wait-S": f"{waited:.6f}",
    })
