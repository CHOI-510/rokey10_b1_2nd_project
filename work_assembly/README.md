# work_assembly — 로컬 조립 판정 및 실행 가이드

관제가 조립 상태를 확인할 때 손목뷰 사진 한 장을 촬영해 `/work/assembly/judge`로 보냅니다. 기본 판정기는 **팀의 SmolVLM2-2.2B LoRA 어댑터 `smolvlm2_v2`**입니다. 팀의 **YOLO 조립 분류기**도 같은 서비스에서 선택할 수 있습니다. 두 로컬 백엔드는 조립 판정에 OpenAI API 키가 필요 없으며, 모델 로딩이나 추론에 실패하면 관제에 오류를 반환합니다.

이 문서는 로컬 판정 통합 변경을 적용한 코드 기준입니다. 기준 커밋 `4a12317`의 `main`에서는 관측 모델을 실행할 수 있지만, 관제 완료 판정은 GPT-4o를 사용합니다. README와 통합 코드를 함께 반영해야 아래 명령을 사용할 수 있습니다.

## 1. 판정 흐름과 모델 선택

| 기능 | ROS 인터페이스 | 동작 |
| --- | --- | --- |
| 조립 시작 점검 | `/work/assembly/check` · `work_interfaces/srv/SelfCheck` | 선택한 판정기의 초기화 상태를 확인합니다. 사진 추론은 실행하지 않습니다. |
| 관제 조립 판정 | `/work/assembly/judge` · `work_interfaces/srv/JudgeAssembly` | 관제가 보낸 JPEG와 `step_id`를 받아 `PASS`, `FAIL`, `UNSURE`를 반환합니다. |
| 선택형 단계 모니터 | `/work/assembly/stage` · `std_msgs/msg/String` | 카메라 프레임에서 예측한 단계 번호를 JSON으로 발행합니다. 관제 완료 판정은 서비스 요청에 첨부된 사진으로 수행합니다. |

관제에서 **조립 시작** 또는 **다 했어**를 입력하면 `view_assembly` 자세를 요청하고, `robot_view`를 촬영한 뒤, 사진을 판정 서비스로 보냅니다. 관제는 `PASS`에서 다음 단계로 진행합니다. `FAIL`, `UNSURE`, 서비스 오류나 타임아웃이면 해당 단계를 유지합니다. 연속 미통과 횟수가 설정값에 도달하면 관제 GUI의 **직접 확인 후 통과**를 사용할 수 있습니다. 수동 통과는 모델 검증 결과와 구분해 기록합니다.

| `assembly_judge_backend` | 파일 | 실행 장치 |
| --- | --- | --- |
| `smolvlm2` · 기본값 | `~/work_models/smolvlm2_v2/` | CUDA 사용 가능 시 FP16, 그 외 CPU FP32 |
| `yolo` | `assembly_yolo11n.pt` | 현재 조립 YOLO 코드에서는 CPU |
| `yolo` | `assembly_yolo11n.engine` · YOLO 선택 시 기본 경로 | NVIDIA GPU 0과 호환되는 TensorRT 런타임 |
| `gpt4o` · 명시적으로 선택 | 기존 기준 문장, 참조 사진, OpenAI 설정 | 기존 API 판정 경로 |

팀원의 관측 기능은 [`bd9c6a7` 병합 커밋](https://github.com/CHOI-510/rokey10_b1_2nd_project/commit/bd9c6a7a26bf36223da98e32b5c4f90e40e5841c)에 들어갔습니다. 이후 완료 판정 서비스에 YOLO를 먼저 연결해 검증했고, 현재 통합본은 SmolVLM2를 기본으로 선택합니다. 로컬 백엔드의 실패 시 GPT-4o로 자동 전환하는 동작은 없습니다.

### 관제 단계와 모델 단계 매핑

| 관제 `step_id` | 기대 모델 단계 | 팀 참조 기준에서 새로 확인하는 상태 |
| --- | --- | --- |
| `start` | 1 | 흰 밑판만 놓여 있고 장착된 부품이 없음 |
| `step1` | 2 | 검은 고리형 손잡이 1개 |
| `step2` | 3 | 파란 집게 2개 |
| `step3` | 4 | 빨강·초록 표시 기어 각 1개 |
| `step4` | 5 | 손잡이와 두 기어 사이의 작은 연결부품 2개 |

2~5단계는 앞 단계의 장착 상태를 포함합니다. 작업대에 따로 놓인 부품은 장착으로 세지 않습니다. 실제 기댓값은 [`recipe.yaml`](../work_bringup/config/recipe.yaml)의 `stage`이며, 오른쪽 열은 팀 참조 ZIP의 설명입니다. 통합본의 작업자 안내 문구에는 아직 일부 일반적인 표현이 남아 있습니다.

- 모델 단계가 기대 단계와 같으면 `PASS`, 낮으면 `FAIL`, 높거나 판별할 수 없으면 `UNSURE`입니다.
- YOLO는 320×320 분류를 사용합니다. 최고 점수가 `criteria.yaml`의 기본 기준인 0.70 미만이거나 1·2위 점수 차이가 0.04 미만이면 `UNSURE`입니다.
- SmolVLM2는 단계 번호만 사용합니다. 신뢰도 점수는 서비스의 숫자 필드에서 `0.0`, 판정 기록에서 `null`, 조립 노드 로그에서 `N/A`로 표현합니다. `PASS (0.00)`는 신뢰도가 0이라는 의미가 아닙니다.
- 서비스 응답의 `success=True` 또는 호출 로그의 `OK`는 판단 결과를 정상적으로 받았다는 뜻입니다. 단계가 통과했는지는 `verdict=PASS` 또는 `INSPECT … -> PASS`로 확인합니다.

## 2. 소스 반영과 ROS 빌드

기준 환경은 **Ubuntu 24.04, ROS 2 Jazzy, 시스템 Python 3.12**, 워크스페이스는 `~/cobot2_ws`입니다. Jazzy 워크스페이스를 Ubuntu 22.04의 기본 Python 환경에 그대로 복사해 실행하는 방식은 이 가이드의 재현 환경과 다릅니다. 집 RTX 2060에서도 동일한 ROS 환경을 준비하거나, 우선 모델만 별도 Python 환경에서 점검합니다.

### 새 작업 트리에 통합본 적용

코드 변경이 아직 포함되지 않은 작업 트리에서는 동봉된 `assembly-local-backends.patch`를 사용합니다. 이 패치는 `4a12317` 기준이고, YOLO 판정 연결, SmolVLM2 기본 판정, 비전 Python·장치 지정 변경을 한 번에 포함합니다. 이전의 개별 YOLO·SmolVLM2·비전 패치를 모두 적용한 작업 트리에서는 README만 교체하면 됩니다. 모델 파일은 Git 변경과 별도로 준비합니다.

아래 예시는 `README.md`와 패치 파일을 모두 `~/Downloads`에 둔 경우입니다. 이미 프로젝트 폴더에 있는 파일이라면 절대 경로만 바꾸면 됩니다. 깨끗한 작업 트리에서 작업 브랜치를 만든 다음 아래를 실행합니다.

```bash
cd "$HOME/cobot2_ws/src/work_project"
git status --short --branch
git rev-parse --short HEAD

git apply --check "$HOME/Downloads/assembly-local-backends.patch" &&
  git apply "$HOME/Downloads/assembly-local-backends.patch" &&
  cp "$HOME/Downloads/README.md" work_assembly/README.md &&
  git diff --check
```

### 빌드

기존 팀 프로젝트의 로봇, 카메라, MoveIt 패키지가 별도 워크스페이스에 있으면 팀에서 사용하는 underlay를 먼저 source합니다. 첫 설치는 전체 워크스페이스를 한 번 빌드하고, 기존 빌드가 있다면 아래 변경 패키지를 다시 빌드합니다.

```bash
cd "$HOME/cobot2_ws"
source /opt/ros/jazzy/setup.bash
# 별도 팀 underlay를 사용하는 PC에서만 그 underlay의 install/setup.bash를 source합니다.
colcon build --symlink-install
source install/setup.bash
```

```bash
cd "$HOME/cobot2_ws"
source install/setup.bash
colcon build --symlink-install --packages-select work_assembly work_vision work_bringup work_control
source install/setup.bash

ros2 pkg prefix work_assembly
ros2 interface show work_interfaces/srv/JudgeAssembly
ros2 launch work_bringup system.launch.py --show-args |
  grep -E 'assembly_judge_(backend|model|python)|vision_(python|device)'
```

`--show-args` 출력에 두 종류의 인자가 모두 있어야 합니다. 실행 옵션을 바꾸거나 Python 라이브러리만 업그레이드할 때는 실행 중인 노드를 종료하고 다시 시작하면 됩니다.

## 3. 모델 파일과 Hugging Face 캐시

이 가이드의 공통 위치는 `~/work_models`입니다. 기존에 `~/cobot2_ws/src/work_project/work_models` 또는 `~/Downloads/work_models`를 쓴 경우, 아래 명령에서 확인된 절대 경로를 써도 됩니다.

```text
~/work_models/
├── smolvlm2_v2/
│   ├── adapter_config.json
│   └── adapter_model.safetensors
├── assembly_yolo11n.pt
├── assembly_yolo11n.engine   # YOLO 조립 GPU 실행 시 선택
├── tool_best.pt             # 공구 세그멘테이션
├── tool_best.engine         # 공구 GPU 엔진 선택 시
├── hang_best.pt             # 걸기 세그멘테이션
└── hang_best.engine         # 걸기 GPU 엔진 선택 시
```

- `work_models.zip`을 확인한 결과 `assembly_yolo11n.pt`와 `smolvlm2_v2/`가 들어 있습니다. 홈 디렉터리에서 풀면 `~/work_models/` 아래에 배치됩니다.
- `assembly_yolo11n.engine`, `tool_best.*`, `hang_best.*`는 팀에서 받은 파일을 별도로 복사합니다. 필요하지 않은 형식은 생략할 수 있습니다.
- `assembly_kit_criteria_and_references.zip`에는 단계 설명, 검토용 `criteria.yaml`·`recipe.yaml`, 단계별 RealSense 대표 사진 2장씩 총 10장이 들어 있습니다. 대표 사진은 기존 학습 분할에서 선정됐으므로 독립 검증에는 별도로 촬영한 사진을 사용합니다. ZIP의 설정 전체를 덮어쓰는 작업은 로컬 모델 실행의 필수 단계가 아닙니다.
- `smolvlm2_v2/`는 PEFT 어댑터 폴더입니다. `adapter_config.json`이 지정하는 베이스 가중치 `HuggingFaceTB/SmolVLM2-2.2B-Instruct`는 첫 실행 시 Hugging Face에서 받습니다. 기본 캐시는 `~/.cache/huggingface/hub`입니다. 최초 한 번은 인터넷과 베이스 모델 및 다운로드 임시 공간을 확보합니다. 집 테스트 로그에서는 약 9GB의 모델 파일이 재구성됐습니다.

```bash
unzip -l "$HOME/Downloads/work_models.zip"
unzip -n "$HOME/Downloads/work_models.zip" -d "$HOME"
test -s "$HOME/work_models/smolvlm2_v2/adapter_config.json"
test -s "$HOME/work_models/smolvlm2_v2/adapter_model.safetensors"
ls -lh "$HOME/work_models"
df -h "$HOME"
```

로컬 가중치, 캐시, `.env`, 작업자 사진과 판정 기록은 Git 커밋에서 제외합니다.

## 4. Python 가상환경

ROS의 Python과 동일한 버전으로 `--system-site-packages`를 사용합니다. 일반 `ros2 run` 엔트리포인트는 빌드 시 지정된 Python을 쓸 수 있으므로, 아래 런치에서는 모델 노드의 Python 경로를 명시합니다.

```bash
source /opt/ros/jazzy/setup.bash
/usr/bin/python3 --version
# venv 모듈이 없을 때만 설치합니다.
# sudo apt install python3-venv

/usr/bin/python3 -m venv --system-site-packages "$HOME/.venvs/work-assembly"
PY="$HOME/.venvs/work-assembly/bin/python"
"$PY" -m pip install --upgrade pip
```

**CPU 또는 CUDA 중 하나**를 같은 가상환경에 설치합니다. 둘을 별도로 유지하려면 가상환경 폴더를 각각 만들고 실행 명령의 `PY`와 런치 인자를 함께 바꿉니다.

### 4.1 CPU · 집 노트북 GTX 1050 Ti에서 확인한 경로

```bash
PY="$HOME/.venvs/work-assembly/bin/python"
"$PY" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
```

집 노트북의 실제 테스트는 `torch 2.15.0+cpu`와 `torchvision 0.29.2+cpu`에서 진행했습니다. GTX 1050 Ti 4GB는 현재 코드가 모델 전체를 FP16으로 올리는 SmolVLM2 경로에 VRAM 여유가 부족하므로 이 문서의 집 노트북 명령은 CPU를 사용합니다.

### 4.2 CUDA · 공용 RTX 4060 8GB, 집 RTX 2060 12GB

먼저 `nvidia-smi`에서 GPU가 표시되어야 합니다. 그다음 [PyTorch 공식 설치 선택기](https://pytorch.org/get-started/locally/)에서 드라이버에 맞는 Linux/Pip/CUDA wheel 명령을 선택하고, 시스템 `pip` 대신 `"$PY" -m pip`로 설치합니다. 아래는 CUDA 12.6 wheel의 예시이며, CPU wheel을 설치한 기존 가상환경에서도 wheel을 교체하도록 작성했습니다.

```bash
nvidia-smi
PY="$HOME/.venvs/work-assembly/bin/python"
"$PY" -m pip install --upgrade --force-reinstall torch torchvision \
  --index-url https://download.pytorch.org/whl/cu126
```

4060의 8GB와 2060의 12GB 모두 SmolVLM2 단독 FP16 판정을 시험할 수 있습니다. 통합 런치에서는 공구·걸기 YOLO도 같은 GPU를 사용할 수 있으므로, 먼저 조립 판정을 단독 검증한 뒤 전체 런치의 VRAM과 시간을 확인합니다. 모델 카드의 약 5.2GB 수치는 베이스 모델의 영상 추론 조건이며 이 프로젝트의 메모리 실측값은 아닙니다. [SmolVLM2 모델 카드](https://huggingface.co/HuggingFaceTB/SmolVLM2-2.2B-Instruct)

### 4.3 공통 Python 의존성과 확인

아래 버전은 집 CPU 통합 환경에서 확인한 조합입니다. CUDA wheel은 위 단계에서 GPU와 드라이버에 맞춰 선택합니다. NumPy와 OpenCV도 CPU 검증 환경에 맞춰 지정했습니다.

```bash
PY="$HOME/.venvs/work-assembly/bin/python"
"$PY" -m pip install \
  'numpy==1.26.4' 'opencv-python==4.11.0.86' 'pillow==10.2.0' \
  'transformers==5.25.1' 'peft==0.22.0' 'accelerate==1.16.0' \
  'huggingface_hub==2.5.0' 'httpx2==2.16.2' 'num2words==0.5.14' \
  'jinja2>=3.1.6,<4' 'filelock>=4.3.2,<5' 'brotli>=1.2.0,<2' \
  'ultralytics==8.4.226'

source "$HOME/cobot2_ws/install/setup.bash"
"$PY" - <<'PY'
import sys
import cv2, jinja2, rclpy, torch, ultralytics
from work_interfaces.srv import JudgeAssembly
print(sys.executable)
print("OpenCV:", cv2.__version__, "Jinja2:", jinja2.__version__)
print("Torch:", torch.__version__, "CUDA runtime:", torch.version.cuda)
print("CUDA available:", torch.cuda.is_available())
if torch.cuda.is_available():
    print("GPU:", torch.cuda.get_device_name(0))
PY
```

GPU에서 마지막 출력이 `False`라면 현재 SmolVLM2 코드는 CPU로 실행합니다. 드라이버와 동일 가상환경의 PyTorch를 확인합니다. 홈 웹캠을 송신하는 시스템 Python에는 `cv2`도 필요합니다. 모듈이 없을 때는 Ubuntu의 `python3-opencv` 패키지를 설치합니다.

베이스 모델 전체를 본 실행 전에 받아 두려면 아래를 실행합니다. 오프라인 실행은 다운로드가 끝난 **같은 사용자와 캐시 경로**에서 `HF_HUB_OFFLINE=1`을 지정합니다.

```bash
"$HOME/.venvs/work-assembly/bin/python" - <<'PY'
from huggingface_hub import snapshot_download
print(snapshot_download("HuggingFaceTB/SmolVLM2-2.2B-Instruct"))
PY
```

## 5. 판정 노드 단독 실행과 JPEG 검증

이 절에서는 로봇·카메라·관제 런치 없이, 최신 모델 패키지가 빌드된 상태에서 SmolVLM2 단독 판정기를 확인합니다. 통합 런치를 실행할 때는 이 단독 노드를 먼저 종료해 동일 서비스가 두 번 등록되는 상황을 피합니다.

### 터미널 A · SmolVLM2 판정기

```bash
source "$HOME/cobot2_ws/install/setup.bash"
PY="$HOME/.venvs/work-assembly/bin/python"
"$PY" "$(ros2 pkg prefix work_assembly)/lib/work_assembly/assembly_node" \
  --ros-args -p mode:=real -p judge_backend:=smolvlm2 \
  -p judge_model:="$HOME/work_models/smolvlm2_v2"
```

`assembly judge ready (smolvlm2: …)`가 뜰 때까지 기다립니다. CPU와 GPU의 동일 가중치 경로에서는 실행 환경의 CUDA 사용 여부에 따라 장치가 결정됩니다.

### 터미널 B · 서비스 및 고정 이미지 시험

```bash
source "$HOME/cobot2_ws/install/setup.bash"
ros2 service list -t | grep '/work/assembly/'
ros2 service call /work/assembly/check work_interfaces/srv/SelfCheck '{}'
```

`success=True`는 모델 시작 점검 결과입니다. 실제 추론은 아래처럼 **JPEG 한 장**을 보내 확인합니다. `JPEG`는 가지고 있는 파일로, `STEP`은 모델이 판정해야 할 관제 ID로 바꿉니다. 예시 `step2`의 기댓값은 모델 단계 3입니다. 180초는 이 독립 테스트 클라이언트의 대기 시간이며, 관제 기본 20초와는 별개입니다.

```bash
JPEG="$HOME/Downloads/stage3.jpg" STEP=step2 \
"$HOME/.venvs/work-assembly/bin/python" - <<'PY'
import os
from pathlib import Path
import time

import rclpy
from work_interfaces.srv import JudgeAssembly

path = Path(os.environ["JPEG"])
photo = path.read_bytes()
if not photo.startswith(b"\xff\xd8"):
    raise SystemExit(f"JPEG 파일이 필요합니다: {path}")
rclpy.init()
node = rclpy.create_node("assembly_fixed_photo_check")
try:
    client = node.create_client(JudgeAssembly, "/work/assembly/judge")
    if not client.wait_for_service(timeout_sec=10):
        raise SystemExit("판정 서비스 없음: /work/assembly/judge")
    req = JudgeAssembly.Request(product="assembly_kit", step_id=os.environ["STEP"])
    req.job_id = f"jpeg-{time.time_ns()}"
    req.image.format = "jpeg"
    req.image.data = photo
    started = time.monotonic()
    future = client.call_async(req)
    rclpy.spin_until_future_complete(node, future, timeout_sec=180)
    if not future.done():
        raise SystemExit("180초 안에 판정이 돌아오지 않았습니다.")
    res = future.result()
    print(f"{req.job_id} | {req.step_id} | {time.monotonic() - started:.2f}s")
    print(f"success={res.success} verdict={res.verdict} origin={res.origin}")
    print(res.advice or res.reason)
finally:
    node.destroy_node()
    rclpy.try_shutdown()
PY
```

GPU는 같은 JPEG를 입력한 상태에서 별도 터미널의 `nvidia-smi`로 Python 프로세스와 메모리 사용량을 확인합니다. CPU·GPU 비교는 같은 JPEG와 단계 ID를 사용하고, 첫 요청과 이후 요청의 시간을 각각 적습니다. 관제에서 실제로 받아들이는지는 통합 런치 로그에서 확인합니다.

## 6. 집 웹캠으로 전체 관제 흐름 확인

이 구성은 물리 로봇 없이 GUI와 세 카메라 토픽, 실제 비전 노드, 실제 판정 노드를 연결합니다. 웹캠의 같은 프레임을 세 뷰로 발행하므로 실제 카메라 배치나 공구 위치·깊이의 검증에는 사용할 수 없습니다. 작업자는 실제 조립 키트를 보여주거나, 연결 테스트용 단계 사진을 웹캠에 보여줄 수 있습니다.

웹캠과 아래 런치를 두 터미널에서 실행합니다. 이전 카메라 송신기, 단독 `assembly_node`, 이전 통합 런치가 있으면 해당 터미널에서 종료합니다. 이미 실행 중인 다른 도메인의 공용 장비와 분리하려면 두 터미널에 같은 테스트용 `ROS_DOMAIN_ID`를 지정합니다.

### 터미널 A · 내장 웹캠을 세 토픽에 발행

```bash
source "$HOME/cobot2_ws/install/setup.bash"

python3 - <<'PY'
import cv2
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image

cam = cv2.VideoCapture(0)
if not cam.isOpened():
    raise SystemExit("웹캠을 열 수 없습니다. 다른 앱을 닫거나 카메라 번호를 확인하세요.")

rclpy.init()
node = rclpy.create_node("laptop_three_views")
publishers = {
    view: node.create_publisher(
        Image, f"/camera/{view}/image_raw", qos_profile_sensor_data
    )
    for view in ("top_view", "robot_view", "side_view")
}

def publish_frame():
    ok, frame = cam.read()
    if not ok:
        return
    frame = cv2.resize(frame, (640, 480))
    msg = Image(
        height=480, width=640, encoding="bgr8", step=640 * 3, data=frame.tobytes()
    )
    msg.header.stamp = node.get_clock().now().to_msg()
    for view, pub in publishers.items():
        msg.header.frame_id = view
        pub.publish(msg)

timer = node.create_timer(0.1, publish_frame)
print("웹캠 발행 중: top_view, robot_view, side_view", flush=True)
try:
    rclpy.spin(node)
except (KeyboardInterrupt, ExternalShutdownException):
    pass
finally:
    cam.release()
    node.destroy_node()
    rclpy.try_shutdown()
PY
```

### 터미널 B · 홈 CPU용 임시 설정과 통합 런치

`mode:=fake robot:=false`로 fake 로봇을 사용하고 `vision:=true assembly:=true`로 실제 촬영·판정 서비스를 연결합니다. `camera_mode:=topic topic_format:=raw`는 터미널 A의 ROS 영상을 사용합니다. 전체 시작 점검이 `top_view`와 `side_view`, 공구 모델도 확인하므로 `tool_model`과 `hang_model` 경로를 함께 넣습니다.

집 CPU 실측이 약 50초였으므로 아래 임시 설정에서는 **판정 대기만 180초**로 늘립니다. 원본의 기본값은 20초입니다. `control.yaml`이나 소스 코드를 편집할 필요가 없습니다. 아래 모델 경로는 집 노트북에서 실제 사용한 프로젝트 안의 경로입니다.

```bash
source "$HOME/cobot2_ws/install/setup.bash"
REPO="$HOME/cobot2_ws/src/work_project"
PY="$HOME/.venvs/work-assembly/bin/python"
MODEL_DIR="$REPO/work_models"

TEST_CONFIG="$(mktemp -d /tmp/work-home-config.XXXXXX)"
cp -a "$REPO/work_bringup/config/." "$TEST_CONFIG/"
python3 - "$TEST_CONFIG/control.yaml" <<'PY'
import sys
from pathlib import Path
import yaml

path = Path(sys.argv[1])
config = yaml.safe_load(path.read_text())
config["timeouts_s"]["judge"] = 180.0
path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False))
PY

ros2 launch work_bringup system.launch.py \
  mode:=fake robot:=false vision:=true assembly:=true gui:=true \
  camera_mode:=topic topic_format:=raw config_dir:="$TEST_CONFIG" \
  tool_model:="$MODEL_DIR/tool_best.pt" \
  hang_model:="$MODEL_DIR/hang_best.pt" \
  vision_python:="$PY" vision_device:=cpu \
  assembly_judge_backend:=smolvlm2 \
  assembly_judge_model:="$HOME/work_models/smolvlm2_v2" \
  assembly_judge_python:="$PY" assembly_monitor:=false
```

1. GUI의 세 프리뷰에 영상이 보이고 `vision ready … tool_model=True hang_model=True` 및 `assembly judge ready`가 뜨는지 확인합니다.
2. 시작 점검이 끝난 뒤 `assembly: OK`와 필수 항목을 확인합니다. 웹캠은 깊이 영상을 보내지 않으므로 손목 깊이를 요구하는 공구 작업은 제한됩니다.
3. 밑판만 보여준 뒤 **조립 시작**을 누릅니다. `capture_image robot_view`, `assembly/judge OK …s`, `INSPECT start -> PASS`가 같은 작업 ID에 나오면 GUI가 `step1`로 전환됩니다.
4. 각 단계 사진을 보여주고 **다 했어**를 누릅니다. 앞 요청이 타임아웃돼도 추론이 서버에서 계속되는 경우가 있으므로 연속해서 누르지 않습니다.
5. 판정기에서 `PASS`가 보이더라도 관제 로그에 같은 작업 ID의 `OK`와 `PASS`가 있는지 확인합니다. 이미 타임아웃된 요청의 늦은 결과로는 다음 단계로 넘어가지 않습니다.

## 7. 공용 RTX 4060 및 집 RTX 2060 실행

먼저 [단독 JPEG 검증](#5-판정-노드-단독-실행과-jpeg-검증)을 CUDA 환경에서 실행합니다. 동일한 사진을 기준으로 첫 요청과 반복 요청의 시간을 확인한 다음 단독 노드를 끕니다.

공용 노트북의 팀 카메라 구성이 준비돼 있으면 아래처럼 **실제 카메라 + fake 로봇**으로 관제를 실행할 수 있습니다. `camera_mode:=real`은 팀의 `cobot_camera` 런치를 포함하므로 해당 패키지가 빌드되어 있어야 합니다. 팀 설정은 [`cobot_camera.yaml`](../work_bringup/config/cobot_camera.yaml), [`cameras.yaml`](../work_bringup/config/cameras.yaml)에 있습니다. 카메라가 이미 별도 런치로 올려져 있으면 `camera_mode:=topic topic_format:=raw`를 사용합니다. 수신 토픽이 압축이면 발행 형식에 맞춰 `topic_format:=compressed`를 선택합니다.

```bash
source "$HOME/cobot2_ws/install/setup.bash"
PY="$HOME/.venvs/work-assembly/bin/python"
MODEL_DIR="$HOME/work_models"

ros2 launch work_bringup system.launch.py \
  mode:=fake robot:=false vision:=true assembly:=true gui:=true \
  camera_mode:=real \
  tool_model:="$MODEL_DIR/tool_best.pt" \
  hang_model:="$MODEL_DIR/hang_best.pt" \
  vision_python:="$PY" vision_device:=0 \
  assembly_judge_backend:=smolvlm2 \
  assembly_judge_model:="$MODEL_DIR/smolvlm2_v2" \
  assembly_judge_python:="$PY" assembly_monitor:=false
```

공용 PC에서 TensorRT 공구 엔진이 따로 검증돼 있으면 위 두 `.pt` 경로를 `tool_best.engine`과 `hang_best.engine`으로 바꿀 수 있습니다. SmolVLM2와 세그멘테이션 모델이 같은 8GB를 쓰는 구성에서 VRAM 부족이 생기면, 두 공구 모델을 `.pt`로 지정하고 `vision_device:=cpu`로 실행해 조립 판정용 GPU 메모리를 확보합니다. `vision_device`는 공구·걸기 모델의 장치이며 SmolVLM2 장치는 `assembly_judge_python` 환경의 CUDA 사용 가능 여부로 결정됩니다.

실물 로봇을 포함하는 시연은 팀의 [로봇 실행 절차](../work_robot/README.md)와 기존 공용 런치 설정을 따릅니다. 이미 현장에서 검증한 실제 운용 런치에 위 모델 경로와 Python 인자를 추가합니다. 특히 물리 `view_assembly` 위치·시야는 공용 손목 카메라 기준으로 확인합니다. 집 웹캠 테스트 결과는 물리 로봇 동작이나 실물 전체 시연 결과로 사용하지 않습니다.

## 8. YOLO 조립 판정 선택

공구·걸기용 `tool_best.*`, `hang_best.*`와 조립 단계용 `assembly_yolo11n.*`는 서로 다른 가중치입니다. YOLO 조립 판정을 선택하려면 사용할 통합 런치에서 **`assembly_judge_backend:=yolo`**와 **`assembly_judge_model:=<조립 가중치 경로>`**를 지정합니다. `assembly_monitor`는 선택 사항입니다.

먼저 YOLO `.pt` CPU 판정기를 로봇 없이 실행하려면 다음을 사용합니다. 같은 고정 JPEG 시험으로 SmolVLM2와 결과·시간을 비교할 수 있습니다.

```bash
source "$HOME/cobot2_ws/install/setup.bash"
PY="$HOME/.venvs/work-assembly/bin/python"
"$PY" "$(ros2 pkg prefix work_assembly)/lib/work_assembly/assembly_node" \
  --ros-args -p mode:=real -p judge_backend:=yolo \
  -p judge_model:="$HOME/work_models/assembly_yolo11n.pt"
```

TensorRT 경로를 검증하려면 노드를 종료한 뒤 위 모델 경로만 `"$HOME/work_models/assembly_yolo11n.engine"`으로 바꿉니다. 통합 런치에서는 다음 세 인자를 한 세트로 사용합니다.

```text
assembly_judge_backend:=yolo
assembly_judge_model:=$HOME/work_models/assembly_yolo11n.engine
assembly_judge_python:=$HOME/.venvs/work-assembly/bin/python
```

### TensorRT 런타임과 엔진 호환 확인

팀원에게 엔진을 만든 GPU, TensorRT 버전, export 옵션을 확인한 뒤 해당 엔진과 호환되는 런타임을 설치합니다. 다른 GPU나 TensorRT 버전에서 만든 `.engine`은 빌드 옵션에 따라 로딩에 실패할 수 있습니다. 같은 PC에서 원본 `.pt`로 다시 export하는 방법과 필요한 런타임은 공식 문서를 참조합니다. [NVIDIA 호환표](https://docs.nvidia.com/deeplearning/tensorrt/latest/getting-started/support-matrix.html) · [Ultralytics TensorRT](https://docs.ultralytics.com/integrations/tensorrt/)

설치 후 실제 판정에 쓸 가상환경에서 검사합니다.

```bash
PY="$HOME/.venvs/work-assembly/bin/python"
nvidia-smi
"$PY" -c 'import tensorrt, torch; print(tensorrt.__version__, torch.version.cuda, torch.cuda.is_available())'
```

같은 환경에서 조립 엔진을 직접 한 장 추론해 보려면 다음을 실행합니다.

```bash
ENGINE="$HOME/work_models/assembly_yolo11n.engine" \
"$HOME/.venvs/work-assembly/bin/python" - <<'PY'
import os
import numpy as np
from ultralytics import YOLO

model = YOLO(os.environ["ENGINE"], task="classify")
result = model.predict(np.zeros((320, 320, 3), dtype=np.uint8),
                       imgsz=320, device=0, verbose=False)[0]
print("classes:", result.names)
print("probabilities available:", result.probs is not None)
PY
```

이 검사는 엔진 로딩과 분류 출력만 확인합니다. 정확도는 실제 조립 JPEG로 확인합니다. 팀 엔진이 현재 장치와 맞지 않아 새로 내보낼 때는 별도 작업 폴더에서 `YOLO("assembly_yolo11n.pt", task="classify").export(format="engine", imgsz=320, device=0, half=True)`를 실행한 뒤 위 절차로 확인합니다. 이 문서 작성 시 공용 4060의 TensorRT 경로는 아직 실기 검증 전입니다.

## 9. 단계 모니터 선택 실행

관측 로그가 필요한 경우에만 켭니다. 동일 모델을 관제 판정 서비스와 단계 모니터에서 동시에 쓰면 두 프로세스에서 각각 로드하므로 GPU 메모리를 확인합니다.

```bash
source "$HOME/cobot2_ws/install/setup.bash"
"$HOME/.venvs/work-assembly/bin/python" -m work_assembly.assembly_stage_node --ros-args \
  -p backend:=yolo \
  -p model_path:="$HOME/work_models/assembly_yolo11n.pt" \
  -p camera_topic:=/camera/robot_view/image_raw -p source:=raw
```

별도 터미널에서 `ros2 topic echo /work/assembly/stage`로 확인합니다. SmolVLM2 관측을 쓰려면 `backend:=smolvlm2`, `model_path:="$HOME/work_models/smolvlm2_v2"`로 바꿉니다. 통합 런치에서는 `assembly_monitor:=true`와 `assembly_stage_backend`, `assembly_stage_model`, `assembly_stage_python`을 지정합니다. 압축 영상이면 관측 노드의 `source:=compressed`와 압축 토픽을 함께 지정합니다. `roi:='[0.2, 0.15, 0.8, 0.85]'`는 관측 영역을 자르는 선택 설정입니다. 이 ROI는 완료 판정 서비스에는 적용되지 않습니다.

## 10. 로그 해석과 장애 대응

| 증상 | 확인할 항목 |
| --- | --- |
| `assembly_judge_backend` 또는 `vision_python`을 모르는 인자라고 함 | 통합 패치가 적용된 워크스페이스를 다시 빌드했는지, 현재 터미널에서 그 설치본을 source했는지 `ros2 pkg prefix`와 `--show-args`로 확인합니다. |
| `patch does not apply` | 기존 개별 패치가 이미 적용된 상태인지 확인합니다. 전체 런치를 재실행할 때는 패치 적용 명령을 반복하지 않습니다. |
| `No module named ultralytics` 후 `vision/check NO_SERVER` | 비전 노드가 종료된 상태입니다. 같은 가상환경에서 `import ultralytics`를 확인하고 `vision_python`에 해당 Python을 지정합니다. |
| `No module named peft` 또는 `transformers` | `assembly_judge_python`이 실제 실행하는 가상환경에서 공통 의존성을 설치합니다. |
| `apply_chat_template requires jinja2>=3.1.6` | 해당 가상환경에서 Jinja2를 업그레이드한 뒤 판정 노드를 재시작합니다. 모델이 초기화됐더라도 첫 사진 추론에서 이 오류가 날 수 있습니다. |
| `UnixFileLock`에 `_context`가 없다는 로그 | 시스템의 오래된 `filelock`이 로드되는지 확인하고, 4.3.2 이상을 가상환경에 설치합니다. |
| 다운로드 중 `process() takes no keyword arguments` | 해당 환경의 `httpx2`가 구버전 Brotli를 쓰는지 확인합니다. Brotli 1.2.0 이상을 가상환경에 설치합니다. |
| 베이스 `config.json`을 불러오지 못함 | `hf_hub_download`로 `config.json`을 직접 내려받아, 다운로드·압축·접근 오류의 원문을 확인합니다. 캐시·오프라인 변수·남은 디스크 용량도 확인합니다. |
| `nvidia-smi`가 실패하거나 `torch.cuda.is_available()`이 `False` | 드라이버 인식과 같은 가상환경에서의 CUDA wheel을 각각 확인합니다. `vision_device:=0`은 CPU 전용 Torch로 실행할 수 없습니다. |
| GPU 메모리 부족 또는 TensorRT 엔진 로딩 실패 | 단독 판정을 먼저 시험합니다. VRAM이 부족하면 공구 `.pt`를 CPU로 옮겨 비교합니다. 로딩 오류는 엔진을 만든 GPU·TensorRT 버전과 현재 런타임을 확인합니다. |
| GUI에 프리뷰가 뜨는데 `/work/vision/capture_image`가 없음 | 화면 구독과 사진 촬영 서비스는 따로 확인합니다. 런치의 비전 프로세스가 살아 있고 `vision:=true`인지, 서비스를 조회하는 터미널의 ROS 도메인이 같은지 확인합니다. |
| `assembly: OK`인데 조립 시작이 막힘 | 전체 점검의 `robot`, `board_check`, `table_scan` 필수 항목을 확인합니다. 홈 테스트에서는 세 컬러 토픽과 공구 모델이 시작 점검에 필요합니다. |
| 20초 타임아웃 이후 모델 결과가 찍힘 | 관제가 이미 해당 작업을 중단한 상태입니다. 동일 작업 ID로 요청·모델 응답·관제 결과를 대조합니다. 홈 CPU에서는 임시 설정으로 기다리고, 공용 GPU에서는 실제 응답 시간을 재서 운영 설정을 결정합니다. |
| 서비스 `OK`인데 `step2`가 계속 `FAIL/UNSURE` | 기대 단계는 모델 3입니다. 동일 JPEG를 반복해 결과를 비교한 뒤, 단계별로 정답과 한 부품 부족·추가·가림 사진을 따로 테스트합니다. |

설정 파일 다운로드만 확인하는 명령은 다음과 같습니다.

```bash
"$HOME/.venvs/work-assembly/bin/python" -c \
 'from huggingface_hub import hf_hub_download; print(hf_hub_download("HuggingFaceTB/SmolVLM2-2.2B-Instruct", "config.json"))'
```

기본 판정 기록은 `~/work_data/judge/`의 JPEG와 `judgements.jsonl`에 저장됩니다. `job_id`, `step_id`, `backend`, `verdict`, `photo`를 함께 확인합니다. 기존 `try_judge`는 GPT-4o 템플릿 점검용이므로 로컬 두 백엔드의 비교에는 이 문서의 JPEG 서비스 시험을 사용합니다.

## 11. 확인한 결과와 공용 PC 인수 기준

| 항목 | 확인 상태 |
| --- | --- |
| YOLO 조립 `.pt` 로컬 판정 | 팀 예시 사진으로 CPU 서비스 핸들러 확인. 예시 결과는 `PASS` 5장, `FAIL` 3장, `UNSURE` 2장이며 독립 정확도 시험 수치로 사용하지 않습니다. |
| SmolVLM2 CPU 통합 | 팀 LoRA 로딩, `SelfCheck`, 웹캠 촬영, 실제 서비스 응답, 관제와 GUI의 `start → step1 → step2` 진행 확인. |
| 집 CPU 응답 시간 | 확인한 판정 서비스 호출은 49.2~51.2초, 사진 촬영은 약 0.2~0.3초. 기존 관제 20초 설정에서는 시간 초과가 발생했습니다. |
| `step2` 분류 일관성 | 기대 단계 3인 시도에서 모델이 2 또는 4를 반환한 사례가 있었습니다. 실물 손목 JPEG로 반복 검증이 필요합니다. |
| 공용 RTX 4060 및 집 RTX 2060 | 모형 판단 지연, 전체 동시 실행 시 VRAM, 공용 TensorRT 엔진 로딩·추론, 실물 손목 카메라의 전 단계 정확도는 실측 전입니다. |
| 코드 테스트 | 기준 커밋에 통합 패치를 적용해 조립·관제·런치 테스트 244개 통과. 기존 `hands` 관련 런치 테스트 6개 실패가 남아 있습니다. |

공용 PC에서는 승인된 카메라 자세에서 단계별로 완성·미완성 JPEG를 확보하고, 같은 JPEG를 두 백엔드에 넣어 결과를 비교합니다. 특히 미완성 사진이 `PASS`로 기록되는지, `step2`가 모델 단계 3으로 일관되게 분류되는지, 통합 런치에서 판정 응답이 운영 제한 안에 오는지 확인합니다. 최종적으로 `start → step1 → step2 → step3 → step4`의 자동 진행과 나머지 작업이 함께 실행되는지도 기록합니다.

```bash
source "$HOME/cobot2_ws/install/setup.bash"
cd "$HOME/cobot2_ws/src/work_project"
PYTHONPATH="$PWD/work_assembly:$PWD/work_control:$PWD/work_common:${PYTHONPATH:-}" \
  python3 -m pytest -q work_assembly/test work_control/test work_bringup/test/test_launch.py
```
