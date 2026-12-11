# 🛠️ ToolMate — 로봇을 만드는 사람을 돕는 로봇

> **ROKEY 10기 · 협동-2 · B조 1팀 (M3R1C1)**  
> **팀원:** 최은정 · 송현석 · 정수현 · 이승재 · 김창균

![ROS 2](https://img.shields.io/badge/ROS%202-Jazzy-22314E) ![Ubuntu](https://img.shields.io/badge/Ubuntu-24.04-E95420) ![Python](https://img.shields.io/badge/Python-3.12-3776AB) ![Robot](https://img.shields.io/badge/Robot-M0609%20%2B%20RG2-008B8B)

**ToolMate**는 작업자의 음성 요청에 따라 공구를 찾아 전달하고, 조립 단계의 완료 여부를 확인·안내하며, 사용한 공구를 타공판에 정리하는 ROS 2 기반 협동로봇 시스템입니다. 두산 M0609, OnRobot RG2, 3대의 카메라, 학습 기반 비전·조립 판정, 관리자 GUI 및 작업자 웹 화면을 하나의 관제 흐름으로 연결합니다.

![ToolMate 작업 시나리오](docs/readme_assets/scenario.svg)

## 목차

1. [선정 배경과 기획 의도](#background)
2. [주요 기능](#features)
3. [시스템 설계](#architecture)
4. [알고리즘 및 작업 흐름](#flow)
5. [개발 환경과 사용 장비](#environment)
6. [설치 및 의존성](#install)
7. [실행 순서](#run)
8. [카메라 공유 및 작업공간](#camera)
9. [패키지와 인터페이스](#interfaces)
10. [검증·트러블슈팅·한계](#test)
11. [팀 구성과 관련 문서](#team)

<a id="background"></a>
## 1. 🎯 선정 배경과 기획 의도

자동화 설비가 확대되어도 로봇과 설비를 조립하고 검사·정비하는 과정에는 작업자의 숙련과 판단이 필요한 영역이 남습니다. ToolMate는 이러한 작업자를 대체하기보다 작업의 주변 업무를 보조하는 것을 목표로 합니다.

| 현장 문제 | ToolMate의 접근 | 검증할 지표 |
|---|---|---|
| 신입의 조립 순서 숙지 부담 | 단계별 음성 안내와 사진 기반 완료 확인 | 독립 작업까지 필요한 교육시간, 오류율 |
| 선임의 반복 교육·확인 부담 | 반복 안내·단계 확인을 시스템이 보조 | 선임의 교육 투입시간, 개입 횟수 |
| 숙련자의 공구 탐색·이동·정리 | 음성 요청 기반 공구 전달과 자동 정리 | 부수 작업시간, 전체 사이클 시간 |
| 작업 중 오류와 상태 파악의 어려움 | 관제 상태·실패 사유·작업 이력 기록 | 오류 발견 및 복구시간 |

교육용 조립 셀, 소량 다품종 조립 작업대, 정비·실습 환경을 적용 후보로 고려했습니다. 위 효과는 기획 목표이며, 실제 인력 절감률이나 투자 회수기간을 검증한 결과는 아닙니다.

<a id="features"></a>
## 2. 📌 주요 기능 (Key Features)

| 기능 | 구현 내용 |
|---|---|
| 음성·웹 명령 | Whisper 음성 인식, 문장 해석(GPT-4o 선택), 버튼 및 CLI를 공통 관제 명령으로 연결 |
| 공구 탐색 | 탑뷰 공구 검출, 사이드뷰 후크 점유 및 종류 확인, 손목 RGB-D 정밀 재측정 |
| 공구 전달 | 타공판 또는 작업대의 공구를 파지해 작업자의 손으로 직접 전달 |
| 직접 손 전달 | MediaPipe 손 검출, 탑뷰 XY, 손목 RGB-D와 동일 프레임 마스크 기반 XYZ 추정 |
| 조립 보조 | 조립 단계 안내, 사진 판정(PASS/FAIL/UNSURE), 다음 단계 진행 및 재확인 |
| 공구 정리 | 방향이 확인된 공구를 선별하고 빈 후크를 찾아 고리와 걸쇠 위치를 측정한 후 거치 |
| 로봇 제어 | MoveIt 경로 계획과 두산 API 실행, RG2 Modbus TCP 제어, 강화학습 보정 경로 선택 |
| 관제·안전 | 작업 큐, 시작 점검, 상태 머신, STOP/RESUME, heartbeat 감시 및 실패 사유 관리 |
| 운영 화면·기록 | 관리자 GUI, 작업자 웹, 영상 미리보기, 이벤트 및 작업 결과 JSONL/MongoDB 저장 |

지원 공구는 `screwdriver`, `hammer`, `wrench`, `cutter`입니다. 현재 동일 종류의 공구는 하나라는 전제로 처리하며, 타공판은 공구별 전용 자리가 아니라 빈 후크를 선택합니다.

### 2-1. 조립 보조 시나리오

| 상태 | 작업자 안내 |
|---|---|
| 모델 단계 1 (start) | 흰 밑판 준비 |
| 모델 단계 2 (step1) | 검은 고리형 손잡이 장착 |
| 모델 단계 3 (step2) | 파란 집게 두 개 장착 |
| 모델 단계 4 (step3) | 빨간색·초록색 표시 기어 장착 |
| 모델 단계 5 (step4) | 작은 연결부품 두 개 장착 |

현재 조립 키트 자체에는 별도의 공구가 필요하지 않아 `assembly.auto_fetch_tools: false`입니다. 조립 중 독립적인 공구 요청은 가능하며, 레시피에 공구를 추가하는 확장 구조가 있습니다. `FASTEN`은 메인 프로젝트에서 미구현(HOLD)입니다.

<a id="architecture"></a>
## 3. 🏗️ 시스템 설계 (System Architecture)

### 3-1. 전체 시스템 구성

![전체 시스템 구성도](docs/readme_assets/arch_overview.svg)

관제는 작업 순서와 상태를 관리하고, 비전·로봇·조립 판정은 공통 ROS 2 계약으로 호출됩니다. 각 파트는 다른 파트의 내부 구현에 의존하지 않으며, 카메라 구독·로그 발행·웹 기록 조회 등은 예외입니다.

![HW SW 아키텍처](docs/readme_assets/arch_hw_sw.svg)

### 3-2. ROS 2 노드 구성

![ROS 2 노드 구성도](docs/readme_assets/arch_nodes.svg)

| 계층 | 책임 |
|---|---|
| 입력·표시 | `work_voice`, `work_ui`, 관리자 GUI, CLI |
| 의사결정 | `work_control`: 명령 접수, 큐, 상태 전이, 검증·예외 처리 |
| 인식·판정 | `work_vision`, `work_hand`, `work_assembly` |
| 실행 | `work_robot`: MoveTo/PickPlace/HandOff, DsrMotion, MoveIt 계획, RG2 |
| 데이터 | `work_database`: 결과와 이벤트 저장 |
| 공통 기반 | `work_interfaces`, `work_common`, `work_bringup`, `work_fake` |

<a id="flow"></a>
## 4. 🔄 알고리즘 및 작업 흐름 (Logic Flow)

### 4-1. 관제 상태 머신

![관제 상태도](docs/readme_assets/flow_state.svg)

| 상태 | 의미 |
|---|---|
| CHECKING | 움직이지 않고 시작 조건 점검 |
| READY | 명령 대기 |
| BUSY | 작업 하나 실행 중, 새 요청은 큐에 등록 |
| WAIT_WORKER | 작업자 조립 중, 완료 요청 또는 공구 요청 대기 |
| STOPPED | 새 동작 차단, 원인 확인 및 재개 조건 점검 필요 |

관제 상태는 변수 하나에 저장하지 않고, 요청이 올 때마다 아래 순서로 계산합니다. 위 조건이 먼저 적용됩니다. 화면에 표시하는 상태와 명령 허용 여부(`allowed`)는 같은 계산 결과를 씁니다.

| 순서 | 조건 | 상태 |
|---|---|---|
| 1 | 통과해야 작업을 받는 점검(시작 점검, 점검 실패·안전 정지 뒤 재개)이 진행 중 | CHECKING |
| 2 | STOP·점검 실패·동작 실패로 멈춤 | STOPPED |
| 3 | 실행 중인 작업이 있음 | BUSY |
| 4 | 조립 세션에서 작업자 차례 | WAIT_WORKER |
| 5 | 그 밖의 경우 | READY |

작업 우선순위는 FETCH(1), INSPECT/FASTEN(2), TIDY/STOW(3)이며 작은 번호가 우선입니다. 현재 실행 중인 Action을 무조건 선점하는 구조가 아니고 작업 종료 후 다음 작업을 선택합니다. 기억한 공구 위치는 힌트이며 동작 전에 비전으로 다시 확인합니다.

### 4-2. 공구 전달 (FETCH)

![공구 전달 흐름](docs/readme_assets/flow_fetch.svg)

1. 작업자 요청을 접수하고 후크 또는 작업대에서 공구를 찾습니다.
2. 손목 카메라로 실제 파지점을 다시 측정합니다.
3. 동일한 `job_id`의 `HandOff` Action을 단계별로 호출합니다 (`PICK_HOME`, `APPROACH`, `TRANSFER`).
4. 직접 전달은 PICK_HOME → 탑뷰 손 위치 → APPROACH → 손목 RGB-D 표본 검증 → TRANSFER 순서로 처리합니다.
5. 결과와 실패 원인을 기록합니다. `received`는 사람의 실제 파지 성공을 독립적으로 검출한 값이 아닙니다.

[상세 시퀀스 원본](docs/diagrams/2_fetch.mmd) · [손 전달 계약](docs/UI_HANDOFF.md) · [손 인식 README](work_hand/README.md)

### 4-3. 공구 정리 (TIDY / STOW)

![공구 정리 흐름](docs/readme_assets/flow_tidy.svg)

탑뷰에서 후보를 찾고 손목 RGB-D로 방향과 파지점을 확인합니다. 기본 `vision_order: true`에서는 적합한 후보를 한 번에 하나씩 등록합니다. 빈 후크를 확인한 뒤 공구를 쥔 채 걸기 촬영 자세로 이동하고 `LocateHang`으로 고리와 걸쇠를 측정합니다. 두 위치를 기반으로 보정·거치하고 후크 상태를 재확인합니다. 측정 실패·대상 후크 불일치 시 임의로 계속 움직이지 않습니다.

[상세 시퀀스 원본](docs/diagrams/3_tidy.mmd)

### 4-4. 조립 단계 판정 (INSPECT)

![조립 보조 흐름](docs/readme_assets/flow_assembly.svg)

기본 판정 백엔드는 SmolVLM2이며 YOLO 및 GPT-4o도 선택할 수 있습니다. 관제가 손목 사진과 기대 단계 ID를 전달하고 판정 결과를 받아 단계를 진행합니다. FAIL/UNSURE는 같은 단계에서 재확인합니다. 연속 3회 통과하지 못하면 관리자 GUI에서 직접 확인 후 통과시킬 수 있으며 MANUAL로 기록합니다. STOP 이후 도착한 판정은 폐기합니다.

[상세 시퀀스 원본](docs/diagrams/4_assembly.mmd) · [조립 판정 README](work_assembly/README.md)

### 4-5. 시작 점검 (Preflight)

관제가 켜질 때, `PREFLIGHT` 명령을 받을 때, 점검 실패·안전 정지 뒤 `RESUME` 할 때 실행합니다. 로봇을 움직이지 않고 유료 API도 호출하지 않습니다.

| 항목 | 구분 | 확인 내용 | FAIL이면 |
|---|---|---|---|
| `robot` | 필수 | 로봇 Action 서버, 관제 시작 뒤 측정한 RobotState(STOPPED·EMPTY·안전 정상), heartbeat 왕복(`control_id`), 남은 goal | READY 차단 |
| `board_check` | 필수 | 후크 확인 카메라 영상, 공구 모델, 후크 ROI | READY 차단 |
| `table_scan` | 필수 | 작업대 카메라 영상, 공구 모델, 좌표 보정값 | READY 차단 |
| `hook_refine` | 선택 | 손목 카메라 영상·depth·보정값 | 타공판에서 꺼내기 불가 |
| `table_refine` | 선택 | 손목 카메라 영상·depth·보정값 | 작업대에서 집기 불가 (전달·정리 모두) |
| `hang_check` | 선택 | 손목 영상·depth·보정값, 걸기 모델(ring·pin) | 정리(걸기) 불가 |
| `assembly` | 선택 | 조립 판정 서비스·자체 점검·조립 사진 카메라 | 조립 시작 불가 |
| `voice` | 선택 | 문장 해석 서비스 | 버튼·CLI만 사용 |
| `config` | 선택 | 실제 로봇용 자세 누락, 위치가 없는 후크 | 경고 |

필수 3개 중 하나라도 FAIL이면 이유와 함께 STOPPED로 남고, 선택 항목 FAIL은 해당 기능만 막습니다. 시작 직후에는 다른 노드가 늦게 뜰 수 있어 최대 20초(`startup.wait_s`) 동안 점검을 반복합니다.

### 4-6. 동작 전 조건 (인터록)

로봇을 움직이는 모든 요청(`MoveTo`, `PickPlace`, `HandOff`)은 보내기 전에 같은 검사(`RobotMonitor.problem`)를 거칩니다. 조건을 모르는 경우에도 움직이지 않습니다.

| 확인 항목 | 기준 |
|---|---|
| 상태 신선도 | 앞 동작이 끝난 뒤 새로 측정한 RobotState, 측정 후 1초 이내 |
| 동작 | STOPPED |
| 그리퍼 | 새로 집는 동작은 EMPTY. 공구를 쥔 채 이어가는 동작(손 전달 APPROACH·TRANSFER, 정리 HAND → HOOK)은 HOLDING |
| 안전 상태 | 정상. 실제 로봇에서 안전 상태를 읽지 못하면 불가 |
| 시계·실행 환경 | 로봇 stamp가 관제보다 0.2초 넘게 앞서면 불가. FAKE와 REAL 로봇이 동시에 상태를 보내면 불가 |
| 데이터 출처 | 실제 로봇은 이번 작업에 쓴 비전 결과가 모두 실제 카메라에서 온 경우에만 (`origin_mismatch`) |
| 기능 준비 | 작업에 필요한 점검 항목 통과. 예: 정리는 `hang_check`가 FAIL이면 공구를 집기 전에 멈춤 |
| 비전 신뢰도 | 0.5(`vision.min_confidence`) 미만 결과는 쓰지 않음 |

조건이 2초 안에 맞지 않으면 그 작업을 HOLD로 끝냅니다. 로봇이 움직이는 중이거나 공구를 쥔 것이 확실하면 STOPPED로 멈춥니다.

### 4-7. 실패 처리 원칙과 예외 상황

실패는 **로봇이 움직였는지**를 기준으로 두 가지로 처리합니다.

| 구분 | 언제 | 처리 |
|---|---|---|
| HOLD | 움직이기 전 실패 (공구를 못 찾음, 좌표 없음, 빈 후크 없음, 기능 미준비) | 그 작업만 끝내고 이유를 안내, 남은 큐는 계속 |
| STOPPED | 움직인 뒤 실패하거나 결과가 불확실 (공구를 쥐었거나 떨어뜨렸을 수 있음) | 큐 전체 정지, 관련 공구 위치를 UNKNOWN으로 기록, 사람이 확인한 뒤 RESUME |

| 상황 | 감지 | 처리 | 복귀 조건 |
|---|---|---|---|
| 필수 점검 FAIL | Preflight | READY 차단, 이유와 함께 STOPPED | RESUME 시 점검 재실행, 통과해야 READY |
| 사용자 STOP (관리자 GUI·작업자 웹·음성·CLI) | 명령 수신. 음성의 정지 말은 문장 해석 없이 바로 처리 | 새 작업 차단, 진행·대기 중 Action 취소 요청, 기억한 로봇 자세 폐기 | 보낸 Action이 모두 끝나고 로봇 정지·빈 그리퍼가 확인된 뒤 RESUME. 중단된 작업은 다시 하지 않고 남은 큐만 실행 |
| 펜던트 비상정지·보호 정지 | RobotState.safety | 즉시 STOPPED + 안내 | 펜던트에서 해제 후 RESUME. SAFE_OFF면 서보만 다시 켜고(움직이지 않음) 점검 재실행 |
| 관제 신호 끊김 | 로봇 노드: 0.1초 주기 heartbeat가 동작 중 1초(`control_timeout_s`) 끊기거나 관제 ID가 바뀜 | 로봇 노드가 스스로 정지 | 관제 재시작 후 점검 |
| 로봇 상태를 모름 | RobotState 미수신·1초 초과·시계 불일치 | 새 동작 거부 | 새 상태 수신 |
| 동작 실패 (움직이기 전) | Action 결과 `motion_started=false` | HOLD | 다음 작업 진행 |
| 동작 실패·시간 초과 (움직인 뒤) | `motion_started=true`, goal을 보낸 뒤 수락·종료를 확인하지 못함, 이동 30초·집기 90초 초과 | STOPPED, 공구 UNKNOWN | 현장 확인 후 RESUME |
| 손 전달 실패 | TRANSFER 결과 `HANDOFF_RETRY_READY` | 공구를 쥔 채 HOME 복귀, 손 위치를 다시 재서 재시도 | 최대 3회. 3회 실패하면 공구를 쥔 채 STOPPED |
| 꺼낸 뒤 후크가 비지 않음 | 전달 뒤 `board_check` 재확인 | STOPPED, 공구 UNKNOWN | 현장 확인 후 RESUME |
| 정리 전 공구가 움직임 | 집기 직전 `table_scan` 재확인 | 옛 좌표로 움직이지 않고 그 공구 HOLD | 다음 공구 진행 |
| 빈 후크 없음 | `board_check` | HOLD + 안내 | 후크를 비운 뒤 다시 요청 |
| 걸기 위치 측정 실패, 걸쇠가 후크 기준에서 60mm(`pin_match_mm`) 초과 | `LocateHang` | 공구를 쥔 채 STOPPED + 안내 | 현장 확인 후 RESUME |
| 조립 판정 FAIL·UNSURE (촬영·API 실패 포함) | 판정 결과 | 같은 단계에서 고칠 점 안내 후 재확인 | 연속 3회 미통과 시 관리자 GUI에서 수동 통과 (MANUAL 기록) |
| STOP 이후 도착한 판정·문장 해석 | STOP 순번 비교 | 결과 폐기 | — |
| 되묻기에 응답 없음 | 15초(`timeouts_s.confirm`) | 되묻던 명령 무효 | 다시 요청 |

**소프트웨어 STOP 및 일반 카메라·MediaPipe는 안전 인증된 보호장치를 대체하지 않습니다.** 실제 사람과 협업하는 운용 전에는 위험성 평가, 안전 기능 및 속도·거리 검증이 필요합니다.

[STOP 시퀀스](docs/diagrams/5_stop.mmd) · [Preflight 시퀀스](docs/diagrams/6_preflight.mmd) · [상세 상태 계약](docs/INTERFACES.md)

### 4-8. 관리자 GUI / 작업자 웹 / DB

![운영 인터페이스 구성](docs/readme_assets/ui.svg)

| 구분 | 기능 |
|---|---|
| 관리자 GUI (`work_control`) | 관제·로봇 상태, 점검 항목, 작업 큐, 후크 상태, 카메라 영상, 이벤트 로그, 명령 및 STOP/RESUME, 수동 조립 확인 |
| 작업자 웹 (`work_ui`) | Next.js 화면, 음성 입력, 작업 안내·상태, FastAPI를 통한 명령 및 영상·이력 조회 |
| 데이터 (`work_database`) | `/work/task_result`, `/work/event_log`를 JSONL 및 설정된 MongoDB에 저장 |

웹 STOP 응답은 정지 요청 접수 여부입니다. 실제 정지는 관제 상태와 장비에서 확인합니다. 웹 음성은 Whisper 및 브라우저 음성 재생 경로를 사용하며 ROS 마이크/TTS 기본 구현은 미구현 안내/콘솔 출력입니다.

<a id="environment"></a>
## 5. 💻 개발 환경과 사용 장비 (Environment & Hardware)

| 구분 | 구성 |
|---|---|
| OS / ROS | Ubuntu 24.04 Noble / ROS 2 Jazzy |
| 언어 | Python 3.12 (시스템 Python), JavaScript/TypeScript |
| 로봇 계획·시뮬레이션 | MoveIt 2, Gazebo Harmonic, MuJoCo |
| 인식 | Ultralytics YOLO, OpenCV, MediaPipe, RealSense RGB-D |
| AI | SmolVLM2, YOLO 조립 판정, OpenAI GPT-4o·Whisper |
| 웹·DB | Next.js, FastAPI, rosbridge, MongoDB, JSONL |
| 통신 | ROS 2 DDS, H.264 UDP Unicast, USB, Modbus TCP |
| 형상 관리 | GitHub, 기능 브랜치, PR 검토 |

| 장비 | 수량 | 용도 |
|---|---:|---|
| Doosan M0609 | 1 | 공구 파지·이송·거치 |
| OnRobot RG2 | 1 | 그리퍼 제어 및 파지 상태 확인 |
| Intel RealSense D435i | 1 | 손목 RGB-D, 정밀 파지·거치·조립·손 위치 |
| USB 웹캠 | 2 | 탑뷰 작업대, 사이드뷰 타공판 |
| 공용 개발 노트북 | 1 | 실제 통합 실행 및 GPU 추론 (팀 사용 RTX 4060 Laptop 8GB) |
| 팀원 개발 PC | 5인 사용 | 병렬 개발·학습·검증 (RTX 2060 12GB 환경도 별도 검증) |
| 타공판·후크 | 1판·4개 | 공구 보관 |
| 작업대·매트·조립 키트 | 각 1 | 조립 및 공구 인계 |

<a id="install"></a>
## 6. 📦 설치 및 의존성 (Installation)

신규 PC의 전체 절차는 [환경 설정 가이드](docs/environment_set.md)를 우선 확인합니다. 기존 공용 PC는 이미 설치된 드라이버·워크스페이스를 보존하고 설치본 중복을 피합니다.

### 6-1. ROS 및 빌드 도구

Ubuntu 24.04에서 [ROS 2 Jazzy APT 저장소 설정](https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html)을 먼저 완료합니다.

```bash
sudo apt update
sudo apt install git unzip python3-tk python3-venv python3-colcon-common-extensions python3-rosdep \
  ros-jazzy-ros-base ros-jazzy-ros2-control ros-jazzy-ros2-controllers \
  ros-jazzy-control-msgs ros-jazzy-moveit ros-jazzy-realsense2-description \
  ros-jazzy-rosbridge-suite
source /opt/ros/jazzy/setup.bash
```

### 6-2. 소스 준비

```bash
mkdir -p ~/ws_work/src
cd ~/ws_work/src
git clone --branch main https://github.com/CHOI-510/rokey10_b1_2nd_project.git work_project
git clone https://github.com/CHOI-510/m0609-rg2-simulation.git
git clone https://github.com/CHOI-510/cobot_camera.git
git clone https://github.com/ahnisinc/cobot_rg2.git
```

공식 `doosan-robot2`도 별도로 받아 둔 경우, 팀 가이드에 따라 공식 복사본에 `COLCON_IGNORE`를 두고 `cobot_rg2/doosan-robot2` 쪽을 사용합니다. 같은 이름의 ROS 패키지가 두 번 빌드되지 않도록 확인합니다. 수업용 샘플과 드라이버는 제출 ZIP에서 제외하되 실행 PC에는 별도 설치해야 합니다.

```bash
cd ~/ws_work
colcon list --base-paths src | awk '{print $1}' | sort | uniq -d
# 중복 출력이 없어야 함
# 신규 rosdep 환경에서는 sudo rosdep init 을 최초 1회 실행
rosdep update
rosdep install --from-paths src/work_project src/m0609-rg2-simulation src/cobot_camera src/cobot_rg2 \
  --ignore-src --rosdistro jazzy --skip-keys ament_python -y
colcon --log-base log_toolmate build --base-paths src \
  --build-base build_toolmate --install-base install_toolmate --symlink-install \
  --packages-up-to work_bringup cobot_camera dsr_common2 dsr_hardware2
source install_toolmate/setup.bash
```

### 6-3. Python 의존성 및 모델

루트 [requirements.txt](requirements.txt)는 ROS 의존성 외 Python 라이브러리를 정의합니다. ROS와 AI의 NumPy/OpenCV ABI 충돌을 피하도록 파트별 Python 환경을 권장합니다. 시스템 Python을 강제로 덮어쓰지 않습니다.

```bash
/usr/bin/python3 -m venv --system-site-packages ~/.venvs/toolmate-deps
~/.venvs/toolmate-deps/bin/python -m pip install -r ~/ws_work/src/work_project/requirements.txt
```

위 환경은 의존성 준비 예시이며 실제 노드가 사용하는 Python과 일치시켜야 합니다. 조립 GPU 런타임, 비전, 손 인식의 구체적인 환경은 각 README를 따릅니다.

| 항목 | 경로·문서 |
|---|---|
| 공구 YOLO | `work_models/tool_best.pt` |
| 걸기 YOLO | `work_models/hang_best.pt` (`ring`, `pin`) |
| 조립 SmolVLM2 | `work_models/smolvlm2_v2/` (adapter 설정 및 가중치) |
| 조립 YOLO 선택 | [조립 README](work_assembly/README.md) |
| MediaPipe | `~/models/hand_landmarker.task`, `~/.venvs/toolmate-hand/bin/python` ([설치](work_hand/README.md)) |
| 강화학습 보정 | [RL 모델 README](work_robot/work_robot/rl_models/README.md) |
| API 키 | [.env.example](.env.example) 참고, 실제 키는 로컬 환경에만 보관 |

가중치는 Git에서 제외한 파일이 있으므로 팀 제공 모델 파일을 별도로 준비합니다. 공용 런치의 기본 모델 경로는 `~/ws_work/src/work_project/work_models/`입니다. TensorRT engine은 생성 환경과 호환성이 필요하므로 제출용 `.pt` 원본을 함께 준비합니다. SmolVLM2의 어댑터와 필요한 베이스 모델 정보도 포함합니다.

### 6-4. 웹·DB

[작업자 웹 README](work_ui/README.md), [Next.js](work_ui/my-next-app/README.md), [FastAPI](work_ui/fast_api/README.md), [DB README](work_database/README.md)에 따라 Node.js/npm, uv 및 환경 변수와 DB 연결을 준비합니다. 실제 API 키와 MongoDB 인증정보는 공개 저장소 및 제출 ZIP에 포함하지 않습니다.

<a id="run"></a>
## 7. 🚀 실행 순서 (How to Run)

### 7-1. 공통 터미널 설정

```bash
cd ~/ws_work
source /opt/ros/jazzy/setup.bash
# 신규 분리 빌드: install_toolmate, 기존 공용 빌드: install 중 하나만 source
source install_toolmate/setup.bash
export ROS_DOMAIN_ID=50
ros2 pkg prefix work_bringup
```

팀의 DDS 설정과 ROS_DOMAIN_ID를 맞추고 여러 PC를 사용할 때는 시계도 동기화합니다. 동일 파트를 두 PC에서 중복 실행하지 않습니다.

### 7-2. 장비 없는 Fake 실행 (먼저 권장)

```bash
ros2 launch work_bringup system.launch.py mode:=fake robot:=false bringup:=false moveit:=false camera_mode:=topic handoff:=true gui:=true
```

새 터미널에서 같은 환경을 source한 후:

```bash
ros2 run work_control cli status
ros2 run work_control cli request 드라이버
ros2 run work_control cli start
ros2 run work_control cli say 망치 줘
ros2 run work_control cli --help
```

Fake는 실제 카메라·모델·로봇 성능을 검증하지 않습니다. 동일 인터페이스의 정상/실패 흐름을 확인하는 용도입니다.

### 7-3. 실물 통합 실행 (공용 노트북)

장비 연결, TCP·툴, 캘리브레이션, 모델 경로, 작업공간 및 물리 안전 조건을 담당자와 점검합니다. 실제 사람과의 직접 전달은 별도 위험성 평가 및 감독 하에만 검증합니다.

```bash
cd ~/ws_work
source /opt/ros/jazzy/setup.bash
source install/setup.bash  # 기존 공용 노트북 기준
ros2 launch work_bringup shared_laptop.launch.py --show-args
# 실제 장비 연결: 초기 점검만 할 때는 직접 전달 비활성화 (FETCH는 HOLD)
ros2 launch work_bringup shared_laptop.launch.py handoff:=false
# 안전 점검 및 감독 준비 완료 후 기존 런치를 종료하고 직접 전달 모드로 재실행
# ros2 launch work_bringup shared_laptop.launch.py
```

기본 설정에는 트레이 전달 자세와 전달 칸 설정이 없습니다. `handoff:=false`에서는 FETCH가 파지 전에 HOLD합니다. 구형 PickPlace 전달은 별도의 사용자 설정에 명시적으로 전달 자세와 칸을 추가한 경우에만 호환 지원합니다.

공용 런치 기본값은 `mode:=real`, `camera_mode:=real`, `handoff:=true`, `handoff_hand:=true`, `rl_samples:=2`, `rl_hang:=direct`, `rl_handoff:=direct`입니다. **direct 보정 기본 설정을 학습 정책 실행으로 해석하지 않습니다.** `qtable`/`ppo`는 선택 가능한 정책 경로입니다. 재측정·보정을 끄는 비교 설정은 `rl_samples:=1 rl_hang:=none rl_handoff:=none`입니다.

별도의 수업 bringup이나 RG2 드라이버가 같은 장치를 점유하지 않도록 합니다. MoveIt은 계획 전용으로 동작하고 실제 이동은 두산 API로 실행합니다. 설정상 PTP 계획 실패 시 미검증 OMPL 경로를 자동 실행하지 않습니다.

### 7-4. 웹 API 및 화면 (별도 터미널)

```bash
cd ~/ws_work/src/work_project/work_ui/fast_api/src/fast_api
uv run fastapi dev
```

```bash
cd ~/ws_work/src/work_project/work_ui/my-next-app
npm run dev
```

포트·환경 변수·영상 전송 옵션은 [웹 README](work_ui/README.md)를 따릅니다. rosbridge 기본 포트는 9090입니다.

### 7-5. 파트별 실행 / 주요 런치 인자

| 목적 | 실행 또는 인자 |
|---|---|
| 전체 인자 확인 | `ros2 launch work_bringup system.launch.py --show-args` |
| 실제 비전 + Fake 나머지 | `vision:=true camera_mode:=udp tool_model:=/절대경로/tool_best.pt` |
| 실제 사진·조립 모델 | `vision:=true assembly:=true camera_mode:=topic` (모델·Python 지정 필요) |
| 두산 에뮬레이터 | `robot:=true robot_mode:=virtual` |
| RViz 계획 모델 | `ros2 launch work_bringup moveit.launch.py rviz:=true` |
| 다른 PC 파트 사용 | `mode:=real robot:=false camera_mode:=topic` |

위 인자 예시는 `ros2 launch work_bringup system.launch.py` 뒤에 붙입니다. **실제 로봇 + Fake 비전에서는 PickPlace를 보내지 않습니다.** 실제 로봇의 MoveTo는 물리 장비를 움직입니다.

종료 전에는 STOP을 요청하고 실제 로봇이 멈춘 것을 확인한 후 런치를 종료합니다. Ctrl-C 자체를 안전 정지로 간주하지 않습니다.

<a id="camera"></a>
## 8. 📷 카메라 공유 및 작업공간

![카메라 공유 구조](docs/readme_assets/camera.svg)

개발 과정에서 카메라 3대를 팀원들이 공유할 수 있도록 ROS Topic과 H.264 UDP 전송을 구성했습니다. 무선 네트워크의 영상 정체·드롭 문제를 완화하기 위해 Unicast를 사용했고, 개발 중 약 15 FPS 수준의 수신을 목표로 확보했습니다(환경별 차이 있음). 최종 통합은 USB 직접 연결 기반 real 모드를 사용합니다.

| 모드 | RGB | 손목 Depth | 용도 |
|---|---|---|---|
| real | O | O | 카메라 USB 연결 PC에서 `cobot_camera` 실행 |
| topic | O | O (발행·정렬 조건 충족 시) | 외부 ROS 영상 구독, raw/compressed |
| udp | O | X | H.264 컬러 공유, 개발용; 정밀 3D 작업은 제한 |

| 카메라 | 기본 컬러 Topic | 역할 |
|---|---|---|
| top_view | `/camera/top_view/image_raw` | 작업대 공구·손 접근 XY, homography |
| side_view | `/camera/side_view/image_raw` | 후크 ROI·점유·공구 종류 |
| robot_view | `/camera/robot_view/image_raw` | 손목 정밀 파지, 걸기, 조립 확인 |
| robot_depth | `/camera/robot_depth/image_raw` | 정렬 Depth, camera_info 및 hand-eye 보정과 결합 |

UDP는 `udp.layout: rgb`, `udp.targets`에 수신 PC 주소와 시작 포트를 설정하고 `enable_udp:=true`로 실행합니다. 기본 포트 5000/5001/5002는 top/side/robot 순서입니다. real/topic 요청 후 프레임 대기는 0.2초, UDP는 2.5초 설정입니다. UDP 색상만으로는 손목 XYZ 측정을 대체할 수 없습니다.

```bash
sudo apt install python3-gi gir1.2-gst-plugins-base-1.0 gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good gstreamer1.0-libav
```

`topic`의 손목 depth에는 송신 측 `align_depth: true`가 필요합니다. 무선 compressed 컬러는 JPEG, depth는 거리값 보존 PNG를 사용합니다. 카메라 장치명은 `/dev/top_view`, `/dev/side_view`이며 [udev 규칙](work_bringup/udev/99-cobot-cameras.rules) 및 실제 장치와 일치시킵니다. 보정 파일과 조립 기준 사진 변경 후 빌드 설치본을 확인합니다.

### 작업공간 (BASE, mm)

![작업공간 설정 좌표](docs/readme_assets/workspace.svg)

| 구역 | 좌표 또는 치수 |
|---|---|
| 작업대 모델 | X -400~912, Y ±321 |
| 목표점 허용 범위 | X 150~890, Y -300~300, Z 20~650 |
| 타공판 앞면 | X 912 |
| 후크 H01/H02/H03/H04 | X 812, Z 500, Y 200/80/-40/-160 |
| 매트 | 515 × 515 |
| 매트 위 작업면 Z | 27.2 |
| 매트 중심 (BASE XY, 충돌 모델) | (487.06, 7.69) |
| 조립 관측 TCP | (409.15, -35.68, 185.77) |
| 작업자 구역 모델 | Y < -321 |

출처: `work_bringup/config/{robot,board,poses,cameras}.yaml`. 목표점 범위는 실제 경로 안전 보장을 의미하지 않습니다. 고정 카메라 장착 좌표가 없어 배치도에 임의의 실측 위치를 넣지 않았습니다. 현장 재티칭 및 캘리브레이션 확인이 필요합니다.

<a id="interfaces"></a>
## 9. 📡 패키지 구성과 인터페이스

```text
work_project/
├── work_interfaces/    # msg / srv / action
├── work_common/        # 공통 이름·타입·오류·노드 기반
├── work_control/       # 관제 FSM, scheduler, tasks, 관리자 GUI
├── work_vision/        # 공구·후크·고리/걸쇠·RGB-D 측정
├── work_hand/          # MediaPipe 손 위치 및 손바닥 마스크
├── work_robot/         # 모션·MoveIt·그리퍼·HandOff·RL 보정
├── work_assembly/      # 조립 판단 백엔드
├── work_voice/         # 명령 해석 및 안내
├── work_database/      # 작업 결과·이벤트 저장
├── work_ui/            # Next.js + FastAPI (COLCON_IGNORE)
├── work_fake/          # Fake 서비스와 Action
├── work_bringup/       # launch, 설정, URDF, udev
├── docs/               # 인터페이스·협업·실행 가이드·그림
├── CONTRIBUTING.md
└── requirements.txt
```

<details open>
<summary><b>주요 Service / Action</b></summary>

| 이름 | 타입 | 책임 |
|---|---|---|
| `/work/job_command` | JobCommand (Service) | 공통 명령 접수 |
| `/work/emergency_stop` | EmergencyStop (Service) | 정지 요청 |
| `/work/voice/parse_command` | ParseCommand (Service) | 문장 해석 |
| `/work/vision/locate_tools` | LocateTools (Service) | 파지 후보 |
| `/work/vision/inspect_board` | InspectBoard (Service) | 후크 점유·공구 상태 |
| `/work/vision/locate_hang` | LocateHang (Service) | 고리·걸쇠 위치 |
| `/work/vision/capture_image` | CaptureImage (Service) | 요청 이후 사진 |
| `/work/hand/locate` | LocateHand (Service) | 탑뷰 손 XY |
| `/work/vision/capture_hand_frame` | CaptureHandFrame (Service) | RGB-D 프레임·토큰 |
| `/work/hand/locate_palm_mask` | LocatePalmMask (Service) | 동일 프레임 손바닥 마스크 |
| `/work/vision/measure_hand_frame` | MeasureHandFrame (Service) | XYZ 표본 |
| `/work/vision/locate_hand_depth` | LocateHandDepth (Service) | 최종 손 XYZ 확정 |
| `/work/assembly/judge` | JudgeAssembly (Service) | 단계 완료 판정 |
| `/work/robot/move_to` | MoveTo (Action) | 이동 및 도착 자세 반환 |
| `/work/robot/pick_place` | PickPlace (Action) | 파지·이송·거치 |
| `/work/robot/handoff` | HandOff (Action) | 공구 직접 전달 |
| `/work/robot/recover` | RecoverRobot (Service) | 제한된 SAFE_OFF 복구 |

</details>

| Topic | 데이터 | 발행 → 구독 |
|---|---|---|
| `/work/control_status` | ControlStatus | 관제 → GUI·웹·음성 |
| `/work/announce` | String | 관제 → 안내 |
| `/work/text_result` | TextResult | 관제 → UI·음성 |
| `/work/robot/state` | RobotState (5Hz) | 로봇 → 관제 |
| `/work/control/heartbeat` | String (10Hz) | 관제 → 로봇 |
| `/work/task_result` | TaskResult | 관제 → DB |
| `/work/event_log` | LogEvent | 전체 → DB·GUI |

정확한 필드·QoS·오류 처리 계약은 [INTERFACES.md](docs/INTERFACES.md)와 [work_interfaces](work_interfaces/)를 기준으로 합니다. 설정은 [config README](work_bringup/config/README.md)를 참고합니다.

<a id="test"></a>
## 10. 🧪 검증, 트러블슈팅 및 한계

### 10-1. 단계별 검증

| 단계 | 검증 목적 |
|---|---|
| 단위 테스트 | 상태 전이, 좌표·입력 검증, 명령 계약 |
| Fake | 실제 장비 없이 정상·실패·정지 흐름 확인 |
| 혼합 실행 | 특정 카메라 또는 조립 모델 등 파트 단독 연결 |
| 에뮬레이터/시뮬레이션 | 모델, 관절 상태, 계획 및 학습 실험 |
| 실제 장비 | 파지·전달·거치, 센서 보정, 통합 시나리오 확인 |

```bash
cd ~/ws_work/src/work_project
# 작업공간 install/setup.bash 또는 install_toolmate/setup.bash source 후
PYTHONPATH=work_common:work_control:work_vision:work_assembly:work_voice:work_robot:work_database:work_fake:$PYTHONPATH \
  python3 -m pytest -q work_*/test
```

웹 테스트는 Next.js/FastAPI README를 참고합니다. 아래는 Fake 실패 재현 절차입니다.

```bash
ros2 launch work_bringup system.launch.py scenario:=camera_down
# 다른 터미널: 카메라 복구를 가정
ros2 param set /work_fake_world scenario normal
ros2 run work_control cli resume
```

### 10-2. 주요 개선 사례

| 문제 | 개선 방식 |
|---|---|
| 무선 ROS 영상 프레임 정체 | H.264 UDP Unicast 공유와 최종 USB 직접 연결 |
| 손목 깊이와 RGB 불일치 | 정렬 Depth, 같은 프레임 토큰·마스크 및 좌표 검증 |
| 비전 오차·후크 위치 불일치 | 손목 재측정, 고정 후크 기준과 측정값 비교 |
| ROS/AI Python 의존성 충돌 | 전용 Python 런타임과 환경 분리 |
| 두산 드라이버 중복 | colcon 패키지 중복 제거 및 동일 서비스 네임스페이스 사용 |
| 실물 접근 전 계획 문제 | M0609+RG2+카메라 모델, 충돌 장면 및 MoveIt 계획 연동 |
| 동시 개발 코드 충돌 | 공통 인터페이스, 기능 브랜치, PR 검토, Fake 회귀 검증 |

### 10-3. 적용 범위와 후속 과제

현재 프로젝트는 조립 안내 및 공구 보조 시제품입니다. 실물 반복 성공률, AI 일반화 성능, 사람과 로봇의 안전 거리·힘, 교육시간 및 경제성 절감 효과는 별도의 반복 시험과 평가가 필요합니다. Fake 통과를 실물 작업 성공으로 해석하지 않습니다. 강화학습·VLA 실험과 실제 기본 보정 경로는 구분하며, 실제 실행 옵션과 정책 파일에 따라 검증합니다.

<a id="team"></a>
## 11. 👥 팀 구성과 문서

| 역할 | 담당 | 주요 업무 | 참여 패키지 |
|---|---|---|---|
| 관제·통합 (팀장) | 최은정 | 시스템 설계, 관제·GUI, 공통 개발 환경, 통합·검증 | `work_control`, `work_interfaces`, `work_common`, `work_bringup`, `work_fake`, `work_database` |
| 로봇 제어 | 송현석 | 로봇·그리퍼, MoveIt, 파지·전달·거치 | `work_robot` |
| 강화학습·VLM | 정수현 | MuJoCo 학습, 로봇 보정 정책, 조립 모델 학습·판정 | `work_assembly`, `work_robot` |
| DB·웹 UI·음성 | 이승재 | AI 모델 학습·검증, 웹·FastAPI, 음성·DB, 손 인식 연동 | `work_database`, `work_ui`, `work_voice`, `work_hand` |
| 비전·3D 인식 | 김창균 | 학습 데이터 구축, 공구·거치 모델 학습 및 검증, 카메라 보정·RGB-D·손 위치 | `work_vision`, `work_hand` |

참여 패키지는 독점 소유권이 아닌 공동 개발 범위입니다. 팀원 5인이 기능별 병렬 개발과 PR 기반 통합·검증에 참여했습니다.

| 문서 | 내용 |
|---|---|
| [CONTRIBUTING.md](CONTRIBUTING.md) | 브랜치·PR 및 협업 규칙 |
| [docs/MERGE.md](docs/MERGE.md) | 파트 통합 절차 |
| [docs/INTERFACES.md](docs/INTERFACES.md) | 시스템 계약 및 상태·통신 규격 |
| [docs/environment_set.md](docs/environment_set.md) | 신규 PC 설치·빌드 및 GPU 환경 |
| [docs/UI_HANDOFF.md](docs/UI_HANDOFF.md) | UI 및 손 전달 관련 계약 |
| [관제](work_control/README.md) · [로봇](work_robot/README.md) · [비전](work_vision/README.md) | 파트별 구현 및 시험 |
| [조립](work_assembly/README.md) · [손](work_hand/README.md) | 모델 및 인식 구성 |
| [웹](work_ui/README.md) · [DB](work_database/README.md) | 운영 화면·기록 연동 |
| [설정](work_bringup/config/README.md) | 셀 좌표 및 모델·카메라·로봇 설정 |

### 관련 개발 저장소

| 저장소 | 활용 |
|---|---|
| [협동-1 프로젝트](https://github.com/CHOI-510/rokey10_b1_1st_project) | ROS 2 관제 및 통합 구조 경험 |
| [협동-2 코어 프로젝트](https://github.com/CHOI-510/rokey10_b1_2nd_core) | 조립 보조 초기 프로토타입과 인터페이스 검증 |
| [M0609-RG2 Simulation](https://github.com/CHOI-510/m0609-rg2-simulation) | URDF·MoveIt·Gazebo·MuJoCo 개발 자산 |
| [cobot_camera](https://github.com/CHOI-510/cobot_camera) | 카메라 3대 공유 및 RGB-D 전송 |

### 제출 산출물 확인

- 프로젝트 소스 ZIP: 새로 개발한 소스, 설정, API 스크립트, README 및 그림, 실제 사용 모델 가중치 포함.
- `build/`, `install/`, `log/` 및 별도 이름의 빌드 산출물, 가상환경, `node_modules`, 외부 두산 드라이버 및 수업 샘플 제외.
- 공개 Git 저장소에 미포함한 모델은 제출 ZIP에 별도 복사. API 키·DB 비밀번호·개인 영상은 제외.
- 결과보고서 PDF에 초기 객체 배치 사진 및 사용 객체별 사진·설명을 포함하고 시연 영상은 별도 제출.

---
**ToolMate | ROKEY 10기 B-1 | 협동-2 프로젝트**
