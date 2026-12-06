# work_control — 관제

**모든 공정은 관제를 거친다.** 무엇을 언제 할지는 관제가 정하고, 파트(비전·로봇·조립 판단·음성)는 관제가 부를 때만 일한다.
파트끼리는 직접 부르지 않는다. 메시지와 규칙 전체는 [docs/INTERFACES.md](../docs/INTERFACES.md) 에 있다.

## 한 장 구조
```
명령 입구 (JobCommand)          음성 문장 · CLI · 관제 모니터 · 작업자 웹
   │  TEXT 면 ParseCommand(음성 노드)로 해석 -> 실행 또는 되묻기(YES/NO)
   ▼
큐 (scheduler.py)               FETCH > INSPECT > TIDY/STOW. Action 하나는 끊지 않고, 작업 사이에만 끼워넣음
   ▼
작업 스레드 (tasks/*.py)        순서만 쓴다. 비전·로봇·판단 호출은 TaskContext(tasks/base.py) 한 줄씩
   │  fetch.py   공구 꺼내 건네기          tidy.py  정리 (집기 -> 걸기 촬영 -> LocateHang -> 걸기)
   │  assembly.py 조립 단계 진행 (단계를 넘기는 결정은 여기서만)
   ▼
호출 (clients.py)               서비스 · Action 을 동기처럼. STOP 뒤 새 goal 0, 끝난 게 확인될 때까지 goal 추적, 요청·결과 로그
   ▼
비전 /work/vision/*   로봇 /work/robot/move_to · pick_place   조립 판단 /work/assembly/judge
```
옆에서 같이 도는 것:
- **시작 점검** (`preflight.py`): 켜질 때 · `cli check` · 점검 실패 뒤 `cli resume`. 로봇을 움직이지 않고 유료 API 도 안 부른다.
- **로봇 상태 감시** (`robot_monitor.py`): `/work/robot/state` 의 측정 시각을 보고 "지금 새 동작을 보내도 되는지" 판단. 모르면 안 된다고 본다.
  펜던트 비상정지(`safety`)를 보면 바로 STOPPED.
- **생존 신호** (`/work/control/heartbeat`): 끊기거나 관제 ID 가 바뀌면 로봇 노드가 스스로 멈춘다.
- **세계 상태** (`world.py`): 공구가 마지막으로 어디 있었는지, 어느 후크가 찼는지. 진실은 비전 관측이고 이건 "어디부터 찾을지" 힌트.
- **설정 검사** (`startup.py`): 잘못된 카메라 · 자세 · 단계 설정을 켤 때 바로 알린다.

## 상태
| `state` | 뜻 |
|---|---|
| `CHECKING` | 시작 점검 중 |
| `READY` | 명령을 받아 실행할 수 있음 |
| `BUSY` | 작업 실행 중 |
| `WAIT_WORKER` | 작업자 응답 대기 (되묻기 · 조립 중) |
| `STOPPED` | 멈춤. `hold_reason` 에 이유. 고친 뒤 `cli resume` |

`session` 은 `IDLE` / `ASSEMBLY`. 재개(RESUME)는 보낸 Action 이 모두 끝났고 로봇이 정지 + 빈 그리퍼로 확인된 뒤에만 된다.
중단된 작업은 다시 하지 않고 남은 큐만 실행한다.

## 파일
| 파일 | 하는 일 |
|---|---|
| `control_node.py` | 노드. 명령 입구, 큐, 작업 스레드, STOP · RESUME, 상태 발행(`/work/control_status` 2Hz), 결과(`/work/task_result`), 안내(`/work/announce`) |
| `scheduler.py` | 작업 큐 (ROS 없음, 단위 테스트). 같은 (작업, 공구) 중복 금지, FETCH(x) 가 오면 대기 중 STOW(x) 삭제 |
| `tasks/base.py` | `TaskContext`: `inspect_board` · `locate` · `locate_hang` · `capture` · `move_to` · `pick_place` · `judge` 등 한 줄 호출. `TaskEnd(pause=True)` 면 큐를 멈추고 사람 확인 |
| `tasks/fetch.py` · `tidy.py` · `assembly.py` | 작업 순서 (각 파일 맨 위 설명) |
| `clients.py` | 서비스 · Action 호출, goal 추적, 호출 로그 |
| `preflight.py` | 시작 점검 항목 (맨 위 표) |
| `robot_monitor.py` | 로봇 상태로 동작 가능 여부 |
| `world.py` · `startup.py` | 세계 상태 · 설정 검사 |
| `cli.py` | `ros2 run work_control cli ...` |
| `admin_gui.py` | 관제 모니터 (카메라 3대 미리보기, 상태 · 큐 · 로그, 명령 버튼, `CONFIRM_STEP`). launch `gui:=true` |

## 명령
```bash
ros2 run work_control cli status                 # 상태 + 마지막 점검 결과 (점검을 새로 하지 않음)
ros2 run work_control cli check                  # 시작 점검 다시 (로봇은 안 움직임) -> 끝나면 status 로 확인
ros2 run work_control cli resume                 # 멈춘 이유를 고친 뒤
ros2 run work_control cli request 드라이버       # 공구 건네기
ros2 run work_control cli start | done | guide | end | tidy | stop | cancel [공구]
ros2 run work_control cli say 망치 줘             # 음성처럼 문장으로 (되물으면 cli yes / no)
ros2 run work_control cli home                   # 홈 자세로 (작업·점검이 없고 그리퍼가 비었을 때)
ros2 run work_control cli release                # 그리퍼만 열기 (멈춰 있어도 됨. 쥔 공구는 떨어짐)
```

### 홈 이동 · 그리퍼 열기
- **HOME**: 관제 화면 [홈 이동], `cli home`, 음성 "홈으로 가". 작업·점검이 없고 로봇이 멈춰 있고 그리퍼가 비었을 때만 받는다. 기존 `MoveTo('home')` 로 움직인다.
- **RELEASE_GRIPPER**: 관제 화면 [그리퍼 열기], `cli release`, 음성 "그리퍼 열어". 팔은 움직이지 않고 그리퍼만 연다 (`/work/robot/release_gripper`).
  **멈춘(STOPPED) 상태에서도 받는다.** 공구를 쥔 채 멈추면 재개 조건(그리퍼 비어 있음)을 못 채우므로, 열고 나서 재개한다.
  지금 하는 작업이 있거나(멈추지 않았는데 대기 작업이 있어도) 비상정지·보호 정지면 거절한다.
- 둘 다 음성(문장)으로 오면 확신이 높아도 **항상 되묻고**, 관제 화면 버튼은 확인 창을 띄운다. "~하지 마" 같은 부정문은 명령으로 보지 않는다.

## 로그 읽기
launch 콘솔과 관제 모니터 로그 창에 `[단계] 내용 (job=..)` 으로 나온다. 관제가 파트에 보낸 요청과 결과는 `[CALL]` 한 줄씩:
```
[CALL] -> robot/pick_place tool=hammer pick_from=TABLE place_to=TRAY target=... (job=f2)
[CALL] <- robot/pick_place OK 18.4s motion_started=True (job=f2)
[CALL] <- vision/locate_hang FAIL NO_CALIBRATION 'hang settings not validated / RGB geometry not verified' 0.1s (job=s3)
```
- `->` 보냄, `<-` 결과 · 걸린 시간. 이름은 `파트/서비스` (`robot/check`, `vision/check` 처럼 같은 이름이 있어서). 실패는 WARN 에 에러 코드(`work_common/errors.py`)와 파트가 적은 이유.
- 파트 안에서 무슨 일이 있었는지(검출 개수, 계획 시간 등)는 그 파트 노드 로그(`[work_vision]`, `[work_robot]`)를 본다.
  파트는 `self.event(msg, level, stage, job_id)` 로 남긴다 (`work_common/node_base.py`). 같은 job 으로 묶여 보인다.

## 설정 (`work_bringup/config`)
| 파일 | 관제가 읽는 것 |
|---|---|
| `control.yaml` | `startup`(auto_ready · wait_s), `fetch`(trays), `tidy`(pin_match_mm), `views`(과정별 카메라 · 촬영 자세), `assembly`(auto_fetch_tools · auto_tidy_after · stay_in_view · max_attempts), `vision.min_confidence`, `timeouts_s` |
| `recipe.yaml` | 조립 단계 (`id`, 안내 `guide`, 필요한 공구 `tools`). 판단 기준 · 정답 사진은 `work_assembly/config/criteria.yaml` 에 같은 id |
| `voice.yaml` | `keywords.STOP` 정지 말 (TEXT 에 들어 있으면 해석을 기다리지 않고 바로 STOP) |
| `poses.yaml` · `board.yaml` · `tools.yaml` | 쓰는 자세 이름, 후크 위치, 공구 이름 (점검 · world) |

## 시험
```bash
ros2 launch work_bringup system.launch.py                      # 전부 fake: 관제만 실제
ros2 launch work_bringup system.launch.py scenario:=camera_down # 시나리오 목록: work_fake/work_fake/fake_world.py 맨 위
cd ~/cobot2_ws/src/work_project && python3 -m pytest -q work_control/test work_fake/test   # install/setup.bash source 한 셸
```
`work_fake/test/test_flow.py` 가 관제 + fake 로 건네기 -> 걸기 -> 조립 -> 정리를 끝까지 돌린다. 관제를 고치면 이것부터 돌린다.

## 고칠 때 지킬 것
- task 파일에는 **순서만** 쓴다. 카메라 · 자세는 `control.yaml views`, 호출은 `TaskContext`.
- 로봇 동작이 실패하거나 결과가 불확실하면 STOPPED (공구를 쥐고 있을 수 있음). "다시 해 보기" 를 자동으로 넣지 않는다.
- STOP 확인과 goal 전송은 `clients.py` 의 gate lock 안에서만. task 에서 Action 을 직접 보내지 않는다.
- 메시지 · 토픽 이름 · 설정 키를 바꾸면 모든 파트에 알린다 ([CONTRIBUTING.md](../CONTRIBUTING.md)).

## 관리자 영상과 HOME 이동

- 관리자 GUI는 큰 화면에 선택한 실시간 카메라 원본을, 아래에 나머지 두 카메라를 표시합니다. 작은 원본을 누르면 큰 화면의 카메라가 바뀝니다. 마지막 비전 판정 사진은 현재 작업 카드와 조작 탭 사이에 표시합니다. 검출 영상은 비전 서비스가 사용한 프레임에 마스크를 표시해 발행합니다. 발행을 끌 때는 `vision_preview:=false`를 사용합니다.
- **홈 이동** 버튼 또는 문장 명령 **홈으로 가**로 HOME을 요청합니다. 문장 요청은 관제의 확인 질문에 **네**로 답하면 진행됩니다. 관제는 작업과 점검이 끝났고 로봇이 정지 상태이며 그리퍼가 비어 있을 때 기존 `MoveTo`로 실행합니다.
- 문장 명령은 먼저 키워드를 검사하고 애매하면 `llm.yaml`의 GPT-4o에 해석을 요청합니다. ROS 음성 인식 결과도 관제의 같은 텍스트 명령 경로로 들어옵니다.

## 손 전달 통합

공용 launch의 기본값 또는 `system.launch.py handoff:=true`로 켜면 음성·GUI·CLI의 직접 공구 요청(`REQUEST_TOOL`)이 손 전달로 실행됩니다. 관제는 기존 FETCH 큐, 타공판·작업대 공구 탐색, 파지점 측정, STOP·복구를 사용합니다. 기본 실행과 조립 단계의 자동 공구 요청은 트레이로 전달합니다.

| 순서 | 담당 | ROS 2 계약 |
|---|---|---|
| 1. 기존 비전으로 파지점 확인 | 관제 → 비전 | 기존 `InspectBoard`, `LocateTools` |
| 2. 공구를 집고 쥔 채 HOME 도착 | 관제 → 로봇 | `/work/robot/handoff`의 `HandOff(PICK_HOME)`. 관제는 성공 후 같은 job ID로 `HANDOFF_READY` 작업 이벤트 발행 |
| 3. HOME 이후 탑뷰 사진에서 손 XY 계산 | 관제 → 비전·손 | `/work/vision/capture_image` → `/work/hand/locate` (`LocateHand`). 입력 사진과 같은 촬영 시각 및 성공·손 검출·펴짐·좌표 플래그 확인 |
| 4. 공구를 쥔 채 손목 촬영 자세로 접근 | 관제 → 로봇 | `HandOff(APPROACH)`에 base XY(mm)를 전달. 결과의 실제 TCP 자세 `reached_posx`를 다음 단계에 사용 |
| 5. 손목 RGB-D로 손 XYZ 확정 | 관제 → 비전·손·비전 | `CaptureHandFrame` → `LocatePalmMask` → `MeasureHandFrame` 반복. 동일 프레임 토큰·시각 및 3표본/0.5초/10mm 안정성 검증 → 기존 LocateHandDepth로 최종 확정 |
| 6. 공구 전달·인수 확인·복귀 | 관제 → 로봇 | `HandOff(TRANSFER)`에 XYZ와 촬영 시각 전달. 로봇은 손·경로가 여전히 유효한지 확인하고 인수를 확인한 뒤 그리퍼를 열고 복귀. 관제는 성공과 `received=true` 이후에만 전달 완료를 기록 |

각 단계는 같은 `job_id`로 연결합니다. 단계별 센서 유효성 및 로봇 작업영역 판단은 해당 노드가 맡습니다. 실기에서 여러 PC를 쓰면 카메라와 ROS 노드의 시각을 동기화하세요. 새 서비스나 Action이 연결되지 않으면 시작 점검의 `handoff`에 표시되고 손 전달 요청은 파지 전에 종료됩니다. HOME 이후 측정이나 전달이 실패하면 관제는 다음 작업을 멈추고 기존 복구 절차를 사용합니다.

TRANSFER 하강 중 아래 세 경우는 로봇이 그리퍼를 열지 않고 공구를 쥔 채 z `robot.yaml handoff.scan_z_mm`까지 올라간 뒤 HOME으로 복귀하고 `HANDOFF_RETRY_READY`(28)로 응답합니다.

- 예상치 못한 접촉: 목표 높이 전에 외력 변화가 `contact_n`(5 N)을 넘음
- 외력값을 읽을 수 없음: 내려가기 전에 못 읽었거나, 내려가는 중 3번 잇달아 못 읽음
- 목표 전에 멈춤: 접촉 없이 목표 자세에 도착하지 못함

관제는 이 응답을 받으면 탑뷰로 손 XY를 다시 찾고(`locate_hand_xy`) → APPROACH → 손목 뎁스(`locate_hand_depth`) → TRANSFER를 다시 실행합니다. 3번 연속 실패하면 로봇은 공구를 쥔 채 HOME에 있고 작업은 `HOLD(pause)`로 멈춥니다. HOME 복귀를 확인하지 못했거나 다른 코드(안전 정지 등)로 실패하면 재시도하지 않고 바로 `HOLD`합니다.

MediaPipe는 `work_hand`에서만 실행합니다. 관제는 동일 손목 RGB-D의 RGB와 마스크를 중계하며, 비전은 기존 깊이·가림·좌표 검사를 수행합니다. 실제 모드에서 기존 LocateHandDepth와 새 서비스 세 개가 시작 점검과 FETCH 전 점검에 포함됩니다. `timeouts_s.handoff_depth`는 전체 반복 예산(기본 8초, 최종 검증 1초 포함)입니다. 프레임 유효시간 1.5초와 표본 안정성 조건은 그대로 유지합니다. NO_FRAME·NO_DEPTH·STALE_FRAME 응답은 연속 3회 실패 시 측정을 종료하며, 실패한 표본 및 이전 표본은 폐기합니다. 서비스 시간 초과·연결 실패·응답 토큰 불일치 시 HOLD하며 깊이만으로 대체하지 않습니다. 최종 좌표는 관제와 비전 양쪽이 안정성을 확인한 경우에만 사용합니다.

실기 통합 시 비전은 `CaptureHandFrame`, `MeasureHandFrame`, `LocateHandDepth`, 손은 `LocateHand` 및 `LocatePalmMask`, 로봇은 `HandOff`를 제공해야 합니다. 손 담당이 다른 PC에서 `work_hand`를 띄우면 관제 PC에는 `handoff:=true`를 사용합니다. 같은 PC에서 띄우려면 `handoff_hand:=true`와 `handoff_model`, 필요하면 `handoff_python`도 지정합니다. 모든 PC의 인터페이스를 동일 버전으로 빌드하고 시계를 동기화합니다.

장비 없이 순서를 확인할 때는 아래처럼 실행합니다. `scenario:=no_hand`, `fist`, `hand_no_depth`, `hand_not_received`로 중단 경로를 확인할 수 있습니다. `handoff_retry`(첫 하강만 실패 → 재시도에서 전달), `handoff_retry_fail`(매번 실패 → 3회 뒤 HOLD)로 재시도 경로를 확인합니다.

```bash
ros2 launch work_bringup system.launch.py mode:=fake handoff:=true gui:=false voice:=false db:=false rosbridge:=false
# 다른 터미널에서 실행
ros2 run work_control cli request 드라이버
```


관리자 GUI의 큰 패널은 실시간 원본 영상이다. 마지막 비전 판정 프레임은 우측 사이드바에서 확인한다. 로그는 현재 탭 너비에 맞춰 줄바꿈된다. `gui:=true vision_preview:=true`로 시작하면
공구·타공판 마스크, 파지 후보의 PCA 축과 파지 픽셀, 검증이 끝난 걸기 검사에서
링 중심과 훅 핀 끝을 확인할 수 있다. 촬영 시각과 작업 ID는 판정 프레임에 연결된다.
이동 줄에는 현재 작업에서 요청한 목표와 수신한 Action 단계가 표시된다.
전체 로봇 경로를 투영하거나 별도 연속 추론을 실행하지 않는다.
