# STATUS: DONE | 손 찾기 | ROS 없이 사진으로 검출기 시험
"""사진 파일로 손 찾기를 시험한다 (ROS·로봇 없이). 결과를 출력하고 손 위치를 그린 사진을 옆에 저장한다.
예) ros2 run work_hands try_hand hand.jpg                 # 검출만
    ros2 run work_hands try_hand hand.jpg --view top_view # + top_view 보정값으로 좌표
    ros2 run work_hands try_hand hand.jpg --confirm       # + GPT-4o 확인 (API 비용)"""
import argparse
import os

import cv2
from work_common.config import Config
from work_common.openai_client import LlmClient

from .confirm_template import Confirm
from .hand_detector import HandDetector
from .hand_point import decode, find_hand, load_table_maps


def main():
    p = argparse.ArgumentParser(description='사진으로 손 찾기 시험')
    p.add_argument('photo')
    p.add_argument('--model', default='', help='hand_landmarker.task 경로 (또는 WORK_HAND_MODEL)')
    p.add_argument('--view', default='', help='좌표를 계산할 카메라 (cameras.yaml)')
    p.add_argument('--min-confidence', type=float, default=0.6)
    p.add_argument('--confirm', action='store_true', help='GPT-4o 로 받을 준비 확인')
    a = p.parse_args()
    detector = HandDetector(model_path=a.model)
    if not detector.ready:
        raise SystemExit(detector.reason)
    cfg = Config()
    confirm = None
    if a.confirm:
        lcfg = cfg.load('llm')
        confirm = Confirm(LlmClient(lcfg, timeout_s=lcfg['judge_timeout_s']))
    with open(a.photo, 'rb') as f:
        data = f.read()
    if not a.photo.lower().endswith(('.jpg', '.jpeg')):         # 노드에는 jpeg 가 온다
        data = cv2.imencode('.jpg', decode(data))[1].tobytes()
    try:
        r = find_hand(data, detector, a.min_confidence, load_table_maps(cfg).get(a.view) if a.view else None, confirm)
    finally:
        detector.close()
    print(r)
    if r.found:
        img = decode(data)
        u, v = (int(round(x)) for x in r.pixel_uv)
        cv2.circle(img, (u, v), 12, (0, 255, 0) if r.palm_open else (0, 0, 255), 3)
        out = os.path.splitext(a.photo)[0] + '_hand.jpg'
        cv2.imwrite(out, img)
        print(f'저장: {out}')
