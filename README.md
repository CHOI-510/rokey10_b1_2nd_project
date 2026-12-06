# work_project

협동-2 B조1팀: 음성 명령으로 공구를 건네고, 조립 단계를 확인·안내하고, 공구를 타공판에 정리하는 협동로봇.
Ubuntu 24.04 / ROS 2 Jazzy / Doosan M0609 + OnRobot RG2 / RealSense D435i(손목) + 웹캠 2대.

관제(`work_control`)가 작업을 접수하고 ROS 서비스와 Action을 호출합니다. 웹 UI는 FastAPI를 거치고, 손 검출 노드는 보조 영상을 FastAPI에서 읽습니다.

**팀원은 이 순서로 읽는다:** README → [CONTRIBUTING.md](CONTRIBUTING.md)(브랜치·PR 규칙) → [docs/MERGE.md](docs/MERGE.md)(파트별로 볼 파일과 코드 넣는 법) → [docs/INTERFACES.md](docs/INTERFACES.md)(구조·메시지·좌표)

**파트 담당은 내 패키지 README 부터:** [관제](work_control/README.md) · [비전](work_vision/README.md) · [로봇](work_robot/README.md) · [조립 판단](work_assembly/README.md) · [작업자 웹 화면](work_ui/README.md) · [설정값](work_bringup/config/README.md)

| 패키지 | 역할 |
|---|---|
| `work_interfaces` / `work_common` / `work_bringup` | 메시지 / 공통 코드 / launch·설정 |
| `work_control` | 관제: 명령 입구, 큐, 정지·재개, 작업 순서, **조립 단계 진행**, 관제 모니터 GUI |
| `work_vision` | 후크 상태, 공구 위치, 사진 촬영 (카메라 3대) |
| `work_assembly` | 조립 완료 판정 서비스. 기본 SmolVLM2, 선택 YOLO 또는 GPT-4o |
| `work_hand` | MediaPipe 손 검출, 탑뷰 접근 XY, 손목 RGB의 손바닥 마스크 |
| `work_robot` | MoveTo, PickPlace, HandOff, 로봇 상태 (펜던트 비상정지 등 안전 상태 포함) |
| `work_voice` | 문장 입력·해석과 안내 구독 (ROS 마이크·TTS 구현은 아래 참조) |
| `work_database` | 작업 결과·이벤트를 JSONL 및 설정된 MongoDB에 저장 |
| `work_ui` | 작업자 웹 화면 (**ROS 패키지 아님**, `COLCON_IGNORE`). rosbridge 로 관제에 붙는다. [work_ui/README.md](work_ui/README.md) |
| `work_fake` | 장비·API 없이 시험하는 가상 비전·로봇·조립 판단·손 전달 |

## 현재 동작

- 공구 요청은 구성을 따라 트레이에 놓거나 작업자의 손에 전달합니다. 정리는 작업대 공구를 손목 RGB-D로 다시 확인하고 타공판에 겁니다. 기본 `tidy.vision_order: true`에서는 방향이 확인된 후보를 한 번에 하나씩 큐에 넣습니다.
- 조립 시작과 단계 완료는 관제가 손목 사진을 판정 서비스로 보내 확인합니다. 단계 진행은 관제가 관리합니다.
- 웹 음성 입력은 Next.js의 Whisper 경로를 사용하고, 웹 응답 음성은 브라우저에서 재생합니다. ROS 마이크와 ROS TTS의 기본 구현은 각각 미구현 안내와 콘솔 출력입니다.
- 장비 없는 검증은 Fake 실행과 테스트를 사용합니다. 로봇·카메라·모델·MongoDB 연결 상태는 사용하는 PC에서 각각 확인합니다.

[관제](work_control/README.md) · [손 검출](work_hand/README.md) · [조립](work_assembly/README.md) · [비전](work_vision/README.md) · [로봇](work_robot/README.md) · [UI](work_ui/README.md) · [DB](work_database/README.md) · [설정](work_bringup/config/README.md)

## 빌드
```bash
cd ~/ws_work
source /opt/ros/jazzy/setup.bash
colcon build --symlink-install --base-paths src/work_project
source install/setup.bash
```
OpenAI 와 비전 모델에는 `requirements.txt` 의 패키지도 필요하다. API 키는 `.env` 에 넣는다 (`.env.example` 참고).

## 실행
```bash
ros2 launch work_bringup system.launch.py mode:=fake                        # 전부 fake
ros2 launch work_bringup shared_laptop.launch.py                             # 공용 노트북 실물 구성
ros2 launch work_bringup system.launch.py --show-args                       # 인자 전체 보기
```
공용 노트북(`~/ws_work`)에서는 ROS와 작업공간을 source한 뒤
`ros2 launch work_bringup shared_laptop.launch.py`로 실행합니다. 손 전달에는
`~/.venvs/toolmate-hand/bin/python`과 `~/models/hand_landmarker.task`가 필요합니다.
[MediaPipe 설치 절차](work_hand/README.md#빌드-및-실행)를 참고해 해당 경로에 준비합니다.
공구·걸기 모델과 `smolvlm2_v2/`는 `~/ws_work/src/work_project/work_models/`에 둡니다.
조립 판정 Python은 `~/.local/bin/toolmate-assembly-python`을 사용합니다.
필요한 인자는 `ros2 launch work_bringup shared_laptop.launch.py --show-args`에서 확인합니다.

공용 launch는 `rl_samples:=2 rl_hang:=direct rl_handoff:=direct`로 시작합니다.
재측정과 보정을 끄려면 `rl_samples:=1 rl_hang:=none rl_handoff:=none`을 지정합니다.
예전 로컬 모델과 환경은 새 경로가 동작할 때까지 보관합니다. 신규 PC는 [환경 설치](docs/environment_set.md)를 참고합니다.

웹 UI와 영상 API는 각각 별도 터미널에서 실행합니다.

```bash
cd ~/ws_work/src/work_project/work_ui/my-next-app
npm run dev
```

```bash
cd ~/ws_work/src/work_project/work_ui/fast_api/src/fast_api
uv run fastapi dev
```

MongoDB 설정은 [DB README](work_database/README.md)를 참고합니다.

실제 로봇에는 `doosan-robot2`, `m0609_rg2_bringup`·`onrobot-ros2`(수업 패키지), MoveIt(`ros-jazzy-moveit`), `ros-jazzy-realsense2-description`, 그리고 계획 모델 패키지 `m0609_gz` 가 필요하다. 한 작업공간(`cobot2_ws/src`)에 다 넣어 빌드해도 되고 작업공간을 나눠 차례로 source 해도 된다 (패키지 이름으로 찾음). 두산 드라이버 모델은 `work_bringup/urdf/m0609_rg2_driver.urdf.xacro`(두산 원본 xacro + 수업 패키지 `urdf/` 의 RG2 · 브라켓 매크로)라 수업 패키지 판(공용 노트북 판은 `xacro/` 폴더 없음)과 상관없이 뜬다. RG2 · 카메라 매크로가 없으면 그 부분만 빼고 띄우며 launch 첫 줄 `[work] 두산 bringup: ...` 에 무엇을 넣었는지 나온다. `m0609_gz` 는 작업공간 `src/` 에 clone 해서 같이 빌드한다 (빌드에는 ament_cmake 만 필요, Gazebo 는 시뮬레이션을 돌릴 때만): `git clone https://github.com/CHOI-510/m0609-rg2-simulation.git` 후 `colcon build` (저장소 안 `src/m0609_gz` 가 패키지). **수업 bringup(`m0609_rg2_bringup bringup*.launch.py`)은 따로 켜지 않는다**: real 모드에서 OnRobot 드라이버(그리퍼 접속을 뺏음)와 RealSense 노드(손목 카메라를 뺏음)를 같이 띄운다. 떠 있으면 launch 가 경고한다 (`pkill -f OnRobotRGControllerServer`).
| 인자 | 값 (기본값) | 뜻 |
|---|---|---|
| `mode` | **`fake`** / `real` | 실제로 켜지 않은 파트를 fake 로 대신할지 |
| `vision` `robot` `assembly` | `true` / `false` (안 쓰면 mode 에 따름) | `true`: 실제 노드 실행. `false`: fake 모드는 fake 로 대신, real 모드는 실행하지 않음(다른 PC 등에서 따로 실행) |
| `voice` | **`true`** / `false` | 음성 (문장 해석 + TTS). 끄면 문장 명령을 쓸 수 없고 버튼·CLI 는 된다 |
| `camera_mode` | `real` / `udp` / **`topic`** | 아래 표 |
| `topic_format` | **`raw`** / `compressed` | `topic` 에서 받을 형식 |
| `udp_port` | **`5000`** | `udp` 시작 포트 (top, side, robot 순서로 +0, +1, +2) |
| `bringup` | `true` / `false` (안 쓰면 실제 로봇일 때만) | 두산 드라이버 (`robot.launch.py` = 1차 box_bringup 이식). **OnRobot 드라이버는 띄우지 않는다** (Compute Box 동시 접속 1개, 로봇 노드가 Modbus 로 직접 씀). 로봇을 따로 켰으면 `false` |
| `robot_mode` · `robot_host` | **`real`** / `virtual` · **`default`** | bringup 대상 (실물 / 두산 에뮬레이터) · IP (default: real 192.168.1.100, virtual 127.0.0.1) |
| `moveit` | `true` / `false` (안 쓰면 실제 로봇일 때만) | 로봇 큰 이동 경로를 계획하는 `move_group` (`moveit.launch.py`, 계획 전용, `/dsr01`). 모델은 `m0609_gz` 패키지 (M0609 + RG2 + 손목 브라켓·D435, 아래 참고). 패키지가 없으면 알리고 건너뜀 → 로봇 시작 점검에서 막힘 |
| `rosbridge` · `rosbridge_port` | **`true`** · **`9090`** | 작업자 웹 화면용 WebSocket. `rosbridge_server` 가 없으면 알리고 건너뜀 (`sudo apt install ros-jazzy-rosbridge-suite`) |
| `tool_model` · `hang_model` | **`none`** | 공구 모델(작업대·타공판, 클래스는 소문자로 `tools.yaml` 키와 맞춤) · 걸기 모델(손목, `ring`·`pin`) `.pt` 경로. 커밋하지 않는다 |
| 그 밖 | | `voice_input:=mic`, `use_llm`, `gui`, `db`, `scenario`, `camera_config`, `config_dir` |

모르는 인자나 잘못된 값이 있으면 **아무것도 실행하지 않고** 이유를 알려 준다.

한 파트만 실제로 시험할 때:
```bash
ros2 launch work_bringup system.launch.py vision:=true camera_mode:=udp tool_model:=/path/tool_best.pt   # 실제 비전 (UDP 영상)
ros2 launch work_bringup system.launch.py vision:=true assembly:=true camera_mode:=topic            # 실제 사진 + 기본 SmolVLM2 (모델 필요)
ros2 launch work_bringup system.launch.py robot:=true                                               # 실제 로봇 (두산 드라이버 + move_group 까지 이것 하나로)
ros2 launch work_bringup system.launch.py robot:=true robot_mode:=virtual                           # 두산 에뮬레이터 + 실제 로봇 노드
ros2 launch work_bringup moveit.launch.py rviz:=true                                                # 계획 모델 확인 (관절 상태는 bringup 이 줌)
ros2 launch work_bringup system.launch.py mode:=real robot:=false camera_mode:=topic                # 로봇 노드는 다른 PC 에서
```
- Fake 비전은 회색 시험 이미지를 반환한다. 실제 조립 판정 모델은 실제 영상이나 별도의 시험 JPEG로 검증한다.
- fake 로봇은 실제로 움직이지 않으니, 실제 손목 카메라는 미리 촬영 위치에 둔다.
- 실제 로봇 + fake 비전에서는 PickPlace 를 보내지 않는다. MoveTo 는 **실제로 로봇을 움직인다**.
- 실제 비전 + fake 로봇에서는 손목 카메라의 공구 좌표를 쓰지 않는다.
- 같은 파트를 두 PC 에서 동시에 켜지 않는다. 여러 PC 를 쓰면 `ROS_DOMAIN_ID` 와 시계를 맞춘다.

### 명령 보내기
```bash
ros2 run work_control cli status                                # 관제는 켜지면 스스로 점검한다. 통과하면 READY, 실패하면 STOPPED + 이유
ros2 run work_control cli resume                                # 점검 실패를 고친 뒤: 다시 점검해서 통과하면 READY
ros2 run work_control cli request 드라이버
ros2 run work_control cli start                               # 다른 명령은 cli --help 참조
ros2 run work_control cli say 망치 줘                           # 음성처럼 문장으로. 되물으면 cli yes / no
ros2 run work_voice voice_node --ros-args -p input_mode:=keyboard   # launch 에 voice:=false 를 주고 실행 (TTS 도 꺼짐)
```
fake scenario 목록과 설명은 `work_fake/work_fake/fake_world.py` 맨 위에 있다 (판단 실패·정지·점검 실패·트레이 가득 참 포함).
점검 항목과 실패했을 때 하는 일은 [INTERFACES.md](docs/INTERFACES.md#시작-점검-preflight) 에 있다.

펜던트 비상정지를 fake 로 시험하기 (`scenario:=pendant_estop` 은 공구를 든 채 자동으로 눌렀다 3초 뒤 풂):
```bash
ros2 param set /work_fake_world robot_safety EMERGENCY_STOP        # 버튼 누름 -> 관제 STOPPED + 안내, 재개 안 받음
ros2 param set /work_fake_world robot_safety SAFE_OFF              # 버튼 풂
ros2 run work_control cli resume                                   # 서보 켜기 -> 다시 점검 -> READY
```

시작 점검 실패 → 고침 → 재개를 fake 로 시험하기 (`camera_down` 은 고칠 때까지 계속 실패한다):
```bash
ros2 launch work_bringup system.launch.py scenario:=camera_down    # 약 20초 기다린 뒤 STOPPED + "board_check: side_view 영상 없음"
ros2 param set /work_fake_world scenario normal                    # 사람이 카메라를 고친 것처럼
ros2 run work_control cli resume                                   # 다시 점검 -> 통과 -> READY
```

## 카메라
### 영상 받는 방법 (`camera_mode`)
| | `real` | `topic` | `udp` |
|---|---|---|---|
| 상황 | 카메라가 이 PC 에 연결됨 | `cobot_camera` 가 다른 PC 나 다른 터미널에서 실행 중 | 다른 PC 가 H.264 UDP 로 보냄 |
| launch 가 실행하는 것 | `cobot_camera` | 없음 | `udp_camera` (수신) |
| 컬러 3대 · 조립 사진 · 후크 확인 · 고정 카메라 좌표 | ✅ | ✅ | ✅ |
| **손목 카메라 공구 좌표 (Depth)** | ✅ | ✅ | ❌ `NO_DEPTH` |
| 요청 뒤 쓰는 영상 | 0.2초 이후 | 0.2초 이후 | **2.5초 이후** (촬영 시각이 없어서 더 기다림) |

고정 카메라 좌표에는 보정값, 후크 확인에는 후크 영역(`hook_rois`), 후크 위치에는 `board.yaml` 고정값이 필요하다.
파트별로 채울 설정값과 그 상태는 [work_bringup/config/README.md](work_bringup/config/README.md) 에 있다.

- **real:** 이미 다른 터미널에서 `cobot_camera` 가 실행 중이면 같은 장치를 두 번 열게 되므로 `topic` 을 쓴다.
  웹캠 이름(`/dev/top_view`, `/dev/side_view`)은 `work_bringup/udev` 규칙으로 정한다. 다른 설정은 `camera_config:=<파일>`.
- **topic:** 손목 좌표를 쓰려면 보내는 쪽이 `align_depth: true` 여야 한다. 무선이면 `topic_format:=compressed` 를 쓰고,
  보내는 쪽은 `enable_compressed_color:=true` 로 실행한다 (컬러는 JPEG, Depth 는 거리값이 그대로인 PNG). 이 PC 와 시계를 맞춘다.
- **udp:** 보내는 쪽 설정은 `udp.layout: rgb`, `udp.targets: ["이 PC 의 IP:5000"]`, `enable_udp:=true` 다.
  방화벽에서 UDP 5000~5002 를 열고, 같은 포트를 쓰는 다른 수신 프로그램은 끈다. 검은 NO SIGNAL 화면과 깨진 프레임은 쓰지 않는다.
  화면 왼쪽 위에 카메라 이름이 찍히고 압축으로 화질이 떨어진다. **조립 정답 사진도 실제로 쓸 방식으로 찍는다.**
  받는 PC 에 필요한 패키지:
  ```bash
  sudo apt install python3-gi gir1.2-gst-plugins-base-1.0 gstreamer1.0-plugins-base \
    gstreamer1.0-plugins-good gstreamer1.0-libav
  ```

카메라가 달린 PC 에서는 `cobot_camera` 를 따로 실행하고(ROS 토픽과 UDP 를 같이 보낼 수 있음) 그 PC 의 launch 는 `camera_mode:=topic` 으로 한다.

### 과정별 카메라
과정마다 쓸 카메라와 촬영 전 이동 자세를 `work_bringup/config/control.yaml` 의 `views` 에서 정한다.
어떤 과정이든 3대 중 아무거나 쓸 수 있다. 잘못된 설정은 관제가 시작할 때 알려 준다.

## 실물에서 꼭 지킬 것
캘리브레이션 파일이나 정답 사진을 추가하면 다시 빌드한다. **소프트웨어 STOP 은 물리 비상정지를 대신하지 않는다.**
비상정지는 관제 모니터의 STOP(음성 "멈춰", `cli stop`)과 **티치 펜던트 버튼**에서 된다.
작업자 웹 STOP은 FastAPI를 거쳐 관제의 `/work/emergency_stop`을 호출합니다. 웹 응답은 정지 요청 접수 여부이며, 실제 정지는 관제 상태와 장비에서 확인합니다. [웹 STOP 계약](work_ui/README.md)
실제 로봇은 안전 상태(펜던트 비상정지 등)를 읽지 못하면(`UNKNOWN`) 관제가 시작 점검을 통과시키지 않고 동작도 보내지 않는다.
펜던트를 누르면 관제도 바로 멈추고, 풀고 나서 재개하면 서보만 다시 켜고 점검한 뒤 이어서 한다 ([INTERFACES.md](docs/INTERFACES.md#정지와-재개)).
**끄기 전에 STOP 을 누르고 로봇이 멈춘 것을 확인한다.** launch 를 Ctrl-C 로 끄면 로봇 노드도 같이 꺼져서 스스로 멈추지 못할 수 있다.

## 테스트
```bash
cd ~/ws_work/src/work_project     # install/setup.bash 를 source 한 셸 (아니면 ROS 테스트는 건너뜀)
PYTHONPATH=work_common:work_control:work_vision:work_assembly:work_voice:work_robot:work_database:work_fake:$PYTHONPATH python3 -m pytest -q work_*/test
```

웹 테스트는 [Next.js](work_ui/my-next-app/README.md#검증)와 [FastAPI](work_ui/fast_api/README.md#검증)를 참고합니다.

## 👥 팀 구성과 역할

| 역할 | 담당 | 주요 업무 | 담당 및 참여 패키지 |
|---|---|---|---|
| 관제·통합 (팀장) | 최은정 | 시스템 설계, 작업 스케줄링, 안전 관리, 관리자 GUI, 개발 인프라 구축, 시스템 통합 및 검증 | `work_control`, `work_interfaces`, `work_common`, `work_bringup`, `work_fake`, `work_database` |
| 로봇 제어 | 송현석 | 로봇·그리퍼 제어, MoveIt 경로 계획, 공구 파지·전달·거치 | `work_robot` |
| 강화학습·VLM | 정수현 | MuJoCo 기반 강화학습, 공구 전달·거치 정책, SmolVLM2 조립 단계 판정 | `work_assembly`, `work_robot` |
| DB·웹 UI·음성 | 이승재 | 작업자 웹 UI, FastAPI, STT·LLM, 데이터베이스 및 손 인식 연동 | `work_database`, `work_ui`, `work_voice`, `work_hand` |
| 비전·3D 인식 | 김창균 | 공구 검출·분할, 카메라 보정, RGB-D 기반 위치 추정, 손 인식 | `work_vision`, `work_hand` |

### 협업 방식

- 기능 중심의 역할 분담 및 병렬 개발
- 공통 ROS 2 인터페이스를 기반으로 각 기능의 독립적인 구현
- 로봇 제어, 데이터베이스, 손 인식 등 교차 기능에 대한 공동 개발
- 기능별 브랜치와 Pull Request 기반의 변경 사항 검토 및 통합
- Fake·부분 실물·전체 실물 환경을 활용한 단계별 검증

※ 담당 패키지는 주도 개발 및 공동 개발에 참여한 범위를 의미하며, 패키지별 독점적인 소유권을 의미하지 않습니다.
