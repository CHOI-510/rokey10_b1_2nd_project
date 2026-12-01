# FastAPI 카메라 공유

UDP를 직접 열지 않고 기존 `work_vision/udp_camera`가 발행하는 JPEG ROS 토픽을
rosbridge WebSocket으로 구독한다. FastAPI 프로세스마다 연결 하나와 카메라별 최신 프레임
하나를 유지하므로 여러 브라우저가 같은 UDP 포트를 차지하지 않는다.

```text
영상: 카메라 UDP → work_vision/udp_camera → ROS CompressedImage
     → rosbridge WebSocket → FastAPI → HTTP JPEG → Next.js UI
명령 설계: UI → FastAPI → rosbridge → work_control → work_robot / work_vision
```

카메라 영상은 이미 발행되는 ROS 토픽을 공유한다. 영상 바이트를 `work_control` 명령 처리에
통과시키지 않는다. 이번 구현 범위는 카메라 표시이며 상태·작업 명령 API는 별도 구현 대상이다.
`work_ui` 밖의 코드와 바탕화면 `test` 코드는 수정하지 않는다.

## 실행

아래 명령의 기준 디렉토리는 저장소 루트다. 각 서버는 별도 터미널에서 실행한다.
ROS 터미널에서는 먼저 ROS 환경과 현재 워크스페이스 `install/setup.bash`를 source 한다.

1. `06_grasp_realtime.py` 등 UDP 5000~5002를 직접 사용하는 뷰어를 종료한다.
   이 프로그램은 ROS 발행 기능이 없어 실행 중인 창을 그대로 공유할 수 없다.
   대신 기존 프로젝트 UDP 수신 노드를 한 번만 실행해 비전·관제·웹이 함께 구독한다.
   송신 카메라의 대상 IP는 이 수신 노드를 실행하는 PC여야 한다.

2. 기존 시스템을 UDP 모드로 실행한다. 아래는 로봇을 움직이지 않는 fake 모드 예시다.
   기존 운영 인자는 유지하되 `camera_mode:=udp rosbridge:=true`를 적용한다.

   ```bash
   ros2 launch work_bringup system.launch.py camera_mode:=udp rosbridge:=true voice:=false gui:=false db:=false
   ```

3. 관제의 기존 `work_bringup/launch/system.launch.py`에서 실행되는 rosbridge를 사용한다.
   **현재 저장소의 `WEB_TOPICS`는 상태·안내·로그만 허용하므로, 아래 카메라 JPEG 토픽 3개를
   관제 담당자가 허용 목록에 반영한 뒤 기존 launch를 다시 실행해야 실제 영상이 전달된다.**
   이 변경은 `work_ui` 밖이므로 이번 작업에서 적용하지 않았다. 새 launch 파일도 추가하지 않는다.

   ```text
   /camera_udp/top_view/image_raw/compressed
   /camera_udp/side_view/image_raw/compressed
   /camera_udp/robot_view/image_raw/compressed
   ```

   기존 `WEB_TOPICS` 3개는 유지하고 위 토픽만 추가하면 된다. `topic`/`real` 모드에서는
   `/camera_udp` 대신 `/camera`를 사용한다. 사용자 지정 토픽은 그 이름을 허용해야 한다.
   현재 설치된 rosbridge의 허용 목록 파라미터는 읽기 전용이므로 실행 중 `ros2 param set`으로
   바꾸는 방법은 사용할 수 없다. 허용 전에도 API/UI는 실행되지만 카메라는 `신호 없음`으로 표시된다.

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
| `CAMERA_MODE` | `udp` | `udp`, `topic`, `real`; 기존 관제 launch의 `camera_mode`와 일치 |
| `CAMERA_TOP_TOPIC` | 아래 표 | 작업대 JPEG 토픽을 직접 지정 |
| `CAMERA_SIDE_TOPIC` | 아래 표 | 타공판 JPEG 토픽을 직접 지정 |
| `CAMERA_ROBOT_TOPIC` | 아래 표 | 그리퍼 JPEG 토픽을 직접 지정 |
| `CAMERA_FPS` | `5` | rosbridge 구독 최대 FPS, 1~15 |
| `CAMERA_STALE_SECONDS` | `3` | 마지막 JPEG 수신 후 신호 없음으로 처리할 시간 |
| `FASTAPI_URL` (Next.js) | `http://127.0.0.1:8000` | Next.js 서버에서 접근할 FastAPI 주소 |

커스텀 토픽 변수는 FastAPI에서 설정하고 관제 rosbridge 허용 목록에도 같은 토픽을 반영한다.
`topic`/`real` 모드에서는 `/camera_udp` 대신 `/camera`를 사용하며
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

```bash
cd work_ui/fast_api
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
```

프레임 검증·캐시 공유·신호 만료·HTTP 응답·연결 단절과 재구독을 테스트한다.
실제 영상은 위 실행 절차 후 UI와 `/api/cameras`에서 확인한다.
