# 설정 (config v0.4)

## 원칙
- **매번 바뀌는 좌표는 config 에 없다.** 공구·후크·고리·걸쇠 위치는 비전이 재서 메시지로 보낸다.
- **config 에는 한 번 재면 안 바뀌는 값만** 둔다. 파일마다 담당이 한 명이다. 남의 파일 값은 대신 채우지 않는다.
- 값이 `null` 이면 그 기능은 **움직이기 전에 거절**한다 (추측해서 움직이지 않는다). 시작 점검(preflight)에 무엇이 비었는지 나온다.

## 파일별 담당

| 파일 | 담당 | 들어 있는 것 |
|---|---|---|
| `robot.yaml` | 로봇 | 연결·속도, 그리퍼, 작업영역, 공구별 그리퍼 값(`grip`), 꺼내기 거리(`board`), 걸기 촬영 자세(`hang_view`) |
| `poses.yaml` | 로봇 | 고정 자세 3개 (`home`, `view_assembly`, `tray`) |
| `calib/robot_view_hand_eye.yaml` | 로봇 (읽는 쪽은 비전) | 손목 카메라 핸드-아이 |
| `cameras.yaml` | 비전 | 카메라 토픽·보정, 후크 영역, 트레이 칸 크기, 비전 전용 공구 값 |
| `calib/top_view_homography.yaml` | 비전 | top_view 보정 |
| `tools.yaml` | 공통 | 공구 이름(4종), 음성 이름 |
| `board.yaml` | 공통 (비전이 실측) | 후크 4곳 `H01~H04` 와 고정 위치 `[x, y, z]` |
| `control.yaml` | 관제 | 작업 순서, 과정별 카메라, 대기 시간 |
| `recipe.yaml`, `../../work_assembly/config/criteria.yaml` | 조립 | 조립 순서, 판단 기준 |
| `voice.yaml`, `llm.yaml` | 음성 | 키워드, 모델 |
| `moveit/joint_limits.yaml` | 로봇 | MoveIt 계획 관절 한계 (`dsr_motion.py JOINT_LIMIT_DEG` 와 같게) |
| `moveit/moveit.rviz` | 관제 | `moveit.launch.py rviz:=true` 화면 (Move Group Namespace `/dsr01`) |

상태: ✅ 채움 · ⚠️ 가정값 (실측 후 확인) · ⬜ 비어 있음

---

## 로봇 담당

### 채울 값
| 값 | 상태 | 무엇 | 비어 있으면 |
|---|---|---|---|
| `robot.yaml hang_view.offset_mm` | ⚠️ | 걸기 촬영 자세 = 후크 위치(`board.yaml`) + 이 값. 처음 값 `[-250, 0, 0]`. 손목 depth 가 잘 재지는 거리(`view_x_mm` 근처)로 맞추는 것을 권장 | 정리(걸기) 안 함 |
| `robot.yaml hang_view.abc_deg` | ⚠️ | 그 자세의 방향 (ZYZ). 처음 값 `[0, 90, 0]` (그리퍼가 판(+x)을 향함). 저속으로 확인하고 고리·걸쇠가 한 화면에 들어오게 조정 | 〃 |
| `poses.yaml home` | ⬜ | top_view·side_view 시야 밖 자세 | 후크 확인·작업대 찾기 전에 못 비켜서 그 작업이 멈춤 |
| `poses.yaml view_assembly` | ⬜ | 조립 확인 손목 카메라 자세 (조립 중 머무는 자리) | 조립 판단 안 됨 |
| `robot.yaml grip.<공구>.command_mm` | ⚠️ | 잡을 때 보내는 폭 = 폭 − 10. 실제로 잡아 보고 조정 | — |
| `calib/robot_view_hand_eye.yaml` | ⚠️ | 통합 후 비전 좌표와 티칭 자세를 2~3곳 비교 | — |

이미 채운 값: `workspace_mm`, `poses.yaml tray`, `grip`(폭·벌림·힘), `board.view_x_mm`(450, 손목 depth 측정 위치), `board.abc_deg`(⚠️ 가정 `[0, 90, 0]`, 판을 향함), `board.approach_mm`(100, 잡으러 들어가는 거리), `board.lift_mm`(30),
`gripper.host`(192.168.1.1, 툴체인저 Modbus TCP, port 502), `tcp_name`·`tcp_z_mm`(Pegboard_RG2_v1, 208.4), `tool_weight_name`·`tool_weight_kg`·`tool_cog_mm`(Tool Weight, 1.53 kg, [13.52, 79.74, 0.12] mm, 1차 펜던트 값 · 같은 장착). TCP · 툴은 goal 마다 확인하고 다르면 다시 건다

> **왜 `hang_view` 가 필요한가:** 걸 때 로봇은 공구를 쥔 채 후크 앞으로 가서 손목 카메라로 고리·걸쇠를 본다.
> side_view 는 후크 **위치**만 주므로, 그 위치에서 **얼마나 떨어져 어느 방향으로 설지**는 로봇이 정해야 한다.
> 후크마다 티칭하던 자세 4개(예전 `hang_H0x`)를 이 한 세트로 대신한다 (꺼낼 때의 `board.approach_mm` 와 같은 종류의 값).

| 공구 | width_mm | open_mm (+20) | command_mm (−10) | force_n |
|---|---|---|---|---|
| screwdriver | 24 | 44 | 14 | 20 |
| hammer | 12.5 | 32.5 | 2.5 | 20 |
| wrench | 26 | 46 | 16 | 20 |
| cutter | 29 | 49 | 19 | 20 |

### 고칠 코드 (`work_robot/dsr_motion_template.py` → 팀원 DsrMotion)
`motion.py` 함수 이름·인자가 바뀌었다. 후크 티칭 자세는 없다.

| 이전 | 지금 | 할 일 |
|---|---|---|
| `approach_hook(hook, tool, target)` | `approach_board(target, tool)` | `tool['grip']['open_mm']` 로 벌림 → `target.point_mm`(비전이 손목 depth 로 잰 잡을 점) 앞 `board.approach_mm` 에서 들어감. **카메라는 다루지 않는다** |
| `leave_hook(hook, tool)` | `leave_board(target, tool)` | `board.lift_mm` 들어 올려 걸쇠에서 빼고 앞(−x)으로 나옴 |
| `approach_table(target, tool)` | 그대로 | 다가가기 전 `open_mm` 로 벌림 추가 |
| `to_hang_view(hook, tool, posx)` | `to_hang_view(tool, posx)` | `posx` 는 노드가 계산해서 준다 (후크 위치 + `hang_view`) |
| `hang(hook, tool, ring_mm, pin_mm)` | `hang(tool, ring_mm, pin_mm)` | (pin − ring) 보정해서 걸기 |

`tool` = `tools.yaml` 항목 + `id` + `grip`(`robot.yaml grip.<공구>`). 그리퍼 값 검사(폭 < open_mm ≤ 110 등)와 작업영역 검사는 `robot_node` 가 이미 한다.

---

## 비전 담당

### 채울 값
| 값 | 상태 | 무엇 | 비어 있으면 |
|---|---|---|---|
| `board.yaml hooks.H01~H04` | ✅ 실측 | 후크 4곳 고정 위치 `[x, y, z]` (base, mm). TCP 를 걸쇠에 대고 읽은 값 | 그 후크로 꺼내기·걸기 안 함 (시작 점검 WARN) |
| `cameras.yaml side_view.hook_rois.H01~H04` | ⚠️ 입력, 현장 확인 | 후크별 픽셀 영역 `[x0, y0, x1, y1]` (아래 설명). 실제 화면에서 각 후크·걸린 공구가 자기 영역 안에 있는지 확인 | 후크 확인 안 됨 (**시작 점검 FAIL**, 하나라도 빠지면 FAIL) |
| `cameras.yaml top_view.homography` | ⚠️ 입력, 현장 확인 | `calib/top_view_homography.yaml` (기준점 1개 + 25 mm 격자 가정의 임시값). 작업대 여러 곳에서 실측 좌표와 비교 | 작업대 공구 좌표 없음 (**시작 점검 FAIL**) |
| `cameras.yaml top_view.table_z_mm` | ✅ 27.2 실측 | 작업대 윗면의 **base z (mm)**. TCP(Z 208.4 설정)를 작업대 윗면에 대고 펜던트의 z 를 읽는다. top_view 좌표의 z 는 이 값 (잡는 높이는 로봇이 정함) | 〃 |
| `cameras.yaml tray_half_mm` | ✅ 150 | 트레이 칸 = `poses.yaml tray` x, y ± 150 mm (전체 300 × 300 mm) | 칸이 하나도 없으면 시작 점검 FAIL |
| `cameras.yaml tools.<공구>.grasp_offset_mm` | ✅ null 유지 | PCA 방식에서는 쓰지 않는다. **값을 넣으면 그 공구 좌표를 내지 않는다** | — |
| `cameras.yaml robot_view.depth_scale_m` | ⚠️ | 0.001. cobot_camera 실행 로그 값과 같은지 확인 | — |
| `cameras.yaml hang.*` | ⚠️ 임시값 | 걸기(LocateHang, Hang v4) 설정. `ring_plane_tcp`·`pin.protrusion_mm` 실측 후 `validated`·`rectified_rgb` 를 `true` 로. 코드 기본값은 `work_vision/hang_settings.py` | 걸기 '준비 안 됨' → 정리 안 함 (공구를 집기 전에 멈춤) |

이미 채운 값: `robot_view.ignore_roi`, `tools.<공구>.handle_end`, `min_confidence`(0.5)

> **왜 `hook_rois` 가 필요한가:** 공구 모델(tool_best.pt)은 공구 4종만 찾고 **후크는 찾지 않는다**.
> 그래서 "H02 가 비었다", "H03 에 망치가 걸렸다" 를 알려면 side_view 화면에서 후크 4곳의 영역을 한 번 정해 둬야 한다
> (카메라와 후크가 고정이라 한 번만). 후크 **위치**는 화면에서 재지 않고 `board.yaml` 고정값을 쓴다.

### 코드 (`work_vision`)
- `InspectBoard` 는 후크마다 점유·공구 종류를 보고, 그 후크의 `board.yaml` 고정 위치를 `HookState.point_mm` 에 붙여 준다
  (위치가 없거나 공구 종류를 모르면 `has_point=false`).
- 꺼낼 때 잡을 점은 `LocateTools(robot_view)`(과정 `hook_refine`)가 그 후크 앞 depth 측정 위치에서 손목 depth 로 잰다.
- PCA: 방향(손잡이·머리)을 모르는 공구는 좌표를 내지 않는다 (커터 포함. 예외 처리는 추후).
- 모델 클래스(`Cutter`, `Wrench`, `Screwdriver`, `Hammer`)는 detector 가 자동으로 소문자로 바꿔 `tools.yaml` 키와 맞춘다.
  모델을 다시 학습하거나 이름을 바꿀 필요 없다. **detector 를 교체해도 이 규칙을 유지**한다.
- 걸기 모델 클래스 `pin`, `ring` 은 그대로 쓴다.

---

## 관제
채울 값 없음. `tidy.pin_match_mm`(60): 손목으로 잰 걸쇠가 `board.yaml` 후크 위치와 y, z 로 이만큼 안이어야 그 후크에 건다 (후크 간격보다 작게). 바꿀 때만: `fetch.trays`(칸을 늘리면 `poses.yaml` 에 같은 이름 자세 추가), `views`(과정별 카메라), `timeouts_s`.

### MoveIt (`moveit.launch.py`, 계획 전용)
- 로봇 노드(DsrMotion)가 큰 이동 경로를 `/dsr01/move_action` 으로 계획하고 DSR `movej` 로 실행한다. move_group 은 궤적을 실행하지 않는다.
- `robot.yaml moveit.ompl_execute: false`(기본): PTP 가 막혀 OMPL 우회 경로만 있으면 실물로 보내지 않는다. `vel_scale`·`acc_scale` 은 계획 요청에만 들어가고 실물 속도는 `robot.vel`·`acc` 다.
- 계획 모델은 config 에 없다: `m0609_gz` 패키지(github.com/CHOI-510/m0609-rg2-simulation, 작업공간 `src/` 에 clone)의 URDF·SRDF 를 `rg2:=true camera:=true` 로 읽는다 (M0609 + RG2 + 손목 브라켓·D435). 장착·충돌 쌍은 그 저장소에서 고친다.
- kinematics · OMPL · Pilz 설정은 두산 `dsr_moveit_config_m0609` 그대로. Pilz 에는 결과 검증·RViz 표시 어댑터만 더한다.
- `joint_limits.yaml` 을 바꾸면 `dsr_motion.py JOINT_LIMIT_DEG` 도 같이 (계획이 로봇 코드가 고른 관절해를 거절하지 않게). ⚠️ URDF 보다 넓힌 한계가 실제로 먹는지 J4 > 180° 목표로 확인 필요.
- RViz 로 볼 때 Context 탭에서 Pilz **PTP** 를 한 번 골라야 한다 (안 고르면 `planner ID ''` 로 거절). 로봇 코드는 PTP 를 직접 지정한다.

## 조립·음성
| 값 | 상태 | 무엇 |
|---|---|---|
| `recipe.yaml` | ⚠️ | 예시 제품(demo_toy). 실제 조립 순서·안내·공구 4종 중에서 |
| `work_assembly/config/criteria.yaml` | ⚠️ | 예시. 단계별 판단 문장, 정답 사진(`references`), `min_confidence` |
| `voice.yaml wakeword` | ⚠️ | '로키' (팀에서 확정) |

## 설정 파일 밖 (실행할 때)
| 값 | 어디 |
|---|---|
| 공구 모델 | `tool_model:=<경로>/tool_best.pt` |
| 걸기 모델 | `hang_model:=<경로>/hang_best.pt` |
| OpenAI 키, MongoDB | 저장소 루트 `.env` (`.env.example` 참고) |
| 로봇 · MoveIt | `robot:=true` 면 `bringup`·`moveit` 이 같이 켜짐. `robot_mode:=real\|virtual`, `robot_host:=<IP>` ([README](../../README.md)) |

`.pt`, `.env` 는 git 에 올리지 않는다.

---

## 없앤 것 (예전 브랜치에서 쓰던 키)

| 예전 | 지금 |
|---|---|
| `board.yaml hooks.H05`, `H06` | 후크 4개 (`H01~H04`) |
| `board.yaml hooks.*.default_tool`, `size` / `tools.yaml hook_size` / `control.yaml tidy.any_hook` | 없음. 어느 공구든 빈 후크 아무 데나 |
| `board.yaml hooks.*.view_pose`, `hang_view_pose`, `default_grasp_posx` / `poses.yaml board_H01~06`, `hang_H01~06` | 없음. 후크·공구 좌표는 비전(side_view), 걸기 촬영 자세는 `robot.yaml hang_view` 로 계산 |
| `board.yaml hooks.*.approach_dir`, `lift_mm` | `robot.yaml board.approach_mm`, `lift_mm` (한 세트) |
| `board.yaml hooks.*.rois.<카메라>` | `cameras.yaml <카메라>.hook_rois` |
| `cameras.yaml side_view.board_homography`, `board_x_mm`, `calib/side_view_board.yaml` | 보정 파일은 참고용. 실행 시 후크 위치는 `board.yaml` 고정값 |
| `board.yaml tray_areas_mm` | `poses.yaml tray` ± `cameras.yaml tray_half_mm` 로 계산 |
| `board.yaml holder`, `tools.yaml loop_to_grasp_mm`, `robot.yaml vel_slow` | 없음 (아무 코드도 읽지 않았음) |
| `tools.yaml grip_command_mm`, `grip_width_mm`, `grip_force_n` | `robot.yaml grip.<공구>.command_mm`, `width_mm`, `force_n` (+ `open_mm`) |
| `tools.yaml thickness_mm` | 없음. 잡는 부분 폭은 `robot.yaml grip.<공구>.width_mm`, 꺼낼 때 깊이는 손목 RealSense depth, top_view z 는 작업대 윗면 |
| `tools.yaml handle_end`, `grasp_offset_mm` | `cameras.yaml tools.<공구>.handle_end`, `grasp_offset_mm` |
| `control.yaml vision.min_confidence` (비전 검출용) | `cameras.yaml min_confidence` (관제 기준은 `control.yaml` 에 그대로) |
| `control.yaml fetch.refine_with_wrist` | 없음. 꺼낼 때는 항상 `views.hook_refine`(손목 depth)으로 잡을 점을 잰다 |
| `control.yaml views.table_refine`, `poses.yaml view_table` | 없음. 위/아래를 모르는 공구는 비전이 결과에서 빼고, 정리하지 않는다 (자주 생기면 예외 처리 추가) |
| `poses.yaml tray_2` | 없음. 칸을 늘리면 `fetch.trays` 와 자세 추가 |
| `tools.yaml spanner` | 없음. 공구 모델이 4종. 음성 '스패너' 는 `wrench` |

## 바뀐 인터페이스
- `HookState`: `has_point`, `point_mm[3]` 추가 (side_view 좌표)
- `PickPlace`: `hook_mm[3]` 추가 (`TABLE → HANG_VIEW`). `HOOK → TRAY` 는 `target` 필수 (side_view 공구 중앙)

## 흐름
- **꺼내기:** 비전 side_view(어느 후크에 그 공구가 있는지) → 로봇: 그 후크 위치의 y, z, x = `view_x_mm`(450)로 이동(`MoveTo 'board'`) → **비전: 손목 RealSense depth 로 잡을 점(3D)** → 로봇: 벌림 → 그 점 앞 `approach_mm` 에서 들어가 잡기 → 들어 올려 빼기 → tray
- **걸기:** 비전 top_view(작업대 공구) + side_view(빈 후크) → 로봇: 집어서 쥔 채 촬영 자세(후크 위치 + `hang_view`) → 비전 hang_model(ring, pin) → 로봇: 보정해서 걸기
