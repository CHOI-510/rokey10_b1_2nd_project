# 팀원 코드 합치기

브랜치와 PR 규칙은 **[CONTRIBUTING.md](../CONTRIBUTING.md)**, 메시지 설명은 [INTERFACES.md](INTERFACES.md) 에 있다.

## 시작하기: 이 순서로 파일을 본다
1. **template**: 만들 함수의 이름·입력·결과를 본다. 새 파일을 만들 때 이것을 본뜬다.
2. **연결 노드**: 내 함수가 언제 불리고 결과가 어떻게 쓰이는지 본다. **표시된 import 한 줄만** 바꾼다.
3. **인터페이스**: 노드가 관제와 주고받는 메시지다. 변환은 연결 노드가 하므로 팀원 코드에서 직접 보내지 않아도 된다.
4. **fake**: 관제가 기대하는 응답과 실패 상황의 예시다. **실제 알고리즘이나 장비 제어를 대신하는 참고 코드는 아니다.**
5. **테스트**: 지켜야 할 조건이 코드로 적혀 있다. import 를 바꾼 뒤 그대로 돌린다.

| 파트 | 1. template | 2. 연결 노드와 형식 | 3. 인터페이스 (`work_interfaces/`) | 4. fake (`fake_world.py` 의 함수) | 5. 테스트 |
|---|---|---|---|---|---|
| 비전 | [detector_template.py](../work_vision/work_vision/detector_template.py), [pca_template.py](../work_vision/work_vision/pca_template.py) | [vision_node.py](../work_vision/work_vision/vision_node.py), [data.py](../work_vision/work_vision/data.py) | [LocateTools](../work_interfaces/srv/LocateTools.srv), [InspectBoard](../work_interfaces/srv/InspectBoard.srv), [CaptureImage](../work_interfaces/srv/CaptureImage.srv), [GraspTarget](../work_interfaces/msg/GraspTarget.msg), [HookState](../work_interfaces/msg/HookState.msg) | `locate`, `inspect_board`, `capture_image` | [work_vision/test](../work_vision/test) |
| 로봇 | [dsr_motion_template.py](../work_robot/work_robot/dsr_motion_template.py) | [robot_node.py](../work_robot/work_robot/robot_node.py), [motion.py](../work_robot/work_robot/motion.py) | [MoveTo](../work_interfaces/action/MoveTo.action), [PickPlace](../work_interfaces/action/PickPlace.action), [RobotState](../work_interfaces/msg/RobotState.msg) | `move_to`, `pick_place`, `publish_state` | [work_robot/test](../work_robot/test) |
| 조립 판단 | [judge_template.py](../work_assembly/work_assembly/judge_template.py) | [assembly_node.py](../work_assembly/work_assembly/assembly_node.py), [judgement.py](../work_assembly/work_assembly/judgement.py) | [JudgeAssembly](../work_interfaces/srv/JudgeAssembly.srv) | `judge` | [work_assembly/test](../work_assembly/test) |
| 음성 | [mic_template.py](../work_voice/work_voice/mic_template.py), [tts_template.py](../work_voice/work_voice/tts_template.py) | [voice_node.py](../work_voice/work_voice/voice_node.py), [tts_node.py](../work_voice/work_voice/tts_node.py) | [JobCommand](../work_interfaces/srv/JobCommand.srv)(`TEXT`), [ParseCommand](../work_interfaces/srv/ParseCommand.srv), [ControlStatus](../work_interfaces/msg/ControlStatus.msg), `/work/announce` | 없음 | [work_voice/test](../work_voice/test) |
| DB | [storage_template.py](../work_database/work_database/storage_template.py) | [db_node.py](../work_database/work_database/db_node.py) | [TaskResult](../work_interfaces/msg/TaskResult.msg), [LogEvent](../work_interfaces/msg/LogEvent.msg) | 없음 | [work_database/test](../work_database/test) |
| UI (웹) | `work_ui/` 전체 (웹 프로젝트, ROS 패키지 아님) | `work_bringup` launch 의 rosbridge 허용 목록 | [ControlStatus](../work_interfaces/msg/ControlStatus.msg), [JobCommand](../work_interfaces/srv/JobCommand.srv), [EmergencyStop](../work_interfaces/srv/EmergencyStop.srv), `/work/announce` | 없음 | [work_ui/README.md](../work_ui/README.md) 의 확인 목록 |

fake 는 모두 [fake_world.py](../work_fake/work_fake/fake_world.py) 에 있고, 시나리오 목록은 파일 맨 위에 있다.
- **비전·로봇·조립 판단**은 실제 노드와 fake 가 **같은 이름과 타입**의 서비스·Action·토픽을 쓴다. 그래서 launch 인자로 바꿔도 관제는 그대로다.
  fake 는 카메라 영상·이동 경로·힘·실제 사진을 확인하지 않고, 로봇 노드의 설정값·작업영역 검사도 하지 않는다. **fake 통과가 실제 장비 통과를 뜻하지 않는다.**
- **음성·DB·UI 는 fake 가 따로 없다.** fake 모드에서도 실제 노드가 실행되고, 실제 관제가 만든 상태·안내·결과로 시험한다.
  마이크 없이 문장 명령을 시험하려면 `ros2 run work_control cli say 망치 줘` 를 쓴다.

## 규칙
- **`*_template.py` 만 교체한다.** 나머지 파일은 통신·안전 검사라 그대로 둔다.
- 팀원 코드는 내용을 알 수 있는 새 파일로 넣고(예: `dsr_motion.py`), 노드에서 `# <- 팀원 코드로 교체할 곳` 이라고 적힌 import 를 바꾼다.
  template 은 참고용으로 남겨도 된다. 함수 이름이나 결과 형식이 다르면 **새 파일 안에서** 맞춘다.
- 노드·실행 파일·토픽 이름은 바꾸지 않는다. `work_interfaces`, `work_common`, `work_bringup/config` 의 키는 관제와 상의해서 바꾸고, 메시지가 바뀌면 모두 다시 빌드한다.
- 파일 첫 줄에 `# STATUS: TEMPLATE | DONE | COMMON` 을 적는다 (만드는 중이면 PARTIAL).
- `rclpy.init` / `spin` 은 노드에 이미 있으니 팀원 코드에 넣지 않는다. 새 의존성은 `package.xml` 이나 `requirements.txt` 에 적는다.
- `.env`(API 키)는 주고받거나 커밋하지 않는다.

## 교체할 파일
| 파트 | 교체할 파일 | 지킬 것 | 채울 설정 |
|---|---|---|---|
| 비전 | `detector_template.py` | `Detector(model_path, conf)`, `ready`, `run(bgr) -> [Detection]` | `cameras.yaml`, `calib/*.yaml`, `board.yaml` rois·tray_areas_mm(칸마다 `id`) |
| | `pca_template.py` | `analyze(mask, handle_end, loop_mask) -> AxisResult`, 못 잡으면 `ValueError` | `tools.yaml` thickness_mm·grasp_offset_mm·handle_end |
| 로봇 | `dsr_motion_template.py` | `class DsrMotion(Motion)`, `motion.py` 의 함수 전부 (`self_check()`·`safety()`·`recover_safe_off()` 포함) | `robot.yaml` workspace_mm 등, `poses.yaml`(home·tray·tray_2 …), `board.yaml` default_grasp_posx, `tools.yaml` grip_command_mm·grip_width_mm |
| 조립 판단 | `judge_template.py` | `Judge(llm, criteria, ref_dir)`, `judge(step_id, jpeg) -> Judgement` | `work_assembly/config/criteria.yaml`, `references/` |
| 음성 | `mic_template.py` | `listen(node)` 에서 `node.send_text(문장)` 반복 | `voice.yaml` |
| | `tts_template.py` | `Speaker(node)`, `say(text)` | |
| DB | `storage_template.py` | `Storage(data_dir)`, `save(table, row)` (MongoDB: `db[table].insert_one(row)`) | 노드 파라미터 `data_dir`, `.env` 의 `MONGO_URI` |
| UI | `work_ui/` 에 웹 프로젝트 | rosbridge 로 상태 구독·명령·정지, 안전 규칙 두 개 ([work_ui/README.md](../work_ui/README.md)) | 웹 서버 환경변수 (`MONGO_URI` 등, 저장소에 올리지 않음) |
| 관제 | - | - | `recipe.yaml`, `control.yaml` views |

각 패키지 `test/` 의 `connected ...` 테스트는 **지금 연결된 코드**를 검사한다. import 를 바꾼 뒤 그대로 돌리면 된다.
(모든 동작을 확인하지는 못한다. 장비 시험은 따로 한다)

## 파트별 확인
- **비전:** 응답이 8초 안에 와야 한다 (`control.yaml` service. UDP 는 영상을 기다리는 데만 최대 4초). 마스크는 입력 사진과 같은 크기의 bool 배열이다.
  `grasp_offset_mm` 을 넣으면 pca 의 `grasp` 대신 **`handle_end` 에서 잰 거리**로 잡는다. 고정 동작으로 걸려면 어느 끝에서 재는지 로봇 담당과 맞춘다.
  `heading_known=False` 인 공구는 집을 수는 있지만 걸 수 없다 (커터처럼 구분이 어려운 공구는 다른 방법 필요).
- **로봇:** `stop()` 은 동작 중에 다른 스레드에서 불려도 바로 멈춰야 한다. 각 동작은 먼저 `check_abort()` 를 부른다.
  `state()` 는 실제 정지·파지 상태와 **장비에서 읽은 순간의** `time.monotonic()` 을 준다. 저장해 둔 값이면 저장할 때의 시각을 준다. 모르면 `UNKNOWN`.
  관제 연결이 끊기면 감시 스레드가 `stop()` 을 부른다. 실패하면 예외를 내야 다시 시도하고, 여러 번 불려도 괜찮아야 한다.
  노드가 꺼질 때도 동작 중이면 `stop()` 을 부르지만 이때는 ROS 통신이 이미 끊겼을 수 있다. 이것만 믿지 않는다.
  로봇만 시험할 때도 관제를 켜 둔다 (관제 신호가 없으면 goal 을 받지 않는다).
  z 는 공구 윗면, posx 는 모두 같은 TCP 기준이다.
  **후크·작업대·트레이 동작은 `tool` 을 받는다** (`tools.yaml` 의 그 공구 값 + `id`). 공구마다 고리와 잡는 점의 거리가 다르면 여기서 보정한다 (`loop_to_grasp_mm`).
  `self_check()` 는 **움직이지 않고** 장비 연결·모드·에러 상태를 보고 `(problems, warnings)` 를 돌려준다. 시작 점검에서 불린다.
  **`safety()` 는 펜던트 비상정지를 관제에 알리는 유일한 길이다.** `return dsr_safety(get_robot_state())` 처럼 `motion.py` 의 표를 쓴다 (5Hz, 막히지 않게).
  `recover_safe_off()` 는 `SAFE_OFF` 일 때 `set_robot_control(3)`(CONTROL_RESET_SAFET_OFF)만 한다. 상태 확인은 노드가 한다 (1차 프로젝트 `safe_off_recovery.py` 와 같은 기준).
  설정·좌표 검사에서 실패하면 움직이지 않은 것으로 알린다 (`motion_started=false`, 노드가 처리). 움직인 뒤의 실패는 관제가 멈춘다.
- **조립 판단:** 사진은 실제 시연과 같은 손목 카메라·`view_assembly` 자세·해상도·조명으로 모은다 ([references/README.md](../work_assembly/references/README.md)).
  알 수 없으면 추측하지 말고 `UNSURE`. API 오류(`LlmUnavailable`)는 잡지 말고 그대로 올린다.
  프롬프트용 사진과 시험용 사진을 나누고, **미완성을 PASS 로 판단한 횟수**를 단계별로 센다. GPT 의 confidence 는 정확한 확률이 아니다.
  사진 수를 정하면 걸리는 시간을 재서 `llm.yaml judge_timeout_s` 와 `control.yaml timeouts_s.judge` 를 맞춘다.
  시연 중 판단한 사진은 `~/work_data/judge/` 에 쌓인다. `judgements.jsonl` 의 `truth` 를 채우면 실제 정확도와 새 시험 사진이 된다.
- **음성:** 해석·실행·되묻기는 관제가 한다. TTS 중에도 정지 말은 보내야 한다. `node.question` 이 있으면 wakeword 없이 답을 받는다.
  시작 점검 중(`CHECKING`)에도 정지 말은 바로 듣는다. 다른 명령은 관제가 "점검 중이에요" 하고 거절한다.
- **DB:** `task_result` 에 `kind=PREFLIGHT`(시작 점검) 줄이 추가된다. 작업 통계를 낼 때는 이 줄을 빼고 센다.
- **UI:** `allowed_commands` 로 버튼을 켜고 끈다. `confirm_question` 이 있으면 네·아니요를 보여준다. STOP 은 항상 누를 수 있게 한다.
  `state` 에 `CHECKING`(시작 점검 중)이 있고, `STOPPED` 면 `hold_reason`(점검 실패 이유 포함)을 크게 보여준다.
  `robot_safety` 가 `NORMAL` 이 아니면(펜던트 비상정지 등) 빨갛게 크게 보여준다.
  상태가 2초 끊기면 "연결 끊김"을 크게 보여주고, STOP 응답이 2초 안에 없으면 물리 비상정지를 누르라고 띄운다 (`ui_contract.py` 와 같은 값).
  "직접 확인 후 통과"(`CONFIRM_STEP`)는 관제 모니터에만 둔다. 웹은 rosbridge 로 허용된 토픽·서비스만 쓸 수 있다.

## 붙였는지 확인: 시작 점검 항목
파트를 붙이고 launch 한 뒤 `ros2 run work_control cli status`(또는 관제 모니터 "시작 점검")에서 그 파트 항목을 본다.
FAIL 이면 아래 "채울 것"부터 본다. WARN 은 그 기능만 못 쓰는 것이라 시험은 계속할 수 있다.

| 파트 | 점검 항목 | 통과하려면 채울 것 |
|---|---|---|
| 로봇 | `robot` (필수) | `DsrMotion.state()` 가 실제 값, `self_check()` 구현, 펜던트 비상정지가 풀려 있음, `robot.yaml workspace_mm`, 관제 켜 두기. WARN: `safety()` 미구현(펜던트 비상정지 감지 안 됨)·그리퍼 값·`default_grasp_posx`·쓰는 자세(`config`) |
| 비전 | `board_check` (필수) | 후크 카메라 영상, `tool_model`, `board.yaml rois.<카메라>` |
| | `table_scan` (필수) | 작업대 카메라 영상, `tool_model`, 그 카메라 보정값, `tray_areas_mm`(칸마다 `id`). WARN: `thickness_mm`(`config`) |
| | `table_refine` | 손목 영상 + depth(`align_depth: true`), `hand_eye` |
| 조립 판단 (LLM) | `assembly` | `.env OPENAI_API_KEY`, 조립 사진 카메라 영상. WARN: 정답 사진 없는 단계. FAIL 이면 조립 시작만 막힘 |
| 음성 | `voice` | `voice_node` 실행 (없으면 WARN, 버튼·CLI 는 됨) |
| UI · DB | (항목 없음) | 웹 화면에 상태가 오는지(rosbridge 9090), DB 에 `task_results`·`event_logs` 가 쌓이는지 |

메시지 정의(`work_interfaces`)가 PC 마다 다르면 같은 이름이라도 연결되지 않거나 값이 깨질 수 있다. **PC 마다 같은 커밋으로 다시 빌드한다** (연결이 안 되면 점검에서 "응답 없음").

## 순서
1. 최신 `main` 에서 새 브랜치를 만든다 ([CONTRIBUTING.md](../CONTRIBUTING.md)).
2. **한 파트씩** 합치고, 매번 빌드 → 테스트 → fake `normal` 실행까지 확인한다. 실물을 연결하면 `cli status` 로 시작 점검 결과부터 본다
   (fake 로 점검 실패를 보려면 `camera_down`, `no_judge_key`, 트레이가 찬 경우는 `trays_full`).
3. 비전: `tray_areas_mm` 와 후크 ROI 를 먼저 정하고 단독으로 확인한다 (로봇은 움직이지 않음).
4. 조립 판단: 시험용 사진으로 단계별 정확도를 확인한다.
5. 로봇: 저속·빈 그리퍼로 **동작 중 STOP**(관제 모니터·작업자 웹 화면), **동작 중 펜던트 비상정지**(관제가 STOPPED 가 되는지, 풀고 재개하면 서보가 켜지는지),
   **동작 중 관제 강제 종료**(로봇이 스스로 멈추는지), RobotState 부터 확인하고, 티칭한 위치에서 공구 하나로 시험한다.
6. 실제 비전 + 로봇은 공구 1개·후크 1개로 시작한다: 후크 → 트레이 → 작업자가 작업대에 놓음 → 같은 후크.
7. 음성 → DB·UI → 공구 추가 → 조립 전체 순으로 넓힌다.

## 새 동작 추가하기 (강화학습 포함)
관제는 "무엇을 언제 할지"만 정하고, "어떻게 움직일지"는 로봇 Action 안에 둔다. 새 동작도 같은 틀을 따른다.
1. `work_interfaces/action/` 에 Action 하나 (결과에 `success · error_code · message · motion_started`).
2. 로봇 노드에 Action 서버. 관제 신호 감시·`stop()`·작업영역 검사는 기존 동작과 똑같이 적용한다.
3. 관제: `types.py JobKind` + 우선순위, `tasks/` 파일 하나, 명령이 필요하면 `Command` + `voice.yaml` 단어.
4. 시작 점검: 필요한 서버·모델이 있는지 `preflight.py` 에 항목 하나 (없으면 그 명령만 막는다 — `assembly` 항목 참고).
5. fake 에 같은 이름의 서버와 실패 시나리오, 테스트.
- **강화학습 정책은 2번의 Action 서버 안에서만 실행한다.** 관제·비전·안전 검사는 그대로 두고 정책만 바꿔 끼울 수 있게 한다.
  정책의 출력도 작업영역·속도·힘 제한을 통과해야 하고, 학습 전용 모드(fake 로봇·시뮬레이터)와 시연 모드를 launch 인자로 나눈다.
- 보상·평가에 쓸 기록은 이미 있다: `task_result`(작업별 성공·소요 시간·실패 단계), `event_log`, 판단 사진과 `judgements.jsonl`.

## 나중에 추가할 수 있는 것: 로봇이 조립품을 잡아 주기 (미구현)
마지막 단계 뒤에 사람이 든 조립품을 그리퍼로 잡아 주고, 사람이 볼트·너트를 조립한다.
- 구조: `JobKind` 하나 + `tasks/` 파일 하나 + 새 로봇 Action (예: `HoldPart`). 시작과 놓기는 관제가 결정한다. 강화학습 코드는 그 Action 안에만 둔다.
- 먼저 정할 것: **STOP 때 그리퍼를 유지할지 놓을지.** 지금 관제는 그리퍼가 비어 있어야 새 동작과 재개를 허용하므로,
  "일부러 잡고 있는 상태"를 따로 만들고 놓기 확인 순서를 정해야 한다.
- 사람 손 가까이에서 움직이므로 안전 검토가 먼저다 (손 끼임, 속도·힘 제한, 접촉하면 정지, 물리 비상정지).
  정해진 자세 + 저속 + 힘 제어로 먼저 만들어 보고, 부족한 부분에만 강화학습을 쓰는 것을 권한다. 학습한 동작에도 로봇 쪽 제한을 똑같이 적용한다.
