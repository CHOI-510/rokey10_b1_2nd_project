# STATUS: PARTIAL | 비전 | 현장 검증 필요
"""Hang V5 초기 알고리즘 상수. 별도 YAML 없음. 단위 mm/px."""
IMAGE_SHAPE = (480, 640)
PIN_OFFSET_MM = 100.0  # 타공판 앞면에서 자유단까지 법선 거리 (사용자 실측)
MIN_RAY_COS = .3
CAMERA_DEPTH_RANGE_MM = (100., 1000.)
MAX_SEPARATION_MM = 350.
BOARD = dict(depth_range_mm=[350., 850.], ransac_threshold_mm=3.,
             min_inlier_ratio=.65, min_valid_points=60, min_span_mm=40.,
             min_facing_cos=.7, sample_rows=16, sample_cols=20, sample_radius_px=2)
RING_MIN_AREA = 1500
RING_DOMINANCE = 1.5
RING_EDGE_MARGIN = 5
RING_MIN_RADIUS = 12
PIN_MIN_AREA = 250
PIN_TOP_FRACTION = .10
PIN_ROW_SUPPORT = .35
PIN_MIN_ROWS = 3
# Ring 장착부 가까운 공구의 보이는 면에 대한 추정. 실물 검증 전 변경 가능.
TOOL_MAX_GAP_PX = 40.
TOOL_AMBIGUITY_PX = 10.
TOOL_NEAR_RADIUS_PX = 100.
TOOL_MIN_POINTS = 60
TOOL_MIN_SPAN_MM = 8.
TOOL_PLANE_THRESHOLD_MM = 3.
TOOL_MIN_INLIER_RATIO = .70
TOOL_MIN_FACING_COS = .5
# 보이는 면에서 공구 내부의 절반 두께 이동: Ring이 공구 중앙면에 있다는 가정.
TOOL_CENTER_FRACTION = .5
FRAME_COUNT = 5
MIN_SUCCESS_FRAMES = 3
MAX_DEVIATION_MM = 5.
BUDGET_S = 6.
