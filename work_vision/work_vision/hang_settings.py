"""Hang v4: common TCP ring plane; dynamic board depth, no manual ROIs.
실제 값은 cameras.yaml `hang:` (비전 담당). 여기 CONFIG 는 기본값 (테스트·yaml 에 없는 키용).
실측을 마치면 cameras.yaml 에서 validated·rectified_rgb 를 true 로 바꾼다. 그 전에는 시작 점검에서 걸기가 '준비 안 됨'."""
from copy import deepcopy

CONFIG = dict(
    validated=False, rectified_rgb=False, image_size_wh=[640,480],
    min_confidence=.5, min_ray_plane_cos=.1,
    selection_roi=None,  # native pixel ROI; YAML sets production range
    mask_repair=dict(enabled=True, max_attempts=3, budget_s=6.0),
    ring_plane_tcp=dict(point_mm=[0.,0.,0.], normal=[1.,0.,0.]),
    ring=dict(min_area_px=30, area_dominance_ratio=2.,
              edge_margin_px=0, min_opening_radius_px=5),
    pin=dict(min_area_px=20, top_fraction=.1,
             row_support_fraction=.3, min_consecutive_rows=3, protrusion_mm=100., match_tie_mm=1.),
    board=dict(normal_base=[1.,0.,0.], bbox_margin_px=60, stride_px=4,
               mask_margin_px=5, histogram_bin_mm=5., min_samples=30,
               min_valid_ratio=.30, max_spread_mm=8., min_span_px=20,
               min_plane_ratio=.50, reference_tolerance_mm=None),
)


def _merge(base, over):
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        elif v is not None:
            base[k] = v
    return base


def hang_config(cfg):
    """CONFIG 기본값 위에 cameras.yaml `hang:` 을 덮어쓴 사본. cfg 는 work_common Config (None 이면 기본값만)."""
    over = cfg.load('cameras').get('hang') if cfg is not None else None
    return _merge(deepcopy(CONFIG), over)


def hang_ready(cfg):
    """실측·정렬 확인이 끝났는지 (둘 다 true 여야 LocateHang 을 쓴다)."""
    c = hang_config(cfg)
    return c.get('validated') is True and c.get('rectified_rgb') is True
