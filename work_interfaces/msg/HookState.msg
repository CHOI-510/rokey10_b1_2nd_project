# 카메라로 본 후크 하나의 상태 (관제 상태에서는 마지막으로 본 값)
string hook_id          # board.yaml hooks 의 이름 (H01~H04)
bool occupied
string class_id         # occupied 일 때 공구 종류, 모르면 빈 문자열
float32 confidence
# side_view 로 잰 좌표 (base, mm). 비전 -> 관제 -> 로봇 (관제는 그대로 전달)
#   occupied=true : 그 공구 seg 의 중앙 (꺼낼 때 로봇이 이 점 앞으로 간다)
#   occupied=false: 후크 자리 (걸 때 로봇이 이 점을 기준으로 손목 촬영 자세를 정한다)
# side_view 는 y, z 를 잰다. x 는 타공판 앞면 기준값(cameras.yaml side_view.board_x_mm).
# 꺼낼 때는 로봇이 이 점 앞으로 가고(MoveTo 'board'), 비전이 손목 RealSense depth 로 잡을 점을 다시 잰다 (LocateTools hook_refine)
bool       has_point    # false: 좌표를 못 구함 (보정값 없음 등) -> 관제는 이 후크로 꺼내거나 걸지 않는다
float64[3] point_mm
