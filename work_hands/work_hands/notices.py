"""손 판단 불가와 실행/통신/영상 장애의 구분. 통신·음성 재생은 담당하지 않는다."""

NOTICE_TEXTS = {
    'recognized': '',
    'api_error': 'FastAPI 영상 서버에 연결할 수 없습니다. 서버 주소와 실행 상태를 확인해 주세요.',
    'model_error': '손 검출기를 실행할 수 없습니다. Python 환경과 모델 설정을 확인해 주세요.',
    'inference_error': '손 검출 처리 중 오류가 발생했습니다. 실행 로그를 확인해 주세요.',
    'bridge_error': '카메라 서버에 연결되지 않았습니다. rosbridge 연결을 확인해 주세요.',
    'camera_waiting': '카메라 영상을 수신하지 못하고 있습니다. 카메라 연결을 확인해 주세요.',
    'camera_timing_error': '카메라 영상이 지연되었거나 시간이 맞지 않습니다. 영상 전송과 카메라 시간을 확인해 주세요.',
    'camera_decode_error': '카메라 영상을 읽을 수 없습니다. 영상 형식과 실행 로그를 확인해 주세요.',
    'hand_not_found': '손이 인식되지 않습니다. 카메라에 손을 보여 주세요.',
    'hand_pose_unknown': '대상 손의 자세를 판단할 수 없습니다. 손을 펴거나 주먹을 쥐어 보여 주세요.',
    'llm_error': '손의 자세를 판단하지 못했고 AI 보조 확인 중 오류가 발생했습니다. 실행 로그를 확인해 주세요.',
}
HAND_UNKNOWN_STATES = frozenset(('hand_not_found', 'hand_pose_unknown'))


def recognition_state(result, detector_ready, bridge_connected, api_connected=True):
    if not detector_ready:
        return 'model_error'
    if not api_connected:
        return 'api_error'
    if not bridge_connected:
        return 'bridge_error'
    if result['decision'] == 'recognized':
        return 'recognized'
    cameras = list(result.get('cameras', {}).values())
    valid = [camera for camera in cameras if camera['status'] == 'ok']
    if valid:
        return 'hand_pose_unknown' if any(camera.get('found') for camera in valid) else 'hand_not_found'
    statuses = {camera['status'] for camera in cameras}
    if 'detector_error' in statuses:
        return 'inference_error'
    if statuses & {'stale', 'unsynced'}:
        return 'camera_timing_error'
    if 'error' in statuses:
        return 'camera_decode_error'
    return 'camera_waiting'
