# /work/control_status : UI 가 보는 유일한 상태
builtin_interfaces/Time stamp
string mode             # fake / real
string state            # CHECKING / READY / BUSY / WAIT_WORKER / STOPPED
string session          # IDLE / ASSEMBLY
uint8 step              # 현재 조립 단계 (1부터)
uint8 total_steps
string step_id          # 지금 확인할 단계 (recipe.yaml id, 시작 확인이면 start.id)
string last_verdict     # 마지막 판단: PASS / FAIL / UNSURE / MANUAL(사람이 확인)
uint8 attempts          # 이 단계에서 연속으로 통과하지 못한 횟수
JobInfo current_job
bool has_current_job
JobInfo[] queue
ToolState[] tools
HookState[] hooks       # 마지막으로 본 후크 상태
string[] allowed_commands
string last_reason
string last_announce
string hold_reason      # STOPPED 인 이유
bool resume_ready       # 지금 RESUME 을 받을 수 있는지
string confirm_question # 비어 있지 않으면 YES / NO 를 기다리는 중
string robot_origin     # RobotState 요약 (오래되면 빈 값 / UNKNOWN)
string robot_motion
string robot_grip
string robot_safety     # RobotState.safety (NORMAL 이 아니면 화면에 크게)
string preflight_state  # CHECKING / PASSED / FAILED / '' (아직 안 함)
PreflightItem[] preflight
string[] parts_missing  # 지금 응답하지 않는 서비스·Action 이름
