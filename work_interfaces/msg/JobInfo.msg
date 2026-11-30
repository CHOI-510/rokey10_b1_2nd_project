# 스케줄러 작업 하나 (UI 표시용)
string job_id
string kind             # FETCH / STOW / TIDY / INSPECT / FASTEN
string item_id
string source           # cli / ui / voice / system
string state            # QUEUED / RUNNING
uint8 priority          # 작을수록 먼저
