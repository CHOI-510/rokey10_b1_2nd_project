# 팀원 코드 합치기

브랜치와 PR 규칙은 **[CONTRIBUTING.md](../CONTRIBUTING.md)**, 메시지 설명은 [INTERFACES.md](INTERFACES.md) 에 있다.

## 파트별 코드와 계약

| 파트 | 실행 코드 | 인터페이스 |
|---|---|---|
| 관제 | [control_node.py](../work_control/work_control/control_node.py), tasks와 scheduler | JobCommand, EmergencyStop, ControlStatus, TextResult |
| 비전 | [vision_node.py](../work_vision/work_vision/vision_node.py), YOLO·PCA·걸기·RGB-D 프레임 | LocateTools, InspectBoard, LocateHang, CaptureImage, 손목 프레임 서비스 |
| 손 검출 | [hand_node.py](../work_hand/work_hand/hand_node.py) | LocateHand, LocatePalmMask |
| 로봇 | [robot_node.py](../work_robot/work_robot/robot_node.py), DsrMotion, MoveIt, handoff | MoveTo, PickPlace, HandOff, RobotState |
| 조립 | [assembly_node.py](../work_assembly/work_assembly/assembly_node.py) | JudgeAssembly, SelfCheck. 별도 모니터는 `/work/assembly/stage` |
| 음성 | [voice_node.py](../work_voice/work_voice/voice_node.py), tts_node | ParseCommand, JobCommand(TEXT), announce. 웹 STT는 Next.js |
| DB | [db_node.py](../work_database/work_database/db_node.py), [mongo_storage.py](../work_database/work_database/mongo_storage.py) | TaskResult, LogEvent |
| 웹 | [FastAPI와 Next.js](../work_ui/README.md) | 허용된 rosbridge 서비스·토픽과 HTTP |

`work_fake`는 장비 없이 관제 시나리오를 시험하는 가상 제공자다. Fake 테스트 통과로 실제 장비와 센서 조건을 확인할 수는 없다.

## 수정 및 병합

- 실제 연결 코드와 파트별 README를 확인하고 기능을 수정한다. 템플릿은 새 구현의 참고로 사용한다.
- ROS 메시지, 토픽, 설정 키가 바뀌면 발행·구독 노드와 Fake, 문서, 테스트를 함께 확인하고 같은 커밋으로 다시 빌드한다.
- `package.xml` 및 각 Python 의존성 파일에 필요한 설치 항목을 기록한다. 키·모델·실제 이미지·가상환경은 커밋 전에 제외 여부를 확인한다.

## 파트별 확인
- **비전·로봇·조립 판단:** 지킬 것·좌표 약속·혼자 시험하는 법·확인 목록은 각 패키지 README 에 있다 ([비전](../work_vision/README.md) · [로봇](../work_robot/README.md) · [조립 판단](../work_assembly/README.md)). 여기에 다시 적지 않는다 (두 곳에 적으면 한쪽만 고쳐져서 어긋난다).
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
| 로봇 | `robot` (필수) | `DsrMotion.state()` 가 실제 값, `self_check()` 구현, 펜던트 비상정지가 풀려 있음, `robot.yaml workspace_mm`, 관제 켜 두기. **`safety()` 구현** (실제 로봇이 `UNKNOWN` 이면 FAIL). WARN: 그리퍼 값·`hang_view`·쓰는 자세(`config`) |
| 비전 | `board_check` (필수) | 후크 카메라 영상, `tool_model`, `cameras.yaml <카메라>.hook_rois` (후크 4개 모두). WARN(`config`): `board.yaml` 후크 위치 없음 → 그 후크로 꺼내기·걸기 불가 |
| | `table_scan` (필수) | 작업대 카메라 영상, `tool_model`, 그 카메라 보정값 |
| | `hook_refine` | 손목 영상 + depth(`align_depth: true`), `hand_eye` (`hook_refine` 이 없으면 타공판에서 꺼내지 못함) |
| | `hang_check` | 손목 영상 + depth, `hand_eye`, `hang_model` |
| 조립 판단 | `assembly` | 선택 백엔드 초기화와 촬영 위치·영상. 기본 SmolVLM2, GPT-4o 선택 시 OpenAI 설정. |
| 손 전달 | `handoff` | 손 위치·마스크, 비전 프레임 서비스와 로봇 HandOff 연결. 보조 영상 수신은 별도로 확인. |
| 음성 | `voice` | `voice_node` 실행 (없으면 WARN, 버튼·CLI 는 됨) |
| UI · DB | (항목 없음) | 웹 화면에 상태가 오는지(rosbridge 9090), DB 에 `task_results`·`event_logs` 가 쌓이는지 |

메시지 정의(`work_interfaces`)가 PC 마다 다르면 같은 이름이라도 연결되지 않거나 값이 깨질 수 있다. **PC 마다 같은 커밋으로 다시 빌드한다** (연결이 안 되면 점검에서 "응답 없음").

## 순서
1. 최신 `main` 에서 새 브랜치를 만든다 ([CONTRIBUTING.md](../CONTRIBUTING.md)).
2. **한 파트씩** 합치고, 매번 빌드 → 테스트 → fake `normal` 실행까지 확인한다. 실물을 연결하면 `cli status` 로 시작 점검 결과부터 본다
   (fake 로 점검 실패를 보려면 `camera_down`, `no_judge_key`).
3. 비전: 후크 ROI·후크 위치(`board.yaml`)를 먼저 정하고 단독으로 확인한다 (로봇은 움직이지 않음).
4. 조립 판단: 시험용 사진으로 단계별 정확도를 확인한다.
5. 로봇: 저속·빈 그리퍼로 **동작 중 STOP**(관제 모니터. 작업자 웹 화면 STOP 은 연결한 뒤에), **동작 중 펜던트 비상정지**(관제가 STOPPED 가 되는지, 풀고 재개하면 서보가 켜지는지),
   **동작 중 관제 강제 종료**(로봇이 스스로 멈추는지), RobotState 부터 확인하고, 티칭한 위치에서 공구 하나로 시험한다.
6. 실제 비전 + 로봇은 현장 위험성 평가와 감독 하에 공구 1개·후크 1개로 시작한다: 후크 → 직접 손 전달 → 작업자가 작업대에 놓음 → 같은 후크.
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
