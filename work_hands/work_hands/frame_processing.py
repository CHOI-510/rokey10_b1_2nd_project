"""프레임 한 장의 손 검출·자세 분류·표시. 통신 및 LLM 코드를 포함하지 않는다."""
import time
from dataclasses import replace

import cv2

from .hand_data import check_hand, decode
from .multiview import classify_gesture
from .preview import draw_hand


def process_frame(packet, detector, min_confidence, mirror_handedness=False):
    started = time.monotonic()
    image = decode(packet.jpeg)
    base = dict(view_id=packet.view, found=None, hand_count=None, hands=None,
                stamp=packet.stamp, frame_id=packet.frame_id, source_age_s=packet.source_age_s, transport=packet.transport)
    if packet.source_error or time.monotonic() > packet.valid_until:
        return dict(base, status='stale', reason=packet.source_error or '프레임 유효 시간 초과'), image
    if not detector.ready:
        return dict(base, status='detector_error', reason=detector.reason), image
    try:
        hands = detector.detect_all(image)
    except (ValueError, RuntimeError) as exc:
        return dict(base, status='detector_error', reason=str(exc)), image
    records = []
    for hand in hands:
        if mirror_handedness:
            hand = replace(hand, handedness={'Left': 'Right', 'Right': 'Left'}.get(hand.handedness, 'Unknown'))
        check_hand(hand, image.shape[1], image.shape[0])
        if hand.confidence < min_confidence:
            continue
        # 프레임 밖 관절은 자세 판단 근거로 쓰지 않는다.
        points = hand.landmarks
        inside = (points[:, 0] >= 0).all() and (points[:, 0] < image.shape[1]).all() and (points[:, 1] >= 0).all() and (points[:, 1] < image.shape[0]).all()
        gesture = classify_gesture(points) if inside else 'unknown'
        records.append(dict(handedness=hand.handedness, palm_open=hand.palm_open, gesture=gesture,
                            confidence=hand.confidence, pixel_uv=[hand.u, hand.v]))
        draw_hand(image, hand, points)
        cv2.putText(image, gesture.upper(), (max(0, int(hand.u) - 40), min(image.shape[0] - 5, int(hand.v) + 30)),
                    cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 255, 255), 2)
    data = dict(view_id=packet.view, status='ok', found=bool(records), hand_count=len(records), hands=records,
                stamp=packet.stamp, frame_id=packet.frame_id, source_age_s=packet.source_age_s, transport=packet.transport,
                inference_ms=(time.monotonic() - started) * 1000.)
    return data, image
