# STATUS: PARTIAL | 비전 | 실기 검증 및 통합 승인 필요
"""걸기 모델 전용 검출기. 기존 공구 Detector는 변경하지 않는다."""
import threading
import numpy as np
from .data import Detection


class HangDetector:
    def __init__(self, model_path, conf=0.5, device=None):
        self.conf, self.device = conf, device
        self.model, self.lock = None, threading.Lock()
        if model_path and model_path != 'none':
            from ultralytics import YOLO
            self.model = YOLO(model_path)
            if self.model.task != 'segment' or set(self.model.names.values()) != {'ring', 'pin'}:
                raise ValueError('hang_model must be a ring/pin segmentation model')
            self.run(np.zeros((480, 640, 3), np.uint8))

    @property
    def ready(self):
        return self.model is not None

    def run(self, bgr):
        if not self.ready:
            return []
        with self.lock:
            r = self.model.predict(bgr, imgsz=640, conf=self.conf, device=self.device,
                                   retina_masks=True, verbose=False)[0]
            if r.masks is None:
                return []
            masks = r.masks.data.cpu().numpy() > 0.5
            classes = r.boxes.cls.cpu().numpy().astype(int)
            scores = r.boxes.conf.cpu().numpy()
        if masks.shape[1:] != bgr.shape[:2] or len(masks) != len(classes) or len(scores) != len(classes):
            raise ValueError('hang detector mask/box mismatch')
        return [Detection(r.names[c], float(s), m) for c, s, m in zip(classes, scores, masks)]
