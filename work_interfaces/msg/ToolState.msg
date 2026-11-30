# 공구 하나의 마지막으로 알려진 위치 (관제 world가 관리)
string tool_id          # tools.yaml 키와 동일
string location         # SLOT / HANDED / FLOOR / UNKNOWN
string hook_id          # location == SLOT 일 때
builtin_interfaces/Time last_seen
