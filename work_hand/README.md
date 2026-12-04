# work_hand

관제가 넘긴 탑뷰 사진 한 장에서 MediaPipe로 손을 찾고, 손바닥 중심 픽셀을 로봇 베이스 좌표계의 XY(mm)로 변환하는 ROS 2 노드입니다.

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
  -p config_dir:="$PWD/src/work_project/work_bringup/config"
```

MediaPipe가 시스템 Python에 설치된 환경에서는 `ros2 run work_hand work_hand`로 시작할 수 있습니다. `model_path`의 기본값은 `WORK_HAND_MODEL` 환경변수입니다. `config_dir`를 생략하면 기존 프로젝트의 설정 경로를 사용합니다.

`cameras.yaml`의 `top_view.homography`가 가리키는 보정 파일을 읽습니다. 입력은 보정에 사용한 탑뷰와 같은 해상도, 방향, 화각이어야 합니다. 기본 해상도는 640×480이며 `image_width`, `image_height` 파라미터로 지정할 수 있습니다.

## 관제에서 호출

1. 홈 위치에 도착하면 기존 `/work/vision/capture_image`에 `view_id=top_view`로 사진을 요청합니다.
2. 받은 `CompressedImage`를 `view_id=top_view`와 함께 `/work/hand/locate` (`work_interfaces/srv/LocateHand`)에 넘깁니다. 응답의 `stamp`는 입력 영상의 촬영 시각입니다.
3. `success`, `found`, `palm_open`, `has_point`가 모두 참이면 `point_mm[:2]`를 접근용 XY로 읽습니다. `pixel_uv`는 손목과 네 손가락 뿌리 랜드마크의 평균입니다. 여러 손을 검출하면 기본적으로 좌표를 반환하지 않습니다.
4. 관제에서 정한 접근 높이와 손목 카메라의 깊이로 후속 동작을 진행합니다. `point_mm[2]`는 서비스 형식에 포함된 보정 평면의 높이(`table_z_mm`)입니다. 실제 손 높이는 손목 카메라에서 확인합니다.

손이 보이지 않으면 `success=true, found=false`입니다. 손가락이 충분히 펴지지 않으면 손 위치 픽셀만 반환합니다. `palm_open`은 영상에서 손가락이 펴진 정도를 뜻하며, 손바닥이 위를 향하는지는 손목 영상에서 확인해야 합니다. `confidence`는 MediaPipe의 왼손·오른손 분류 점수입니다.

호모그래피의 XY는 보정 평면에 투영한 근사값입니다. 손이 평면에서 높을수록 투영 오차가 생길 수 있습니다. 저장소의 탑뷰 호모그래피는 임시 보정값이므로 실기 접근에 사용하기 전에 현장에서 위치를 확인해야 합니다.

## 추가 검증 및 통합 범위

- 기존 서비스 이름, LocateHand 요청/응답, 손 펼침 필수 조건, 복수 손 보류를 기본값으로 사용합니다.
- 기본값 `reject_multiple:=true`에서는 복수 손 검출 시 좌표를 반환하지 않습니다 (`success=true`, `found=false`, `has_point=false`, reason 제공).
- 촬영 시각이 0이거나 잘못된 요청은 INVALID_REQUEST로 반환합니다. 응답 stamp는 원본 영상과 같습니다.
- work_hand는 한 프레임만 처리합니다. 정지 XY 확인이 필요하면 관제에서 별도 합의 후 여러 프레임을 요청해야 합니다. 이 패키지는 카메라를 직접 열거나 이동 요청을 보내지 않습니다.
- 손목 카메라의 정밀 XYZ는 관제가 호출한 비전의 LocateHandDepth가 측정합니다. 촬영 자세 이동과 전달은 관제가 호출한 로봇의 HandOff(APPROACH/TRANSFER)가 담당합니다.

### 단위 테스트 (ROS 없이)

```bash
cd ~/cobot2_ws/src/work_project/work_hand
python -m unittest discover -s test -v
```

실기에서는 반드시 보정 해상도, 좌표 정확도, 가림, 작업자 구역 및 별도의 로봇 안전 기능을 검증해야 합니다. 단일 프레임 검출이나 손 펼침은 공구 전달 안전을 보장하지 않습니다.

통합본에서는 복수 손이 보이면 좌표를 반환하지 않습니다. 단일 영상 계약은 유지합니다.
