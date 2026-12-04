"""Local assembly stage inference backends."""

import json
from pathlib import Path

import cv2
import numpy as np

from .judgement import Judgement

CLASSIFICATION_STAGES = range(1, 6)


class YoloStageClassifier:
    score_label = "confidence"

    def __init__(self, weights):
        import torch
        from ultralytics import YOLO

        self.model = YOLO(str(weights), task="classify")
        is_engine = Path(weights).suffix.lower() == ".engine"
        self.device = 0 if is_engine or torch.cuda.is_available() else "cpu"
        if is_engine:
            # Initialize TensorRT on CUDA before reading class names.
            result = self.infer(np.zeros((320, 320, 3), dtype=np.uint8))
            names = result.names
        else:
            names = self.model.names
        self.stages = {index: int(name) for index, name in names.items()}
        if sorted(self.stages.values()) != list(CLASSIFICATION_STAGES):
            raise ValueError("Expected YOLO classes named 1 through 5")

    def infer(self, image):
        return self.model.predict(image, imgsz=320, device=self.device, verbose=False)[0]

    def predict(self, image, min_score, min_margin):
        height, width = image.shape[:2]
        size = max(height, width)
        top, left = (size - height) // 2, (size - width) // 2
        padded = cv2.copyMakeBorder(image, top, size - height - top, left,
                                    size - width - left, cv2.BORDER_REPLICATE)
        result = self.infer(padded)
        scores = result.probs.data.cpu().numpy()
        runner_up, best = np.argsort(scores)[-2:]
        score = float(scores[best])
        margin = score - float(scores[runner_up])
        stage = self.stages[best] if score >= min_score and margin >= min_margin else None
        return stage, score, margin


class StageAssemblyJudge:
    """Judge the image attached to the service request against the recipe stage."""

    def __init__(self, classifier, recipe, min_confidence):
        self.classifier = classifier
        self.expected = {step['id']: step['stage'] for step in (recipe['start'], *recipe['steps'])}
        if any(type(stage) is not int or stage not in CLASSIFICATION_STAGES
               for stage in self.expected.values()):
            raise ValueError('recipe.yaml stage must be an integer from 1 to 5')
        self.min_confidence = min_confidence

    def judge(self, step_id, jpeg):
        image = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError('조립 확인 사진을 디코딩할 수 없음')
        stage, score, _ = self.classifier.predict(image, self.min_confidence, 0.04)
        expected = self.expected[step_id]
        # SmolVLM2 returns a stage label without a confidence score.
        confidence = score if score is not None else 0.0
        if type(stage) is not int or stage not in CLASSIFICATION_STAGES:
            return Judgement('UNSURE', '사진에서 조립 단계를 확실히 확인하지 못했어요.', confidence)
        if stage == expected:
            return Judgement('PASS', confidence=confidence)
        if stage < expected:
            return Judgement('FAIL', f'아직 {stage}번 조립 상태로 보여요. {expected}번 상태까지 조립해 주세요.', confidence)
        return Judgement('UNSURE', f'예상은 {expected}번 상태인데 {stage}번으로 보여요. 조립 순서를 확인해 주세요.', confidence)


class SmolStageClassifier:
    def __init__(self, adapter):
        import torch
        from peft import PeftModel
        from transformers import AutoModelForImageTextToText, AutoProcessor

        self.torch = torch
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.dtype = torch.float16 if self.device.type == "cuda" else torch.float32
        config = json.loads((adapter / "adapter_config.json").read_text(encoding="utf-8"))
        base_id = config["base_model_name_or_path"]
        self.processor = AutoProcessor.from_pretrained(base_id)
        base = AutoModelForImageTextToText.from_pretrained(base_id, dtype=self.dtype).to(self.device)
        self.model = PeftModel.from_pretrained(base, str(adapter)).eval()

    def predict(self, image, _min_score, _min_margin):
        from PIL import Image

        photo = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        messages = [{"role": "user", "content": [
            {"type": "image", "image": photo},
            {"type": "text", "text": (
                "RealSense로 촬영한 조립 영역 이미지다. 밑판 위의 실제 장착 상태를 보고 "
                "조립 단계를 1~5 중 하나로 판정해. 주변에 따로 놓인 부품은 장착으로 "
                "세지 마. 단계 번호 하나만 답해."
            )},
        ]}]
        with self.torch.inference_mode():
            inputs = self.processor.apply_chat_template(
                messages, tokenize=True, add_generation_prompt=True,
                return_dict=True, return_tensors="pt",
            ).to(self.device, dtype=self.dtype)
            output = self.model.generate(**inputs, do_sample=False, max_new_tokens=8)
        answer = self.processor.decode(
            output[0, inputs.input_ids.shape[1]:], skip_special_tokens=True
        ).strip()
        return (int(answer) if answer in {"1", "2", "3", "4", "5"} else None), None, None
