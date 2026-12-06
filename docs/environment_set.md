# ToolMate 개발 환경 설정

새 Ubuntu PC에 `~/ws_work`를 만들고 ROS 2 Jazzy에서 ToolMate를 빌드하는 절차입니다. 데스크탑 `jeong`에서 아래 구성으로 **23개 패키지 빌드와 Fake 관제 시작 점검**을 확인했습니다. GPU 조립 판정과 실물 로봇·카메라 검증은 각각 별도 단계입니다.

- 기준 환경은 **Ubuntu 24.04 Noble, ROS 2 Jazzy, 시스템 Python 3.12**입니다.
- 워크스페이스는 **`~/ws_work`**, 빌드 결과는 **`~/ws_work/install_toolmate`**를 사용합니다.
- 기존 `~/ros2_jazzy` 소스 설치본이나 다른 로봇 워크스페이스가 있어도 보존할 수 있습니다. 이 가이드에서는 새 터미널에서 **APT로 설치한 `/opt/ros/jazzy`**를 먼저 불러옵니다.
- 조립 가중치와 모델별 세부 검증은 [조립 판정 README](../work_assembly/README.md), 실물 운용은 [로봇 README](../work_robot/README.md)를 참고합니다.

## 1. ROS 2 Jazzy와 빌드 도구 설치

Ubuntu 버전을 확인하고, ROS APT 저장소가 없다면 [ROS 2 Jazzy Ubuntu 설치 가이드](https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html)에 따라 먼저 추가합니다.

```bash
grep -E '^(VERSION_ID|VERSION_CODENAME)=' /etc/os-release

sudo apt update
sudo apt install git unzip python3-tk python3-venv python3-colcon-common-extensions python3-rosdep \
  ros-jazzy-ros-base ros-jazzy-ros2-control ros-jazzy-ros2-controllers \
  ros-jazzy-control-msgs

source /opt/ros/jazzy/setup.bash
ros2 pkg prefix rclpy
ros2 pkg prefix hardware_interface
ros2 pkg prefix control_msgs
ros2 pkg prefix controller_manager
```

네 개의 `ros2 pkg prefix` 결과가 `/opt/ros/jazzy` 아래를 가리켜야 합니다. `ROS_DISTRO=jazzy`는 환경변수 값이므로 이것만으로 APT 설치를 확인할 수는 없습니다. `command -v ros2`가 `~/ros2_jazzy/install/…`를 가리킨다면 기존 소스 설치본을 사용 중인 터미널입니다. `.bashrc`에서 이전 워크스페이스를 자동으로 불러오는 경우에는 그 설정도 확인합니다.

## 2. 워크스페이스에 저장소 5개 클론

새 워크스페이스 기준입니다. 이미 받은 폴더가 있으면 해당 `git clone` 줄만 건너뜁니다.

```bash
mkdir -p "$HOME/ws_work/src"
cd "$HOME/ws_work/src"

git clone --branch main https://github.com/CHOI-510/rokey10_b1_2nd_project.git work_project
git clone https://github.com/CHOI-510/m0609-rg2-simulation.git
git clone https://github.com/CHOI-510/cobot_camera.git
git clone --branch jazzy https://github.com/DoosanRobotics/doosan-robot2.git
git clone https://github.com/ahnisinc/cobot_rg2.git
```

| 폴더 | 이 워크스페이스에서의 역할 |
| --- | --- |
| `work_project` | 관제, 비전, 조립, 로봇, 통합 런치 |
| `m0609-rg2-simulation` | `m0609_gz` 모델. 실물 통합 런치의 MoveIt에서도 사용 |
| `cobot_camera` | 카메라 3대의 ROS 영상 발행. 통합 런치의 `camera_mode:=real`에서 사용 |
| `doosan-robot2` | 공식 Jazzy 소스 참고용. 3절에서 이 복사본을 빌드에서 제외 |
| `cobot_rg2` | 팀 코드와 서비스 이름이 맞는 두산 드라이버, RG2 모델과 관련 패키지 |

## 3. 두산 패키지 중복 제거

공식 저장소와 `cobot_rg2/doosan-robot2`에 `dsr_controller2`, `dsr_common2`, `dsr_msgs2` 등 같은 이름의 ROS 패키지가 있습니다. **`src/doosan-robot2/COLCON_IGNORE`를 추가하고 `src/cobot_rg2/doosan-robot2`를 사용합니다.**

| 출처 | `dsr01`에서 제공하는 로봇 상태 서비스 |
| --- | --- |
| 공식 Doosan Jazzy 브랜치 | `/dsr01/system/get_robot_state` |
| `cobot_rg2`에 포함된 두산 드라이버 | `/dsr01/dsr_controller2/system/get_robot_state` |
| `work_robot`이 기다리는 서비스 | `/dsr01/dsr_controller2/system/get_robot_state` |

두산 패키지를 모두 같은 복사본에서 가져와야 C++ 컨트롤러와 Python DSR 클라이언트의 이름이 맞습니다. `/dsr01/joint_states`는 MoveIt이 구독하는 별도의 관절 상태 토픽입니다. [공식 컨트롤러](https://github.com/DoosanRobotics/doosan-robot2/blob/jazzy/dsr_controller2/src/dsr_controller2.cpp) · [cobot_rg2 컨트롤러](https://github.com/ahnisinc/cobot_rg2/blob/HEAD/doosan-robot2/dsr_controller2/src/dsr_controller2.cpp) · [팀 클라이언트](../work_robot/work_robot/dsr_motion.py)

```bash
cd "$HOME/ws_work"
touch src/doosan-robot2/COLCON_IGNORE

if [ -f src/cobot_rg2/doosan-robot2/COLCON_IGNORE ]; then
  mv --backup=numbered src/cobot_rg2/doosan-robot2/COLCON_IGNORE \
    src/cobot_rg2/doosan-robot2/COLCON_IGNORE.disabled
fi

colcon list --base-paths src |
  grep -E '^(dsr_controller2|dsr_common2|dsr_msgs2|m0609_rg2_bringup|m0609_gz|cobot_camera|work_bringup)[[:space:]]'

colcon list --base-paths src | awk '{print $1}' | sort | uniq -d
```

첫 출력에서 `dsr_*` 세 패키지의 위치가 모두 `src/cobot_rg2/doosan-robot2/…`인지 확인합니다. 마지막 명령은 **출력이 비어 있어야** 합니다. 다른 워크스페이스의 `install/setup.bash`를 중복으로 source하면 설치본 검색 순서가 다시 섞일 수 있습니다.

## 4. 의존성 설치와 빌드

`rosdep`을 처음 설정하는 PC에서는 `sudo rosdep init`을 한 번 실행합니다. `20-default.list`가 이미 있으면 초기화가 완료된 상태입니다.

```bash
cd "$HOME/ws_work"
source /opt/ros/jazzy/setup.bash

rosdep update &&
rosdep install --from-paths \
  src/rokey10_b1_2nd_project \
  src/m0609-rg2-simulation \
  src/cobot_camera \
  src/cobot_rg2 \
  --ignore-src --rosdistro jazzy --skip-keys ament_python -y &&
colcon --log-base log_toolmate build \
  --base-paths src \
  --build-base build_toolmate \
  --install-base install_toolmate \
  --symlink-install \
  --packages-up-to work_bringup cobot_camera dsr_common2 dsr_hardware2
```

`--skip-keys ament_python`은 현재 `cobot_camera/package.xml`에 빌드 도구 의존성으로 기재된 키만 rosdep에서 건너뜁니다. Python 패키지의 빌드 타입은 그대로 사용합니다. `--packages-up-to`는 프로젝트에 필요한 패키지와 그 의존성을 빌드합니다. 옵션 없이 전체를 빌드하면 이동형 양팔용 `dsr_mobile_wbc2`나 다른 두산 모델 패키지도 대상에 들어옵니다.

기존의 `build/`, `install/`, `log/`를 삭제할 필요는 없습니다. 이 절차에서는 `build_toolmate/`, `install_toolmate/`, `log_toolmate/`를 일관되게 사용합니다. 요약에 `stderr output`이 있어도 `failed`나 `aborted`가 없다면 로그의 경고 내용을 확인한 뒤 다음 단계로 진행합니다.

## 5. Fake 관제 점검

새 터미널에서 현재 빌드의 설치본을 불러옵니다.

```bash
cd "$HOME/ws_work"
source install_toolmate/setup.bash

ros2 pkg prefix dsr_controller2
ros2 pkg prefix dsr_common2
ros2 pkg prefix work_bringup

ros2 launch work_bringup system.launch.py \
  mode:=fake robot:=false bringup:=false moveit:=false handoff:=true \
  camera_mode:=topic gui:=true
```

세 패키지 경로가 모두 `~/ws_work/install_toolmate/…` 아래인지 확인합니다. GUI와 `control ready (mode=fake)`가 나온 뒤 `robot`, `board_check`, `table_scan`, `assembly`가 `OK`이고 **“점검을 통과했어요. 준비됐어요.”**가 나오면 기본 기동 검증이 끝난 것입니다. 이 모드에서 카메라·조립 판정·로봇은 Fake 응답을 사용합니다.

## 6. RTX 2060에서 실제 조립 모델만 검증

Fake 런치를 종료하고 진행합니다. 팀에게 받은 `work_models.zip`을 `~/Downloads`에 둡니다. Git에는 모델 설정과 코드가 있으며, 가중치는 별도로 배치합니다.

```bash
nvidia-smi
unzip -n "$HOME/Downloads/work_models.zip" -d "$HOME"
ls -lh "$HOME/work_models/smolvlm2_v2/"{adapter_config.json,adapter_model.safetensors}
```

데스크탑 `jeong`에서 RTX 2060 12GB와 NVIDIA 드라이버가 `nvidia-smi`에 표시되는 것까지 확인했습니다. 아래는 CUDA 12.6 wheel 예시입니다. 다른 PC에서는 [PyTorch 설치 선택기](https://pytorch.org/get-started/locally/)에서 그 PC의 드라이버에 맞는 CUDA wheel을 선택합니다.

```bash
/usr/bin/python3 -m venv --system-site-packages "$HOME/.venvs/work-assembly"
PY="$HOME/.venvs/work-assembly/bin/python"

"$PY" -m pip install torch torchvision \
  --index-url https://download.pytorch.org/whl/cu126 &&
"$PY" -m pip install \
  'numpy==1.26.4' 'opencv-python==4.11.0.86' \
  'transformers==5.25.1' 'peft==0.22.0' 'accelerate==1.16.0' \
  'huggingface_hub==2.5.0' 'httpx2==2.16.2' pillow num2words \
  'jinja2>=3.1.6,<4' 'filelock>=4.3.2,<5' 'brotli>=1.2.0,<2' &&
"$PY" -c 'import torch; print(torch.__version__, torch.version.cuda); print(torch.cuda.get_device_name(0)); print(torch.ones(1, device="cuda"))'
```

`NVIDIA GeForce RTX 2060`과 `device='cuda:0'`가 출력되면 PyTorch GPU 연산까지 확인한 것입니다. 공구·걸기 YOLO도 같은 환경에서 실행하려면 `"$PY" -m pip install 'ultralytics==8.4.226'`을 추가합니다.

```bash
source "$HOME/ws_work/install_toolmate/setup.bash"

"$HOME/.venvs/work-assembly/bin/python" \
  "$(ros2 pkg prefix work_assembly)/lib/work_assembly/assembly_node" \
  --ros-args -p mode:=real -p judge_backend:=smolvlm2 \
  -p judge_model:="$HOME/work_models/smolvlm2_v2"
```

첫 실행에서는 어댑터의 설정에 따라 Hugging Face에서 SmolVLM2 베이스 가중치를 내려받습니다. `assembly judge ready (smolvlm2: …)`가 보이면 로딩이 끝난 것입니다. 다른 터미널에서 `source "$HOME/ws_work/install_toolmate/setup.bash"`를 실행하고 아래를 확인합니다.

```bash
ros2 service call /work/assembly/check work_interfaces/srv/SelfCheck '{}'
```

`success=True`를 확인한 뒤 [고정 JPEG 시험](../work_assembly/README.md#5-판정-노드-단독-실행과-jpeg-검증)으로 같은 사진의 CPU·GPU 응답 시간을 비교합니다. 특히 `step2`는 **모델 3단계**를 기대하며, 관제 기본 판정 제한은 **20초**입니다. `SelfCheck`는 모델 초기화 확인까지 수행합니다. 실제 분류와 시간 측정은 JPEG 시험에서 확인합니다.

## 7. 공용 장비로 통합 실행하기 전 확인

기존에 띄운 Fake/단독 조립 노드는 통합 런치 전에 종료합니다. 공용 노트북의 기존 설치가 `install/`을 사용하면 그 경로를 source합니다. 이 문서에서 새로 만든 분리 빌드는 `install_toolmate/`를 사용합니다. 팀이 사용하는 ROS 도메인과 카메라 설정을 확인한 뒤 [프로젝트 실물 실행 절차](../README.md)에서 실행합니다. 공용 장비의 런치에서 아래 값이 실제 PC와 맞는지 확인합니다.

| 항목 | 확인할 값 |
| --- | --- |
| ROS 통신 | 카메라·관제·로봇 PC의 동일한 `ROS_DOMAIN_ID`와 팀의 DDS 설정. B-1 기본 도메인은 50 |
| 카메라 | `camera_mode:=real`은 `cobot_camera`를 포함. 이미 ROS 영상이 발행 중이면 `camera_mode:=topic`과 실제 발행 형식의 `topic_format` 사용 |
| 카메라 장치와 보정 | 팀 기본 설정의 `/dev/top_view`, `/dev/side_view`, 손목 RealSense 정렬 depth 및 해당 장비의 보정값. PC마다 USB 포트를 확인한 뒤 [udev 규칙](../work_bringup/udev/99-cobot-cameras.rules)을 적용 |
| 실물 로봇과 MoveIt | 팀이 확인한 `robot_host`, `dsr01` 네임스페이스, 관절 상태·서비스와 현장 티칭값 |
| 비전 | 실제 `tool_model`과 `hang_model` 절대 경로, `vision_python`과 `vision_device` |
| 조립 | `assembly_judge_backend:=smolvlm2`, 어댑터 폴더를 가리키는 `assembly_judge_model`, CUDA를 확인한 `assembly_judge_python` |
| 손 전달 | `~/.venvs/toolmate-hand/bin/python`, `~/models/hand_landmarker.task`, FastAPI의 사이드·손목 JPEG |
| UI·DB | [웹 실행](../work_ui/README.md#실행)과 [MongoDB 설정](../work_database/README.md#실행-준비) |

로봇 드라이버가 실행 중이라면 다른 터미널에서 서비스와 토픽을 조회할 수 있습니다.

```bash
source "$HOME/ws_work/install_toolmate/setup.bash"
ros2 service list -t | grep -E 'get_robot_state|check_motion'
ros2 topic info /dsr01/joint_states -v
```

`/dsr01/dsr_controller2/system/get_robot_state`가 팀 프로젝트가 기다리는 상태 서비스입니다. `/dsr01/system/get_robot_state`만 나온다면 사용 중인 두산 설치본의 prefix와 다른 터미널에서 띄운 드라이버를 확인합니다. 둘 다 없다면 컨트롤러 시작 로그와 로봇 연결 상태부터 확인합니다.

## 자주 막히는 지점

| 증상 | 확인·조치 |
| --- | --- |
| `/opt/ros/jazzy/setup.bash: No such file or directory` | `command -v ros2`로 설치 위치를 확인합니다. `~/ros2_jazzy/install/…`은 소스 설치본입니다. 이 문서의 경로를 쓰려면 Ubuntu 24.04에서 Jazzy APT 기반을 설치합니다. |
| `Duplicate package names` | 공식 `src/doosan-robot2`의 `COLCON_IGNORE` 위치와 `colcon list` 출력을 확인합니다. |
| `Cannot locate rosdep definition for [ament_python]` | 4절의 rosdep 명령에 `--skip-keys ament_python`이 있는지 확인합니다. |
| `Findhardware_interface.cmake`, `Findcontrol_msgs.cmake` | 1절의 제어 패키지 설치와 `ros2 pkg prefix`를 확인하고 작업공간을 다시 빌드합니다. |
| `dsr_mobile_wbc2`에서 빌드가 실패함 | 전체 빌드 대신 4절의 `--packages-up-to`를 사용합니다. M0609용 `dsr_hardware2`는 포함합니다. |
| `adapter_config.json`, `adapter_model.safetensors`가 없음 | `~/work_models/smolvlm2_v2/` 아래에 두 파일이 있는지 확인합니다. |
| `nvidia-smi`는 되는데 Torch가 CPU만 표시함 | 노드에 지정한 Python으로 CUDA wheel을 재확인합니다. 시스템 Python과 가상환경의 출력은 다를 수 있습니다. |
| Fake의 `assembly/check`는 `OK`인데 실물 판정이 느림 | Fake는 실제 모델 추론을 실행하지 않습니다. CUDA 가상환경에서 단독 JPEG 시험 후 통합 로그의 판정 시간을 확인합니다. |
