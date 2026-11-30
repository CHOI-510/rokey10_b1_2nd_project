# /work/robot/state : 로봇 -> 관제 (5Hz). 명령 여부가 아니라 실제 로봇 상태
builtin_interfaces/Time stamp   # 로봇에서 상태를 읽은 시각 (발행한 시각이 아님)
string origin           # FAKE / REAL
string motion           # MOVING / STOPPED / UNKNOWN
string grip             # EMPTY / HOLDING / UNKNOWN
string message
