"""카메라 상태 응답 모델을 정의하며, 영상 프레임은 JPEG 바이트로 반환한다."""
from typing import Literal

from pydantic import BaseModel

Camera = Literal["TOP VIEW", "SIDE VIEW", "ROBOT GRIPPER"]


class CameraState(BaseModel):
    topic: str
    available: bool
    age_s: float | None
    transport: Literal['ros_topic', 'direct_udp'] = 'ros_topic'
    fps_limit: int | None = None
    direct_port: int | None = None
    direct_error: str | None = None


class CameraStatus(BaseModel):
    rosbridge_connected: bool
    video_connected: bool
    transport_mode: Literal['auto', 'topic', 'direct']
    wired_interface: str | None = None
    wired_address: str | None = None
    direct_error: str | None = None
    error: str | None
    fps: int
    cameras: dict[Camera, CameraState]
