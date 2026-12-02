# 카메라 하나의 점검 결과 (비전이 만든다)
string view_id
bool   frame_ok         # 최근 프레임이 들어온다
bool   depth_ok         # depth 가 필요한 카메라면 color 와 짝이 맞는 depth 가 들어온다 (필요 없으면 true)
bool   calibrated       # 공구 좌표 보정값이 있다 (고정: homography + table_z_mm 또는 타공판 보정, 손목: hand_eye)
int32  hook_rois        # 이 카메라에 정한 후크 ROI 수 (cameras.yaml hook_rois)
string detail
