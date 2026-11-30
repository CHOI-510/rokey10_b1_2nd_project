# STATUS: DONE | 비전 | 검출·축 결과 형식 (교체하지 않음)
"""detector / pca 코드(template 또는 팀원 코드)가 돌려주는 형식."""
from dataclasses import dataclass

import numpy as np

LOOP_CLASS = 'loop'           # 공구 고리 (손잡이 방향 판단용, 공구가 아님)


@dataclass
class Detection:
    class_id: str             # tools.yaml 키 또는 LOOP_CLASS
    confidence: float
    mask: np.ndarray          # HxW bool (입력 사진과 같은 크기)


@dataclass
class AxisResult:             # 모두 픽셀 (u, v)
    axis: np.ndarray          # 단위 벡터, 손잡이 -> 머리 방향 (heading_known 일 때)
    grasp: np.ndarray         # 기본 잡을 점. tools.yaml grasp_offset_mm 이 있으면 geometry 가 다시 계산
    handle_end: np.ndarray    # 축 위 손잡이 쪽 끝 (grasp_offset_mm 의 기준)
    head_point: np.ndarray    # 축 위 머리 쪽 점 (방향 계산용)
    heading_known: bool       # 손잡이와 머리를 구분했는지. False 면 걸 수 없다
