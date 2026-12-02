"""앱 구성과 시작·종료를 관리하며, HTTP 요청 처리는 라우터에 둔다."""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from fast_api.integrations.rosbridge import RosbridgeClient, RosbridgeSettings
from fast_api.routers import cameras, health, root
from fast_api.services.camera_service import CameraService, CameraSettings


@asynccontextmanager
async def lifespan(app: FastAPI):
    rosbridge = RosbridgeClient(RosbridgeSettings.from_env())
    camera_service = CameraService(rosbridge, CameraSettings.from_env())
    app.state.rosbridge = rosbridge
    app.state.camera_service = camera_service
    try:
        await rosbridge.start()
        await camera_service.start()
        yield
    finally:
        try:
            await camera_service.close()
        finally:
            await rosbridge.close()


app = FastAPI(lifespan=lifespan)
app.include_router(root.router)
app.include_router(cameras.router)
app.include_router(health.router)
