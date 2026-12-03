"""손 검출 관측 계약. 이동/정지/그리퍼 명령은 받지 않는다."""
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

View = Literal['top_view', 'side_view', 'robot_view']
Side = Literal['Left', 'Right', 'Unknown']
Gesture = Literal['open', 'closed', 'unknown']
State = Literal['recognized', 'model_error', 'inference_error', 'api_error', 'bridge_error',
                'camera_waiting', 'camera_timing_error', 'camera_decode_error',
                'hand_not_found', 'hand_pose_unknown']


class CameraHand(BaseModel):
    handedness: Side
    gesture: Gesture
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    pixel_uv: tuple[Annotated[float, Field(allow_inf_nan=False)], Annotated[float, Field(allow_inf_nan=False)]]
    palm_open: bool


class CameraObservation(BaseModel):
    transport: Literal['ros_topic', 'direct_udp'] = 'ros_topic'
    status: Literal['ok', 'waiting', 'stale', 'unsynced', 'error', 'detector_error']
    found: bool | None = None
    hands: list[CameraHand] | None = Field(default=None, max_length=2)
    hand_count: int | None = Field(default=None, ge=0, le=2)
    reason: str = Field(default='', max_length=500)
    frame_id: str = Field(default='', max_length=80)
    inference_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)


    @model_validator(mode='after')
    def consistent_camera_result(self):
        """정상 검출 결과에서 손 개수/유무/목록이 서로 일치해야 한다."""
        if self.status == 'ok' and (self.hands is None or self.found != bool(self.hands) or self.hand_count != len(self.hands)):
            raise ValueError('카메라 손 검출 결과가 불일치')
        return self


class FusedHand(BaseModel):
    handedness: Literal['Left', 'Right']
    gesture: Gesture
    views: list[View] = Field(max_length=3)
    reason: str = Field(default='', max_length=300)


class HandObservation(BaseModel):
    decision: Literal['recognized', 'unknown']
    recognition_state: State
    detector_ready: bool
    hands: list[FusedHand] = Field(max_length=2)
    cameras: dict[View, CameraObservation] = Field(min_length=1, max_length=3)
    valid_for_s: float = Field(ge=0, le=3, allow_inf_nan=False)


    @model_validator(mode='after')
    def consistent_recognition(self):
        """인식 성공과 실제 카메라 관측이 서로 모순된 결과는 보관하지 않는다."""
        if (self.recognition_state == 'recognized') != (self.decision == 'recognized'):
            raise ValueError('인식 상태와 통합 판단이 불일치')
        if self.decision == 'recognized':
            supported = False
            for hand in self.hands:
                if hand.gesture == 'unknown':
                    continue
                supported |= any(view in self.cameras and self.cameras[view].status == 'ok' and
                                 any(sample.handedness == hand.handedness and sample.gesture == hand.gesture
                                     for sample in (self.cameras[view].hands or [])) for view in hand.views)
            if not self.detector_ready or not supported:
                raise ValueError('인식 성공을 뒷받침하는 손 관측이 없음')
        return self
