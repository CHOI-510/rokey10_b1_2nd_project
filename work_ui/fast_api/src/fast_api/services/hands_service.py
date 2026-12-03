"""외부 검출기의 최신 관측을 보관하고 기존 rosbridge 연결로 안내/로그를 전달한다."""
import json
import logging
import os
import time

from fast_api.integrations.speech import LocalSpeaker
from fast_api.schemas.hands import HandObservation

logger = logging.getLogger(__name__)
NOTICES = {
    'recognized': '',
    'model_error': '손 검출기를 실행할 수 없습니다. Python 환경과 모델 설정을 확인해 주세요.',
    'inference_error': '손 검출 처리 중 오류가 발생했습니다. 실행 로그를 확인해 주세요.',
    'api_error': '손 검출기와 영상 API의 연결을 확인해 주세요.',
    'bridge_error': '카메라 서버에 연결되지 않았습니다. rosbridge 연결을 확인해 주세요.',
    'camera_waiting': '카메라 영상을 수신하지 못하고 있습니다. 카메라 연결을 확인해 주세요.',
    'camera_timing_error': '카메라 영상이 지연되었습니다. 영상 전송 상태를 확인해 주세요.',
    'camera_decode_error': '카메라 영상을 읽을 수 없습니다. 영상 형식을 확인해 주세요.',
    'hand_not_found': '손이 인식되지 않습니다. 카메라에 손을 보여 주세요.',
    'hand_pose_unknown': '대상 손의 자세를 판단할 수 없습니다. 손을 펴거나 주먹을 쥐어 보여 주세요.',
}


class HandsService:
    def __init__(self, rosbridge, speaker=None, clock=time.monotonic, camera_service=None):
        self.rosbridge, self.clock = rosbridge, clock
        self.camera_service = camera_service
        self.audio_mode = os.getenv('HANDS_AUDIO_MODE', 'local')
        if self.audio_mode not in ('local', 'topic', 'none'):
            raise ValueError('HANDS_AUDIO_MODE는 local/topic/none이어야 함')
        self.speaker = speaker or LocalSpeaker(logger, enabled=self.audio_mode == 'local')
        self.started_at = clock()
        self.observation = None
        self.received_at = None
        self.valid_until = 0.
        self.state = None
        self.state_since = clock()
        self.last_notice = float('-inf')
        self.last_log = float('-inf')

    async def accept(self, observation: HandObservation):
        now = self.clock()
        data = observation.model_dump(mode='json')
        self.observation, self.received_at = data, now
        self.valid_until = now + observation.valid_for_s
        state = observation.recognition_state
        if state != self.state:
            self.state, self.state_since = state, now
        if now - self.last_log >= 1.:
            stamp = time.time_ns()
            await self.rosbridge.publish('/work/event_log', 'work_interfaces/msg/LogEvent', dict(
                stamp=dict(sec=stamp//1_000_000_000, nanosec=stamp%1_000_000_000), node='work_hands',
                job_id='', level='INFO' if state == 'recognized' else 'WARN', stage='HANDS_STREAM',
                msg=json.dumps(data, ensure_ascii=False)))
            self.last_log = now
        if state != 'recognized' and now < self.valid_until and now - self.started_at >= 5. and now - self.state_since >= 2. and now - self.last_notice >= 15.:
            if self.audio_mode != 'none':
                text = NOTICES[state]
                await self.rosbridge.publish('/work/announce', 'std_msgs/msg/String', dict(data=text))
                if self.audio_mode == 'local':
                    self.speaker.say(text)
            self.last_notice = now

    def get_status(self):
        now = self.clock()
        age = max(0., now - self.received_at) if self.received_at is not None else None
        available = self.observation is not None and now < self.valid_until
        video_connected = self.rosbridge.connected or (self.camera_service and self.camera_service.video_connected)
        if available and self.observation['recognition_state'] in ('recognized', 'hand_not_found', 'hand_pose_unknown') and not video_connected:
            available = False
        return dict(available=available, age_s=age,
                    reason='' if available else '손 검출 결과 없음 또는 유효 시간 초과',
                    observation=self.observation if available else None)

    def close(self):
        self.speaker.close()
