# FastAPI 카메라 공유

기본 CAMERA_TRANSPORT=auto는 물리 유선 링크와 실제 직접 영상 수신 여부를 확인한다.
유선으로 H.264/RTP UDP가 도착하면 FastAPI가 직접 받고, 무선이거나 직접 영상이 없으면 기존
rosbridge의 JPEG ROS 토픽을 사용한다. UI와 work_hands는 동일한 HTTP 영상 캐시를 공유한다.
rosbridge 연결은 여전히 하나이며, UDP 포트는 FastAPI의 수신기만 소유한다.

```text
유선 직접 영상: 카메라 H.264/RTP UDP → FastAPI → HTTP JPEG → UI / work_hands
무선/대체 영상: ROS CompressedImage → 기존 rosbridge → FastAPI → HTTP JPEG → UI / work_hands
명령 설계: UI → FastAPI → rosbridge → work_control → work_robot / work_vision
```

카메라 영상은 이미 발행되는 ROS 토픽을 공유한다. 영상 바이트를 `work_control` 명령 처리에
통과시키지 않는다. 이번 구현 범위는 카메라 표시이며 상태·작업 명령 API는 별도 구현 대상이다.
`work_ui` 밖의 코드와 바탕화면 `test` 코드는 수정하지 않는다.

## 코드 구조

기존 패키지명 `fast_api`와 실행 경로 `fast_api.main:app`를 유지한다.

```text
src/fast_api/
├── main.py                       # 객체 생성, lifespan, 라우터 등록
├── routers/
│   ├── cameras.py                # /api/cameras, JPEG 프레임 HTTP 응답
│   ├── health.py                 # /health
│   ├── root.py                   # 기존 /, /items 예제 API 유지
│   └── dependencies.py           # app.state의 공유 객체 주입
├── services/
│   └── camera_service.py         # 카메라 설정, JPEG 검증, 캐시, 신호 만료
├── integrations/
│   └── rosbridge.py              # 공통 WebSocket 연결, 구독, 메시지 분배, 재연결
└── schemas/
    ├── camera.py                 # 카메라 상태 응답 모델
    └── health.py                 # 서버 상태 응답 모델
```

- `main.py`가 `RosbridgeClient` 하나와 `CameraService` 하나를 생성한다.
  연결 작업은 백그라운드에서 실행하므로 ROS가 꺼져 있어도 HTTP 서버는 시작된다.
  종료 시 카메라 구독을 해제한 뒤 rosbridge 연결 작업을 취소한다.
- `RosbridgeClient`는 카메라 종류나 JPEG, HTTP를 알지 않는다. `subscribe()`로 등록한
  토픽과 타입·옵션·콜백을 보관하고 재연결 시 다시 구독한다. 같은 토픽의 여러 소비자는
  하나의 ROS 구독을 공유하며 마지막 소비자가 해제될 때 `unsubscribe`를 전송한다.
  수신 콜백은 동기 함수이므로 오래 걸리는 추론이나 외부 I/O를 콜백에서 실행하지 않는다.
- `CameraService`는 rosbridge 메시지에서 JPEG를 추출하고 카메라별 최신 프레임만 보관한다.
  연결이 끊기면 캐시를 비우며 `get_frame()`은 신호가 없거나 만료됐을 때 `None`을 반환한다.
- 라우터가 서비스 결과를 HTTP 상태 코드로 변환한다. 서비스에서 `HTTPException`이나
  `Response`를 사용하지 않는다. `schemas`의 응답 모델은 OpenAPI에도 반영된다.
- 새 기능은 별도 서비스와 라우터로 추가한다. 공유 클라이언트는 `get_rosbridge()`로,
  카메라 서비스는 `get_camera_service()`로 주입한다. 요청마다 ROS 연결을 새로 만들지 않는다.
  작업 명령을 위한 `call_service`는 이번 리팩터링 범위에 포함하지 않는다.

## 실행

아래 명령의 기준 디렉토리는 저장소 루트다. 각 서버는 별도 터미널에서 실행한다.
ROS 터미널에서는 먼저 ROS 환경과 현재 워크스페이스 `install/setup.bash`를 source 한다.

1. 기존 관제 launch와 카메라 수신 노드를 사용한다. 기본값 `CAMERA_MODE=topic`은
   `/camera/{view}/image_raw/compressed`를 구독한다. 기존 관제가 켜져 있으면 중복 실행하지 않는다.
   바탕화면 테스트 프로그램의 OpenCV 창을 공유하는 방식이 아니라, 이미 발행 중인 ROS 영상을 공유한다.

2. 관제가 꺼져 있는 경우 기존 실행 인자를 유지하고 rosbridge를 함께 실행한다.
   아래는 실제 영상·손 검출만 확인하는 real 모드 예시다. 로봇 드라이버·이동·공구 비전·조립 판단은 실행하지 않는다.
   기존 fake 관제와 동시에 실행하지 않는다. 이 명령 자체는 카메라를 실행하지 않는다.

   ```bash
   ros2 launch work_bringup system.launch.py \
     mode:=real camera_mode:=topic topic_format:=compressed \
     vision:=false robot:=false assembly:=false \
     rosbridge:=true voice:=false gui:=false db:=false
   ```

3. 기존 `work_bringup/launch/system.launch.py`의 rosbridge 허용 목록을 따른다.
   현재 관제는 `/camera/*/image_raw/compressed`를 허용하므로 기본 `topic` 모드로 연결된다.
   새 launch 파일은 필요하지 않다.

   현재 다른 노트북이 보내는 UDP는 FastAPI의 기본 `CAMERA_TRANSPORT=auto`가 직접 수신한다.
   이 구성에서는 launch를 `camera_mode:=topic`으로 유지한다. `CAMERA_MODE=topic`은 대체 ROS 토픽 경로이며
   직접 UDP 수신을 끄는 설정이 아니다. 유선 직접 수신에는 송신 대상 IP·포트가 일치해야 한다.
   README의 기존 `camera_mode:=udp`는 별도의 ROS `udp_camera` 수신기를 실행하는 방식이다.
   해당 방식은 `/camera_udp/*/image_raw/compressed` 허용 목록도 필요하므로 현재 제한된 수정 범위에서는 사용하지 않는다.
   `mode:=real`만 주면 실제 로봇·비전·조립 판단까지 기본으로 켜지므로 영상 시험에는 위의 비활성화 인자를 유지한다.
   같은 UDP 포트를 사용하는 `06_grasp_realtime.py` 등 직접 수신 뷰어와 수신 노드를 중복 실행하지 않는다.

4. FastAPI를 실행한다. `--workers 1`로 공유 연결을 하나만 유지한다.

   ```bash
   cd work_ui/fast_api
   uv sync --locked
   uv run uvicorn fast_api.main:app --host 127.0.0.1 --port 8000 --workers 1
   ```

5. Next.js를 실행한 뒤 브라우저에서 해당 PC의 3000 포트에 접속한다.
   Next.js가 `/api/cameras` 요청을 FastAPI에 프록시하므로 태블릿에서도 localhost/CORS 문제가 없다.

   ```bash
   cd work_ui/my-next-app
   npm run dev -- --hostname 0.0.0.0
   ```

## 환경변수

FastAPI는 셸 환경변수 또는 uvicorn `--env-file <파일>`로 설정한다.

### 전체 관제 로그 저장

FastAPI 실행 중 `/work/event_log`를 구독하여 **수신한 모든 로그**를
MongoDB `event_logs` 컬렉션에 저장한다. 한글·영문·숫자·빈 본문을 포함하며 언어·등급 필터는 적용하지 않는다.
관제·로봇·비전 등 이 토픽에 발행된 모든 노드의 이벤트를 같은 기준으로 저장한다.

DB 설정은 셸의 `MONGODB_URI`, `MONGODB_DB_NAME`을 우선 사용하고, 지정하지 않은 값은
`work_ui/my-next-app/.env.local`에서 읽어 채팅과 같은 DB를 사용한다.
두 값이 없으면 저장 기능을 비활성화하고 경고를 남긴다. 의존성을 `uv sync`로 설치하고
FastAPI를 재시작하면 적용된다. 웹 화면을 열어 두지 않아도 FastAPI가 실행 중이면 저장한다.

각 문서는 `t`, `stamp`, `received_at`, `node`, `job_id`, `level`, `stage`, `msg`를 보존한다.
단계별 조회 예: `db.event_logs.find({stage: "ASSEMBLY"}).sort({t: -1})`.
DB 쓰기는 별도 작업에서 수행하고 실패 시 2초 후 같은 문서 ID로 재시도한다.
메모리 대기열은 최대 10,000건이며 초과분은 오류를 기록하고 제외한다.
종료 시 최대 5초 동안 저장을 기다리며, 프로세스 강제 종료나 장기 DB 장애 중에는 미저장 로그가
유실될 수 있다. 구독 시작 전의 과거 로그는 수집하지 않는다.
ROS `work_database`는 전체 수신 기록의 JSONL 백업도 유지한다.
`db_node`도 MongoDB 저장을 지원한다. `db:=true`로 실행하면 작업 결과는 `task_results`, 전체 이벤트는
`event_logs`에 저장하며 전체 수신 내용의 JSONL 백업도 유지한다. FastAPI 수집기와 `db_node`는 같은
이벤트 ID를 사용하므로 새 이벤트를 중복 수집해도 한 문서로 저장한다. 설치·실행은 `work_database/README.md` 참고.
Next.js는 `.env.local`의 `FASTAPI_URL`로 FastAPI 서버 주소를 설정한다. 변경 후 Next.js를 재시작한다.

| 변수 | 기본값 | 의미 |
|---|---|---|
| `ROSBRIDGE_URL` | `ws://127.0.0.1:9090` | ROS 서버가 다른 PC이면 그 PC 주소 |
| `CAMERA_MODE` | `topic` | `udp`, `topic`, `real`; 기존 관제 launch의 `camera_mode`와 일치 |
| `CAMERA_TOP_TOPIC` | 아래 표 | 작업대 JPEG 토픽을 직접 지정 |
| `CAMERA_SIDE_TOPIC` | 아래 표 | 타공판 JPEG 토픽을 직접 지정 |
| `CAMERA_ROBOT_TOPIC` | 아래 표 | 그리퍼 JPEG 토픽을 직접 지정 |
| `CAMERA_FPS` | `15` | rosbridge 구독 최대 FPS, 1~15 |
| `CAMERA_STALE_SECONDS` | `3` | 마지막 JPEG 수신 후 신호 없음으로 처리할 시간 |
| `FASTAPI_URL` (Next.js) | `http://127.0.0.1:8000` | Next.js 서버에서 접근할 FastAPI 주소 |

커스텀 토픽 변수는 FastAPI에서 설정하고 관제 rosbridge 허용 목록에도 같은 토픽을 반영한다.
기본 `topic` 및 `real` 모드에서는 아래 표의 `/camera_udp` 대신 `/camera`를 사용하며
외부 카메라 노드가 `sensor_msgs/msg/CompressedImage` JPEG 토픽을 발행해야 한다.

| UI | UDP 포트 | UDP 모드 공유 토픽 |
|---|---|---|
| TOP | 5000 | `/camera_udp/top_view/image_raw/compressed` |
| SIDE | 5001 | `/camera_udp/side_view/image_raw/compressed` |
| ROBOT | 5002 | `/camera_udp/robot_view/image_raw/compressed` |

## API와 장애 처리

- `GET /health`: HTTP 서버 생존과 rosbridge 연결 여부.
- `GET /api/cameras`: 각 카메라의 토픽, 가용 여부, 마지막 수신 경과 시간, bridge 오류.
- `GET /api/cameras/{TOP|SIDE|ROBOT}/frame`: 최신 `image/jpeg`. 신호 없음은 503, 잘못된 카메라는 404.
- UI는 토픽 영상만 최대 15FPS로 조회하고, 유선 직접 영상은 새 프레임이 도착하면 즉시 받는다. 요청을 중첩하지 않고 오류 시 1초 후 재시도하며
  오래된 화면 대신 `신호 없음 · 재연결 중`을 표시한다. 탭 전환/종료 시 요청과 타이머를 정리한다.
- FastAPI는 rosbridge 단절 시 캐시를 비우고 2초 간격으로 재연결한다.
- rosbridge 연결 성공만으로 영상 수신을 보장하지 않는다. `available: false`면 송신 대상 IP,
  수신 노드 실행 여부, UDP 포트 점유, 토픽 이름, rosbridge 허용 목록을 확인한다.
- 원본 카메라 영상만 표시하며 YOLO 마스크나 파지점 오버레이는 포함하지 않는다.

## 검증

### ROS 원본과 FastAPI 수신 비교

저장소 루트에서 ROS 환경을 source한 시스템 Python으로 실행한다. 이 도구는
카메라를 재시작하거나 파라미터를 변경하지 않는다. 결과의 `received_hz`는 이 PC에
실제로 도착한 빈도이며, 송신 PC의 발행 빈도를 뜻하지 않는다.

```bash
source /opt/ros/jazzy/setup.bash
python3 work_ui/fast_api/scripts/check_camera_transport.py --seconds 20
```

원본 수신부터 낮으면 송신 PC·네트워크·DDS 구간을 먼저 확인한다. 원본은 일정한데
API의 `age_s`만 증가하면 rosbridge 전달과 JPEG 검증 구간을 확인한다.
`publishers`가 여러 개면 송신 PC에서 중복 프로세스와 남은 DDS 발견 정보를 구분한다.
노드 이름만 보고 임의로 프로세스를 종료하지 않는다.

### 송신 측 전송량 조절

`config/camera-compression-low-bandwidth.yaml`은 송신 PC의 JPEG 압축 노드용
품질 60 설정이다. 실행 중인 노드에 자동 적용되지는 않는다. 송신 PC의 압축 노드
실행 명령에 `--ros-args --params-file <파일의 절대 경로>`를 추가하거나 기존
실행 설정의 같은 파라미터에 병합한다. 실제 노드 이름이 다르면 맞춰야 한다.
적용 후 `out.compressed.jpeg_quality` 또는 사용 중인 `out.jpeg_quality`를 조회해
60이 반영됐는지 확인하고 위 진단을 다시 실행한다.

해상도·FPS는 송신 프로그램의 설정 위치를 확인한 뒤 컬러 영상 기준
640×480, 5 FPS부터 비교한다. 로봇 비전도 같은 원본을 사용하면 필요한 성능을
확인하고 웹 전용 미리보기에서 먼저 낮춘다. 깊이·정렬·로봇 제어 설정은 변경하지 않는다.
수신 PC의 `CAMERA_FPS`만 낮춰서는 PC 사이 ROS 전송량이 줄지 않는다.
QoS는 현재의 `best_effort`, 최신 프레임 큐 1을 유지한다. 실측 비교에서
`reliable` 구독으로 개선되지 않았으므로 일괄 변경하지 않는다.

```bash
cd work_ui/fast_api
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
```

프레임 검증·캐시 공유·신호 만료·HTTP 응답 모델·연결 단절과 재구독·일반 토픽의 구독 공유·ROS 장애 시 시작과 종료를 테스트한다.
실제 영상은 위 실행 절차 후 UI와 `/api/cameras`에서 확인한다.

## 손 검출기와 기존 UI LLM 연결

rosbridge 연결은 이 FastAPI가 기존처럼 하나만 소유한다. work_hands는 ROS/WebSocket에 직접 연결하지 않고
기존 JPEG API를 읽어 손을 검출한 뒤 결과를 HTTP로 반환한다. 새로운 launch나 rosbridge 인스턴스는 없다.

- 기존 `GET /api/cameras/{camera}/frame`에 `X-Camera-Frame-Id`, `X-Camera-Age-S` 헤더를 추가했다.
  같은 프레임의 ID는 변하지 않으며, 새 영상이 수신될 때만 갱신된다. 기존 JPEG 응답 본문과 URL은 유지한다.
- `POST /api/hands/observations`: 좌우 손·자세·카메라 상태와 유효 기간을 검증해 저장한다.
- `GET /api/hands`: 최신 유효 결과. 만료되면 available=false와 observation=null을 반환한다.
- HandsService는 기존 app.state.rosbridge를 재사용해 `/work/event_log`, `/work/announce`를 발행한다.
  로봇 Action/서비스 명령은 노출하지 않는다.
- Next.js의 기존 `/api/chat`은 질문마다 이 API를 서버에서 조회해 UI LLM에 관측을 함께 제공한다.
  API 키는 기존 Next.js 서버에만 두며 FastAPI/검출기로 옮기지 않는다.

`HANDS_AUDIO_MODE`는 local(기본), topic, none을 지원한다. local은 이 FastAPI PC의 한국어 음성 엔진
(espeak-ng 또는 Speech Dispatcher)을 사용하며 작업 스레드에서 발화한다. topic은 기존 ROS TTS가 담당한다.
안내는 시작 유예 5초, 상태 지속 2초, 재안내 간격 15초를 적용한다. 검출기의 모델 오류와 손 미검출을 구분한다.

업데이트 후 FastAPI와 Next.js를 한 번 재시작하고 work_hands는 `-p fastapi_url:=http://127.0.0.1:8000`으로 실행한다.
카메라 표시 이름은 TOP VIEW / SIDE VIEW / ROBOT GRIPPER이며 기존 환경변수는
CAMERA_TOP_TOPIC / CAMERA_SIDE_TOPIC / CAMERA_ROBOT_TOPIC을 그대로 사용한다.

## 유·무선 영상 경로 자동 선택

기본값 `CAMERA_TRANSPORT=auto`:

1. 물리 Ethernet 인터페이스의 링크(carrier)와 IPv4를 확인한다. Wi-Fi, Docker, 루프백은 유선 후보에서 제외한다.
2. 유선 주소로 들어오는 기존 H.264/RTP UDP를 카메라별로 수신한다. 실제 유효 JPEG가 도착하기 전까지 토픽 수신을 유지한다.
3. 정상 직접 영상이 있는 카메라는 `direct_udp`로 선택하고 해당 카메라 토픽 구독을 해제한다.
4. 케이블이 빠지거나 직접 영상이 만료/오류가 되면 `ros_topic`으로 복귀하고 토픽을 재구독한다.
5. 카메라별로 독립 전환하므로 한 카메라만 직접 영상이 없어도 나머지 카메라는 유선 경로를 유지한다.

제어·상태·로그·음성 안내의 관제 통신은 기존 rosbridge 연결을 계속 사용한다. 바뀌는 것은 영상 입력 경로다.
직접 영상은 rosbridge가 끊겨도 볼 수 있으며, work_hands와 UI LLM은 이 영상의 손 검출 결과를 사용할 수 있다.

| 환경변수 | 기본값 | 역할 |
|---|---|---|
| CAMERA_TRANSPORT | auto | auto / topic(토픽 고정) / direct(유선 직접 수신 고정) |
| CAMERA_WIRED_INTERFACE | 빈 값 | 유선 NIC 지정. 빈 값은 연결된 물리 유선 NIC 중 이름순 첫 후보 사용 |
| CAMERA_UDP_BASE_PORT | 5000 | top/side/robot 포트를 시작 포트부터 +0/+1/+2로 설정 |
| CAMERA_DIRECT_TOP_PORT | 5000 | top 포트 개별 지정 |
| CAMERA_DIRECT_SIDE_PORT | 5001 | side 포트 개별 지정 |
| CAMERA_DIRECT_ROBOT_PORT | 5002 | robot 포트 개별 지정 |

`CAMERA_MODE`는 토픽 경로의 기존 /camera 또는 /camera_udp 선택에 그대로 사용한다.
현재 환경처럼 일반 카메라 토픽을 쓴다면 `CAMERA_MODE=topic`과 `CAMERA_TRANSPORT=auto`를 함께 사용한다.
설정 예는 `config/camera-transport-auto.env.example`에 있다. 변경 후 FastAPI를 재시작한다.

### 직접 송신 쪽 조건

랜선을 꽂는 것만으로 새 영상 스트림이 만들어지지는 않는다. 카메라 송신 프로그램에서
**이 FastAPI PC의 유선 IPv4**로 H.264/RTP(payload 96)를 보내야 한다.
송신 대상은 `/api/cameras`의 `wired_address`와 카메라별 `direct_port`로 확인한다.
현재 점검 당시 유선 IP는 192.168.1.20, 무선 IP는 172.24.3.152였다. 주소는 이후 바뀔 수 있다.
`hostname -i`가 반환한 127.0.1.1은 루프백이므로 영상 송신 대상으로 사용하지 않는다.
송신 PC 주소와 송신 옵션을 이 수신기에서 임의로 추측하거나 원격 변경하지 않는다.
직접 송신이 꺼져 있으면 자동 모드는 토픽을 유지한다.

기존 UDP 뷰어 또는 work_vision UDP 수신기가 같은 포트를 점유하면 직접 수신기를 중복 바인딩하지 않는다.
`reuse=false`로 포트 충돌을 오류로 보고하고 자동 모드에서는 토픽으로 복귀한다. 기존 프로그램을 자동 종료하지 않는다.

### 디코더와 확인 방법

시스템 GStreamer의 udpsrc → rtpjitterbuffer → rtph264depay → avdec_h264 → jpegenc 경로를 사용한다.
`gst-launch-1.0` 및 UDP/RTP/H.264/JPEG 플러그인이 필요하다. Python GI/OpenCV를 FastAPI에 추가하지 않는다.
참고: [GStreamer udpsrc](https://gstreamer.freedesktop.org/documentation/udp/udpsrc.html),
[jpegenc](https://gstreamer.freedesktop.org/documentation/jpeg/jpegenc.html).

```bash
curl -s http://127.0.0.1:8000/api/cameras
```

- `transport_mode`: 설정된 선택 정책
- `wired_interface`, `wired_address`: 탐지한 유선 후보
- `cameras.<이름>.transport`: 실제 선택 경로 direct_udp / ros_topic
- `direct_error`: 포트 충돌·디코더·네트워크 조회 오류
- `video_connected`: 영상 경로가 연결됐는지. 제어용 rosbridge_connected와 별개

HTTP JPEG에는 `X-Camera-Transport` 헤더도 넣는다. work_hands 확인 창과 UI LLM에도 카메라별 경로를 전달한다.
로컬에서 ROS 원본과 FastAPI FPS를 비교할 때는 `CAMERA_TRANSPORT=topic`으로 동일 경로를 비교해야 한다.

임시 루프백 포트에서 합성 H.264/RTP를 보내 실제 JPEG 디코딩을 검증하는 테스트를 포함한다.
실제 세 카메라 송신 설정과 케이블 전환의 현장 검증은 별도로 필요하다.

## export 없이 자동 설정 적용

FastAPI 시작 시 `src/fast_api/config/camera-transport.env`를 자동으로 읽는다.
이 파일에 `CAMERA_TRANSPORT=auto`를 저장했으므로 매번 터미널에서 export하지 않아도 기존 실행 명령 그대로 자동 전환을 사용한다.
설정 파일은 Python 패키지 안에 포함되어 작업 디렉토리와 관계없이 읽는다.
운영 환경변수나 uvicorn --env-file에 CAMERA_TRANSPORT를 명시했다면 그 값이 우선한다.
기존 강제 topic/direct 설정이 있다면 제거하거나 auto로 변경해야 한다. 파일 변경 후 FastAPI를 재시작한다.

## 유선 직접 영상은 원본 FPS로 수신

직접 UDP 디코더에는 videorate/max-rate나 15FPS 고정 caps를 넣지 않는다.
CAMERA_FPS=15는 rosbridge 토픽 구독에만 적용한다. `/api/cameras`의 카메라별 fps_limit은
직접 영상에서 null(프로그램 상한 없음), 토픽 영상에서 15로 표시된다.

UI와 work_hands는 직접 영상에 대해 마지막 ID 이후 새 프레임이 생기면 바로 받는다.
`GET /api/cameras/{camera}/frame?after_id=<마지막ID>&wait_ms=1000`은 최대 1초 동안 새 프레임을 기다린다.
새 프레임이 있으면 200/JPEG를 반환하고, 기존 프레임만 있으면 204를 반환한다. 204는 영상 오류가 아니다.
영상 자체가 없거나 만료됐으면 기존대로 503을 반환한다. 매개변수 없는 기존 JPEG 조회도 그대로 지원한다.
`X-Camera-Wait-S`는 서버가 새 프레임을 기다린 시간이며, 클라이언트는 이를 네트워크 지연과 구분한다.
카메라별 독립 요청이라 느린 카메라 하나가 다른 카메라의 FPS를 제한하지 않는다.
수신·표시·추론 속도는 실제 송신 FPS, 디코딩 및 CPU/화면 처리 성능에 따라 달라진다.

## 채팅 명령 → 관제

### 문장 해석 결과와 일반 대화 전환

FastAPI는 `/work/text_result` (`work_interfaces/msg/TextResult`)도 구독합니다.
`TEXT` 접수 응답의 `job_id`를 `text_id`로 사용하고, ID·원문·`source: ui`가 일치하는 결과를 최대 12초 기다립니다.
결과는 최대 256건·2분 보관하므로 결과가 접수 응답보다 먼저 도착해도 처리합니다. 대기 중 다른 HTTP 요청이나 STOP 처리를 막지 않습니다.

- `UNRECOGNIZED`: `accepted: false`, `reason: unrecognized_command`, `text_result: UNRECOGNIZED`를 반환하고 Next.js가 기존 GPT-4o로 일반 답변합니다.
- `EXECUTED`·`CONFIRM`: 관제 처리·확인 질문을 표시합니다.
- `REJECTED`·`PARSE_ERROR`·`IGNORED`, 접수/결과 미확인: 관제 결과를 표시하고 일반 LLM으로 전환하지 않습니다.
- ROS 서비스 접수 제한은 기존 1.5초이며, 문장 결과 대기는 별도입니다. Next.js의 TEXT 전송 제한은 16초입니다.

**관제 담당자 반영 항목:** `work_bringup/launch/system.launch.py`의 `WEB_TOPICS`에 `/work/text_result`를 추가해야 실제 WebSocket에서 수신할 수 있습니다.
새 `TextResult` 메시지를 포함해 `work_interfaces`를 빌드·source한 뒤 rosbridge와 관제를 재시작합니다. UI 작업에서는 관제·launch 코드를 수정하지 않습니다.

### 명령 API

Next.js가 `POST /api/command`로 요청을 보내면, FastAPI는 기존 공유 rosbridge 연결에서
`/work/job_command` 서비스를 `source: ui`로 호출합니다. 새 WebSocket 연결이나 별도 launch는 만들지 않습니다.

- `GET /api/status`: `status`, `age_s`, `connected`, `announce` 반환. `/work/control_status`와 `/work/announce`를 구독합니다.
- `POST /api/command`: `{request_id: UUID, command: "REQUEST_TOOL", item_id: "screwdriver", text: "드라이버 가져와"}`
- 공구 정리: `{request_id: UUID, command: "TIDY", item_id: "", text: "공구 정리해줘"}`. 채팅에서 정리 요청을 인식하면 손 검출 조회·GPT 답변 대신 관제로 전달합니다. 관제가 작업대 공구를 탐색하고 공구별 STOW 작업으로 정리합니다.
- 그 밖의 자연어: `{request_id: UUID, command: "TEXT", item_id: "", text: "다음 공구 줘"}`. 관제가 기존 ParseCommand(키워드 + 선택적 LLM)에 현재 상태·단계·필요 공구를 전달해 해석합니다. `work_voice`의 해석 서비스가 실행 중이어야 하며, 마이크는 필요하지 않습니다. fake 모드의 LLM은 기존 `use_llm` 설정에 따릅니다.
- 직접 지정 가능한 명령은 `REQUEST_TOOL`, `TIDY`, `START_ASSEMBLY`, `END_ASSEMBLY`, `DONE`, `NEXT_GUIDE`, `CANCEL`, `STOP`, `RESUME`, `PREFLIGHT`, `TEXT`, `YES`, `NO`입니다. `REQUEST_TOOL`은 공구 ID 필수, `CANCEL`은 공구 ID 또는 빈 값, 그 밖에는 `item_id`를 비웁니다. `TEXT`는 비어 있지 않은 `text`가 필요합니다.
- `CONFIRM_STEP`은 계약에 명시하되 작업자 API는 `admin_only`로 거절합니다. 브라우저에서 `source: admin`을 보내도 허용하지 않습니다. 수동 통과는 기존 관리자 관제 화면에서 수행합니다.
- `POST /api/stop`: 상태의 신선도와 무관하게 `/work/emergency_stop`에 정지를 요청합니다.
- STOP 외에는 관제 상태가 2초 이내이고 `allowed_commands`에 허용될 때 전달합니다. 움직임을 만드는 명령은 `robot_safety == NORMAL`도 확인합니다. `RESUME`, `PREFLIGHT`, `TEXT`, `YES`, `NO` 등은 관제의 복구·해석 판단을 따르며 안전 상태만으로 일괄 차단하지 않습니다. STOP은 상태와 무관하게 전송을 시도합니다.
- 서비스 응답 제한은 전송을 포함해 1.5초입니다. 시간 초과·연결 끊김은 접수 여부 미확인(`reply: unknown`)이며 재연결 후 자동 실행하지 않습니다.
- 관제·로봇 코드는 수정하지 않습니다. 실제 파지·이동·전달·정리는 기존 관제 FETCH/TIDY/STOW와 로봇 노드가 수행합니다.
- 스키마는 `schemas/control.py`, 상태 검증·전송은 `services/control_service.py`, HTTP 경계는 `routers/control.py`로 분리합니다. 명령은 `source: ui`로만 전달하고 재시도 큐에 쌓지 않습니다.

FastAPI를 재시작해 새 라우터를 적용하세요. `ROSBRIDGE_URL`은 관제 rosbridge 주소를 사용하고,
기존 실행과 마찬가지로 `--workers 1`로 실행합니다. 실제 실행 전 관제 화면에서 준비/안전 상태를 확인하세요.

네트워크·로봇 없이 모의 검증:

```bash
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p test_control_api.py
```
