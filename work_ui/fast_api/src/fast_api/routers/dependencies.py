"""요청마다 연결을 만들지 않고 앱 전체에서 공유하는 서비스 객체를 가져온다."""
from fastapi import Request

from fast_api.integrations.rosbridge import RosbridgeClient
from fast_api.services.camera_service import CameraService


async def get_camera_service(request: Request) -> CameraService:
    return request.app.state.camera_service


async def get_rosbridge(request: Request) -> RosbridgeClient:
    return request.app.state.rosbridge
