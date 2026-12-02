# FastAPI 카메라 공유

UDP를 직접 열지 않고 기존 관제 시스템의 카메라 노드가 발행하는 JPEG ROS 토픽을
rosbridge WebSocket으로 구독한다. FastAPI 프로세스마다 연결 하나와 카메라별 최신 프레임
하나를 유지하므로 여러 브라우저가 같은 UDP 포트를 차지하지 않는다.

```text
영상: 기존 카메라 수신 노드 → ROS CompressedImage
     → rosbridge WebSocket → FastAPI → HTTP JPEG → Next.js UI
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
   아래는 fake 모드 예시이며, 카메라 ROS 토픽은 기존 카메라 노드에서 제공해야 한다.

   ```bash
   ros2 launch work_bringup system.launch.py camera_mode:=topic topic_format:=compressed rosbridge:=true voice:=false gui:=false db:=false
   ```

3. 기존 `work_bringup/launch/system.launch.py`의 rosbridge 허용 목록을 따른다.
   현재 관제는 `/camera/*/image_raw/compressed`를 허용하므로 기본 `topic` 모드로 연결된다.
   새 launch 파일은 필요하지 않다.

   UDP 수신 노드의 `/camera_udp/...`를 공유해야 하는 별도 환경에서는 FastAPI에
   `CAMERA_MODE=udp`를 설정하고 기존 관제도 `camera_mode:=udp`로 실행한다.
   이때 관제 rosbridge에서 `/camera_udp/*/image_raw/compressed`도 허용되어야 한다.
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
Next.js는 `.env.local`의 `FASTAPI_URL`로 FastAPI 서버 주소를 설정한다. 변경 후 Next.js를 재시작한다.

| 변수 | 기본값 | 의미 |
|---|---|---|
| `ROSBRIDGE_URL` | `ws://127.0.0.1:9090` | ROS 서버가 다른 PC이면 그 PC 주소 |
| `CAMERA_MODE` | `topic` | `udp`, `topic`, `real`; 기존 관제 launch의 `camera_mode`와 일치 |
| `CAMERA_TOP_TOPIC` | 아래 표 | 작업대 JPEG 토픽을 직접 지정 |
| `CAMERA_SIDE_TOPIC` | 아래 표 | 타공판 JPEG 토픽을 직접 지정 |
| `CAMERA_ROBOT_TOPIC` | 아래 표 | 그리퍼 JPEG 토픽을 직접 지정 |
| `CAMERA_FPS` | `5` | rosbridge 구독 최대 FPS, 1~15 |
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
- UI는 요청이 끝난 다음 200ms 후 다음 프레임을 요청한다. 오류 시 1초 후 재시도하고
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
