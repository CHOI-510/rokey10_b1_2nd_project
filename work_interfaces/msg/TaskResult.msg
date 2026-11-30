# /work/task_result : 작업 하나가 끝날 때 1회 (시작 점검도 1회)
builtin_interfaces/Time stamp
string job_id
string kind             # FETCH / INSPECT / TIDY / STOW / FASTEN / PREFLIGHT(시작 점검: reason 에 항목=결과)
string item_id
string source
string outcome          # PASS / FAIL / HOLD
string reason
float32 duration_s
