# 작업자 UI 넘김 문서 v0.2 (2026-12-01)

> v0.2: 연결 구조를 1차와 같은 **FastAPI 경유**로 바꿈 (v0.1 은 브라우저 → rosbridge 직접이었음).

작업자 웹 화면(work_ui) 담당에게 넘기는 문서다. **연동 규칙의 원본은 `work_ui/README.md`** 이고, 이 문서는 그 README 에 목업(PC B안 + 모바일)을 맞춰 보고 **빠진 것과 새로 정할 것**만 적는다.

- 목업: https://claude.ai/artifact/BTCF5T3T3JnNAPmTGyxB2D (PC B안, 모바일)
- 기준 저장소: `CHOI-510/rokey10_b1_2nd_project` main (2026-12-01)

---

## 1. 목업 영역 → 데이터 (PC B안 기준)

| 목업 영역 | 쓸 값 | 지금 저장소 | 할 일 |
|---|---|---|---|
| 상단 상태 배지 | `state`, `hold_reason`, `mode` | ✅ 있음 | 색은 README 기준으로 (아래 4장) |
| 날짜·시간 | 브라우저 시계 | ✅ | - |
| 로봇·비전·음성 연결 점 | `parts_missing`, `preflight` | ✅ 있음 | 선택 |
| STOP | `/work/emergency_stop` | ✅ 있음 | README 안전 규칙 2개 그대로 |
| 음성 바: 인식한 문장 | - | ❌ 없음 | **3-B** |
| 음성 바: 듣는 중 | - | ❌ 없음 | **3-B** (선택) |
| 큰 카메라 + 작은 카메라 2개 | 카메라 영상 3개 | ❌ 웹에 안 열려 있음 | **3-A** |
| 큰 화면에 띄울 카메라 | - | ❌ 없음 | **3-A** `camera_focus` |
| 지금 하는 일 (작업 이름) | `current_job.kind`, `item_id` | ✅ 있음 | - |
| 지금 하는 일 (찾기→집기→놓기 진행) | - | ❌ JobInfo 에 단계 없음 | **3-C** |
| 다음 순서 (대기열) | `queue[]` | ✅ 있음 | 보기만 |
| "정리를 뒤로 미뤘어요" 한 줄 | `last_announce` | ✅ 사실상 있음 | 관제가 이미 "…하던 것 끝나고 할게요" 를 말함. 별도 필드 안 만듦 |
| 조립 단계 1/2/3 | `session`, `step`, `total_steps`, `step_id` | ✅ 있음 | - |
| 단계 안내 문구·필요 공구 | recipe.yaml `guide`, `tools` | ❌ 웹이 yaml 을 못 읽음 | **3-D** |
| 단계 그림 | - | ❌ | **3-D** 파일 이름 규칙 |
| 공구 이름(한글) | tools.yaml `names_ko[0]` | ❌ 웹이 yaml 을 못 읽음 | **3-E** |
| AI 안내 | `/work/announce`, `last_announce` | ✅ 있음 | - |
| [다 했어] | `DONE` | ✅ 있음 | `allowed_commands` 로 켜고 끔 |
| [관리자 호출] | - | ❌ 명령 없음 | **3-F 결정 필요** |

---

## 2. 이미 있는 것 (README 그대로 따르면 됨)

- 연결: **1차 `box_ui` 와 같은 구조.** 브라우저 → API 서버(FastAPI) → rosbridge(`ws://localhost:9090`) → 관제. 기록도 같은 API 서버 → MongoDB. 브라우저는 rosbridge·MongoDB 에 직접 붙지 않는다.
- 상태: 관제의 `/work/control_status` (`ControlStatus`, 0.5초마다) 하나를 API 서버가 들고 있다가 `GET /api/status` 로 준다 (+ `age_s`, `announce.seq`). 브라우저는 0.5초마다 (또는 SSE).
- 명령: `POST /api/command` `{command, item_id, text}` → 서버가 `source:'ui'` 로 `/work/job_command` 호출. 버튼은 **`allowed_commands` 에 있을 때만** 켠다.
- 정지: `POST /api/stop` 따로. 서버가 `/work/emergency_stop` 을 바로 부른다.
- 안전: `age_s` 2초 초과 또는 API 서버 응답 2초 없음 → "연결 끊김" + STOP 외 버튼 끄기 / STOP 응답 2초 없으면 물리 비상정지 경고. STOP 은 언제나 켜 둔다.
- 기록: `task_results`, `event_logs` 컬렉션. `MONGO_URI` 는 API 서버에만.

1차와 다른 점은 세 가지뿐이다: 상태 폴링 1초 → **0.5초**(또는 SSE), 연결 끊김을 HTTP 성공이 아니라 **`age_s`(관제 상태가 얼마나 오래됐나)** 로 판단, 안내 문장 중복을 막는 **`announce.seq`**. 자세한 엔드포인트와 코드 예는 `work_ui/README.md`.

---

## 3. 새로 정할 것 (관제 담당이 저장소에 반영)

원칙: 화면에 필요한 값은 **전부 관제가 `ControlStatus` 에 실어 준다.** 웹이 yaml·다른 노드를 직접 읽지 않게 한다.

### 3-A. 카메라 영상 (작업자 화면에 넣기로 함)
README 에는 "카메라 영상 = 관제 모니터용"으로 되어 있다. B안을 쓰려면 바꿔야 한다.

- **영상:** `web_video_server` 를 launch 에 옵션으로 추가 (`web_video:=true`, 포트 8080).
  웹은 `<img src="http://<관제 PC>:8080/stream?topic=/camera/robot_view/image_raw&type=mjpeg&quality=50">` 로 띄운다.
  rosbridge·API 서버로 영상을 받지 않는다 (무겁고 상태·STOP 까지 느려진다). 영상만 브라우저가 web_video_server 에 직접 붙는다.
- **열어 둘 토픽 3개:** `/camera/top_view/image_raw`, `/camera/side_view/image_raw`, `/camera/robot_view/image_raw` (cameras.yaml 의 color).
  web_video_server 도 로그인이 없으므로 rosbridge 와 같이 **시연 네트워크 안에서만**.
- **`ControlStatus.camera_focus` 추가** (`string`, `top` / `side` / `robot`): 큰 화면에 띄울 카메라. 관제가 정한다.
  | 상황 | camera_focus |
  |---|---|
  | FETCH·STOW 중 (공구 집기·놓기) | `robot` |
  | TIDY 중 (타공판에 걸기) | `side` |
  | WAIT_WORKER (작업자 조립 차례) | `top` |
  | 그 외 | `top` |
  작업자가 작은 화면을 누르면 화면 안에서만 바꾸고, 다음 작업이 시작되면 다시 `camera_focus` 를 따른다.
- 영상이 안 오면 그 칸에 "신호 없음" (admin_gui 와 같은 문구).

### 3-B. 음성 상태
지금 voice_node 는 들은 문장을 `JobCommand(TEXT, source='voice')` 로 관제에 보내기만 한다. 화면에 보일 값이 없다.

- **1단계 (voice 수정 없음, 권장):** 관제가 `source='voice'` 의 TEXT 를 받을 때 기록해서 `ControlStatus` 에 싣는다.
  - `last_heard` (`string`): 들은 문장
  - `last_heard_result` (`string`): `ACCEPTED` / `REJECTED` / `ASKING` (되묻는 중) / `PARSING`
  - `last_heard_stamp` (`builtin_interfaces/Time`): 화면이 일정 시간(예: 8초) 지나면 흐리게
- **2단계 (선택):** "듣는 중" 표시. voice 가 `/work/voice/state` (`std_msgs/String`: `IDLE` / `LISTENING` / `OFF`) 를 내보내고, 관제가 받아 `voice_state` 로 싣는다 (노드끼리 직접 연결 금지 → 관제 경유). 웹 허용 목록은 바꾸지 않는다.

### 3-C. 지금 하는 일의 세부 단계
로봇 Action feedback 에 이미 `stage`·`progress` 가 온다 (`tasks/base.py` 에서 로그로만 씀). 이걸 `JobInfo` 에 싣는다.

- **`JobInfo.stage` (`string`), `JobInfo.progress` (`uint8`, 0~100) 추가.** RUNNING 인 작업만 채운다.
- 화면에 보일 이름은 웹이 바꾼다: `APPROACH`→다가가기, `GRASP`→집기, `LIFT`→들기, `HANG`→걸기, `PLACE`→놓기, `RELEASE`→놓기, `RETREAT`→돌아가기. 비전 단계는 관제가 `LOCATE`(찾기)로 채운다.
- 목업의 3칸 진행 표시(찾기→집기→놓기)는 이 값으로 그린다. 못 맞추면 진행 표시 없이 `stage` 이름만 보여도 된다.

### 3-D. 조립 안내 내용
웹은 recipe.yaml 을 못 읽는다. 관제는 이미 `session.guide(recipe)` 로 문구를 만든다.

- **`ControlStatus.step_guide` (`string`), `step_tools` (`string[]`, tools.yaml 키) 추가.** 조립 중이 아니면 빈 값.
- **그림:** 웹 프로젝트의 `public/recipe/<step_id>.png` (예: `step1.png`, `start.png`). 파일이 없으면 그림 칸을 빈 자리표시로. recipe 를 바꾸면 그림도 같은 id 로 넣는다.

### 3-E. 공구 한글 이름
README 는 "`names_ko[0]` 을 보여라"라고 하지만 웹은 tools.yaml 을 못 읽는다.

- **`ToolState.name_ko` (`string`) 추가** — 관제가 tools.yaml `names_ko[0]` 을 넣는다. `queue`·`current_job` 의 `item_id` 는 `tools[]` 에서 찾아 이름을 쓴다.
- 지금 공구 5종: `screwdriver` 드라이버, `hammer` 망치, `wrench` 몽키, `spanner` 스패너, `cutter` 커터.

### 3-F. [관리자 호출] 버튼 — 결정 필요
`JobCommand` 에 해당 명령이 없다. 둘 중 하나:
1. **빼기:** 작업자 화면에서 제거. 시연 인원이 옆에 있으면 충분.
2. **`CALL_ADMIN` 추가:** 관제가 admin_gui 에 알림을 띄우고 "관리자를 불렀어요" 를 announce. 로봇 동작에는 영향 없음, `allowed_commands` 에 항상 포함.

### 3-G. README
- FastAPI 구조, 화면 나눔(카메라·대기열 보기), 안전 규칙, 코드 예는 **2026-12-01 반영함**.
- 남은 것: 3-A~3-E 필드를 work_interfaces 에 넣을 때 "보여 줄 것" 표에 추가, web_video_server 를 launch 에 넣을 때 실행 방법 추가.

### 추가 필드 한눈에

```
# ControlStatus.msg 에 추가
string camera_focus           # top / side / robot
string last_heard             # 음성으로 들은 마지막 문장
string last_heard_result      # ACCEPTED / REJECTED / ASKING / PARSING
builtin_interfaces/Time last_heard_stamp
string voice_state            # (선택) IDLE / LISTENING / OFF, 모르면 ''
string step_guide             # 지금 단계 안내 문구 (recipe.yaml guide)
string[] step_tools           # 지금 단계 공구 (tools.yaml 키)

# JobInfo.msg 에 추가
string stage                  # RUNNING 일 때만. LOCATE / APPROACH / GRASP / LIFT / HANG / PLACE / RELEASE / RETREAT
uint8 progress                # 0~100

# ToolState.msg 에 추가
string name_ko                # tools.yaml names_ko[0]

# JobCommand.srv command 에 (3-F 에서 2번을 고르면)
CALL_ADMIN
```
work_interfaces 를 바꾸므로 **관제 담당만 수정**하고, 바꾼 뒤 팀 전원 다시 빌드한다. work_fake 도 같은 필드를 채워야 화면을 fake 로 시험할 수 있다.

---

## 4. 목업에서 UI 담당이 바꿀 것

목업은 "작업 중" 한 장면만 그린 초안이다. 실제 화면에는 아래가 더 필요하다.

1. **상태 색은 README 기준:** CHECKING `#7F77DD`, READY `#1D9E75`, BUSY `#378ADD`, WAIT_WORKER `#BA7517`, STOPPED `#E24B4A`. (목업은 BUSY 를 주황으로 그렸음 → 파랑으로)
2. **버튼 영역:** 목업에는 [다 했어]만 있다. `allowed_commands` 에 따라 **조립 시작 / 조립 그만 / 공구 요청(5종) / 요청 취소 / 정리 / 다음 안내 / 재개** 가 켜지고 꺼져야 한다. 공구 요청은 공구 5개 버튼(`tools[].name_ko`, 위치가 `SLOT` 일 때만 강조)으로.
3. **되묻기:** `confirm_question` 이 있으면 화면 가운데에 질문 + [네] [아니요].
4. **STOPPED 화면:** `hold_reason` 을 크게, `resume_ready` 면 [재개]. `robot_safety` 가 `NORMAL` 이 아니면 빨갛게 "펜던트 비상정지".
5. **CHECKING 화면:** "준비 중이에요" + `preflight` 중 FAIL 항목만.
6. **연결 끊김:** "관제 연결 끊김 (보이는 상태는 옛날 값)" 배너, STOP 외 버튼 끄기.
7. **fake 표시:** `mode == 'fake'` 면 구석에 FAKE.
8. **모바일:** 카메라는 탭(`camera_focus` 탭이 기본 선택), STOP 은 항상 화면 위에 고정.

---

## 5. 순서와 담당

| 순서 | 할 일 | 담당 |
|---|---|---|
| 1 | 3-F 결정 (관리자 호출 빼기 / 넣기) | 관제 + 팀 |
| 2 | 3장 필드를 work_interfaces 에 추가, 관제·fake 가 채우기, README 3-G 반영 | 관제 |
| 3 | web_video_server launch 옵션 추가 | 관제 |
| 4 | 그동안 1차 `robot-api` 를 옮겨 `/api/status`·`/api/command`·`/api/stop` + 지금 필드로 화면 뼈대 + 안전 규칙 2개 + 버튼 영역 | UI |
| 5 | 추가 필드 반영 (카메라, 음성, 단계 진행, 조립 안내) | UI |
| 6 | MongoDB 저장 (`storage_template.py`) + 조회 API | DB |
| 7 | README "PR 전에 확인할 것" 전부 + 카메라 3개 신호 없음 확인 | UI |

4번은 2번을 기다리지 않아도 된다. 지금 있는 필드만으로 상태·버튼·STOP·조립 단계·대기열·안내 문구가 다 나온다.
