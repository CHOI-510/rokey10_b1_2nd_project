# work_hand

관제가 넘긴 탑뷰 사진과 기존 FastAPI의 사이드·손목 사진을 MediaPipe로 검사하고 결과를 통합하는 ROS 2 노드입니다.
접근용 XY(mm)는 보정된 탑뷰의 손바닥 중심으로만 계산합니다. 기존 `work_hands`를 import하거나 실행하지 않습니다.

### 독립 모델 준비

`work_hand`와 `work_vision`의 기본 모델은 `~/models/hand_landmarker.task`입니다.
기존 모델 파일을 이 위치에 복사하거나 공식 MediaPipe 모델을 설치합니다.
저장소에는 모델 바이너리를 포함하지 않습니다.

```bash
mkdir -p "$HOME/models"
curl -fL https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task -o "$HOME/models/hand_landmarker.task"
```

모델 경로 우선순위는 `model_path` (통합 launch의 `handoff_model`) > `WORK_HAND_MODEL` > 기본 경로입니다.
MediaPipe는 `work_hand`에서만 실행합니다. `LocatePalmMask` 서비스는 관제가 전달하는 손목 RGB PNG 한 장에서 손 검출 상태, 단일 손바닥 중심 및 마스크(이진 PNG)를 산출합니다.
탑뷰 서비스와 동일한 모델 인스턴스를 사용하며, 별도의 FastAPI 영상 조회는 하지 않습니다.
FastAPI 영상 공급과 ROS 서비스 의존성은 그대로 유지합니다.

```text
관제 CaptureImage → 탑뷰 사진 ───────────┐
기존 FastAPI → 사이드·손목 최신 JPEG ───┤
                                      ↓
                         세 카메라 MediaPipe 검출
                                      ↓
                         좌우·자세·유효 시간 통합
                                      ↓
                    기존 /work/hand/locate 응답
```

상시 영상 처리기가 아니라 관제의 서비스 요청마다 세 카메라를 검사합니다.
별도의 카메라 장치·UDP 수신기·rosbridge를 만들지 않으며 launch 파일도 추가하지 않습니다.

## 빌드 및 실행

아래 명령은 ROS 2 Jazzy와 기존 프로젝트 패키지가 설치된 `~/cobot2_ws`를 기준으로 합니다. MediaPipe는 ROS와 같은 Python 버전의 가상환경에 설치합니다.

```bash
cd ~/cobot2_ws
source /opt/ros/jazzy/setup.bash
source install/local_setup.bash
colcon build --base-paths src/work_project/work_hand --packages-select work_hand --symlink-install
source install/local_setup.bash

python3 -m venv --system-site-packages .venv-work-hand
.venv-work-hand/bin/python -m pip install -r src/work_project/work_hand/requirements.txt
mkdir -p data
curl -fL https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task -o data/hand_landmarker.task

ros2 run --prefix "$PWD/.venv-work-hand/bin/python" work_hand work_hand --ros-args \
  -p model_path:="$PWD/data/hand_landmarker.task" \
  -p config_dir:="$PWD/src/work_project/work_bringup/config" \
  -p fastapi_url:=http://127.0.0.1:8000
```

MediaPipe가 시스템 Python에 설치된 환경에서는 `ros2 run work_hand work_hand`로 시작할 수 있습니다. `model_path`의 기본값은 `WORK_HAND_MODEL` 환경변수입니다. `config_dir`를 생략하면 기존 프로젝트의 설정 경로를 사용합니다.

먼저 카메라 송신·기존 rosbridge·FastAPI가 실행되어 있어야 합니다. FastAPI의 `/api/cameras`에서
`SIDE VIEW`, `ROBOT GRIPPER`에 `available=true`인지 확인합니다. 서버가 다른 PC에 있으면 `fastapi_url`을 바꿉니다.
HTTP 프록시 환경변수는 사용하지 않으며 지정한 서버의 영상 API만 읽습니다.
FastAPI가 꺼져 있거나 보조 영상이 모두 없으면 탑뷰 한 대로 조용히 진행하지 않고 좌표 반환을 보류합니다.

현재 작업공간 경로에서는 프로젝트 루트에서 아래처럼 이 패키지만 다시 빌드할 수 있습니다.
ROS와 기존 `work_common`, `work_interfaces`가 빌드된 환경에서 실행합니다.

```bash
cd /home/lee/ws_cobot_pjt/ws_dsr
colcon build --symlink-install \
  --base-paths src/rokey10_b1_2nd_project/work_hand --packages-select work_hand
source install/local_setup.bash
```

`cameras.yaml`의 `top_view.homography`가 가리키는 보정 파일을 읽습니다. 입력은 보정에 사용한 탑뷰와 같은 해상도, 방향, 화각이어야 합니다. 기본 해상도는 640×480이며 `image_width`, `image_height` 파라미터로 지정할 수 있습니다.

## 관제에서 호출

1. 홈 위치에 도착하면 기존 `/work/vision/capture_image`에 `view_id=top_view`로 사진을 요청합니다.
2. 받은 `CompressedImage`를 `view_id=top_view`와 함께 `/work/hand/locate` (`work_interfaces/srv/LocateHand`)에 넘깁니다. 응답의 `stamp`는 입력 영상의 촬영 시각입니다.
3. 서비스가 FastAPI에서 사이드·손목 최신 JPEG를 병렬로 가져와 탑뷰와 함께 검출합니다.
4. `success`, `found`, `palm_open`, `has_point`가 모두 참이면 `point_mm[:2]`를 접근용 XY로 읽습니다. `pixel_uv`는 탑뷰의 손목과 네 손가락 뿌리 랜드마크 평균입니다. 좌표는 카메라 간 평균하지 않습니다.
5. 관제에서 정한 접근 높이와 손목 카메라의 깊이로 후속 동작을 진행합니다. `point_mm[2]`는 서비스 형식에 포함된 보정 평면의 높이(`table_z_mm`)입니다. 실제 손 높이는 `CaptureHandFrame` → `LocatePalmMask` → `MeasureHandFrame` → `LocateHandDepth`로 확인합니다.

탑뷰에 손이 보이지 않으면 `success=true, found=false`입니다. 탑뷰 손은 있지만 통합 조건이 충족되지 않으면
픽셀만 반환하고 `palm_open=false, has_point=false`입니다. `palm_open=true`는 여러 카메라에서 손가락 펼침을
확인했다는 뜻이며 손바닥이 위를 향한다는 의미는 아닙니다. `confidence`는 탑뷰의 좌우 분류 점수입니다.
응답 `reason`에는 최종 판단과 카메라별 좌우·자세·수신 오류가 들어갑니다.

## 통합 규칙과 파라미터

- 기본적으로 탑뷰를 포함한 두 카메라 이상에서 같은 좌우 손의 펼침을 확인해야 좌표를 반환합니다.
- 유효한 다른 영상에서 손이 접혔거나 좌우 분류가 충돌하거나 복수 손이 보이면 반환을 보류합니다.
- 미검출·애매한 자세는 펼침 확인 수에 포함하지 않습니다. 한 카메라가 가려져도 나머지 두 대가 확인하면 진행할 수 있습니다.
- 탑뷰 손이 없으면 다른 카메라에서 손을 찾았더라도 XY를 만들지 않습니다.
- HTTP 영상 나이는 FastAPI 캐시 수신 경과 시간입니다. 전송 시간을 보수적으로 더하고 탑뷰 촬영 시각과 비교합니다.
  실제 하드웨어 동기화가 아니므로 모든 PC의 시계를 맞춰야 합니다. UDP 송신기의 오래된 반복 영상까지 검증하지는 못합니다.
- 좌우 라벨은 같은 사람을 보장하지 않습니다. 한 작업자가 한 손만 내미는 조건을 전제로 하며 사람 ID 추적·3D 재구성은 하지 않습니다.

| ROS 파라미터 | 기본값 | 의미 |
|---|---|---|
| fastapi_url | FASTAPI_URL 또는 http://127.0.0.1:8000 | 기존 영상 서버 |
| camera_timeout_s | 0.4 | 보조 카메라 HTTP 조회 제한, 최대 1초 |
| max_frame_age_s | 1.5 | 추론 종료 시점에도 유효해야 하는 영상 나이 |
| max_camera_skew_s | 0.5 | 탑뷰와 보조 영상의 수신·촬영 시각 허용 차이 |
| min_confirming_views | 2 | 펼침 확인이 필요한 카메라 수, 2 또는 3 |
| mirrored_views | 없음 | 좌우 라벨을 반대로 보정할 카메라 ID 목록 |
| reject_multiple | true | 복수 손 보류. 다중 카메라 모드에서는 false를 허용하지 않음 |

세 카메라 모두 확인하도록 하려면 실행 명령에 `-p min_confirming_views:=3`을 추가합니다.
특정 영상의 좌우 반전이 확인된 경우에만 `-p mirrored_views:="[side_view]"`처럼 지정합니다.
영상 자체나 탑뷰 픽셀 좌표는 반전하지 않고 좌우 라벨만 바꿉니다.

`camera_client.py`는 HTTP JPEG 조회·만료 검사를, `palm.py`는 카메라별 손 검출을,
`multiview.py`는 결과 통합을, `hand_node.py`는 기존 ROS 서비스 응답과 탑뷰 좌표 변환을 담당합니다.

호모그래피의 XY는 보정 평면에 투영한 근사값입니다. 손이 평면에서 높을수록 투영 오차가 생길 수 있습니다. 저장소의 탑뷰 호모그래피는 임시 보정값이므로 실기 접근에 사용하기 전에 현장에서 위치를 확인해야 합니다.

## 추가 검증 및 통합 범위

- 기존 서비스 이름, LocateHand 요청/응답, 손 펼침 필수 조건, 복수 손 보류를 기본값으로 사용합니다.
- 복수 손 검출 시 좌표를 반환하지 않습니다. 탑뷰 자체가 모호하면 `found=false`, 보조 영상만 모호하면 탑뷰 픽셀은 남지만 `has_point=false`입니다.
- 촬영 시각이 0이거나 잘못된 요청은 INVALID_REQUEST로 반환합니다. 응답 stamp는 원본 영상과 같습니다.
- work_hand는 요청당 카메라별 한 프레임을 처리합니다. 기존 관제가 서비스 요청을 반복하여 XY 정지를 확인하는 계약은 유지합니다. 이 패키지는 카메라를 직접 열거나 이동 요청을 보내지 않습니다.
- 손목 카메라의 정밀 XYZ는 관제가 호출한 비전의 MeasureHandFrame이 측정하고 LocateHandDepth가 확정합니다. 촬영 자세 이동과 전달은 관제가 호출한 로봇의 HandOff(APPROACH/TRANSFER)가 담당합니다.

### 단위 테스트 (ROS 없이)

```bash
cd ~/cobot2_ws/src/work_project/work_hand
python -m unittest discover -s test -v
```

실기에서는 반드시 보정 해상도, 좌표 정확도, 가림, 작업자 구역 및 별도의 로봇 안전 기능을 검증해야 합니다. 단일 프레임 검출이나 손 펼침은 공구 전달 안전을 보장하지 않습니다.

서비스 콜백 테스트는 ROS와 빌드된 `work_interfaces`를 source한 Python에서 실행합니다.
ROS가 없는 환경에서는 해당 테스트만 건너뛰고 검출·통합·HTTP 테스트를 수행합니다.
실제 카메라·로봇 통합 시험은 단위 테스트와 별도로 수행해야 합니다.

기존 단일 탑뷰 요청/응답 형식은 유지합니다. UI의 `/api/hands/observations` 전송과 세 영상 미리보기는
이번 서비스에 포함되지 않으므로 기존 `work_hands`의 화면·LLM 연동까지 대체하는 것은 아닙니다.
