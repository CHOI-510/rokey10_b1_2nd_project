# /work/robot/state : 로봇 -> 관제 (5Hz). 명령 여부가 아니라 실제 로봇 상태
builtin_interfaces/Time stamp   # 로봇에서 상태를 읽은 시각 (발행한 시각이 아님)
string origin           # FAKE / REAL
string motion           # MOVING / STOPPED / UNKNOWN
string grip             # EMPTY / HOLDING / UNKNOWN
string message
string control_id       # 로봇이 지금 듣고 있는 관제 신호의 ID (끊겼으면 빈 값). 관제는 자기 ID 와 같은지로 양방향 연결을 확인
string safety           # NORMAL / EMERGENCY_STOP(펜던트·하드웨어 비상정지) / SAFETY_STOP(보호 정지: 충돌 감지 등)
                        # / SAFE_OFF(서보 꺼짐) / NOT_READY(초기화·티칭 모드 등) / UNKNOWN(읽을 수 없음)
string safety_detail    # 컨트롤러가 준 원래 상태 이름 (예: SAFE_STOP2)
