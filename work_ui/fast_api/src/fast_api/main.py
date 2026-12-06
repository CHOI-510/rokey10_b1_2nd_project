"""앱 구성과 시작·종료를 관리하며, HTTP 요청 처리는 라우터에 둔다."""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from fast_api.integrations.camera_defaults import load_camera_defaults
from fast_api.integrations.rosbridge import RosbridgeClient, RosbridgeSettings
from fast_api.routers import cameras, hands, health, root, control
from fast_api.services.control_service import ControlService
from fast_api.services.camera_service import CameraService, CameraSettings
from fast_api.services.hands_service import HandsService
from fast_api.services.event_log_service import EventLogService


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_camera_defaults()
    rosbridge = RosbridgeClient(RosbridgeSettings.from_env())
    camera_service = CameraService(rosbridge, CameraSettings.from_env())
    app.state.rosbridge = rosbridge
    app.state.control_service = ControlService(rosbridge)
    app.state.camera_service = camera_service
    app.state.hands_service = HandsService(rosbridge, camera_service=camera_service)
    app.state.event_log_service = EventLogService(rosbridge)
    try:
        await app.state.control_service.start()
        await app.state.event_log_service.start()
        await rosbridge.start()
        await camera_service.start()
        yield
    finally:
        app.state.hands_service.close()
        try:
            await camera_service.close()
        finally:
            try:
                await app.state.event_log_service.close()
            finally:
                await rosbridge.close()


app = FastAPI(lifespan=lifespan)
app.include_router(root.router)
app.include_router(cameras.router)
app.include_router(health.router)

app.include_router(hands.router)

app.include_router(control.router)
