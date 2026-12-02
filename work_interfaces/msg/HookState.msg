# 카메라로 본 후크 하나의 상태 (관제 상태에서는 마지막으로 본 값)
string hook_id          # board.yaml hooks 의 이름 (H01~H04)
bool occupied
string class_id         # occupied 일 때 공구 종류, 모르면 빈 문자열
float32 confidence
# 그 후크의 고정 위치 (base, mm. board.yaml). 비전 -> 관제 -> 로봇 (관제는 그대로 전달)
#   꺼내기: 로봇이 이 위치 앞(MoveTo 'board')으로 가고, 비전이 손목 RealSense depth 로 잡을 점을 잰다 (LocateTools hook_refine)
#   걸기  : 로봇이 이 위치 + robot.yaml hang_view 자세에서 멈추고, 비전이 고리·걸쇠를 잰다 (LocateHang)
bool       has_point    # false: 후크 위치가 없음(board.yaml null) 또는 걸린 공구 종류를 모름 -> 이 후크로 꺼내거나 걸지 않는다
float64[3] point_mm
