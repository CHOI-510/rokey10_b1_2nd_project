# 구조와 인터페이스

## 구조
```
음성 · UI · CLI ──JobCommand──▶ 관제 ──서비스·Action──▶ 비전 · 로봇 · 조립 판단 · 음성(문장 해석)
음성 · UI ◀─control_status · announce─ 관제 ◀─응답 · RobotState─ 각 파트
                                     관제 ──task_result──▶ DB
```
- 파트끼리 직접 부르지 않는다. 다른 파트 패키지도 import 하지 않는다 (`work_interfaces`, `work_common` 만).
- 예외: 카메라 영상 구독과 `/work/event_log`(기록용, 공정 판단에 쓰지 않음).
- 이름은 `names.py`, 값은 `types.py`, 오류는 `errors.py`, 설정은 `work_bringup/config` 에만 둔다.
- 노드는 `WorkNode` 를 상속하고 `run_node()` 로 실행한다. `/work/*` 서비스에서 예외가 나면 자동으로 실패 응답을 보낸다.

## 상태
`ControlStatus.state` 는 위에서부터 먼저 맞는 값이다.

| state | 조건 | 하는 일 |
|---|---|---|
| `STOPPED` | **관제 시작 직후**, STOP, 로봇 동작 실패·결과 불확실·동작 뒤 확인 실패, 관제 내부 오류 | RESUME 전까지 새 작업을 시작하지 않음 |
| `BUSY` | 작업 하나를 실행 중 | 새 명령은 큐에 넣음 |
| `WAIT_WORKER` | 조립 중이고 작업자 차례 | DONE 을 기다림. 공구 요청·정리도 가능 |
| `READY` | 그 밖의 경우 | 명령을 기다림 |

- `session`: `IDLE` / `ASSEMBLY`. 조립 중에는 `step`(1부터), `step_id`(지금 확인할 단계), `last_verdict`, `attempts`(연속으로 통과 못 한 횟수)를 쓴다.
- 작업: `FETCH`(1) → `INSPECT`·`FASTEN`(2) → `TIDY`·`STOW`(3). 작은 번호 먼저. `TIDY` 는 공구별 `STOW` 로 나뉜다. `FASTEN` 은 미구현(HOLD).
- 작업 결과: `PASS` / `FAIL`(조립 미완료) / `HOLD`(못 함·판단 못 함·중단).
- 공구 위치: `SLOT`(후크) / `HANDED`(건넴) / `FLOOR`(작업대) / `UNKNOWN`. 힌트로만 쓰고 움직이기 전에 비전으로 다시 찾는다.
- 로봇: `motion` = `MOVING` / `STOPPED` / `UNKNOWN`, `grip` = `EMPTY` / `HOLDING` / `UNKNOWN`.
  `RobotState.STOPPED` 는 **로봇이 실제로 멈춘 것**이고, 관제의 `STOPPED` 는 **새 작업을 막은 것**이다.
- 지금 쓸 수 있는 명령은 `allowed_commands` 에 있다.

## 서비스 · Action
| 이름 | 타입 | 제공 | 내용 |
|---|---|---|---|
| `/work/job_command` | `JobCommand` | 관제 | 모든 명령의 입구 |
| `/work/emergency_stop` | `EmergencyStop` | 관제 | STOP 과 같음 (STOP 버튼용) |
| `/work/voice/parse_command` | `ParseCommand` | 음성 | 문장 → 명령·공구·되물을지 |
| `/work/vision/locate_tools` | `LocateTools` | 비전 | 카메라 → `GraspTarget[]` (트레이에 있는 공구는 제외) |
| `/work/vision/inspect_board` | `InspectBoard` | 비전 | 카메라 → `HookState[]` |
| `/work/vision/capture_image` | `CaptureImage` | 비전 | 카메라 → 요청 이후에 찍힌 사진 1장 |
| `/work/assembly/judge` | `JudgeAssembly` | 조립 판단 | 제품·단계 ID·사진 → `PASS` / `FAIL` / `UNSURE` + 할 말 |
| `/work/robot/move_to` | `MoveTo` | 로봇 | 자세 이름 → `reached_posx` |
| `/work/robot/pick_place` | `PickPlace` | 로봇 | 공구를 집어서 놓기 |

관제만 부르는 것: 비전·조립 판단·로봇·`ParseCommand`. 비전 응답에는 모두 `success · error_code · reason · origin · stamp` 가 있다.

| PickPlace | pick_from | place_to | target |
|---|---|---|---|
| 타공판 공구 건네기 | HOOK | TRAY | 선택 |
| 작업대 공구 건네기 | TABLE | TRAY | 필수 |
| 작업대 공구 정리 | TABLE | HOOK | 필수, `heading_known=true` |

트레이에서 바로 집는 동작은 없다. 작업자가 다 쓴 공구를 작업대에 놓으면 정리한다.

## 토픽
| 이름 | 타입 | 발행 → 구독 |
|---|---|---|
| `/work/control_status` | `ControlStatus` | 관제 → UI, 음성 |
| `/work/announce` | `String` | 관제 → TTS |
| `/work/robot/state` | `RobotState` | 로봇 → 관제 (5Hz) |
| `/work/control/heartbeat` | `String` (관제 ID) | 관제 → 로봇 (10Hz) |
| `/work/task_result` | `TaskResult` | 관제 → DB |
| `/work/event_log` | `LogEvent` | 전체 → DB, 관제 모니터 |

## 조립 확인
```
"다 했어" → 관제
 ① 관제 → 로봇 : MoveTo(view_assembly)   조립품이 잘 보이는 자세
 ② 관제 → 비전 : CaptureImage(robot_view) → 사진
 ③ 관제 → work_assembly : JudgeAssembly(단계 ID, 사진) → GPT-4o → 결과
 ④ 관제가 결정: PASS 다음 단계(마지막이면 종료) / FAIL 고칠 점 안내 / UNSURE 다시 확인
```
- **단계는 관제만 넘긴다.** work_assembly 는 사진 1장을 판단만 하고 다른 노드를 부르지 않는다.
- PASS 가 아니면 같은 단계에서 DONE 을 다시 받는다. 촬영·API·형식 오류도 통과시키지 않고 `UNSURE` 로 다룬다.
- 조립 시작 상태도 같은 방법으로 확인한다 (`recipe.yaml start.id`).
- STOP 뒤에 도착한 판단은 버린다. STOP·취소는 실패 횟수에 넣지 않는다.
- `max_attempts`(3)번 연속으로 통과하지 못하면 관제 모니터의 "직접 확인 후 통과"(`CONFIRM_STEP`)를 쓸 수 있다.
  음성·작업자 화면·문장으로는 할 수 없고, 화면에서 본 단계와 지금 단계가 같아야 한다. 결과는 `MANUAL` 로 남는다.
  (`source=admin` 은 실수를 막는 구분이며 로그인 같은 보안 기능은 아니다)
- 단계 ID 는 `recipe.yaml`(순서·안내·공구)과 `work_assembly/config/criteria.yaml`(확인 기준·정답 사진)이 같아야 한다.
  기준이 없는 단계가 있으면 work_assembly 가 시작되지 않는다. 확신이 `min_confidence` 보다 낮은 PASS 는 UNSURE 가 된다.
- `mode:=real` 에서는 FAKE 사진이나 FAKE 판단을 쓰지 않는다.

## 문장 명령
1. 음성·UI 는 문장을 `JobCommand(command=TEXT, text=문장)` 로 보낸다. 응답 `parsing` 은 접수했다는 뜻이고, 결과는 announce 와 control_status 로 온다.
2. 정지 말(`voice.yaml` STOP)은 해석하지 않고 바로 STOP 한다.
3. 나머지는 관제가 `ParseCommand` 로 해석한다. 확실하면 실행하고, 애매하면 `confirm_question` 으로 되묻는다.
   조립 다시 시작과 문장으로 한 전체 취소는 항상 되묻는다. 버튼·CLI 명령은 바로 실행한다.
4. 문장은 말한 순서대로 하나씩 처리한다 (STOP 만 바로). STOP 전에 한 말은 버린다.
5. 답은 `YES` / `NO` 또는 "네" / "아니요" 문장으로 보낸다. 15초가 지나거나 STOP·조립 단계 변화가 있으면 무효다.
   문장으로 한 답은 말할 때 묻고 있던 질문에만 쓴다.

## 정지와 재개
- STOP: 새 작업을 막고 Action 에 취소를 요청한다. 대기 큐는 남긴다. 해석 중이던 문장은 버린다.
- 로봇 동작 실패, 결과 불확실, 동작 뒤 확인 실패도 `STOPPED` 로 멈춘다 (`hold_reason`).
- RESUME: 보낸 Action 이 모두 끝나고, **그 뒤에 로봇에서 측정한** RobotState 가 `STOPPED` + `EMPTY` 일 때만 (`resume_ready`).
  중단된 작업은 다시 하지 않고 남은 큐만 실행한다. 공구를 쥐고 있으면 사람이 안전 절차에 따라 빼낸다.
- 새 로봇 동작도 같은 RobotState 조건일 때만 보낸다. 1초 넘게 새로 측정한 상태가 없거나, 시계가 안 맞거나, FAKE·REAL 로봇이 같이 있으면 보내지 않는다.
- `RobotState.stamp` 는 발행한 시각이 아니라 **장비에서 상태를 읽은 시각**이다. 로봇과 관제를 다른 PC 에서 실행하면 시간을 동기화한다.
- **관제는 켜질 때마다 `STOPPED` 로 시작한다.** 이전 큐와 조립 단계는 남지 않는다. 사람이 확인하고 RESUME 한다 (조건은 위와 같고, 시작 이후에 측정한 상태만 쓴다).
- **로봇 노드는 동작 중에 관제 신호가 1초(`robot.yaml control_timeout_s`) 끊기거나 관제 ID 가 바뀌면 스스로 정지한다.**
  ID 는 관제가 켜질 때마다 바뀌므로 1초 안에 다시 켜져도 알 수 있다. 결과는 `CONTROL_LOST` 실패다. 정지 명령이 실패하면 0.5초마다 다시 시도한다.
  관제 신호가 없으면 goal 을 받지 않는다. 관제는 작업 스레드가 죽거나 lock 이 풀리지 않으면 신호를 보내지 않는다.
- 로봇 노드·PC 가 꺼지거나 `stop()` 이 동작하지 않으면 소프트웨어로 멈출 수 없다. **물리 비상정지가 꼭 필요하다.**
- 화면은 상태가 2초 끊기면 "연결 끊김"을 표시한다. STOP 이 2초 안에 확인되지 않으면 물리 비상정지를 누르라고 알린다.
- 조립 검사가 실패·취소·중단되면 같은 단계에서 DONE 으로 다시 검사한다.
- 급한 명령이 와도 실행 중인 작업은 끊지 않고 다음 순서에 끼워 넣는다 (STOP 제외).

## 좌표
- 로봇 base 기준, 길이 mm, 각도 deg. 자세는 두산 posx `[x, y, z, a, b, c]` (ZYZ). 변환은 `work_common/geometry.py` 만 쓴다.
- `yaw_deg`: 손잡이 → 머리 방향, base +X 에서 반시계 `[0, 360)`. `heading_known=false` 면 집을 수는 있지만 걸 수 없다.
- **TCP +X = 손잡이 → 머리.** 그래서 집은 뒤 고리는 항상 같은 쪽이고, 걸기는 고정 동작이다.
- **`point_mm` 의 z 는 공구 윗면이다** (모든 카메라 공통). 고정 카메라는 작업대 높이 + `thickness_mm`, 손목 카메라는 depth 로 구한다.
- **posx·`capture_posx`·핸드아이는 모두 로봇에 설정한 같은 TCP 기준이다.** 플랜지 기준 핸드아이는 `T_tcp_cam = inv(T_flange_tcp) @ T_flange_cam` 으로 바꿔서 넣는다.
- **트레이 안의 공구는 집거나 정리하지 않는다** (`board.yaml tray_areas_mm`, base 좌표라 어떤 카메라에도 적용). 공구 중심이나 잡을 점이 트레이 안이면 뺀다.
- 그리퍼 값은 둘로 나눈다: `grip_command_mm`(보내는 폭, 보통 공구보다 좁게), `grip_width_mm`(잡았을 때 측정되는 폭).
- 비전은 잡을 점과 방향만 주고(`grasp_offset_mm` 반영), 접근 자세·TCP 오프셋·높이는 로봇이 정한다.
- 좌표가 NaN 이거나 작업영역 밖이면 움직이지 않는다 (`robot.yaml workspace_mm`). 이동 **경로**는 검사하지 않는다.

## 카메라
카메라 3대를 과정마다 골라 쓴다. 관제 코드는 과정 이름만 쓰고, 카메라와 자세는 `control.yaml views` 에서 정한다.

| 과정 | 하는 일 | 기본 카메라 (촬영 자세) |
|---|---|---|
| `board_check` | 후크 상태 | `side_view` |
| `table_scan` | 작업대 공구 찾기 | `top_view` |
| `table_refine` | 공구 방향을 모를 때 다시 보기 | `robot_view` (`view_table`) |
| `hook_refine` | 걸린 공구 다시 재기 (기본 꺼짐) | `robot_view` (후크별 `view_pose`) |
| `assembly` | 조립 확인 사진 | `robot_view` (`view_assembly`) |

- 손목 카메라(`robot_view`, RealSense)는 자세가 꼭 필요하다. 고정 카메라에도 자세를 넣으면 로봇이 화면을 비켜 준다.
- 카메라를 바꾸면 필요한 값도 채운다. 사진은 추가 설정이 없고, 후크 확인은 `board.yaml rois.<카메라>`,
  공구 좌표는 그 카메라의 보정값(고정: `homography` + `table_z_mm`, 손목: `hand_eye`)이 필요하다. 없으면 `NO_CALIBRATION`.
- 고정 카메라의 공구 좌표는 작업대 평면 기준이라 작업대가 보여야 한다. 조립 사진의 카메라를 바꾸면 정답 사진도 다시 찍는다.
- 없는 카메라·자세, 자세 없는 손목 카메라는 관제가 시작할 때 오류로 알린다.
- **영상 받는 방법은 launch 의 `camera_mode`(real / udp / topic)로 고른다** ([README](../README.md)). 토픽은 `work_common/camera_topics.py` 한 곳에서 정하고 비전과 관제 모니터가 같은 방식을 쓴다.
  udp 는 `/camera_udp/<카메라>/image_raw` 로 따로 나오고 **Depth 가 없다** (손목 공구 좌표는 `NO_DEPTH`). 시각은 받은 시각이라 2.5초를 더 기다린다 (`cameras.yaml udp.settle_s`).
- 구독은 `CAMERA_QOS`(BEST_EFFORT), 해상도는 학습과 같은 640×480.
- 요청 이후에 찍힌 영상만 쓴다. depth 는 color 와 시각·`frame_id` 가 같아야 한다 (`align_depth: true`).
- 카메라와 비전을 다른 PC 에서 실행하면 시간을 동기화한다.
- 비전 모델의 클래스 이름은 `tools.yaml` 키와 같아야 한다 (고리는 `loop`).

그림: `docs/diagrams/` (0 구성, 1 상태는 PNG / 2 건네기, 3 정리, 4 조립, 5 정지는 Mermaid `.mmd`)
