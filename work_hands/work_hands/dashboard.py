"""세 카메라를 한 창에 표시. 표시 좌표는 리사이즈 전 원본 픽셀 결과와 분리한다."""
import cv2
import numpy as np


def status_hint(camera):
    reason = camera.get('reason', '')
    if 'mediapipe' in reason.lower():
        return 'CHECK MEDIAPIPE / PYTHON VENV'
    if 'hand_landmarker.task' in reason:
        return 'CHECK MODEL FILE PATH'
    if '시각' in reason or '유효 시간' in reason or '만료' in reason:
        return 'CHECK CAMERA CLOCK / FRAME DELAY'
    return {'waiting': 'WAITING FOR ROSBRIDGE CAMERA TOPIC',
            'stale': 'FRAME TOO OLD FOR HAND JUDGMENT',
            'unsynced': 'CAMERA TIMESTAMPS DIFFER',
            'detector_error': 'DETECTOR FAILED / SEE TERMINAL',
            'error': 'FRAME ERROR / SEE TERMINAL'}.get(camera['status'], '')


def make_dashboard(views, images, result):
    width, height = 480, 360
    tiles = []
    for view in views:
        camera = result['cameras'][view]
        tile = np.zeros((height, width, 3), np.uint8)
        if view in images and camera.get('video_available', camera['status'] == 'ok'):
            image = images[view]
            if camera['status'] != 'ok':
                image = (image.astype(np.float32) * .55).astype(np.uint8)
            scale = min(width / image.shape[1], (height - 70) / image.shape[0])
            size = max(1, round(image.shape[1] * scale)), max(1, round(image.shape[0] * scale))
            resized = cv2.resize(image, size)
            x, y = (width - size[0]) // 2, 70 + (height - 70 - size[1]) // 2
            tile[y:y+size[1], x:x+size[0]] = resized
        label = f"{view} [{camera.get('transport', 'ros_topic').upper()}]: {camera['status'].upper()}"
        cv2.putText(tile, label, (8, 26), cv2.FONT_HERSHEY_SIMPLEX, .48, (0, 220, 255), 2)
        hint = status_hint(camera)
        if hint:
            cv2.putText(tile, hint, (8, 52), cv2.FONT_HERSHEY_SIMPLEX, .47, (0, 160, 255), 1)
        if not camera.get('video_available', camera['status'] == 'ok'):
            cv2.putText(tile, 'NO RECENT VIDEO', (40, height // 2), cv2.FONT_HERSHEY_SIMPLEX, .65, (0, 180, 255), 2)
        tiles.append(tile)
    row = np.concatenate(tiles, axis=1)
    banner = np.zeros((85, row.shape[1], 3), np.uint8)
    text = ' | '.join(f"{h['handedness']}={h['gesture']}" for h in result['hands'])
    state = result.get('recognition_state', result['decision'])
    text = f"{state.upper()}  {text}"
    if result.get('llm_review'):
        text += f"  LLM(snapshot): {result['llm_review']['status']}"
    cv2.putText(banner, text, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, .65, (0, 255, 255), 2)
    connection = 'CONNECTED' if result.get('rosbridge_connected') else 'DISCONNECTED'
    detector = 'READY' if result.get('detector_ready', True) else 'ERROR - CHECK PYTHON / MODEL (SEE TERMINAL)'
    api = 'CONNECTED' if result.get('api_connected') else 'DISCONNECTED'
    cv2.putText(banner, f'FASTAPI: {api} | VIDEO: {"CONNECTED" if result.get("video_connected") else "DISCONNECTED"} | CONTROL ROSBRIDGE: {connection} | DETECTOR: {detector}', (12, 52),
                cv2.FONT_HERSHEY_SIMPLEX, .5, (0, 200, 255), 1)
    cv2.putText(banner, 'Q / ESC: quit | advisory recognition only', (12, 74), cv2.FONT_HERSHEY_SIMPLEX, .45, (200, 200, 200), 1)
    return np.concatenate([banner, row], axis=0)
