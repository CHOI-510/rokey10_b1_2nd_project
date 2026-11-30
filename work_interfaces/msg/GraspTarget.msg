# 잡을 대상 하나. 비전 -> 관제 -> 로봇 (관제는 수정하지 않고 그대로 전달)
# 좌표 규약: base 좌표계, mm, deg (docs/INTERFACES.md)
string     class_id        # tools.yaml 키 (screwdriver, hammer ...)
float64[3] point_mm        # 잡을 점 x, y, z
float32    yaw_deg         # 손잡이 -> 머리 방향 [0, 360) (기울기 + 위/아래)
bool       heading_known   # 위/아래를 확신하는지. false 면 yaw_deg 는 축 방향만 유효 (걸기 금지)
float32    confidence
