# work_ui — 작업자 웹 화면

작업자가 보는 웹 화면(태블릿·브라우저)과 그 뒤의 API 서버를 두는 폴더다. **ROS 패키지가 아니다** (`COLCON_IGNORE` 로 colcon 빌드에서 빠짐).

> **지금 상태 (화면 모양만):** 웹의 STOP·재시작·`작업 완료`·`관리자 호출` 버튼과 음성 인식 결과는 **아직 관제에 연결되지 않았다** (화면 안에서만 바뀜).
> 하단 **로키와 대화**(GPT-4o, Next.js `/api/chat`)는 최신 손 검출 결과를 참고해 답을 글로 보여 주며 로봇 명령을 보내지 않는다 ([my-next-app/README.md](my-next-app/README.md)).
> FastAPI에는 카메라·헬스·손 검출 결과 경로가 있고, 아래 `/api/command`·`/api/stop`·상태 구독은 연결할 때 만들 설계다.
> **연결 전까지 실물 시연의 정지는 관제 모니터(`admin_gui.py`)의 STOP 또는 펜던트 비상정지**로 한다.
1차 프로젝트의 `box_ui` 와 같은 구조다 (웹 화면 `robot-ui` + FastAPI `robot-api`). 관제 모니터(관리자 화면)는 따로 있고 파이썬이다 (`work_control/admin_gui.py`).

```
                 상태·명령·정지·기록 (HTTP)                 rosbridge WebSocket (ws://localhost:9090)
브라우저 ────────────────────────▶ API 서버 (FastAPI) ─────────────────────────▶ rosbridge ──▶ 관제 (work_control)
   │                                    │                                         (launch 가 같이 띄움)
   │                                    └──── MongoDB ◀── db_node (work_database) ◀── 관제
   │
   └──── 카메라 영상 (HTTP JPEG) ──▶ Next.js 프록시 ──▶ FastAPI ──▶ rosbridge ──▶ 기존 ROS 카메라 토픽
```

- 유선 직접 UDP/무선 ROS 토픽 자동 선택과 카메라 공유 실행 절차: [fast_api/README.md](fast_api/README.md). 기존 관제 launch를 사용하며 기본 `topic` 모드는 관제가 허용하는 `/camera/.../compressed` 영상을 공유한다.
- **브라우저는 API 서버하고만 이야기한다.** ROS(rosbridge)와 MongoDB 에 직접 붙지 않는다. API 서버가 rosbridge 로 관제와 이야기하고, DB 를 읽어 준다.
- **API 서버는 관제하고만 이야기한다.** 로봇·비전·음성을 부르지 않는다 (rosbridge 에서도 막혀 있다, 아래 "rosbridge 에 열려 있는 것").
- **API 서버는 관제 상태를 그대로 전달만 한다.** 상태를 고치거나 스스로 판단하지 않는다. 명령의 `source` 는 서버가 `'ui'` 로 고정한다.
- **화면은 상태를 스스로 정하지 않는다.** 버튼을 눌렀다고 화면을 먼저 바꾸지 말고, 다음에 오는 상태를 그대로 보여 준다.
- **STOP 은 다른 요청 뒤에 줄 서지 않게** 따로 엔드포인트를 두고 바로 rosbridge 서비스를 부른다. API 서버가 죽으면 웹 STOP 도 안 되므로, 아래 안전 규칙 2 의 경고(물리 비상정지)가 꼭 떠야 한다.

## 관제 모니터와 나누는 일

| | 작업자 화면 (여기, 웹) | 관제 모니터 (`admin_gui.py`, 파이썬) |
|---|---|---|
| 누가 보나 | 작업자 (작업대 옆 태블릿·PC) | 관제·통합 담당 (개발·시연 운영) |
| 보여 줄 것 | 지금 상태, 조립 단계·안내, 대기열(보기만), 카메라 3개(큰 화면 1 + 작은 화면 2), 안내 문구, 멈춘 이유, 버튼, 작업 기록 | 큐 전체, 공구·후크 상태, 시작 점검 항목, 카메라 영상, 로그 |
| 명령 `source` | `ui` (API 서버가 고정) | `admin` |
| 할 수 없는 것 | `CONFIRM_STEP` (판단 없이 단계 통과), 대기열 순서 바꾸기 | - |
| 켜기 | `rosbridge:=true` (기본) + API 서버 + 웹 서버 | `gui:=true` (기본) |

## 실행
```bash
sudo apt install ros-jazzy-rosbridge-suite                 # 한 번만
ros2 launch work_bringup system.launch.py                  # rosbridge 9090 이 같이 뜬다 (fake 모드)
ros2 launch work_bringup system.launch.py rosbridge_port:=9191   # 포트 바꾸기 / rosbridge:=false 로 끄기
```
- rosbridge 가 설치돼 있지 않으면 launch 가 알리고 나머지는 그대로 띄운다.
- API 서버(`robot-api`)와 웹 서버(`robot-ui`)는 따로 실행한다. 실행 방법·환경변수는 프로젝트를 만들면서 이 README 에 적는다.
- API 서버는 **관제 PC 에서** 실행한다 (rosbridge 에 `ws://localhost:9090` 으로 붙는다). Docker 로 띄우면 호스트의 9090 에 닿게 한다 (`network_mode: host` 등, 1차 `compose.yaml` 참고).
- 태블릿은 관제 PC 와 같은 네트워크에서 웹 서버·API 서버 포트로 붙는다. 방화벽에서 그 포트만 연다. **9090 은 밖에 열 필요가 없다.**
- 화면 시험에 좋은 fake 상황: `scenario:=judge_fail`(조립 실패 안내), `scenario:=pendant_estop`(펜던트 비상정지),
  `scenario:=camera_down`(시작 점검 실패로 멈춤). 전체 목록은 `work_fake/work_fake/fake_world.py` 맨 위.

## API 서버가 할 일 (FastAPI)
1차 `box_ui/robot-api` 와 같은 방식이다 (rosbridge 를 구독해 마지막 상태를 들고 있다가 HTTP 로 준다). 다른 점은 아래 굵은 글씨.

| 엔드포인트 | 하는 일 |
|---|---|
| `GET /api/status` | 마지막 `ControlStatus` + **`age_s`**(서버가 그 상태를 받은 지 몇 초) + **`announce`** `{seq, text}`. 브라우저는 **0.5초마다** 부른다 |
| `GET /api/status/stream` (권장, 선택) | 같은 내용을 SSE 로 바뀔 때마다 보냄. 있으면 폴링 대신 쓴다 (안내 자막이 늦지 않게) |
| `POST /api/command` | `{command, item_id, text}` → `/work/job_command` 를 `source:'ui'` 로 호출, 응답(`accepted`, `reply`, `job_id`, `reason`)을 그대로 돌려줌 |
| `POST /api/stop` | `/work/emergency_stop` `{source:'ui', reason:'button'}` 호출. **1.5초 안에 받은 `accepted` 를 그대로 돌려줌**, 못 받으면 `accepted:false` |
| `GET /api/results`, `GET /api/logs` | MongoDB `task_results`, `event_logs` 조회 (아래 "작업 기록") |
| `GET /health` | 서버 생존 + rosbridge 연결 여부 |

- **`age_s` 는 서버 시계로 잰다.** 태블릿과 관제 PC 시계가 달라도 되게, 브라우저가 `stamp` 를 자기 시계와 비교하지 않는다.
- **`announce.seq`:** `/work/announce` 를 받을 때마다 1 씩 올린다. 브라우저는 `seq` 가 바뀌었을 때만 새 자막으로 띄운다 (폴링으로 같은 문장을 여러 번 받아도 한 번만).
- rosbridge 연결이 끊기면 스스로 다시 붙는다. 다시 붙기 전까지 `age_s` 는 계속 커진다 (그래서 화면이 "연결 끊김"이 된다).
- CORS 는 웹 서버 주소만 허용한다.

### rosbridge 에 열려 있는 것
rosbridge 에는 로그인이 없다. 그래서 launch 가 **화면에 필요한 것만** 열어 둔다 (`system.launch.py` 의 `WEB_TOPICS`, `WEB_SERVICES`). 이제 여기에 붙는 건 API 서버뿐이다.

| 종류 | 이름 | 타입 | API 서버가 하는 일 |
|---|---|---|---|
| 토픽 | `/work/control_status` | `work_interfaces/msg/ControlStatus` | 구독. 0.5초마다 오는 관제 상태 |
| 토픽 | `/work/announce` | `std_msgs/msg/String` | 구독. 관제가 한 말 (자막) |
| 토픽 | `/work/text_result` | `work_interfaces/msg/TextResult` | 구독. TEXT 문장 해석 결과. `text_id`(= TEXT 응답 `job_id`)로 짝 맞춤. `result=UNRECOGNIZED` 면 일반 대화로 전환 |
| 토픽 | `/work/event_log` | `work_interfaces/msg/LogEvent` | 구독 (선택). 실시간 로그 |
| 서비스 | `/work/job_command` | `work_interfaces/srv/JobCommand` | 명령 (`source: 'ui'`) |
| 서비스 | `/work/emergency_stop` | `work_interfaces/srv/EmergencyStop` | 정지 (`source: 'ui'`) |

로봇 Action, 관제 신호(heartbeat), 비전, 노드 파라미터는 쓸 수 없다. 다른 것이 필요하면 관제 담당과 상의해서 목록에 넣는다.
9090 을 시연 네트워크에 열지 않으면 이 다섯 가지도 API 서버만 쓸 수 있다.

## 꼭 지킬 안전 규칙 두 개
관제 모니터와 같은 기준이다 (`work_common/work_common/ui_contract.py`). 값이나 문구를 바꾸면 거기도 같이 바꾼다.

1. **연결 끊김:** `GET /api/status` 의 **`age_s` 가 2초**(`STALE_S`)를 넘거나, API 서버에서 **2초 동안 응답을 못 받으면**
   "관제 연결 끊김 (보이는 상태는 옛날 값)"을 크게 띄우고 **STOP 을 뺀 버튼을 모두 끈다.** 다시 오면 평소대로.
   (API 서버는 살아 있는데 관제가 죽은 경우를 `age_s` 로 잡는다. HTTP 가 성공했다고 연결된 것이 아니다.)
2. **STOP 확인:** `POST /api/stop` 을 보냈는데 **2초**(`STOP_REPLY_S`) 안에 `accepted: true` 가 없거나, 보내지도 못했으면
   **"STOP 이 관제에 전달됐는지 확인하지 못했어요. 물리 비상정지를 누르세요!"**(`STOP_FAILED`) 를 빨갛게 띄운다.

그리고 **STOP 버튼은 언제나 눌리게 둔다** (`allowed_commands` 에 없어도, 연결이 끊겨도). 확인 창 없이 바로 보낸다.

## 보여 줄 것 (`ControlStatus`)
화면이 쓰는 실시간 값은 전부 이 메시지 하나에 있다 (`work_interfaces/msg/ControlStatus.msg`). rosbridge 는 필드 이름을 그대로 JSON 으로 주고, API 서버는 그대로 전달한다. 새로 추가할 필드(카메라·음성·단계 진행·조립 안내)는 `docs/UI_HANDOFF.md` 3장.

| 필드 | 뜻 | 화면 |
|---|---|---|
| `state` | `CHECKING` / `READY` / `BUSY` / `WAIT_WORKER` / `STOPPED` | 가장 크게, 색으로 (아래 표) |
| `hold_reason` | 멈춘 이유 (`STOPPED` 일 때) | `STOPPED` 면 크게. 예: "점검 실패 - board_check: side_view 영상 없음" |
| `resume_ready` | 지금 재개할 수 있는지 | 재개 버튼을 켤지 |
| `confirm_question` | 비어 있지 않으면 관제가 되묻는 중 | 질문 + 네 / 아니요 버튼 |
| `last_announce` | 관제가 마지막으로 한 말 (TTS 와 같은 문장) | 안내 문구. 소리를 못 들어도 보이게 |
| `session`, `step`, `total_steps`, `step_id` | 조립 중인지(`ASSEMBLY`), 몇 단계인지 | "2 / 3 단계" |
| `last_verdict`, `attempts` | 마지막 조립 판단(`PASS`/`FAIL`/`UNSURE`/`MANUAL`), 연속 실패 횟수 | 결과 표시 |
| `current_job`, `has_current_job`, `queue` | 지금 하는 일, 기다리는 일 (`kind`, `item_id`) | "드라이버 가져오는 중", 대기 목록 |
| `tools` | 공구별 위치 (`location`: `SLOT`/`HANDED`/`FLOOR`/`UNKNOWN`, `hook_id`) | 공구 요청 버튼, "트레이에 있음" 표시 |
| `allowed_commands` | 지금 받을 수 있는 명령 | **버튼 켜고 끄기의 유일한 기준** |
| `last_reason` | 마지막 명령을 거절·보류한 이유 | 작게 |
| `robot_safety` | 로봇 안전 상태. `NORMAL` 이 아니면 펜던트 비상정지 등 | `EMERGENCY_STOP` 등이면 빨갛게 크게 |
| `robot_motion`, `robot_grip`, `robot_origin` | 로봇 정지/동작, 그리퍼, FAKE/REAL | 작게 (선택) |
| `preflight_state`, `preflight` | 시작 점검 결과 (항목별 `level`: `OK`/`WARN`/`FAIL`, `detail`) | `FAIL` 항목만 보여 줘도 된다 |
| `mode` | `fake` / `real` | fake 면 구석에 표시 (시연 때 헷갈리지 않게) |
| `hooks`, `parts_missing` | 후크 상태, 응답 없는 노드 | 관제 모니터용. 안 써도 된다 |

| `state` | 뜻 | 화면 예 |
|---|---|---|
| `CHECKING` | 켜진 직후 시작 점검 중. 로봇은 움직이지 않음 | "준비 중이에요" (보라). STOP 만 켜짐 |
| `READY` | 명령을 기다림 | "무엇을 도와드릴까요?" (초록) |
| `BUSY` | 로봇이 일하는 중 (`current_job`) | "드라이버 가져오는 중" (파랑). 공구 요청은 큐에 들어감 |
| `WAIT_WORKER` | 조립 중, 작업자 차례 | "2단계: … 다 하면 '다 했어'" (주황). 다 했어 버튼 |
| `STOPPED` | 새 작업을 막음 | `hold_reason` 을 크게 (빨강). `resume_ready` 면 재개 버튼 |

관제 모니터와 색을 맞추려면: CHECKING `#7F77DD`, READY `#1D9E75`, BUSY `#378ADD`, WAIT_WORKER `#BA7517`, STOPPED `#E24B4A`.

## 버튼 → 명령
버튼은 `allowed_commands` 에 그 명령이 있을 때만 켠다. 화면이 따로 조건을 만들지 않는다.
모든 명령은 `POST /api/command` 에 `{command, item_id, text}` 로 보낸다 (`source` 는 API 서버가 `'ui'` 로 넣는다).

| 버튼 | `command` | `item_id` / `text` | 비고 |
|---|---|---|---|
| 조립 시작 | `START_ASSEMBLY` | | 조립 중이면 처음부터 다시 |
| 조립 그만 | `END_ASSEMBLY` | | 관제가 "조립을 그만하시겠어요?" 하고 되묻는다 → 네 / 아니요 버튼 (`confirm_question`). 네면 조립을 끝내고 정리 |
| 다 했어 | `DONE` | | 관제가 사진을 찍어 판단한다 |
| 다음 안내 | `NEXT_GUIDE` | | 지금 단계 안내를 다시 |
| 공구 요청 | `REQUEST_TOOL` | `item_id: 'hammer'` | **`tools.yaml` 의 키**(`tools[].tool_id`). 화면에 보일 이름은 `tools.yaml` 의 `names_ko[0]` |
| 요청 취소 | `CANCEL` | `item_id: 'hammer'` | 비우면 대기 중인 것 전부 |
| 정리 | `TIDY` | | 작업대 공구를 타공판에 정리 |
| 재개 | `RESUME` | | `resume_ready` 일 때만 켠다 |
| 다시 점검 | `PREFLIGHT` | | 로봇은 움직이지 않는다 (선택) |
| 네 / 아니요 | `YES` / `NO` | | `confirm_question` 이 있을 때 |
| 문장 입력 | `TEXT` | `text: '망치 줘'` | 음성과 같은 해석을 거친다 (선택) |
| **STOP** | `POST /api/stop` | | **언제나 켜 둔다** |

- 응답의 `accepted` 는 "받았다"는 뜻이지 "끝났다"는 뜻이 아니다. 결과는 다음 상태의 `last_reason`·`last_announce`·`queue` 로 본다.
  (`reply`: `queued` / `started` / `duplicate` / `rejected` / `done` / `parsing`)
- `CONFIRM_STEP` 은 관제 모니터 전용이다. 작업자 화면에 두지 않는다 (API 서버도 막고, 보내도 관제가 거절한다).

## 코드 예
구조만 보여 주는 예다. 1차 `robot-api/app/rosbridge.py`(websocket-client) 를 그대로 고쳐 써도 된다. 프레임워크와 디자인은 자유.

**API 서버 (FastAPI + roslibpy)**
```python
import threading, time
import roslibpy
from fastapi import FastAPI

ros = roslibpy.Ros(host='localhost', port=9090); ros.run()
lock = threading.Lock()
latest = {'status': None, 'at': 0.0, 'announce': {'seq': 0, 'text': ''}}

def on_status(msg):
    with lock: latest['status'], latest['at'] = msg, time.monotonic()
def on_announce(msg):
    with lock: latest['announce'] = {'seq': latest['announce']['seq'] + 1, 'text': msg['data']}

roslibpy.Topic(ros, '/work/control_status', 'work_interfaces/msg/ControlStatus').subscribe(on_status)
roslibpy.Topic(ros, '/work/announce', 'std_msgs/msg/String').subscribe(on_announce)
job_cmd = roslibpy.Service(ros, '/work/job_command', 'work_interfaces/srv/JobCommand')
estop = roslibpy.Service(ros, '/work/emergency_stop', 'work_interfaces/srv/EmergencyStop')

app = FastAPI()

@app.get('/api/status')
def status():
    with lock:
        age = time.monotonic() - latest['at'] if latest['at'] else None
        return {'status': latest['status'], 'age_s': age, 'announce': latest['announce']}

@app.post('/api/command')
def command(body: dict):
    if body.get('command') == 'CONFIRM_STEP':
        return {'accepted': False, 'reason': '작업자 화면에서는 쓸 수 없는 명령'}
    req = {'command': body.get('command', ''), 'item_id': body.get('item_id', ''),
           'source': 'ui', 'text': body.get('text', '')}
    return job_cmd.call(roslibpy.ServiceRequest(req), timeout=3)

@app.post('/api/stop')
def stop():
    try:
        res = estop.call(roslibpy.ServiceRequest({'source': 'ui', 'reason': 'button'}), timeout=1.5)
        return {'accepted': bool(res['accepted'])}
    except Exception:
        return {'accepted': False}
```

**브라우저**
```js
const API = process.env.NEXT_PUBLIC_ROBOT_API_URL;     // 예: http://<관제 PC>:8000
const STALE_S = 2, STOP_REPLY_MS = 2000;                // ui_contract.py 와 같은 값
const STOP_FAILED = 'STOP 이 관제에 전달됐는지 확인하지 못했어요. 물리 비상정지를 누르세요!';
let lastOkAt = 0, lastSeq = 0;

setInterval(async () => {                               // 0.5초마다 상태
  try {
    const r = await (await fetch(`${API}/api/status`, { cache: 'no-store', signal: AbortSignal.timeout(1500) })).json();
    lastOkAt = Date.now();
    if (r.age_s == null || r.age_s > STALE_S) return renderDisconnected();   // 규칙 1: 관제가 죽음
    render(r.status);
    if (r.announce.seq !== lastSeq) { lastSeq = r.announce.seq; showCaption(r.announce.text); }
  } catch { /* 아래에서 처리 */ }
  if (Date.now() - lastOkAt > STALE_S * 1000) renderDisconnected();          // 규칙 1: API 서버가 죽음
}, 500);

export async function command(cmd, itemId = '', text = '') {
  try {
    const res = await (await fetch(`${API}/api/command`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ command: cmd, item_id: itemId, text }) })).json();
    if (!res.accepted) showReason(res.reason);
  } catch (e) { showReason(`관제에 보내지 못함: ${e}`); }
}

export async function stop() {                          // 규칙 2: STOP 확인
  try {
    const res = await (await fetch(`${API}/api/stop`, { method: 'POST', signal: AbortSignal.timeout(STOP_REPLY_MS) })).json();
    if (!res.accepted) showAlarm(STOP_FAILED);
  } catch { showAlarm(STOP_FAILED); }
}
```
`work_interfaces` 를 빌드하고 `source install/setup.bash` 한 셸에서 launch 해야 rosbridge 가 이 메시지 타입을 안다.

## 작업 기록 (MongoDB)
지난 작업·로그는 DB 담당이 `work_database` 를 MongoDB 에 저장하게 바꾼 뒤 **같은 API 서버**로 읽는다.

- **저장:** `work_database/work_database/storage_template.py` 의 `Storage.save(table, row)` 를 MongoDB 로 바꾼다
  (`db[table].insert_one(row)`). `db_node.py` 는 그대로 둔다. 관제는 DB 를 기다리지 않으므로 DB 가 꺼져도 로봇은 돈다.
- **컬렉션:** `task_results`(작업 하나가 끝날 때 1줄), `event_logs`(모든 노드의 로그). 필드는 `db_node.py` 의 `on_result`·`on_event`.
  `task_results` 에는 시작 점검 줄(`kind: 'PREFLIGHT'`)도 있으니 작업 통계에서는 뺀다.
- **조회:** API 서버에 `GET /api/results?from=…`, `GET /api/logs?…` 를 둔다. **DB 조회는 상태·명령·정지와 따로** (DB 가 느려도 STOP 이 막히지 않게, 동기 DB 호출이면 스레드에서).
- **실시간 상태는 DB 를 거치지 않는다.** 상태·명령·정지는 언제나 rosbridge 로.
- **접속 정보:** `MONGO_URI` 는 API 서버 환경변수에만 둔다 (`.env`, `.env.local` 은 git 에 올리지 않음). 브라우저 코드에 넣지 않는다.
- 조립 판단 사진(`~/work_data/judge/`)은 work_assembly 가 파일로 남긴다. 화면에 보여 주려면 API 서버가 그 폴더를 읽는다
  (손·얼굴이 나올 수 있어 저장소·외부에 올리지 않는다).

## 폴더 규칙
- 이 폴더의 `COLCON_IGNORE` 는 지우지 않는다 (지우면 colcon 이 웹 프로젝트를 ROS 패키지로 찾으려 한다).
- 1차처럼 `robot-api/`(FastAPI), `robot-ui/`(웹) 두 폴더로 나눈다.
- `node_modules/`, `.next/`, `__pycache__/`, 빌드 결과물, `.env*` 는 올리지 않는다 (루트 `.gitignore`).
- 프로젝트를 만들면 이 README 에 설치·실행 방법(`uv run …`, `npm run dev` 등)과 필요한 환경변수를 적는다.

## PR 전에 확인할 것
- [ ] fake 로 조립 시작 → 다 했어 → 다음 단계 → 끝까지 화면이 따라오는지
- [ ] 버튼이 `allowed_commands` 대로만 켜지는지 (특히 `BUSY`, `STOPPED`, `CHECKING`)
- [ ] **STOP 버튼이 언제나 눌리는지**, 응답이 없으면 물리 비상정지 경고가 뜨는지
- [ ] **관제를 끄면** 2초 안에 "연결 끊김" (API 서버는 켜져 있어도), 다시 켜면 돌아오는지
- [ ] **API 서버를 끄면** 2초 안에 "연결 끊김", STOP 을 누르면 물리 비상정지 경고가 뜨는지
- [ ] 같은 안내 문장이 자막으로 한 번만 뜨는지 (`announce.seq`)
- [ ] `scenario:=pendant_estop` 에서 로봇 비상정지가 빨갛게 보이고, 풀고 재개하면 돌아오는지
- [ ] `scenario:=camera_down` 에서 멈춘 이유가 읽히는지
- [ ] 되물을 때(`ros2 run work_control cli say 그거 줘`) 네 / 아니요가 보이는지
- [ ] 태블릿에서 관제 PC 의 웹·API 서버로 붙는지 (같은 네트워크)
- [ ] MongoDB 접속 정보가 브라우저 코드·저장소에 없는지

## 자주 생기는 문제

| 증상 | 원인 / 해결 |
|---|---|
| 계속 "연결 끊김", `age_s` 가 계속 커짐 | API 서버가 rosbridge 에 못 붙었거나 관제가 안 떴다. 관제 PC 에서 `ros2 topic echo /work/control_status` 로 상태가 나오는지, API 서버 로그에 rosbridge 연결이 됐는지 본다. Docker 면 9090 에 닿는지 |
| 계속 "연결 끊김", `/api/status` 자체가 실패 | API 서버 주소(`NEXT_PUBLIC_ROBOT_API_URL`)·포트·방화벽·CORS |
| 구독은 되는데 메시지 타입 오류 | `work_interfaces` 를 빌드한 셸에서 launch 하지 않았다 |
| 다른 토픽·서비스를 구독/호출하면 조용히 안 됨 | rosbridge 허용 목록 밖이다 (위 "rosbridge 에 열려 있는 것") |
| 버튼을 눌러도 아무 일 없음 | `allowed_commands` 에 없는 명령이었거나 거절됨. 응답의 `reason`, 다음 상태의 `last_reason` 을 본다 |
| 공구 요청이 거절됨 | `item_id` 에 화면 이름("망치")을 넣었다. `tools.yaml` 키(`hammer`)를 넣는다. 문장으로 보내려면 `TEXT` |
| 같은 자막이 계속 다시 뜸 | `announce.seq` 비교를 안 했다 |
