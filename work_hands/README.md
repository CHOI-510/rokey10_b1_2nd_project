# work_hands — 기존 FastAPI 영상으로 손 검출

`work_hands`는 **OpenCV/MediaPipe 손 검출과 확인용 화면 표시**를 담당한다.
관제 통신을 새로 만들지 않고, `work_ui/fast_api`가 유선 직접 UDP 또는 기존 rosbridge 토픽에서 받아 둔 JPEG를 동일한 HTTP API로 읽는다.
손 검출 결과도 FastAPI로 돌려주며, UI의 기존 채팅 LLM이 그 결과를 참고한다.

```text
유선 카메라 직접 H.264/RTP ─────────┐
무선/대체 카메라 → 기존 rosbridge ───┤
                                  ↓
           work_ui/fast_api 공유 카메라 캐시
                    ↓ HTTP JPEG
           work_hands OpenCV + MediaPipe
                    ↓ HTTP 검출 관측
           work_ui/fast_api 최신 손 관측 캐시
                    ├→ 기존 rosbridge로 이벤트·음성 안내 전달
                    └→ Next.js /api/chat → 기존 UI LLM에 관측 데이터 제공
```

현재 실시간 경로는 ROS 노드·rosbridge 서버/클라이언트·OpenAI 클라이언트를 생성하지 않는다.
`work_hands` 하위에 launch 파일을 만들지 않는다. 상위 관제 launch와 카메라 설정은 수정하지 않는다.

## 실행

기존 rosbridge가 켜져 있고 FastAPI가 직접 UDP 또는 기존 ROS 카메라 영상을 수신 중이어야 한다.
이번 결과 API와 영상 메타데이터가 적용되도록 **FastAPI와 Next.js는 한 번 재시작**한다.
`work_hands`는 ROS 환경 source나 API 키 설정 없이 실행할 수 있다.

```bash
cd /home/lee/ws_cobot_pjt/ws_dsr/src/rokey10_b1_2nd_project/work_hands
source my_mediapipe/bin/activate
python -m pip install -r requirements.txt

./my_mediapipe/bin/python -m work_hands.hands_stream_node \
  -p fastapi_url:=http://127.0.0.1:8000 \
  -p model_path:=/home/lee/models/hand_landmarker.task \
  -p show_preview:=true
```

기본값은 top_view, side_view, robot_view 세 대다. `view_id:=robot_view`를 붙이면 한 대만 사용한다.
다른 PC의 FastAPI를 쓴다면 `fastapi_url`을 그 PC의 HTTP 주소로 지정한다.
예전 `rosbridge_url`, `camera_mode`, `topic_format`, `llm_enabled`, `audio_mode` 옵션은 이 실행기에서 사용하지 않는다.
rosbridge 주소·카메라 토픽·UDP 모드는 FastAPI의 기존 환경변수로 설정한다.

## 기존 real 모드로 실제 영상 시험

카메라는 로봇 쪽 노트북에 연결되어 있고, 그 노트북이 이 PC로 H.264/RTP UDP를 보내는 구성을 기준으로 한다.
`mode:=real`은 관제의 실제 모드이고 `camera_mode:=real`은 이 PC에 연결된 카메라를 여는 별도 설정이다.
이 구성에서는 이 PC에서 카메라 장치를 다시 열지 않는다.

기존 fake 관제와 중복 실행하지 않고, ROS 환경이 설정된 터미널에서 기존 launch를 사용한다.
아래 명령은 로봇 드라이버·이동·공구 비전·조립 판단을 실행하지 않는다.

```bash
source /opt/ros/jazzy/setup.bash
source /home/lee/ws_cobot_pjt/ws_dsr/install/setup.bash
ros2 launch work_bringup system.launch.py \
  mode:=real camera_mode:=topic topic_format:=compressed \
  vision:=false robot:=false assembly:=false \
  rosbridge:=true voice:=false gui:=false db:=false
```

별도 터미널에서 FastAPI를 실행한다. `CAMERA_MODE=topic`은 대체 ROS 경로의 선택이며,
`CAMERA_TRANSPORT=auto`에 의한 직접 UDP 수신은 함께 동작한다.
이미 실행 중인 서버가 있다면 새 서버를 중복 실행하지 않고 해당 서버의 설정을 맞춘다.

```bash
cd /home/lee/ws_cobot_pjt/ws_dsr/src/rokey10_b1_2nd_project/work_ui/fast_api
CAMERA_MODE=topic CAMERA_TRANSPORT=auto uv run uvicorn fast_api.main:app \
  --host 127.0.0.1 --port 8000 --workers 1
```

송신 대상은 수신 PC의 현재 유선 IPv4와 UDP 5000(top)·5001(side)·5002(robot)이어야 한다.
이전에 확인한 유선 IP는 `192.168.1.20`이며, 네트워크를 바꿨다면 `ip -4 address`로 다시 확인한다.
랜선을 로봇 제어기에 연결한 것만으로 카메라 송신 노트북까지 영상 경로가 만들어지는 것은 아니다.
송신 노트북에서 이 주소로 도달할 수 있어야 한다.

```bash
curl -s http://127.0.0.1:8000/api/cameras | python3 -m json.tool
```

카메라별 `available=true`, `transport=direct_udp`가 실제 UDP 수신 성공 기준이다.
`rosbridge_connected=true`만으로 영상 수신 성공은 아니다. 수신 전에는 real 모드에서도 화면이 나오지 않는다.
이후 기존 Next.js UI와 위의 `work_hands` 실행 명령을 사용한다.

첨부 프로젝트 README의 `camera_mode:=udp`는 ROS `udp_camera`가 UDP를 받고 `/camera_udp/...`로 발행하는 다른 경로다.
현재 관제 rosbridge는 그 토픽을 허용하지 않으므로 이 절차에서는 FastAPI가 직접 UDP를 받는다.
기존 `udp_camera`와 FastAPI 직접 수신기를 같은 포트에 동시에 실행하지 않는다.
launch 파일은 생성·수정하지 않으며, 이 절차는 실제 로봇에 공구 전달을 요청하는 통합 시험이 아니다.

## 검출 동작

- FastAPI의 기존 `/api/cameras/{camera}/frame` JPEG를 사용한다. ROS 영상 재구독이나 UDP 포트 추가 점유를 하지 않는다.
- FastAPI가 제공하는 프레임 ID가 같으면 재추론하지 않는다. 캐시된 이미지를 새 촬영으로 간주하지 않는다.
- 영상 수신 경과 시간과 HTTP 전송 시간을 반영해 오래된 관측을 제외한다.
  여기서 사용하는 시간은 FastAPI의 영상 수신 시각이며 하드웨어 촬영 동기화나 3D 재구성은 아니다.
- MediaPipe가 카메라당 최대 두 손을 검출한다. Left는 파란색, Right는 초록색이다.
- 네 손가락의 PIP 각도와 손목 거리로 open/closed/unknown을 분류한다. 엄지는 자세 분류에서 제외한다.
- 같은 쪽 손의 서로 다른 카메라 판정이 open/closed로 충돌하면 unknown이다.
  다른 카메라의 unknown은 명확한 관측을 취소하지 않는다.
- 기본 target_hand=Any는 좌우 중 하나라도 명확하면 recognized다. 한 작업자만 있다는 가정이며 사람 ID 추적은 없다.
- 픽셀 좌표는 각 카메라의 원본 영상 기준이다. 서로 다른 카메라 좌표를 평균하거나 3D 로봇 좌표로 변환하지 않는다.
- MediaPipe confidence는 좌우 분류 점수이며 손 존재 확률이 아니다.

모델이 없거나 추론에 실패해도 최근 수신 영상은 오류 표시와 함께 확인할 수 있다.
화면은 세 영상을 왼쪽부터 top/side/robot 순서로 표시하며 Q/ESC/창 닫기로 종료한다.

## 설정

`config/hands.yaml`과 `-p name:=value`를 사용한다.

| 옵션 | 기본값 | 의미 |
|---|---|---|
| fastapi_url | http://127.0.0.1:8000 | 기존 FastAPI 주소. FASTAPI_URL 환경변수도 사용 가능 |
| view_ids | [top_view,side_view,robot_view] | 사용할 카메라 목록 |
| camera_fps | 15 | 토픽 영상 조회·상태 조회 상한. 유선 직접 영상은 제한 없음 |
| max_fps | 45 | 토픽 영상의 합계 추론 상한. 유선 직접 영상에서는 적용하지 않음 |
| frame_timeout_s | 3 | 영상 관측 유효 시간 |
| max_skew_s | 0.5 | 카메라 결과 간 허용 수신 시각 차이 |
| target_hand | Any | Any / Left / Right |
| mirrored_views | [] | 특정 카메라만 좌우 반전일 때 목록 지정 |
| model_path | 환경변수 WORK_HAND_MODEL | hand_landmarker.task 경로 |
| show_preview | true | OpenCV 확인 창 |

## 결과 API와 UI LLM

- `POST /api/hands/observations`: 검출 결과를 FastAPI에 저장한다. 손 좌우/자세/카메라별 상태만 받으며 로봇 명령은 받지 않는다.
- `GET /api/hands`: 유효한 최신 검출 결과를 조회한다. 결과가 없거나 만료됐으면 available=false, observation=null이다.
- Next.js 채팅 서버는 질문을 받을 때 이 API를 직접 조회한다. 브라우저가 보낸 가짜 손 상태를 LLM 맥락으로 쓰지 않는다.
- 기존 UI LLM은 질문 시점의 손 좌우, 자세, 카메라별 수신/오류 상태를 참고해 답변한다.
- LLM이 원본 영상을 자동으로 다시 판정하는 경로는 아니다. work_hands에서는 OpenAI를 호출하지 않는다.
- API 키는 기존 Next.js 서버에만 둔다. work_hands에서 UI 키 파일을 읽거나 키를 별도로 설정할 필요가 없다.
- 현재 실시간 로봇 상태, 공구 접촉/파지 성공, 로봇 정지 실행 여부를 손 관측만으로 확정하지 않는다.

채팅창에서 “지금 어떤 손이 보이고 손 자세는 어때?”라고 물어 결과를 확인할 수 있다.
API가 연결되지 않거나 관측이 오래되면 현재 손 상태를 확인할 수 없다고 답하도록 구성했다.

## 음성 안내와 관제 전달

음성/관제 전달은 FastAPI의 HandsService가 담당한다. 기존 rosbridge 객체의 연결을 그대로 사용한다.

- `/work/event_log`: 손 관측을 최대 1 Hz로 전달
- `/work/announce`: 상태별 한국어 안내
- FastAPI의 `HANDS_AUDIO_MODE=local`(기본)은 서버 PC에서도 로컬 음성을 재생한다.
  topic은 기존 관제 TTS에 맡기고 none은 음성을 끈다. 현재 관제 TTS는 콘솔 출력만 구현돼 있으므로 local에서 소리를 확인한다.
- FastAPI 시작 후 5초 유예, 같은 문제 2초 지속, 최소 15초 재안내 간격을 둔다.
- 모델 오류, API/rosbridge 연결 오류, 영상 미수신·지연·해독 오류, 실제 손 미검출, 손 자세 불명을 구별한다.

## 파일 역할

| work_hands 파일 | 책임 |
|---|---|
| api_client.py | 기존 FastAPI의 영상 조회 및 관측 반환. HTTP 통신만 수행 |
| hand_data.py | ROS와 무관한 손 자료형·값 검사·JPEG 디코딩 |
| hand_detector.py | MediaPipe 손 좌우·관절·중심 검출 |
| frame_processing.py | 한 프레임의 검출·자세 분류·표시 |
| multiview.py | 좌우 손별 카메라 결과 통합 |
| notices.py | 화면과 결과에 사용할 상태 구분 |
| dashboard.py, preview.py | 세 영상 배치와 확인 창 |
| settings.py | 검출기 및 FastAPI 주소 설정 |
| runtime.py | 최신 영상 처리와 결과 반환 조정 |
| hands_stream_node.py | 기존 실행 경로 호환 진입점 |

기존 hands_node.py/hand_point.py/confirm_template.py/try_hand.py는 과거 단일 사진 서비스의 호환 코드이며
새 실시간 경로에서 실행하지 않는다. 별도의 bridge.py, llm_review.py, speech.py는 제거했다.
음성 코드는 work_ui/fast_api/integrations/speech.py로 옮겼다.

## 검증과 현재 범위

손 검출기·FastAPI 캐시 왕복 테스트, FastAPI 카메라/관측/기존 연결 재사용 테스트,
UI LLM 손 정보 전달 테스트 및 TypeScript/ESLint 검사를 수행한다.
실제 카메라 세 대와 유료 LLM 답변의 최종 확인은 현장에서 필요하다.

손 위치로 로봇 이동, 주먹으로 로봇 정지, 힘 감지, 그리퍼 개방, 손에 공구 전달은 아직 구현하지 않았다.

## 유·무선 자동 전환

영상 입력 경로의 선택은 FastAPI가 담당한다. work_hands 실행 명령과 FastAPI URL은 그대로다.
FastAPI 기본 `CAMERA_TRANSPORT=auto`는 유선 H.264/RTP 직접 영상이 실제 수신되면 카메라별로 direct_udp를 선택하고,
케이블이 없거나 직접 영상이 없으면 기존 ros_topic으로 복귀한다. 송신 쪽 UDP 설정이 꺼져 있으면 토픽을 유지한다.

work_hands는 API가 알려주는 video_connected와 영상의 transport를 사용한다. 따라서 유선 직접 영상이 정상이라면
제어용 rosbridge_connected가 false여도 손 검출을 수행한다. 화면의 카메라 이름 옆에 실제 수신 경로를 표시한다.
관제 제어·로그·음성 통신은 기존 FastAPI의 rosbridge가 계속 맡는다. 직접 UDP 디코더를 work_hands에 만들지 않는다.

## 유선 직접 영상 FPS

직접 UDP 영상은 15FPS로 제한하지 않는다. FastAPI는 원본 도착 속도로 최신 JPEG를 갱신하며,
검출기는 카메라마다 독립적으로 새 프레임을 대기해 도착 즉시 받는다. 느린 카메라가 다른 카메라를 막지 않는다.
직접 영상이 활성화된 동안에는 max_fps=45 추론 지연도 적용하지 않고 처리 가능한 속도로 실행한다.
처리가 입력보다 느리면 중간 프레임을 쌓지 않고 카메라별 최신 프레임으로 교체해 지연을 줄인다.
카메라/송신 프로그램이 15FPS만 보내면 수신기에서 원본보다 많은 프레임을 만들지는 않는다.
무선/대체 ros_topic 경로의 15FPS 제한은 유지한다.
