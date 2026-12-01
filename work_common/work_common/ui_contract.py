# STATUS: COMMON | 관제 | 화면 두 개(관제 모니터, 작업자 화면)가 같이 지키는 값과 문구
"""관제 모니터(work_control/admin_gui.py)와 작업자 웹 화면(work_ui, JavaScript)이 같은 기준으로 판단하도록 한 곳에 둔다.
웹은 파이썬을 import 하지 못하므로 work_ui/README.md 에 같은 값을 적어 두었다. 바꾸면 거기도 같이 바꾼다."""

STALE_S = 2.0          # 관제 상태(0.5초마다)가 이만큼 끊기면 "연결 끊김"
STOP_REPLY_S = 2.0     # STOP 응답을 기다리는 시간
STOP_FAILED = 'STOP 이 관제에 전달됐는지 확인하지 못했어요. 물리 비상정지를 누르세요!'
DISCONNECTED = '관제 연결 끊김 (보이는 상태는 옛날 값)'
