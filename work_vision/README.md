# work_vision — 비전

## 손 전달 깊이: RGB 손바닥 우선 선택

`LocateHandDepth`는 같은 시각으로 정렬된 손목 RGB·Depth를 사용합니다.
`hand_mask.py`가 MediaPipe 랜드마크의 손목·네 손가락 뿌리로 손바닥 다각형을 만들고,
`hand_depth.py`의 `palm_xyz()`가 그 영역 안의 깊이만 손 후보로 사용합니다.
다각형은 랜드마크 기반 관심 영역이며 픽셀 단위의 손 분할이나 물체 식별을 보장하지는 않습니다.

- 목표 탑뷰 XY 주변에서 RGB 손바닥 후보가 정확히 하나일 때만 측정합니다.
- 손바닥 영역 밖의 가까운 공구·물체는 손 깊이 후보와 기존 25mm 가림 검사에서 제외합니다.
- 손 영역 안을 가리는 가까운 깊이는 여전히 거부합니다. 실제 가림을 무시하고 뒤의 깊이를 손으로 추정하지 않습니다.
- 손 미검출·복수 후보·깊이 결측·최소 촬영 거리(250mm 이하)·높이 제한·시간에 따른 흔들림 검사는 유지합니다.
- 최소 3프레임·0.5초 동안 안정된 최신 관측 좌표와 원본 시각을 반환합니다.
- RGB 모델 초기화 실패는 `NOT_IMPLEMENTED`, 모델 실행 오류는 `INTERNAL`, 유효한 손 깊이가 없으면 `NO_DEPTH`로 구분합니다.
  이때 RGB를 생략하고 주변 물체의 깊이로 대체하지 않습니다.

실행 전 **비전 노드의 Python**에 MediaPipe가 설치되어 있어야 합니다. 손 검출 노드의 가상환경과
비전 노드의 Python은 다를 수 있습니다. 기존 launch의 `vision_python` 인자로 MediaPipe와 공구 검출 의존성이
함께 설치된 Python을 지정할 수 있습니다. launch 파일 자체를 수정할 필요는 없습니다.

모델 경로는 비전 프로세스가 상속받는 `WORK_HAND_MODEL`로 지정합니다. 생략 시 `~/models/hand_landmarker.task`를 사용합니다.
기존 launch의 `handoff_model`은 `work_hand`에만 전달되므로 손목 검출에도 같은 모델을 쓰려면 환경변수가 필요합니다.

```bash
export WORK_HAND_MODEL="$HOME/ws_work/src/work_project/work_hands/my_mediapipe/hand_landmarker.task"
# 이후 기존 ros2 launch 명령을 같은 터미널에서 실행한다.
```

이 변경은 손 깊이 측정 후보의 선택 방식입니다. 로봇의 경로·힘·충돌 검사나 동작 제한을 해제하지 않습니다.
실제 손·공구 가림과 핸드아이·RGB-Depth 정렬 조건은 실물에서 확인해야 합니다.

회귀 테스트는 저장소 루트에서 ROS와 최신 `work_interfaces`를 빌드하고 source한 상태로 실행합니다.

```bash
PYTHONPATH="work_vision:work_common:$PYTHONPATH" python3 -m pytest \
  work_vision/test/test_hand_depth.py work_vision/test/test_hand_mask.py -q
```

카메라 3대(`top_view`, `side_view`, `robot_view`)로 **후크 상태, 공구 위치, 사진**을 관제에 준다.
관제가 서비스로 부를 때만 일한다. 로봇을 움직이거나 다른 파트를 부르지 않는다 (손목 카메라 촬영 자세는 관제가 먼저 로봇을 보낸다).

| 서비스 | 쓰는 곳 | 내가 채울 것 |
|---|---|---|
| `InspectBoard` → `HookState[]` | 후크에 공구가 있는지, 무슨 공구인지, 그 후크의 고정 위치(`board.yaml`)를 붙여 준다 | 검출 모델, `cameras.yaml side_view.hook_rois`. 후크 위치는 `board.yaml` (위치가 없거나 종류를 모르면 `has_point=false`) |
| `LocateTools` → `GraspTarget[]` | 작업대 공구의 잡을 점·방향 (건네기, 정리. 놓는 자리의 공구 포함), **타공판 공구 앞에서 손목 depth 로 잡을 점 (꺼내기)** | 검출 모델, 축 계산, 보정값 (`tray_occupied` 는 항상 빈 값) |
| `LocateHang` → `ring_mm`, `pin_mm` | 정리할 때 걸기 직전. 로봇이 공구를 쥔 채 그 후크 앞 촬영 자세(후크 좌표 + `robot.yaml hang_view`)에 와 있다 | 걸기 모델(`hang_model`: `ring`, `pin`), 손목 핸드아이 |
| `CaptureImage` → 사진 1장 | 조립 확인 사진 (GPT-4o 는 work_assembly 담당) | 없음 (이미 됨) |
| `CheckVision` | 관제 시작 점검 (영상·depth·보정값·ROI) | 없음 (노드가 함) |

## 내가 교체하는 파일 두 개
`vision_node.py`(통신·프레임·좌표 변환·트레이 제외), `geometry.py`, `board.py`, `cameras.py`, `data.py` 는 그대로 두고, 아래 두 파일만 바꾼다.
새 파일(예: `detector_yolo.py`, `pca_loop.py`)을 만들고 `vision_node.py` 의 표시된 import 두 줄을 바꾼다.
**지금:** 축은 `pca_grasp.py` 로 바뀌었고, 검출은 `detector_template.py`(Ultralytics YOLO, `tool_model:=`·`hang_model:=` 경로만 주면 됨)를 그대로 쓴다.
```python
from .detector_template import Detector      # <- 팀원 코드로 교체할 곳 (지금 그대로 사용)
from .pca_grasp import analyze               # <- 팀원 코드로 교체할 곳 (pca_template -> pca_grasp)
```

### 1. 검출: `Detector(model_path, conf)` → `.ready`, `.run(bgr) -> [Detection]`
- 노드가 켜질 때 **한 번만** 만든다. 모델은 GPU 에 계속 올려 두고 요청마다 추론만 한다. 첫 추론은 느리니 생성할 때 한 번 돌려 둔다.
- `Detection(class_id, confidence, mask)` — `mask` 는 **입력 사진과 같은 크기(480×640)의 bool 배열.**
- `class_id` 는 **`tools.yaml` 키**(`screwdriver`, `hammer`, `wrench`, `cutter`. 모델 클래스 `Screwdriver` 등은 detector 가 소문자로 바꾼다)와 같아야 한다. 공구 모델에 고리 클래스는 없다.
  모델 클래스 이름이 다르면 `class_map` 으로 바꾼다. 모르는 클래스는 노드가 버린다.
- 서비스가 동시에 올 수 있으니 추론은 lock 으로 하나씩 (template 참고).
- 공용 노트북 RTX 4060 8GB 에서 돌린다. `yolo26n-seg`/`s-seg` 급이면 충분하다 (`pip install -U ultralytics`).

### 2. 축 계산: `analyze(mask, handle_end, loop_mask, class_id) -> AxisResult`
- 입력: 공구 마스크, `cameras.yaml tools.<공구>.handle_end`(`wide`/`narrow`, 폭 비교 보조 규칙), 그 공구에 붙은 고리 마스크(없으면 `None`),
  검출이 정한 공구 이름 `class_id`(키워드 인자). **팀원 함수도 `class_id` 인자를 받아야 한다** (안 쓰더라도). 안 받으면 TypeError 로 서비스가 실패한다.
- 결과는 **전부 픽셀 (u, v)**: `axis`(손잡이 → 머리 단위벡터), `grasp`(잡을 점), `handle_end`(손잡이 끝), `head_point`(머리 쪽 점), `heading_known`.
- **손잡이 방향은 폭 비교로 정한다** (공구 모델에 고리 클래스가 없어 `loop_mask` 는 항상 `None`).
  폭으로 방향을 모르면 커터를 포함해 모두 `ValueError`(좌표 안 냄, 예외 처리는 추후). 방향에 따라 잡을 점이 달라지면 `ValueError`.
  `False` 인 공구는 집어서 건넬 수는 있지만 **후크에 걸 수 없다** (지금 `pca_grasp` 는 손잡이 쪽을 못 정하면 그 공구를 결과에서 뺀다. 관제는 다시 보지 않고, 그 공구는 작업대에 남는다).
- 잡을 수 없는 마스크(너무 작음, 축이 안 나옴)는 `ValueError`. 그 공구만 빠지고 나머지는 응답된다.
- base 좌표 변환은 하지 않는다. 노드가 `geometry.py` 로 한다.

노드가 내 결과를 쓰는 순서 (`vision_node._find_targets`):
```
최신 프레임 (요청 이후) → ignore_roi(그리퍼) 제거 → Detector.run
 → 공구마다: 트레이 안이면 tray_occupied 로 / analyze → 픽셀 → base 좌표 → GraspTarget
```

### 3. 걸기 모델: `hang_model` (`ring`, `pin`)
- 손목 카메라 전용 모델. 공구 끝단의 고리(`ring`)와 타공판 걸쇠(`pin`)만 학습한다. 노드 파라미터 `hang_model:=<.pt>`.
- 검출기는 공구 모델과 같은 `Detector` 를 쓴다. 다른 검출기를 쓰려면 `vision_node.py` 의 `self.hang_det` 한 줄을 바꾼다.
- 계산은 **Hang V4** (`hang_service.py` → `hang_analyzer.py`, 같은 RGB-D 프레임 한 장):
  - `ring`: 고리 마스크의 열린 중심 픽셀 → 카메라 광선을 **쥔 공구의 고리 평면**(`cameras.yaml hang.ring_plane_tcp`, TCP 기준 고정)과 교차 → base.
    고리는 얇아 depth 가 불안정하므로 depth 를 쓰지 않는다.
  - `pin`: 걸쇠 마스크의 끝 픽셀 → 걸쇠 주변 depth 로 **타공판 면을 그때 잰다**(`hang_board_depth.py`, 고정 ROI · 고정 거리 없음)
    → 판 면에서 `pin.protrusion_mm` 만큼 앞의 평면과 광선 교차 → base.
  - 걸쇠는 요청한 후크 위치(`board.yaml`)와 `control.yaml tidy.pin_match_mm` 안이어야 한다 (아니면 `HANG_NOT_SEEN`).
  - `ignore_roi` 는 쓰지 않는다 (공구를 쥔 화면). 하나라도 안 보이면 `HANG_NOT_SEEN`, 판 depth 가 모자라면 `NO_DEPTH`.
- **보정이 확인되기 전에는 계산하지 않는다:** `cameras.yaml hang.validated` 와 `rectified_rgb` 가 둘 다 `true` 가 아니면 `NO_CALIBRATION`,
  시작 점검 `hang_check` 도 '준비 안 됨' → 정리(TIDY · STOW)는 공구를 집기 전에 멈춘다. 지금 둘 다 `false`.
- `cameras.yaml hang:` 값 (코드 기본값은 `hang_settings.py`, yaml 이 우선):

  | 키 | 뜻 | 지금 |
  |---|---|---|
  | `validated` | 아래 값을 실물로 확인했는지 | `false` |
  | `rectified_rgb` | 손목 컬러 영상이 왜곡 보정됐고 `camera_info` K 와 맞는지 | `false` |
  | `image_size_wh` | 보정 때 해상도. 실제 영상과 다르면 실패 | `[640, 480]` |
  | `ring_plane_tcp.point_mm` · `normal` | 쥔 공구의 고리 평면 (TCP 기준, mm). 공구 3개가 같은 평면인지도 확인 | 임시 `[0,0,0]` · `[1,0,0]` |
  | `pin.protrusion_mm` | 판 면에서 걸쇠 끝까지 | 임시 `100` |
  | `min_confidence`, `ring`, `pin`, `board` | 검출 · 마스크 · 판 면 측정 문턱 | 코드 기본값 |
- **확정하는 법:** 걸기 촬영 자세에서 H01~H04 마다 `LocateHang` 을 여러 번 불러 `pin_mm` 이 `board.yaml` 위치와 `pin_match_mm` 안인지,
  `ring_mm` 이 반복해서 비슷한지 표로 남긴 뒤 `validated`·`rectified_rgb` 를 `true` 로. **테스트를 통과시키려고 true 로 바꾸지 않는다** (테스트는 가상 보정값을 직접 넣는다).

## 좌표 약속 (로봇 담당과 같이 지킨다)
- **base 기준, mm, deg.** `GraspTarget.point_mm` = 잡을 점. **z:** 손목 카메라는 depth 로 잰 공구 표면, top_view 는 작업대 윗면.
- `HookState.point_mm` 은 그 후크의 `board.yaml` 고정 위치다 (화면에서 재지 않음). 공구는 판 앞에 떠서 매달려 있으므로,
  꺼낼 때는 로봇이 그 후크 앞 depth 측정 위치(`MoveTo('board')`, x = `view_x_mm`)로 간 뒤 **비전이 손목 depth 로 잡을 점을 다시 잰다** (`LocateTools`, 과정 `hook_refine`).
- `yaw_deg` = 손잡이 → 머리 방향, base +X 에서 반시계 `[0, 360)`. 로봇은 **머리가 손목 카메라 반대쪽(TCP −Y)을 향하게** 돌려 잡는다 (비전은 이 값만 정확히 주면 되고, 그리퍼 축 변환은 로봇이 한다). 그래서 걸 때 고리가 항상 같은 쪽(위)에 온다.
- `cameras.yaml tools.<공구>.grasp_offset_mm` 은 **null 유지** (PCA 방식은 이 값이 있으면 그 공구 좌표를 내지 않는다). 아래는 예전 방식 설명.
  비워 두면 마스크 길이의 25% 지점을 잡는다. 걸기는 손목 카메라의 `ring_mm`·`pin_mm` 으로 보정하므로 없어도 되지만, 같은 곳을 잡을수록 보정량이 작아진다. 값은 로봇 담당과 맞춘다.
- 고정 카메라(`top_view`): 호모그래피(픽셀 → 작업대 XY) + `table_z_mm` (z = 작업대 윗면. 공구 높이는 모르므로 잡는 높이는 로봇이 정한다).
- 손목 카메라(`robot_view`): 정렬된 depth(`align_depth: true`) + camera_info + 촬영 자세(`capture_posx` = MoveTo 의 `reached_posx`) + 핸드아이 `T_tcp_cam`.
  핸드아이는 **로봇에 설정한 TCP 기준**이다. 플랜지 기준 결과는 `T_tcp_cam = inv(T_flange_tcp) @ T_flange_cam` 으로 바꿔 넣는다.
- 좌표가 NaN 이거나 믿을 수 없으면 내보내지 않는다 (노드가 막는다).

## 채울 설정
| 파일 | 항목 | 내용 |
|---|---|---|
| `work_bringup/config/calib/top_view_homography.yaml` | `H` | 작업대 마커 4개 이상의 픽셀 ↔ 로봇으로 찍은 base XY, `cv2.findHomography` (`*.example.yaml` 참고) |
| `work_bringup/config/calib/robot_view_hand_eye.yaml` | `T_tcp_cam` | `cv2.calibrateHandEye`, mm |
| `cameras.yaml` | `top_view.table_z_mm`, `robot_view.depth_scale_m`, `ignore_roi` | 작업대 윗면 base z(mm, TCP 를 대고 펜던트로 읽음), cobot_camera 로그의 m/unit, 그리퍼 손가락 영역 |
| `cameras.yaml` | `side_view.hook_rois` | 후크별 픽셀 영역 `[x0, y0, x1, y1]` (H01~H04). 공구 모델이 후크를 찾지 않으므로 어느 후크가 비었는지·빈 후크가 어디인지 이 영역으로 정한다 |
| `board.yaml` | `hooks.H01~H04` | 후크 4곳 고정 위치 `[x, y, z]` (base, mm). 실측 |
| `cameras.yaml` | `tools.<공구>.grasp_offset_mm`, `handle_end` | 비전만 쓰는 공구 값 |
| `cameras.yaml` | `hang:` | 걸기(Hang V4) 보정. 위 [3. 걸기](#3-걸기-모델-hang_model-ring-pin) 표 |

캘리브레이션 파일을 추가하면 다시 빌드한다. 실제 IP 가 들어간 설정은 커밋하지 않는다.

## 혼자 시험하기 (로봇 없이)
**1. 사진으로 바로.** 저장한 사진에 내 코드만 돌려 본다 (ROS 없이).
```python
import cv2
from work_vision.detector_yolo import Detector       # 내 파일
from work_vision.pca_loop import analyze
det = Detector('/path/best.pt', 0.5)
img = cv2.imread('table.jpg')
ds = det.run(img)
loops = [d for d in ds if d.class_id == 'loop']
for d in ds:
    if d.class_id != 'loop':
        print(d.class_id, d.confidence, analyze(d.mask, 'wide', loops[0].mask if loops else None))
```

**2. 실제 카메라로.** 비전만 실제, 로봇·조립 판단은 fake.
```bash
ros2 launch work_bringup system.launch.py vision:=true camera_mode:=topic tool_model:=/path/tool_best.pt hang_model:=/path/hang_best.pt
ros2 run work_control cli status                    # board_check / table_scan 점검 항목이 OK 인지
ros2 service call /work/vision/locate_tools work_interfaces/srv/LocateTools "{job_id: t1, view_id: top_view}"
ros2 service call /work/vision/inspect_board work_interfaces/srv/InspectBoard "{job_id: t2, view_id: side_view}"
```
- 카메라가 이 PC 에 꽂혀 있고 cobot_camera 를 따로 안 띄웠으면 `camera_mode:=real`, UDP 로 받으면 `camera_mode:=udp` (손목 depth 없음).
- 손목 카메라 `LocateTools` 는 `has_capture_posx: true, capture_posx: [...]` 가 필요하다. fake 로봇이면 실제 자세를 펜던트에서 읽어 넣는다.
- 나온 `point_mm` 을 자로 재거나 로봇으로 찍어서 맞는지 본다 (오차를 PR 에 적는다).
- 관제 모니터(`gui:=true`, 기본)에 카메라 3대 화면이 나온다. "신호 없음" 이면 토픽·`ROS_DOMAIN_ID` 부터 본다.

**3. 테스트.**
```bash
cd ~/cobot2_ws/src/work_project
PYTHONPATH=work_common:work_vision:$PYTHONPATH python3 -m pytest -q work_vision/test
```

## 지킬 것
- 응답은 **8초 안에** (`control.yaml timeouts_s.service`). UDP 는 영상을 기다리는 데만 최대 4초.
- **요청 이후에 찍힌 프레임만** 쓴다 (로봇이 움직이던 때 영상 금지). 노드의 `_frame()` 이 해 준다. 직접 구독해서 최신 프레임을 꺼내 쓰지 않는다.
- 해상도는 학습과 같은 640×480. 구독 QoS 는 `CAMERA_QOS`(BEST_EFFORT).
- **트레이 안의 공구는 잡을 대상이 아니다** (작업자가 쓰는 중). 노드가 빼 준다.
- 같은 종류 공구는 하나라고 가정한다. 여러 개면 관제가 confidence 높은 것만 쓴다.
- 실패는 이유와 함께: `NO_FRAME`, `NO_DEPTH`, `NO_CALIBRATION`, `VIEW_NOT_SUPPORTED` (노드가 코드를 붙인다).
- 로그: 실패는 노드가 남긴다(`_fail`). **성공도 한 줄 남긴다** — 무엇을 몇 개 찾았는지, 신뢰도, 좌표, 처리 시간.
  `self.event(f'locate top_view: hammer 0.91 (512.3, -40.1, 52.7) yaw 87 / 0.42s', 'INFO', 'VISION', req.job_id)` 처럼 `job_id` 를 붙이면
  관제의 `[CALL]` 줄과 같은 job 으로 묶여 보인다. 관제는 요청 · 결과 · 걸린 시간만 찍으므로 파트 안 사정은 여기서만 보인다.

## PR 전에 확인할 것
- [ ] 모델 클래스 이름을 소문자로 바꾸면 `tools.yaml` 키와 같다 (`Cutter`·`Wrench`·`Screwdriver`·`Hammer`, 걸기 모델은 `pin`·`ring`)
- [ ] `cli status` 에서 `board_check`, `table_scan` 이 OK (손목을 쓰면 `hook_refine`·`hang_check` 도)
- [ ] 공구 4종을 작업대에 놓고 `LocateTools` 좌표 오차를 쟀다 (몇 mm 인지 PR 에 적는다)
- [ ] 고리가 보일 때 `heading_known=true`, `yaw_deg` 가 손잡이 → 머리 방향이다 (공구를 180° 돌려서 확인)
- [ ] 후크 4개를 채우고 비우며 `InspectBoard` 가 맞다. 애매하면 "차 있음 + 종류 모름" 으로 나온다
- [ ] side_view 화면에서 후크 4곳과 걸린 공구가 각자 `hook_rois` 영역 안에 들어온다 (공구를 걸어 놓고 확인)
- [ ] 꺼내기 촬영 자세(후크 y, z + x `board.view_x_mm`)에서 손목 화면에 공구 손잡이가 잘리지 않는다
- [ ] 트레이 안 공구가 targets 에서 빠지고 `tray_occupied` 에 나온다
- [ ] 응답 시간이 8초보다 충분히 짧다 (첫 요청 포함)
- [ ] 모델 파일(.pt)·사진·실제 IP 를 올리지 않았다 (모델은 공용 노트북 경로로 `tool_model:=`·`hang_model:=` 에 준다)

## 자주 생기는 문제
| 증상 | 원인 / 해결 |
|---|---|
| `NOT_IMPLEMENTED tool_model not loaded` | `tool_model:=` 경로를 안 줬거나 파일이 없다 (걸기는 `hang_model:=`) |
| 후크 좌표가 없음 (`has_point=false`) | `board.yaml` 에 그 후크 위치가 없거나, 그 후크의 공구 종류를 모른다 ("차 있음 + 종류 모름") |
| `NO_CALIBRATION` | 그 카메라의 `homography`+`table_z_mm` / `hand_eye`, 후크 영역(`hook_rois`) 중 빠진 것 (`reason` 에 적혀 있다) |
| `NO_FRAME` | 영상이 안 온다. `ros2 topic hz /camera/top_view/image_raw`, 같은 `ROS_DOMAIN_ID`·RMW 인지, 카메라를 두 번 열지 않았는지 (`real` vs `topic`) |
| `NO_DEPTH` | 손목 depth 가 없거나 color 와 시각이 다르다. `align_depth: true`, udp 모드는 depth 없음 |
| 공구는 잡히는데 방향이 반대 | 고리 마스크가 공구와 안 겹친다(노드는 마스크를 조금 넓혀서 찾는다), 또는 `handle_end` 규칙이 그 공구에 안 맞는다 |
| 그리퍼가 공구로 잡힘 | `cameras.yaml robot_view.ignore_roi` 를 그리퍼 최대 개방 기준으로 넓힌다 |
| fake 모드에서 내 코드가 안 돈다 | `vision:=true` 를 안 줬다. 안 주면 fake 비전이 대신한다 |


## Hang V4 회귀 테스트 및 성공 로그

- `test_vision.py`는 가상 Hang 보정값을 Config 캐시에
  주입한다. 실제 cameras.yaml을 수정하지 않는다.
- Ring/Pin 검출 성공, 유한 좌표, 미검출 오류,
  validated 및 rectified_rgb 미확인 상태를 시험한다.
- 실물 검증 전 cameras.yaml의 두 플래그는 false 유지.

### 성공 로그

- InspectBoard: 후크별 상태, 종류, 신뢰도, 고정 좌표.
- LocateTools: 반환된 공구 개수, 종류, 신뢰도,
  파지점, yaw, 트레이 점유.
- LocateHang: 검출 개수, ring_mm, pin_mm, 신뢰도.
- CaptureImage: 해상도, JPEG 크기.

모든 로그는 INFO / VISION / job_id 및 처리 시간을 포함한다.
추가 로그를 위해 YOLO 추론을 다시 수행하지 않는다.

### 패키지 테스트

```bash
colcon test --packages-select work_vision \
  --event-handlers console_direct+
colcon test-result --verbose
```

실제 장비에서 보정 및 반복 좌표 검증을 마친 후에만
cameras.yaml의 검증 플래그를 true로 변경한다.
