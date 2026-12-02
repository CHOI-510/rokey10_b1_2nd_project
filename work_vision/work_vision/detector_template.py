# STATUS: TEMPLATE | 비전 | 팀원 코드로 교체할 파일
"""검출기. 교체할 때는 vision_node.py 의 import 한 줄만 바꾼다.
지킬 것: Detector(model_path, conf), .ready, .run(bgr) -> [Detection]. class_id 는 tools.yaml 키와 같아야 한다."""
import threading

import numpy as np

from .data import Detection


class Detector:
    def __init__(self, model_path, conf=0.5, class_map=None, device=0, retina_masks=False):
        """노드 시작 시 1번만 생성된다. 모델은 GPU 메모리에 계속 올라가 있고,
        서비스가 올 때마다 run() 으로 추론만 한다.
        class_map: 모델 클래스명 -> 프로젝트 class_id (이름이 다를 때만). 없으면 소문자로 바꾼다 (Hammer -> hammer).
        device: 0 = 첫 번째 GPU, 'cpu' = CPU"""
        self.conf, self.class_map, self.device = conf, class_map or {}, device
        self.retina_masks = bool(retina_masks)
        self.model, self.lock = None, threading.Lock()
        if model_path and model_path != 'none':
            from ultralytics import YOLO   # 지연 import: 모델 없을 때도 노드는 뜬다
            self.model = YOLO(model_path)
            # 첫 추론은 CUDA 초기화 때문에 수 초 걸린다 -> 시작할 때 미리 한 번 돌려둔다
            self.model.predict(np.zeros((480, 640, 3), np.uint8), device=self.device, verbose=False)

    @property
    def ready(self):
        return self.model is not None

    def run(self, bgr):
        if not self.ready:
            return []
        with self.lock:                # 서비스가 동시에 와도 추론은 하나씩
            r = self.model.predict(bgr, conf=self.conf, device=self.device, retina_masks=self.retina_masks, verbose=False)[0]
        if r.masks is None:
            return []
        h, w = bgr.shape[:2]
        out = []
        for i, m in enumerate(r.masks.data.cpu().numpy()):
            name = r.names[int(r.boxes.cls[i])]
            mask = m > 0.5
            if mask.shape != (h, w):
                import cv2
                mask = cv2.resize(mask.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
            out.append(Detection(self.class_map.get(name, name.lower()), float(r.boxes.conf[i]), mask))
        return out
