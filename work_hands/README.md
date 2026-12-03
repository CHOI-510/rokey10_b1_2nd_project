# work_hands — 로봇 카메라 영상에서 작업자 손 인식

로봇 카메라에서 전송받는 **연속 영상에서 손을 인식하는지 확인**하는 패키지.
`hands_stream`은 기존 관제와 동일한 카메라 설정을 읽어 영상을 구독하고, 손 위치 표시 영상과 검출 상태를 발행한다.
기존 `hands_node`의 단일 프레임 서비스도 유지한다. `hands:=true`는 이 서비스를 실행하는 옵션이며 스트림 노드는 별도로 실행한다.
관제 작업 순서(`fetch`)와 로봇 동작에는 아직 연결하지 않았다.

## 구조 (work_assembly 와 같은 방식)
- **카메라를 직접 열지 않는다.** `work_common.camera_topics.camera_topics()`와 상위 `work_bringup/config/cameras.yaml`을 재사용한다.
- `hands_stream`: ROS 카메라 토픽을 지속 구독한다. `topic`/`real`은 `/camera/...`, `udp`는 기존 `work_vision/udp_camera`가 발행하는 `/camera_udp/...`를 사용한다.
- `hands_node`: 관제가 `CaptureImage`로 받은 프레임을 `LocateHand`로 넘기는 기존 서비스 경로다.
- 좌표는 OpenCV 결과(픽셀)에 고정 카메라 보정값(`cameras.yaml` 의 `homography` + `table_z_mm`, 비전 담당 파일)을 **읽기만** 해서 계산한다.
- GPT-4o 는 좌표에 쓰지 않는다 (5~15초, 부정확). `hands.yaml llm_confirm: true` 면 "손바닥을 펴고 받을 준비가 됐나"만 한 번 묻는다.
- 손은 **작업대 위에 펴서 올려 둔다**고 가정한다 → z = 작업대 윗면. 로봇은 손까지 내려가지 않고 그 위 정해진 높이에서 멈춰
  사람이 잡아 당기면 놓는다 (2단계, 로봇 담당).

| 파일 | 상태 | 내용 |
|---|---|---|
| `hands_stream_node.py` | 구현 | 관제 카메라 설정 재사용, 연속 영상 구독, 결과·미리보기 발행 |
| `stream.py` | 구현 | raw/압축 영상 디코딩, 최신 프레임·수신 만료 관리 |
| `hand_detector.py` | 구현 | OpenCV BGR → MediaPipe Tasks 랜드마크 → `Hand(u, v, palm_open, confidence)` 또는 `None` |
| `confirm_template.py` | 바꿔도 됨 | GPT-4o 확인 프롬프트 (`llm_confirm: true` 일 때만) |
| `hand_point.py` | 그대로 | 검출 결과 검사, 신뢰도 기준, 픽셀 → base 좌표 |
| `hands_node.py` | 그대로 | 서비스 `/work/hands/locate`(`LocateHand`), 점검 `/work/hands/check`(`SelfCheck`) |
| `try_hand.py` | 그대로 | ROS 없이 사진 파일로 시험 |
| `config/hands.yaml` | 조정 | `min_confidence`, `llm_confirm`, `detector` |

## 실시간 영상으로 확인 (기본 사용)

카메라 송신과 필요시 UDP 수신기는 기존 관제/카메라 쪽에서 먼저 실행되어 있어야 한다.
`hands_stream`은 영상 구독과 인식만 담당하며 로봇 이동 명령을 보내지 않는다.
카메라가 원격 ROS 토픽을 송신한다면 송수신 PC의 `ROS_DOMAIN_ID`, 네트워크 및 시각 동기화가 필요하다.
아래 명령은 워크스페이스 빌드/source, MediaPipe 설치 및 `WORK_HAND_MODEL` 설정 후 실행한다.

```bash
# 원격 카메라의 robot_view JPEG 토픽 구독 (기본)
ros2 run work_hands hands_stream --ros-args -p view_id:=robot_view -p camera_mode:=topic -p topic_format:=compressed

# 원격 카메라가 raw Image 를 발행하는 경우 (위 명령 대신)
ros2 run work_hands hands_stream --ros-args -p view_id:=robot_view -p camera_mode:=topic -p topic_format:=raw

# 관제가 camera_mode:=udp 로 실행되어 UDP 수신기가 이미 동작 중인 경우
ros2 run work_hands hands_stream --ros-args -p view_id:=robot_view -p camera_mode:=udp
```

UDP 수신기가 아직 없다면 별도 터미널에서 기존 `ros2 run work_vision udp_camera --ros-args -p udp_port:=5000`을 실행한다.
기존 포트 순서는 `top_view=5000`, `side_view=5001`, `robot_view=5002`다. 같은 포트의 수신기를 중복 실행하지 않는다.
`camera_mode:=real`도 지원하지만 스트림 노드 자체가 카메라 드라이버를 실행하지는 않는다.
`view_id:=top_view` 또는 `side_view`로 바꾸면 해당 카메라를 검사한다.
별도 관제 설정 경로를 사용한다면 관제와 동일한 `-p config_dir:=/절대/설정/경로`를 넘긴다.

실행하면 **OpenCV 미리보기 창이 기본으로 열린다.** 수신 영상 위에 손의 21개 관절·연결선,
경계 상자·손바닥 중심과 손 펼침 여부를 표시한다. `Q`, `ESC` 또는 창 닫기로 종료한다.
영상이 없으면 `WAITING FOR CAMERA`, 오래된 영상이면 `STALE FRAME` 화면을 보여 준다.
창을 띄우지 않는 실행은 `-p show_preview:=false`를 추가한다. 로컬 창은 데스크톱 화면 환경이 필요하다.

추가 확인용 출력:

```bash
# JSON 상태: found, palm_open, pixel_uv, confidence, stamp, inference_ms 등
ros2 topic echo /work/hands/stream/result

# 영상 뷰어에서 /work/hands/stream/preview/compressed 선택
ros2 run rqt_image_view rqt_image_view
```

미리보기에는 검출된 손 모두의 관절·경계 상자·손바닥 중심을 표시한다.
화면 위쪽에는 `HANDS: 2`와 같은 개수가, 각 손 옆에는 `Left open=... score=...` 또는
`Right open=... score=...`가 표시된다. Left는 파란색, Right는 초록색이다.
좌우는 화면상의 위치가 아니라 사람의 신체 기준이며, 분류할 수 없는 라벨은 `Unknown`으로 표시한다.
송신 영상 자체가 좌우 반전된 경우 `-p input_is_mirrored:=true`로 좌우 라벨만 보정한다.
화면과 픽셀 좌표를 뒤집지는 않는다. 거울 영상에 따른 라벨 반전은
[MediaPipe 공식 설명](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker?tab=Python)을 따른다.

`result` JSON의 `hands` 배열에는 손별 `handedness`, `palm_open`, `confidence`, `pixel_uv`가 있고,
`hand_count`는 신뢰도 필터를 통과한 손의 개수다. `status=ok`이고 손이 없으면 `hands=[]`,
`hand_count=0`이며 영상/추론 문제 시에는 둘 다 null이다.
기존 최상위 `pixel_uv`, `confidence`, `palm_open`, `handedness`는 가장 큰 손 하나의 값이다.
손 순서는 면적순이며 추적 ID가 아니다. 한 프레임에서 같은 좌우 라벨이 나올 수도 있고 강제로 바꾸지 않는다.
상태 토픽은 `std_msgs/String`의 JSON이며 `status=ok`일 때만 `found`가 true/false다.
영상 대기(`waiting`), 수신/촬영 시각 만료(`stale`), 디코딩·추론 오류(`error`)에서는 `found=null`이다.
영상이 끊기면 새 미리보기를 발행하지 않으므로 뷰어의 마지막 화면과 함께 상태 토픽을 확인한다.
촬영 시각이 0이면 수신 시간만으로 만료를 검사한다. UDP는 기존 수신기가 넣은 수신 시각을 사용하며
송신기가 같은 화면을 반복 전송하는 상황까지 판별하지는 못한다.

`max_fps`(기본 10.0)는 처리 빈도의 상한이며 실제 속도는 장비에 따라 낮아질 수 있다.
`frame_timeout_s` 기본값은 공통 `cameras.yaml`의 1.5초다. 최신 프레임만 처리하며 중간 프레임은 건너뛴다.
스트림은 단일 프레임 IMAGE 추론을 반복한다. 시간 기반 손 추적이나 프레임 간 안정화는 아직 적용하지 않았다.
GPT 확인과 작업대 좌표 변환은 기존 서비스 경로에만 적용하며 스트림은 픽셀 인식을 확인한다.

## 설치 및 모델 설정
ROS를 실행하는 Python 환경에 MediaPipe를 설치한다. OpenCV는 패키지의 rosdep 의존성(`python3-opencv`)으로 설치된다.

```bash
python3 -m pip install 'mediapipe>=0.10.14,<0.11'
mkdir -p "$HOME/models"
curl -fL 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task' -o "$HOME/models/hand_landmarker.task"
export WORK_HAND_MODEL="$HOME/models/hand_landmarker.task"
```

공식 [MediaPipe Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker?tab=Python)의 Tasks IMAGE API를 사용한다.
모델은 자동 다운로드하지 않는다. 서비스는 `config/hands.yaml`의 `detector.model_path`(절대 경로 권장),
빈 값이면 `WORK_HAND_MODEL`을 사용한다. 사진 시험은 `--model /절대/경로/hand_landmarker.task`로도 지정할 수 있다.
의존성이나 모델이 없으면 점검 서비스에 초기화 실패 이유가 표시된다.

워크스페이스 루트에서 빌드하고 환경을 적용한다.

```bash
colcon build --symlink-install --packages-select work_hands
source install/setup.bash
```

## 검출 방식
- `detect_all()`은 최대 `detector.num_hands`개(기본 2)의 손과 각각의 좌우 분류·랜드마크를 반환한다.
  스트림은 이 손들을 모두 표시한다. 스트림의 `-p num_hands:=2`로 상한을 지정할 수도 있다.
- 기존 단일 손 서비스/사진 시험의 `detect()`는 호환성을 위해 가장 큰 손 하나를 반환한다.
- 손목과 네 손가락 뿌리(0, 5, 9, 13, 17)의 평균을 손바닥 중심 픽셀로 반환한다.
- `palm_open`은 엄지를 제외한 네 손가락의 PIP 각도와 손목으로부터의 거리를 이용한 휴리스틱이다.
  손바닥 앞/뒷면이나 물건을 받을 준비 여부를 구별하지 않는다. 가림·기울기·실제 작업 환경에 대한 검증이 필요하다.
- `confidence`는 MediaPipe가 제공하는 **왼손/오른손 분류 점수**이며 손 존재 확률이 아니다.
  손 검출/존재 임계값은 별도의 `detector.min_detection_confidence`로 설정한다.
- 기존 JPEG 서비스와 보정 좌표 변환을 사용한다. 실제 검출 시간은 장비에서 측정해야 한다.

## 보조: 저장된 사진 시험 및 기존 서비스
```bash
ros2 run work_hands try_hand ~/hand.jpg                    # 검출만. 손 위치를 그린 hand_hand.jpg 저장
ros2 run work_hands try_hand ~/hand.jpg --view top_view    # + 좌표 (top_view 보정값 필요)
ros2 run work_hands try_hand ~/hand.jpg --confirm          # + GPT-4o 확인 (API 비용)

ros2 launch work_bringup system.launch.py hands:=true                       # 내 노드 + 나머지는 fake
ros2 launch work_bringup system.launch.py mode:=real hands:=true ...        # 실제 (기본은 real 에서도 실행 안 함)
```
fake 시나리오: `scenario:=no_hand`(손 없음), `scenario:=fist`(주먹, `palm_open=false`).

## 응답 규칙 (`LocateHand.srv`)
- 손이 없거나 신뢰도가 낮으면 `success=true, found=false` (오류가 아님). 검출기 없음·사진 오류·API 실패만 `success=false`.
- `has_point=false`: 그 카메라에 보정값이 없음 (손목 카메라, 또는 `table_z_mm` 미정). 픽셀 `pixel_uv` 는 그래도 준다.

## 2단계 (기능이 되면, 다른 담당과 함께)
`PickPlace` 에 `HAND_WAIT`(쥔 채 대기)·`GIVE`(고정 높이 → 당기는 힘 감지 → 놓기) 추가, `fetch.py` 에 손 건네기 분기와
못 찾으면 트레이로 가는 fallback, `control.yaml views.hand_check`, preflight 항목. 버릴 때는 이 패키지와 이 PR 을 되돌리면 된다.
