# 구조와 인터페이스

## 구조
```
음성 · 웹 UI · CLI ──JobCommand──▶ 관제 ──서비스·Action──▶ 비전 · 로봇 · 조립 판단 · 음성(문장 해석)
음성 · 웹 UI ◀─control_status · announce─ 관제 ◀─응답 · RobotState─ 각 파트
                                     관제 ──task_result · event_log──▶ DB(MongoDB) ──웹 서버 API──▶ 웹 UI (기록)
웹 UI 는 rosbridge(9090)로 붙고, 허용된 토픽·서비스만 쓴다 (work_ui/README.md)
                                     관제 ──task_result──▶ DB
```
- 파트끼리 직접 부르지 않는다. 다른 파트 패키지도 import 하지 않는다 (`work_interfaces`, `work_common` 만).
- 예외: 카메라 영상 구독과 `/work/event_log`(기록용, 공정 판단에 쓰지 않음), 웹 UI 가 DB 에서 기록을 읽는 것.
- 이름은 `names.py`, 값은 `types.py`, 오류는 `errors.py`, 설정은 `work_bringup/config` 에만 둔다.
- 노드는 `WorkNode` 를 상속하고 `run_node()` 로 실행한다. `/work/*` 서비스에서 예외가 나면 자동으로 실패 응답을 보낸다.

## 상태
`ControlStatus.state` 는 위에서부터 먼저 맞는 값이다.

| state | 조건 | 하는 일 |
|---|---|---|
| `CHECKING` | 통과해야 일을 받는 점검 중 (켜진 직후, 점검 실패 뒤 RESUME) | 로봇은 움직이지 않음. TEXT·STOP 만 받음 |
| `STOPPED` | 시작 점검 실패, STOP, 로봇 동작 실패·결과 불확실·동작 뒤 확인 실패, 관제 내부 오류 | RESUME 전까지 새 작업을 시작하지 않음 |
| `BUSY` | 작업 하나를 실행 중 | 새 명령은 큐에 넣음 |
| `WAIT_WORKER` | 조립 중이고 작업자 차례 | DONE 을 기다림. 공구 요청·정리도 가능 |
| `READY` | 그 밖의 경우 | 명령을 기다림 |

- `session`: `IDLE` / `ASSEMBLY`. 조립 중에는 `step`(1부터), `step_id`(지금 확인할 단계), `last_verdict`, `attempts`(연속으로 통과 못 한 횟수)를 쓴다.
- 작업: `FETCH`(1) → `INSPECT`·`FASTEN`(2) → `TIDY`·`STOW`(3). 작은 번호 먼저. `TIDY` 는 공구별 `STOW` 로 나뉜다. `FASTEN` 은 미구현(HOLD).
- 작업 결과: `PASS` / `FAIL`(조립 미완료) / `HOLD`(못 함·판단 못 함·중단).
- 공구 위치: `SLOT`(후크) / `HANDED`(건넴) / `FLOOR`(작업대) / `UNKNOWN`. 힌트로만 쓰고 움직이기 전에 비전으로 다시 찾는다.
- 로봇: `motion` = `MOVING` / `STOPPED` / `UNKNOWN`, `grip` = `EMPTY` / `HOLDING` / `UNKNOWN`,
  `safety` = `NORMAL` / `EMERGENCY_STOP` / `SAFETY_STOP` / `SAFE_OFF` / `NOT_READY` / `UNKNOWN` (컨트롤러 안전 상태, 아래 "정지와 재개").
  `RobotState.STOPPED` 는 **로봇이 실제로 멈춘 것**이고, 관제의 `STOPPED` 는 **새 작업을 막은 것**이다.
- **가정 1: 같은 종류 공구는 하나다.** 비전이 같은 클래스를 두 개 주면 confidence 가 높은 것만 쓰고, 정리도 종류당 한 번만 등록된다.
- **가정 2: STOP 은 관제 lock 을 거친다.** `ctx.commit()` 안에서 서비스·LLM 을 부르지 않는다 (부르면 STOP 이 늦어진다. 그래도 heartbeat 가 끊겨 로봇은 1초 안에 멈춘다).
- 지금 쓸 수 있는 명령은 `allowed_commands` 에 있다. 조립 판단 점검이 FAIL 이면 `START_ASSEMBLY` 가 빠진다.
- 화면용: `hooks`(후크 쪽에서 본 상태), `preflight_state`·`preflight`(점검 항목별 결과), `parts_missing`(지금 응답하지 않는 서비스·Action).

## 시작 점검 (preflight)
관제는 켜지면 **로봇을 움직이지 않고 유료 API 도 부르지 않는** 점검을 한다. 통과하면 바로 `READY` 가 되어 공구 요청·조립 시작을 받는다.
다른 노드가 늦게 뜰 수 있으므로 시작 직후에는 `control.yaml startup.wait_s`(20초) 동안 다시 해 본다.

| 항목 | 필수 | 확인하는 것 |
|---|---|---|
| `robot` | O | 로봇 Action 서버, 관제 시작 뒤 측정한 RobotState 가 `STOPPED`+`EMPTY`+`safety` 정상, **로봇이 이 관제의 heartbeat 를 듣는지**(`RobotState.control_id` 왕복), 끝나지 않은 goal, 로봇 자체 점검(`/work/robot/check`, `success=false` 면 이유가 비어도 FAIL). **실제 로봇은 `safety` 를 못 읽으면(`UNKNOWN`·빈 값) FAIL**, 새 동작도 시작하지 않는다 |
| `board_check` | O | 후크 확인 카메라 영상, 공구 모델, 후크 영역(`hook_rois`). `board.yaml` 후크 **전부**에 영역이 있어야 한다 (빠진 후크 이름을 알려 줌) |
| `table_scan` | O | 작업대 카메라 영상, 공구 모델, 좌표 보정값, 트레이 영역(하나 이상. 놓는 자세가 비어 있으면 FAIL) |
| `hook_refine` | - | 손목 카메라 영상·depth·보정값. 없으면 타공판에서 꺼내지 못함 (WARN. 꺼내기 전에 알리고 HOLD) |
| `hang_check` | - | 손목 카메라 영상·depth·보정값, 걸기 모델(`ring`·`pin`). 없으면 정리(걸기)를 못 함 (WARN) |
| `assembly` | - | 조립 판단 자체 점검(API 키, 정답 사진), 조립 사진 카메라. FAIL 이면 `START_ASSEMBLY` 만 막힌다 |
| `voice` | - | 문장 해석 서비스. 없으면 버튼·CLI 만 (WARN) |
| `config` | - | 실제 로봇에 보낼 자세 중 비어 있는 것, 위치가 없는 후크(`board.yaml`) (WARN) |

- 필수 항목이 하나라도 FAIL 이면 `STOPPED` + `hold_reason`(무엇이 왜) + 안내 말. 고친 뒤 **RESUME 하면 다시 점검**하고, 통과해야 `READY` 가 된다.
  점검을 통과하기 전에는 STOP 을 눌러도 이 조건이 풀리지 않는다.
- `PREFLIGHT`(버튼 "점검", `cli check`, "다시 점검해")로 언제든 다시 한다. 작업 중이면 끝난 뒤에 한다. 이때 state 는 그대로이고
  `preflight_state=CHECKING` 으로 보인다 (그 사이 들어온 명령은 점검 뒤에 실행). `READY` 에서 실패하면 `STOPPED` 가 된다.
- 결과는 `task_result`(`kind=PREFLIGHT`)와 `event_log`(`stage=PREFLIGHT`)에 남는다. 터미널에서는 `cli status`.
- `startup.auto_ready: false` 면 통과해도 `STOPPED` 로 두고 사람이 RESUME 한다 (실물 첫 시험용).
- 점검 서비스: `/work/vision/check`(`CheckVision`), `/work/robot/check`·`/work/assembly/check`(`SelfCheck`). 노드가 처리하므로 팀원 코드는 바꾸지 않아도 된다
  (로봇은 `Motion.self_check()` 를 채우면 장비 연결까지 본다).

## 서비스 · Action
| 이름 | 타입 | 제공 | 내용 |
|---|---|---|---|
| `/work/job_command` | `JobCommand` | 관제 | 모든 명령의 입구 |
| `/work/emergency_stop` | `EmergencyStop` | 관제 | STOP 과 같음 (관제 모니터·작업자 웹 화면 STOP 버튼) |
| `/work/voice/parse_command` | `ParseCommand` | 음성 | 문장 → 명령·공구·되물을지 |
| `/work/vision/locate_tools` | `LocateTools` | 비전 | 카메라 → `GraspTarget[]`. 탑뷰는 촬영 위치, 손목 뷰는 정밀 파지 후보를 제공 |
| `/work/vision/locate_hang` | `LocateHang` | 비전 | 걸기 직전 손목 카메라 → 공구 고리 `ring_mm` · 걸쇠 `pin_mm` (base, 같은 프레임). 관제는 그대로 로봇에 전달 |
| `/work/vision/inspect_board` | `InspectBoard` | 비전 | 카메라 → `HookState[]` (점유·공구 종류·side_view 좌표 `point_mm`) |
| `/work/vision/capture_image` | `CaptureImage` | 비전 | 카메라 → 요청 이후에 찍힌 사진 1장 |
| `/work/hand/locate` | `LocateHand` | 손 | 탑뷰 사진 → 손바닥 중심 픽셀과 base XY(mm) |
| `/work/vision/locate_hand_depth` | `LocateHandDepth` | 비전 | 동일 작업·XY·TCP의 안정된 XYZ 최종 확정, NO_DEPTH 사유 반환 |
| `/work/vision/capture_hand_frame` | `CaptureHandFrame` | 비전 | 새 정렬 RGB-D 보관 → RGB PNG 및 1회용 토큰 |
| `/work/hand/locate_palm_mask` | `LocatePalmMask` | 손 | RGB PNG → 같은 토큰·시각의 검출 상태·손바닥 중심·이진 PNG |
| `/work/vision/measure_hand_frame` | `MeasureHandFrame` | 비전 | 토큰·시각·마스크·XY·TCP → 같은 RGB-D의 XYZ 표본 |
| `/work/assembly/judge` | `JudgeAssembly` | 조립 판단 | 제품·단계 ID·사진 → `PASS` / `FAIL` / `UNSURE` + 할 말 |
| `/work/robot/move_to` | `MoveTo` | 로봇 | 자세 이름 → `reached_posx`. `'board'` + `point_mm` 이면 그 공구 앞 자세를 로봇이 계산 |
| `/work/robot/pick_place` | `PickPlace` | 로봇 | 공구를 집어서 놓기 |
| `/work/robot/handoff` | `HandOff` | 로봇 | 공구를 집고 HOME → 측정 자세 → 전달·인수 확인·복귀 |
| `/work/vision/check` | `CheckVision` | 비전 | 카메라별 영상·depth·보정값·ROI (점검용, 검출 안 함) |
| `/work/robot/check` · `/work/assembly/check` | `SelfCheck` | 로봇 · 조립 판단 | 움직이지 않는 자체 점검 → `problems` / `warnings` |
| `/work/robot/recover` | `RecoverRobot` | 로봇 | `SAFE_OFF`(서보 꺼짐)일 때만 서보를 다시 켠다. 움직이지 않음. 관제가 RESUME 때만 부름 |
| `/work/robot/release_gripper` | `ReleaseGripper` | 로봇 | 그리퍼만 연다 (팔은 안 움직임, 쥔 공구는 떨어짐). 동작 중·비상정지·보호 정지면 거절. 관제가 `RELEASE_GRIPPER` 명령 때만 부름 (멈춰 있어도 됨) |

관제만 부르는 것: 비전·손·조립 판단·로봇·`ParseCommand`. 비전 응답에는 모두 `success · error_code · reason · origin · stamp` 가 있다.

손 전달의 호출 순서와 단계별 필드는 [관제 손 전달 통합](../work_control/README.md#손-전달-통합)에 정리되어 있다.

| PickPlace | pick_from | place_to | target / hang |
|---|---|---|---|
| 타공판 공구 건네기 | HOOK | TRAY (`place_id` = 설정된 놓는 자리) | target 필수 (`hook_refine` 에서 손목 depth 로 잰 잡을 점) |
| 작업대 공구 건네기 | TABLE | TRAY (`place_id` = 설정된 놓는 자리) | target 필수 |
| 정리 1단계: 집어서 쥔 채 걸기 촬영 자세로 | TABLE | HANG_VIEW (`place_id` = 후크) | target 필수, `heading_known=true`, `hook_mm` = 빈 후크의 `HookState.point_mm`. 결과 `reached_posx` |
| 정리 2단계: 쥔 공구를 건다 | HAND | HOOK (`place_id` = 후크) | `has_hang` + `ring_mm`·`pin_mm` (LocateHang 그대로) |

정리 순서: `PickPlace(TABLE → HANG_VIEW)` → `LocateHang(capture_posx = reached_posx)` → `PickPlace(HAND → HOOK)`.
1·2단계 사이에는 로봇이 공구를 쥐고 있다. 관제는 2단계 전에 그리퍼가 `HOLDING` 인지 확인하고, LocateHang 이 실패하거나
**잰 걸쇠(`pin_mm`)가 그 후크의 side_view 자리와 y, z 로 `control.yaml tidy.pin_match_mm`(60) 넘게 떨어지면** 공구를 쥔 채 멈추고(pause) 작업자에게 알린다.
- **시작 점검에서 `hang_check` 가 OK 가 아니면**(손목 depth·보정·걸기 모델 없음, 예: `camera_mode:=udp`) TIDY·STOW 는 **집기 전에** 알리고 HOLD 한다.
걸기 보정(`pin - ring`)과 경로 계획은 로봇이 한다. 재측정을 켜면 관제가 두 측정의 걸쇠 위치를 각각 확인하고 첫 값을 `plan_ring_mm`·`plan_pin_mm`로 보낸다.
기본 `vision_order: true`에서는 손목 정밀 측정에서 방향이 확인된 후보만 `STOW`로 등록한다. 후보가 없으면 `TIDY`가 `vision_order_no_eligible_target`으로 HOLD한다.

트레이에서 바로 집는 동작은 없다. 작업자가 다 쓴 공구를 작업대에 놓으면 정리한다.
- **놓는 자리:** `control.yaml fetch.trays` 중 `poses.yaml` 자세가 있는 첫 칸에 놓는다. **트레이 칸 점유 규칙은 없앴다** (차 있어도 멈추지 않음, 놓는 자리의 공구도 비전이 다른 공구처럼 찾는다 → 정리 대상). `LocateTools.tray_occupied`·`CheckVision.tray_areas_set` 필드는 호환용으로 남아 있고 쓰지 않는다. 방금 건넨 공구가 놓는 자리에서 `fetch.handed_radius_mm` 안에 있으면 다시 집지 않는다. `handoff:=true`인 경우 직접 공구 요청은 손 전달 순서를 따른다.
  놓는 자세가 비어 있는(null) 칸은 선택하지 않는다.
- **후크:** 어느 공구든 빈 후크 아무 데나(`board.yaml hooks` 순서로 첫 빈 후크) 건다. side_view 는 어느 후크가 비었는지·무슨 공구가 걸렸는지만 보고, 후크 위치는 `board.yaml` 고정값을 `HookState.point_mm` 으로 준다. 위치가 없는 후크로는 꺼내거나 걸지 않는다.
- **타공판에서 꺼내기:** 관제가 먼저 `MoveTo('board')`(그 후크 위치의 y, z + x = `robot.yaml board.view_x_mm`, 노드가 계산. 손목 depth 측정 위치)로 보내고, 비전이 손목 RealSense depth 로 잡을 점(3D)을 잰다(`hook_refine`). 그 점을 `PickPlace(HOOK → TRAY).target` 으로 보내면 로봇은 들어가 잡고 빼기만 한다. **카메라는 비전, 로봇은 동작만.**
- **걸기 촬영 자세:** `PickPlace(TABLE → HANG_VIEW)` 의 `hook_mm` + `robot.yaml hang_view` 로 로봇이 계산한다 (티칭 자세 없음).
- **움직이기 전 실패:** `MoveTo`·`PickPlace` 결과의 `motion_started=false`(설정·좌표 검사에서 실패)는 로봇이 움직이지 않은 것이므로 관제를 멈추지 않고 그 작업만 HOLD 한다.

## 토픽
| 이름 | 타입 | 발행 → 구독 |
|---|---|---|
| `/work/control_status` | `ControlStatus` | 관제 → 관제 모니터, 웹 UI(rosbridge), 음성 |
| `/work/announce` | `String` | 관제 → TTS |
| `/work/text_result` | `TextResult` | 관제 → UI·음성. `JobCommand(TEXT)` 문장 하나당 해석 결과 1번 (`text_id` 로 짝 맞춤) |
| `/work/robot/state` | `RobotState` | 로봇 → 관제 (5Hz). 정지·파지·안전 상태(펜던트 비상정지)·들은 관제 ID |
| `/work/control/heartbeat` | `String` (관제 ID) | 관제 → 로봇 (10Hz) |
| `/work/task_result` | `TaskResult` | 관제 → DB |
| `/work/event_log` | `LogEvent` | 전체 → DB, 관제 모니터 |

## 조립 확인
```
"다 했어" → 관제
 ① 관제 → 로봇 : MoveTo(view_assembly)   조립품이 잘 보이는 자세
 ② 관제 → 비전 : CaptureImage(robot_view) → 사진
 ③ 관제 → work_assembly : JudgeAssembly(단계 ID, 사진) → 설정된 판정기 → 결과
 ④ 관제가 결정: PASS 다음 단계(마지막이면 종료) / FAIL 고칠 점 안내 / UNSURE 다시 확인
```
- 기본 완료 판정은 SmolVLM2다. YOLO와 GPT-4o는 명시적으로 선택할 수 있다. `/work/assembly/stage`는 선택형 관측 토픽이다.
- **단계는 관제만 넘긴다.** work_assembly 는 사진 1장을 판단만 하고 다른 노드를 부르지 않는다.
- PASS 가 아니면 같은 단계에서 DONE 을 다시 받는다. 촬영·추론·형식 오류도 통과시키지 않고 `UNSURE` 로 다룬다.
- 조립 시작 상태도 같은 방법으로 확인한다 (`recipe.yaml start.id`).
- **조립 중에는 로봇이 조립 촬영 자세(`view_assembly`)에서 지켜본다.** 작업자가 공구를 달라고 하거나 정리하면 그 일을 하고 다시 그 자세로 돌아간다
  (다음 작업이 남아 있으면 마지막 작업이 끝난 뒤. 공구를 못 찾아도 돌아가고, 로봇 문제로 멈추면 움직이지 않는다). `control.yaml assembly.stay_in_view`.
- **조립 그만하기(`END_ASSEMBLY`, "조립 그만할래"):** 어디서 보내든 관제가 "조립을 그만하시겠어요? 그만하시면 정리를 시작할게요." 하고 되묻는다.
  네면 조립 세션과 그 세션의 대기 작업(검사, 자동 공구 전달)을 지우고 정리(TIDY)를 등록한다. 작업자가 직접 요청한 공구 전달은 남긴다.
  확인(INSPECT) 중이면 끝난 뒤에 다시 말하게 한다. "조립 그만" 의 "그만" 은 정지로 보지 않는다 ("잠깐, 조립 그만" 처럼 다른 정지 말이 있으면 정지).
- STOP 뒤에 도착한 판단은 버린다. STOP·취소는 실패 횟수에 넣지 않는다.
- `max_attempts`(3)번 연속으로 통과하지 못하면 관제 모니터의 "직접 확인 후 통과"(`CONFIRM_STEP`)를 쓸 수 있다.
  음성·작업자 화면·문장으로는 할 수 없고, 화면에서 본 단계와 지금 단계가 같아야 한다. 결과는 `MANUAL` 로 남는다.
  (`source=admin` 은 실수를 막는 구분이며 로그인 같은 보안 기능은 아니다)
- 단계 ID 는 `recipe.yaml`(순서·안내·공구)과 `work_assembly/config/criteria.yaml`(확인 기준·정답 사진)이 같아야 한다.
  기준이 없는 단계가 있으면 work_assembly 가 시작되지 않는다. 확신이 `min_confidence` 보다 낮은 PASS 는 UNSURE 가 된다.
- `mode:=real` 에서는 FAKE 사진이나 FAKE 판단을 쓰지 않는다.
- 판단한 사진과 결과는 work_assembly 가 `~/work_data/judge/` 에 남긴다 (`judgements.jsonl` 의 `truth` 는 사람이 나중에 채워 정확도를 센다).
  손·얼굴이 나올 수 있으니 저장소에 올리지 않는다.

## 문장 명령
1. 음성·UI 는 문장을 `JobCommand(command=TEXT, text=문장)` 로 보낸다. 응답 `parsing` 은 접수했다는 뜻이고, 응답 `job_id` 가 그 문장의 `text_id` 다.
   해석이 끝나면 `/work/text_result` 로 같은 `text_id` 의 결과가 한 번 온다:
   `EXECUTED`(실행·접수, `job_id`) / `CONFIRM`(되물음) / `REJECTED`(알아들었지만 지금 못 함, `reason`) /
   `UNRECOGNIZED`(명령을 못 찾음, `reason=unrecognized_command` → 화면은 일반 대화로 넘겨도 됨) / `PARSE_ERROR`(해석기 응답 없음) / `IGNORED`(STOP·질문 바뀜).
   안내 문장은 지금처럼 announce 와 control_status 로도 온다.
2. 정지 말(`voice.yaml` STOP)은 해석하지 않고 바로 STOP 한다.
3. 나머지는 관제가 `ParseCommand` 로 해석한다. 확실하면 실행하고, 애매하면 `confirm_question` 으로 되묻는다.
   조립 다시 시작과 문장으로 한 전체 취소는 항상 되묻는다. 버튼·CLI 명령은 바로 실행한다.
4. 문장은 말한 순서대로 하나씩 처리한다 (STOP 만 바로). STOP 전에 한 말은 버린다.
5. 답은 `YES` / `NO` 또는 "네" / "아니요" 문장으로 보낸다. 15초가 지나거나 STOP·조립 단계 변화가 있으면 무효다.
   문장으로 한 답은 말할 때 묻고 있던 질문에만 쓴다.

## 정지와 재개
**비상정지는 세 곳에서 된다.**

| 어디서 | 어떻게 관제에 오나 | 관제가 하는 일 |
|---|---|---|
| 관제 모니터 STOP 버튼 | `EmergencyStop` (`source=admin`) | 아래 STOP |
| 작업자 웹 화면 STOP 버튼 (rosbridge 경유. 음성 "멈춰", `cli stop` 도 같음) | `EmergencyStop` / `JobCommand STOP` | 아래 STOP |
| **티치 펜던트 비상정지 버튼** | 로봇 컨트롤러가 바로 멈추고, 로봇 노드가 `RobotState.safety=EMERGENCY_STOP` 로 알림 (0.2초 주기) | 바로 `STOPPED` + 안내. 하던 goal 은 `ROBOT_SAFETY_STOP` 으로 끝남 |

- 펜던트 쪽 순서: 버튼 누름(`EMERGENCY_STOP`, 재개 안 받음) → 버튼 풂(`SAFE_OFF`, "재개라고 말하면 서보를 켜고 다시 점검할게요")
  → RESUME → 관제가 `/work/robot/recover` 로 **서보만** 켬(움직이지 않음) → 시작 점검 → 통과하면 `READY`, 남은 큐 실행.
- 보호 정지(`SAFETY_STOP`: 충돌 감지 등)와 `NOT_READY`(티칭 모드 등)는 펜던트에서 해제한다. 해제되면 "정상으로 돌아왔어요" → RESUME → 시작 점검.
- 로봇 노드는 안전 정지 상태에서 goal 을 받지 않는다. 관제도 `safety` 가 정상이 아니면 새 동작을 보내지 않는다.
- `safety=UNKNOWN`(로봇 쪽 `Motion.safety()` 미구현)이면 펜던트 비상정지를 관제가 모른다.
  **실제 로봇(`origin=REAL`)이면 시작 점검 `robot` 이 FAIL 이고, 관제는 새 동작을 보내지 않는다** (빈 값도 같음).
  fake 로봇은 그대로 동작한다. 이미 READY 인데 UNKNOWN 이 되면 관제를 멈추지는 않고, 다음 동작부터 막는다.
- STOP 은 확인 창 없이 바로 보낸다 (1차 프로젝트 관리자 GUI 는 확인 창이 있었음).
- STOP: 새 작업을 막고 Action 에 취소를 요청한다. 대기 큐는 남긴다. 해석 중이던 문장은 버린다.
- 로봇 동작 실패, 결과 불확실, 동작 뒤 확인 실패도 `STOPPED` 로 멈춘다 (`hold_reason`).
- RESUME: 보낸 Action 이 모두 끝나고, **그 뒤에 로봇에서 측정한** RobotState 가 `STOPPED` + `EMPTY` 일 때만 (`resume_ready`).
  중단된 작업은 다시 하지 않고 남은 큐만 실행한다. 공구를 쥐고 있으면 사람이 안전 절차에 따라 빼낸다.
- 새 로봇 동작도 같은 RobotState 조건일 때만 보낸다. 1초 넘게 새로 측정한 상태가 없거나, 시계가 안 맞거나, FAKE·REAL 로봇이 같이 있으면 보내지 않는다.
- `RobotState.stamp` 는 발행한 시각이 아니라 **장비에서 상태를 읽은 시각**이다. 로봇과 관제를 다른 PC 에서 실행하면 시간을 동기화한다.
- **관제는 켜지면 시작 점검을 하고, 통과하면 `READY` 가 된다** (위 "시작 점검"). 이전 큐와 조립 단계는 남지 않는다. 로봇 상태는 시작 이후에 측정한 것만 쓴다.
- 같은 자세로 `MoveTo` 를 연달아 보내지 않는다 (마지막 이동 뒤 로봇이 움직이지 않았을 때만). STOP·멈춤 뒤에는 자세를 잊고 다시 보낸다.
- **로봇 노드는 동작 중에 관제 신호가 1초(`robot.yaml control_timeout_s`) 끊기거나 관제 ID 가 바뀌면 스스로 정지한다.**
  ID 는 관제가 켜질 때마다 바뀌므로 1초 안에 다시 켜져도 알 수 있다. 결과는 `CONTROL_LOST` 실패다. 정지 명령이 실패하면 0.5초마다 다시 시도한다.
  관제 신호가 없으면 goal 을 받지 않는다. 관제는 작업 스레드가 죽거나 lock 이 풀리지 않으면 신호를 보내지 않는다.
  로봇은 들은 관제 ID 를 `RobotState.control_id` 로 돌려보낸다 (시작 점검에서 왕복 확인).
  그래서 STOP 의 취소 요청이 네트워크 문제로 로봇에 닿지 않으면 신호도 끊긴 것이므로 로봇이 1초 안에 스스로 멈춘다.
- 로봇 노드·PC 가 꺼지거나 `stop()` 이 동작하지 않으면 소프트웨어로 멈출 수 없다. **물리 비상정지가 꼭 필요하다.**
- 화면은 상태가 2초 끊기면 "연결 끊김"을 표시한다. STOP 이 2초 안에 확인되지 않으면 물리 비상정지를 누르라고 알린다 (기준과 문구는 `work_common/ui_contract.py`).
- 조립 검사가 실패·취소·중단되면 같은 단계에서 DONE 으로 다시 검사한다.
- 급한 명령이 와도 실행 중인 작업은 끊지 않고 다음 순서에 끼워 넣는다 (STOP 제외).

## 좌표
- 로봇 base 기준, 길이 mm, 각도 deg. 자세는 두산 posx `[x, y, z, a, b, c]` (ZYZ). 변환은 `work_common/geometry.py` 만 쓴다.
- `yaw_deg`는 손잡이에서 머리 방향으로 잰 base +X 기준 반시계 각도입니다. 탑뷰 스캔의 좌표는 촬영 위치를 고르는 데 사용합니다. 작업대 파지는 손목 재측정의 방향과 파지점이 유효해야 진행합니다.
- **잡을 때 머리가 손목 카메라 반대쪽(TCP −Y)을 향한다** (RG2 손가락은 TCP X 로 벌어지므로 로봇은 TCP +X 를 `yaw_deg` − 90° 로 맞춘다, `robot.yaml table.yaw_offset_deg`). 그래서 집은 뒤 고리는 항상 카메라 쪽이고, 걸기 자세(`hang_view`, TCP +Y = 위)에서 고리가 위로 오는 고정 동작이다.
- **`point_mm` 의 z:** 손목 카메라는 depth 로 잰 공구 표면, 고정 카메라(top_view)는 작업대 윗면(`table_z_mm`). 잡는 높이는 로봇이 정한다.
- **posx·`capture_posx`·핸드아이는 모두 로봇에 설정한 같은 TCP 기준이다.** 플랜지 기준 핸드아이는 `T_tcp_cam = inv(T_flange_tcp) @ T_flange_cam` 으로 바꿔서 넣는다.
- 트레이 점유로 놓는 자리를 선택하지 않습니다. 방금 건넨 공구는 `fetch.handed_radius_mm` 판정 범위 안에서 재파지를 제한합니다.
- 그리퍼 값은 `robot.yaml grip.<공구>`: `width_mm`(잡는 부분 폭 = 잡았을 때 측정되는 폭), `open_mm`(다가가기 전 벌림, 폭 + 20), `command_mm`(보내는 폭, 공구보다 좁게), `force_n`.
- 비전은 잡을 점과 방향만 주고(PCA, `grasp_offset_mm` 은 null 유지), 접근 자세·TCP 오프셋·높이는 로봇이 정한다.
- 좌표가 NaN 이거나 작업영역 밖이면 움직이지 않는다 (`robot.yaml workspace_mm`). MoveIt을 쓰는 큰 이동은 설정된 계획 장면과 관절 한계를 적용합니다.
  비전이 잰 점 중 TCP 가 직접 가지 않는 것(타공판 공구 중앙, `ring_mm`·`pin_mm`)은 y, z 만 검사하고, 그걸로 계산한 TCP 자세는 로봇 코드가 `check_pose` 로 검사한다.

## 카메라
카메라 3대를 과정마다 골라 쓴다. 관제 코드는 과정 이름만 쓰고, 카메라와 자세는 `control.yaml views` 에서 정한다.

| 과정 | 하는 일 | 기본 카메라 (촬영 자세) |
|---|---|---|
| `board_check` | 후크 점유·공구 종류 | `side_view` (`home`) |
| `table_scan` | 작업대 공구 찾기 | `top_view` (`home`) |
| `hook_refine` | 타공판에서 꺼내기 전 잡을 점 (depth) | `robot_view` (`board`: 로봇이 후크 위치 + `robot.yaml board.view_x_mm` 로 계산) |
| `table_refine` | 작업대 공구 손목 정밀 파지 측정 | `robot_view` (`table`) |
| `hang_check` | 걸기 직전 고리·걸쇠 (`LocateHang`) | `robot_view` (자세는 로봇이 후크 좌표 + `robot.yaml hang_view` 로 계산) |
| `assembly` | 조립 확인 사진 | `robot_view` (`view_assembly`) |

- 손목 카메라(`robot_view`, RealSense)는 자세가 꼭 필요하다. 고정 카메라에도 자세를 넣으면 로봇이 화면을 비켜 준다 (기본: `home`. 로봇 팔이 후크·작업대를 가리지 않는 자세로 티칭).
- 카메라를 바꾸면 필요한 값도 채운다. 사진은 추가 설정이 없고, 후크 확인은 `cameras.yaml <카메라>.hook_rois`(후크 위치는 `board.yaml` 고정값),
  공구 좌표는 그 카메라의 보정값(고정: `homography` + `table_z_mm`, 손목: `hand_eye`)이 필요하다. 없으면 `NO_CALIBRATION`.
- 고정 카메라의 공구 좌표는 작업대 평면 기준이라 작업대가 보여야 한다. 조립 사진의 카메라를 바꾸면 정답 사진도 다시 찍는다.
- 없는 카메라·자세, 자세 없는 손목 카메라, 설정끼리 이름이 안 맞는 것(recipe 의 공구, `robot.yaml grip`·`cameras.yaml tools` 의 공구, `hook_rois` 의 후크, `fetch.trays` ↔ 자세)은 관제가 시작할 때 오류로 알린다.
- **영상 받는 방법은 launch 의 `camera_mode`(real / udp / topic)로 고른다** ([README](../README.md)). 토픽은 `work_common/camera_topics.py` 한 곳에서 정하고 비전과 관제 모니터가 같은 방식을 쓴다.
  udp 는 `/camera_udp/<카메라>/image_raw` 로 따로 나오고 **Depth 가 없다** (손목 공구 좌표는 `NO_DEPTH`). 시각은 받은 시각이라 2.5초를 더 기다린다 (`cameras.yaml udp.settle_s`).
- 구독은 `CAMERA_QOS`(BEST_EFFORT), 해상도는 학습과 같은 640×480.
- 요청 이후에 찍힌 영상만 쓴다. depth 는 color 와 시각·`frame_id` 가 같아야 한다 (`align_depth: true`).
- 카메라와 비전을 다른 PC 에서 실행하면 시간을 동기화한다.
- 공구 모델(`tool_model`, tool_best.pt)의 클래스 `Cutter`·`Wrench`·`Screwdriver`·`Hammer` 는 detector 가 소문자로 바꿔 `tools.yaml` 키와 맞춘다. 고리·후크는 공구 모델에 없다.
- 걸기 모델(`hang_model`, 손목 카메라)의 클래스는 `ring`(공구 고리)·`pin`(타공판 걸쇠) 두 개. `hook` 은 후크 자리(H01~H04)를 뜻하므로 클래스 이름으로 쓰지 않는다.

그림: `docs/diagrams/` (0 구성, 1 상태, 7 노드, 8 하드웨어·소프트웨어는 PNG / 2 건네기, 3 정리, 4 조립, 5 정지, 6 시작 점검은 Mermaid `.mmd`)
