# 카메라로 본 후크 하나의 상태 (관제 상태에서는 마지막으로 본 값)
string hook_id          # board.yaml 키와 동일
bool occupied
string class_id         # occupied 일 때 공구 종류, 모르면 빈 문자열
float32 confidence
