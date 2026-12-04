# work_robot — 로봇 (M0609 + RG2)

로봇을 **혼자 독점**하고, 관제가 보내는 동작 두 가지만 한다. 무엇을 언제 할지는 관제가 정하고, **어떻게 움직일지**는 여기서 정한다.

| 관제가 보내는 것 | 하는 일 | 쓰는 곳 |
|---|---|---|
| `MoveTo(pose_name)` → `reached_posx` | `poses.yaml` 의 이름 붙인 자세로 이동. `'board'` + `point_mm` 이면 그 후크 앞 depth 측정 위치(y, z = 후크 위치, x = `board.view_x_mm`, 방향 `board.abc_deg`)를 노드가 계산 | 손목 카메라 촬영 자세 (`view_assembly`, 타공판 공구 앞), 카메라 앞 비키기 (`home`) |
| `PickPlace(tool, pick_from, place_to, target, ring/pin)` | 공구를 집어서 놓기 | 아래 4가지 조합 |
| `RobotState` 발행 (5Hz) | 정지/동작, 파지, 안전 상태(펜던트 비상정지) | 관제가 시작·재개·다음 동작을 결정 |

| PickPlace | pick_from → place_to | target | 순서 (노드가 부르는 `Motion` 함수) |
|---|---|---|---|
| 타공판 공구 건네기 | HOOK → TRAY | 필수. 비전이 공구 앞에서 손목 depth 로 잰 잡을 점 (관제가 먼저 `MoveTo('board')`) | `approach_board` → `grip` → `leave_board` → `place_tray` → `release` → `retreat` |
| 작업대 공구 건네기 | TABLE → TRAY | 필수 | `approach_table` → `grip` → `lift` → `place_tray` → `release` → `retreat` |
| 정리 1단계 | TABLE → HANG_VIEW | 필수, `heading_known=true` | `approach_table` → `grip` → `lift` → `to_hang_view` (쥔 채 멈춤, 결과 `reached_posx`) |
| 정리 2단계 | HAND → HOOK | `ring_mm`·`pin_mm` 필수 | (쥐고 있는지 폭 확인) → `hang` → `release` → `retreat` |

정리는 두 번에 나눠 온다. 1·2단계 사이에 관제가 비전 `LocateHang` 을 불러 고리(`ring_mm`)·걸쇠(`pin_mm`) 위치를 받아 그대로 넘긴다.

> **지금은 `dsr_motion.py` 로 구현돼 있다** (아래 [로봇 담당 구현](#로봇-담당-구현-dsr_motionpy-2026-12-02)). 이 절은 처음 붙일 때의 안내이고, 함수 표는 `DsrMotion` 이 지키는 약속으로 그대로 유효하다.

## 내가 교체하는 파일 하나
`robot_node.py`(Action 서버·검사·정지·관제 신호 감시)와 `motion.py`(함수 틀)는 그대로 두고, `dsr_motion_template.py` 를 본뜬 새 파일(예: `dsr_motion.py`)에
`class DsrMotion(Motion)` 을 만들어 **`motion.py` 의 함수를 전부** 구현한다. 그다음 `robot_node.py` 의 import 한 줄을 바꾼다.
```python
from .dsr_motion import DsrMotion             # <- 팀원 코드로 교체할 곳 (지금 robot_node.py 31번 줄)
```
참고 구현: 코어 프로젝트 `core_robot/real_fasten.py` (DSR), `robot_control/onrobot.py` (RG2).

| 함수 | 할 일 | 주의 |
|---|---|---|
| `state()` | `(RobotMotion, RobotGrip, 읽은 시각)` | **5Hz, 막히면 안 된다.** 실제 장비에서 읽은 값 + 그 순간의 `time.monotonic()`. 모르면 `UNKNOWN` (그러면 관제가 동작을 안 보낸다) |
| `safety()` | `return dsr_safety(get_robot_state())` | 펜던트 비상정지를 관제가 아는 **유일한 길**. 5Hz. **미구현(`UNKNOWN`)이면 관제가 실제 로봇에 동작을 보내지 않는다** (시작 점검 FAIL) |
| `stop()` | 즉시 정지 | **동작 중에 다른 스레드에서 불린다.** 동작과 별도 경로로 바로 멈춘다. 여러 번 불려도 괜찮게, 실패하면 예외 (노드가 0.5초마다 다시 부른다). 노드가 꺼질 때도 불리지만 그때는 ROS 통신이 끊겼을 수 있어 이것만 믿지 않는다 |
| `move_to(posx)` / `current_posx()` | 이동 / 지금 자세 | posx `[x, y, z, a, b, c]` mm·deg, ZYZ, base, 설정한 TCP 기준 |
| `grip(command_mm, force_n)` / `grip_width()` | RG2 닫기 / 실측 폭 | 노드가 `robot.yaml grip.<공구>.width_mm ± grip_ok_tolerance_mm` 로 파지 성공을 본다 |
| `approach_board(target, tool)` · `leave_board(target, tool)` | 공구 앞 → 잡을 자세 / 들어 올려 빼기 | 다가가기 전 `tool['grip']['open_mm']` 로 벌림. `target.point_mm` = 비전이 손목 depth 로 잰 잡을 점(3D). 그 앞 `board.approach_mm` 에서 들어가 잡고 `lift_mm` 들어 올려 뺌. **카메라는 다루지 않는다** |
| `approach_table(target, tool)` · `lift()` | 작업대 공구 위 → 잡을 자세 / 들기 | 다가가기 전 `tool['grip']['open_mm']` 로 벌림. `target` = 비전 `GraspTarget` (아래 좌표 약속) |
| `place_tray(posx, tool)` | 트레이에 놓기 | `posx` = `poses.yaml` 트레이 칸 자세 |
| `to_hang_view(tool, posx)` | 쥔 채 걸기 촬영 자세로 | `posx` = 후크 위치(`board.yaml`) + `robot.yaml hang_view` (노드가 계산). 고리·걸쇠가 한 화면에 보이게 `hang_view` 를 맞춘다 |
| `hang(tool, ring_mm, pin_mm)` | 후크에 걸기 | `pin - ring` 만큼 보정해서 건다 (base, mm). 계산과 MoveIt 계획은 여기서 |
| `release()` · `retreat()` | 그리퍼 열기 / 빠지기 | |
| `self_check()` | `(problems, warnings)` | **움직이지 않고** DSR 서비스·RG2 응답·모드·에러만 본다. 관제 시작 점검에서 불린다 |
| `recover_safe_off()` | `set_robot_control(3)` | `SAFE_OFF` 일 때만 서보를 켠다. 움직이지 않는다 |

- 각 동작 함수는 **시작할 때 `self.check_abort()`** 를 부른다 (STOP 뒤에 다음 동작이 시작되지 않게).
- **여기서 계산한 TCP 자세**(꺼내기 접근점·잡는 자세, 걸기 자세 등)는 움직이기 전에 **`self.check_pose(이름, posx)`** 로 작업영역을 검사한다 (밖이면 `MotionError`). 노드가 `workspace_mm` 으로 연결해 준다.
- 실패는 `MotionError(단계, 설명, 에러코드)` 로 알린다. 노드가 `failed_stage` 와 함께 관제에 보낸다.
- `tool` 은 `tools.yaml` 의 그 공구 항목 + `'id'` + `'grip'`(`robot.yaml grip.<공구>`: `width_mm`·`open_mm`·`command_mm`·`force_n`). 걸 때 고리 위치는 `hang` 이 받는 `ring_mm` 을 쓴다.
- `rclpy.init` / `spin`, Action 서버, 취소 처리는 노드에 이미 있다. 팀원 코드에서 만들지 않는다.

## 노드가 이미 해 주는 것 (건드리지 않는다)
- **움직이기 전 검사:** 자세가 있는지, 좌표가 숫자인지, `robot.yaml workspace_mm` 안인지(타공판 target 은 y, z 만), 그리퍼 값 범위(폭 < `open_mm` ≤ 110), TABLE·HOOK 에 target 이 있는지,
  정리 1단계에 `heading_known` 인지, 걸기 촬영 자세(후크 위치 + `hang_view`)가 작업영역 안인지, 2단계에 `ring_mm`·`pin_mm` 이 숫자이고 y, z 가 작업영역 안인지 (x 는 비전이 잰 판 근처 값이라 검사하지 않는다 → 걸기 자세는 `check_pose`). 여기서 실패하면 `motion_started=false` → 관제는 그 작업만 보류한다. **이동 경로는 검사하지 않는다.**
- **관제 신호 감시:** 관제가 0.1초마다 heartbeat 를 보낸다. 동작 중에 **1초 끊기거나 관제가 다시 켜지면 스스로 `stop()`.** 관제 신호가 없으면 goal 을 받지 않는다.
  → **로봇만 시험할 때도 관제를 켜 둔다.**
- **안전 상태:** `safety()` 가 정상이 아니면 하던 동작을 끝내고(`ROBOT_SAFETY_STOP`) 새 goal 을 받지 않는다.
- 한 번에 goal 하나만. 취소가 오면 `stop()` 을 바로 부르고, 멈춘 것을 확인한 뒤 goal 을 끝낸다.

## 좌표 약속 (비전 담당과 같이 지킨다)
- 모두 **base 기준, mm, deg, 두산 posx(ZYZ), 로봇에 설정한 같은 TCP 기준.** 비전의 핸드아이도 이 TCP 기준이다. TCP 설정을 바꾸면 비전 담당에게 알린다.
- `GraspTarget.point_mm` = 잡을 점. **z:** 손목 카메라는 depth 로 잰 공구 표면, top_view 는 작업대 윗면. 접근 높이·TCP 오프셋·내려갈 깊이는 로봇이 정한다.
- 타공판 공구(`HOOK → TRAY`): side_view 는 y, z 만 잰다. 관제가 로봇을 공구 앞(`MoveTo('board')`)으로 보내고 **비전이 손목 depth 로 잡을 점(3D)을 잰다**. 로봇은 그 점으로만 움직인다.
- `yaw_deg` = 손잡이 → 머리 방향 (base +X 에서 반시계). **잡을 때 머리가 손목 카메라 반대쪽(TCP −Y)을 향하게 맞춘다** (우리 RG2 는 손가락이 TCP X 로 벌어지고 카메라가 TCP +Y 쪽 → TCP +X = yaw − 90°, `robot.yaml table.yaw_offset_deg`).
  그러면 집은 뒤 고리는 항상 같은 쪽에 있다. 남는 오차는 걸기 직전 `ring_mm`·`pin_mm` 으로 보정한다.
- `heading_known=false` 인 공구는 집어서 건넬 수는 있지만 걸지 않는다 (노드가 막는다).
- 비전은 PCA 로 잡을 점을 준다 (`grasp_offset_mm` 은 null 유지). 방향을 모르는 공구는 좌표를 내지 않는다.

## 채울 설정
| 파일 | 항목 | 내용 |
|---|---|---|
| `poses.yaml` | `home`, `view_assembly`, `tray` | 티칭값 (후크 앞 자세는 티칭하지 않는다). `home` 은 top_view·side_view 시야 밖. **`view_assembly` 는 조립 내내 머무는 자세**다 (공구를 건네고 나면 다시 돌아온다). 조립 구역이 다 보이고 작업자 손·동선과 겹치지 않게 잡는다. 바꾸면 조립 판단 정답 사진도 다시 찍어야 한다 (조립 담당에게 알린다) |
| `robot.yaml` | `grip.<공구>.width_mm`, `open_mm`, `command_mm`, `force_n` | 공구 폭(실측), 다가가기 전 벌리는 폭(폭 + 20), 보낼 폭(공구보다 좁게), 힘. **null 이면 그 공구는 집지 않는다** |
| `robot.yaml` | `board.view_x_mm`, `board.abc_deg`, `board.approach_mm`, `board.lift_mm`, `hang_view.offset_mm`, `hang_view.abc_deg` | 타공판: 손목 depth 측정 위치 x(450)·방향, 잡으러 들어가는 거리, 들어 올릴 높이 / 걸기 촬영 자세(후크 위치 기준) |
| `robot.yaml` | `workspace_mm`, `vel`/`acc`, `gripper.host`·`port` | 작업영역 (**없으면 움직이지 않음**), 속도, RG2 툴체인저 Modbus TCP 주소 (기본 `192.168.1.1:502`) |

## 혼자 시험하기
**반드시 이 순서로.** 저속, 빈 그리퍼, 펜던트 비상정지를 손에 쥐고 시작한다.
```bash
ros2 launch work_bringup system.launch.py robot:=true        # 로봇만 실제, 비전·조립 판단은 fake. 관제도 같이 뜬다
ros2 run work_control cli status                             # robot 점검 항목이 OK 인지 (state·safety·self_check·heartbeat 왕복)
ros2 topic echo /work/robot/state                            # motion / grip / safety 가 실제 값인지 (UNKNOWN 이면 동작을 안 보낸다)
ros2 action send_goal /work/robot/move_to work_interfaces/action/MoveTo "{job_id: t1, pose_name: home}" --feedback
```
1. `RobotState` 가 실제 상태를 보여 주는지 (펜던트로 움직여 보고, 그리퍼를 열고 닫아 본다).
2. **동작 중 STOP**: 관제 모니터 STOP 버튼, `cli stop` → 바로 멈추는지.
3. **동작 중 펜던트 비상정지**: 관제가 `STOPPED` 가 되는지 → 풀면 `SAFE_OFF` → `cli resume` 으로 서보만 켜지고 다시 점검하는지.
4. **동작 중 관제 강제 종료** (관제 터미널 Ctrl-C 또는 `kill`): 로봇이 1초 안에 스스로 멈추는지.
5. `MoveTo` 로 티칭한 자세를 하나씩.
6. 후크 하나 + 공구 하나로 `cli request <공구>` (HOOK → TRAY). fake 비전이면 **PickPlace 는 보내지 않는다** (실제 비전과 같이 시험).
7. 실제 비전과 같이: 공구 1개·후크 1개로 후크 → 트레이 → 작업자가 작업대에 놓음 → `cli tidy` 로 같은 후크.

- `cli start` / `cli done` 도 `view_assembly` 로 **실제로 움직인다.**
- 끄기 전에 STOP 을 누르고 멈춘 것을 확인한다. launch 를 Ctrl-C 로 끄면 로봇 노드도 같이 꺼져 스스로 멈추지 못할 수 있다.
- **소프트웨어 STOP 은 물리 비상정지를 대신하지 않는다.**

테스트:
```bash
cd ~/cobot2_ws/src/work_project
PYTHONPATH=work_common:work_robot:$PYTHONPATH python3 -m pytest -q work_robot/test
```

## PR 전에 확인할 것
- [ ] `state()`·`safety()` 가 실제 값이고 막히지 않는다 (5Hz)
- [ ] 동작 중 STOP / 펜던트 비상정지 / 관제 강제 종료에서 모두 멈췄다 (위 2~4)
- [ ] `self_check()` 가 움직이지 않고, DSR·RG2 가 꺼져 있으면 `problems` 를 준다
- [ ] `poses.yaml`, `robot.yaml grip`·`hang_view`, `workspace_mm` 을 채웠다 (못 채운 것을 PR 에 적는다)
- [ ] HOOK → TRAY, TABLE → TRAY, 정리(TABLE → HANG_VIEW → HOOK) 를 각각 몇 번 해 봤는지, 실패한 단계(`failed_stage`)를 PR 에 적는다
- [ ] `work_robot/test` 통과
- [ ] 팀 네트워크의 실제 IP 를 커밋하지 않았다 (툴체인저 기본 주소 `192.168.1.1` 은 괜찮다)

## 자주 생기는 문제
| 증상 | 원인 / 해결 |
|---|---|
| goal 이 거절됨 | 관제가 안 떠 있다(heartbeat 없음), 이미 다른 goal 실행 중, 또는 `safety` 가 정상이 아님 |
| 관제가 동작을 안 보낸다 | `RobotState` 가 `UNKNOWN`·오래됨(1초)·`HOLDING`. `state()` 구현과 시각을 확인한다 |
| `CHECK` 단계에서 실패 (`motion_started=false`) | 자세 또는 `hang_view` 가 null, `workspace_mm` 없음 또는 범위 밖, 그리퍼 값 없음. `message` 에 무엇인지 적혀 있다 |
| `GRASP` 에서 실패 | 닫힌 폭이 `grip.<공구>.width_mm ± 6mm` 밖. 실측해서 다시 넣는다 |
| 움직이다 혼자 멈춤 (`CONTROL_LOST`) | 관제 heartbeat 가 1초 끊겼다. 관제 PC 부하·네트워크, 다른 PC 면 같은 `ROS_DOMAIN_ID` 인지 |
| 펜던트를 풀었는데 재개가 안 됨 | `SAFE_OFF` 상태에서 `cli resume` 해야 서보가 켜진다. 보호 정지(`SAFETY_STOP`)·`NOT_READY` 는 펜던트에서 먼저 해제 |
| fake 모드에서 내 코드가 안 돈다 | `robot:=true` 를 안 줬다. 안 주면 fake 로봇이 대신한다 |

## 로봇 담당 구현 (`dsr_motion.py`, 2026-12-02)
`robot_node.py` 의 import 를 `dsr_motion_template` → `dsr_motion` 으로 바꿨다. 템플릿은 그대로 둔다.
- 출처: core_project `pegboard_pick` 실물 시험 코드(2026-11-30~12-01). **실물 검증:** 판 앞 직선 진입, 고리에서 빼기(외력 감시), 후퇴, 매트 위로 옮겨 아래로 돌리기, 접촉 감지 놓기. **미검증(저속 확인 필요):** `approach_table`, `to_hang_view`, `hang`.
- **큰 이동은 MoveIt**(`moveit_planner.py`): `move_to`·놓기 위로 돌기·작업대 위·걸기 촬영 자세는 move_group 으로 충돌 없는 경로를 **계획만** 하고(관절해는 덜 도는 것부터 3개 모두 Pilz PTP 먼저) DSR `movej` 로 실행한다 (ros2_control 궤적 실행은 실물에서 끊겨 안전 모드였음). 계획은 DSR 에서 방금 읽은 관절값을 출발점으로 하고(`/joint_states` 지연 무관), 보내기 직전에 관절이 그 값에서 0.5° 넘게 다르면 그 계획은 버린다. 그래서 PTP 는 `movej` 와 같은 관절 직선으로 MoveIt 이 검사한 관절 경로를 간다(속도 프로파일은 DSR). PTP 가 다 막혀 OMPL 우회 경로가 필요하면 기본은 **움직이지 않고 실패**한다: 경유점을 솎아 `movesj`(스플라인)로 보내 검사한 경로와 달라질 수 있어서다 (`moveit.ompl_execute: true` 면 실행). 실행은 정지를 확인한 뒤 보내고, 기다리는 중 STOP 이면 명령을 보내지 않는다. 출발점에서 안 움직였으면(명령을 안 받음) 한 번만 다시 보내고, 가다가 멈췄으면 지나온 경로를 다시 보내지 않고 실패한다 (다음 명령이 지금 자세에서 다시 계획). 책상·타공판·매트·작업자 구역을 장면 상자로, 쥔 공구는 tool0 에 붙인 상자로 둔다. 로봇 모델에 손목 카메라가 있어 카메라-팔 충돌도 계획 단계에서 걸러진다. `robot.yaml moveit.required: true` 면 move_group 이 없을 때 큰 이동을 하지 않고 실패한다. move_group 은 `system.launch.py robot:=true` 면 같이 뜬다(`work_bringup/launch/moveit.launch.py`, `/dsr01`, 계획 전용, 모델 `m0609_gz` rg2·camera, 관절 한계 `config/moveit/joint_limits.yaml`). 쥔 공구 상자는 tool0(+x = 플랜지 정면) 기준 중심 `(tcp_z_mm, 0, 0)` + `held_tool_offset_mm`. 공구를 쥐었는데 상자를 못 붙였으면 다음 큰 이동 때 다시 붙여 보고, 그래도 안 되면 움직이지 않는다. 큰 이동마다 계획 직전에 장면과 쥔 공구를 다시 넣는다 (move_group 이 그 사이 다시 떴어도 빈 장면으로 계획하지 않게). RG2 는 Modbus 직접이라 OnRobot ROS 드라이버가 떠 있으면 연결이 안 된다(Compute Box 동시 접속 1개, 시작할 때 한 번만 연결). 판 앞 짧은 직선(진입·들기·후퇴·마지막 하강·걸기)은 DSR `movel`.
- 스레드: DSR_ROBOT2 전용 노드(동작), 상태 노드(0.1 초마다 상태·RG2 읽기 → `state()`·`safety()` 는 저장값), 정지 노드(`stop()`·`recover_safe_off()`).
- 빈손 판정: RG2 폭 원시값 ≤ `gripper.empty_raw_mm` + `empty_margin_mm` 이면 열고 잡기 전 자리로 빠진 뒤 `GRASP_FAILED` (grip 비트는 빈손에도 켜짐). `grip_width()` 는 패드 간격(원시값 − `width_offset_mm`).
- 측정 자세: 관제가 `MoveTo('board')`(x = `board.view_x_mm` 500, y = 후크 y, z = `board.view_z_mm` 300)로 보낸다. 진입은 잡을 점 앞 `board.approach_mm`(100)에서. 판 앞면 `board.front_x_mm`(912)으로 핑거 끝 충돌을, `board.max_standoff_mm`(120)으로 depth 이상(판에서 너무 먼 잡을 점)을 움직이기 전에 거절한다.
- 매트 높이 depth 보정은 없다 (로봇은 카메라를 쓰지 않음) → 평평한 매트 위에만 놓는다. 접촉 감지 범위는 놓기 자세 아래 `place.probe_mm`.
- **TCP · 툴 무게는 goal 마다 확인한다** (`ensure_tool`, 1차 `box_comm/robot.py` 와 같은 순서): robot_node 가 움직이기 전에 부른다. 컨트롤러의 TCP · 툴 이름이 `robot.yaml` 값과 같으면 그냥 지나가고(서비스 2번), 다르면 수동 모드에서 등록(`add_tool` 무게 · 무게중심, `add_tcp`) · 적용 후 자동 모드로 돌아와 다시 확인한다. 그래도 다르면 그 goal 은 **움직이지 않고** `ROBOT_SETUP_FAILED`. SAFE_OFF 복구 뒤에도 확인하고, 시작 점검은 다르면 알린다. 펜던트에서 바꿨거나 컨트롤러가 다시 켜져 풀린 TCP 로 움직이지 않게 하려는 것 (TCP 가 풀리면 208 mm 아래로 박고, 비전 손목 좌표도 TCP 기준이라 같이 틀어진다).
- DsrMotion 만 읽는 키: `robot.tcp_name·tcp_z_mm·tool_weight_name·tool_weight_kg·tool_cog_mm·tool_inertia·vel_fast·acc_fast·vel_slow·acc_slow`, `gripper.width_offset_mm·empty_raw_mm·empty_margin_mm`, `board.front_x_mm·max_standoff_mm·retract_mm·grasp_depth_mm·finger_tip_ahead_mm·tip_board_clear_mm·lift_force_abort_n`, `place.*`, `table.*`, `hang.*`, `moveit.*`.
- 시험: `work_robot/test/test_dsr_motion.py` (가짜 두산 API·가짜 RG2 로 순서와 실패 처리만).

## 손 전달 하강 실패 복구 (`handoff.py`, 2026-12-04)

- `descend_until_contact`는 외력을 계속 읽으며 목표 자세에 도착했을 때만 `None`을 돌려준다 (이때만 그리퍼를 연다).
  - 목표 전에 외력 변화가 `handoff.contact_n`(5 N)을 넘음 → 그 자리에서 멈추고 변화량(N)을 돌려줌
  - 내려가기 전 외력을 못 읽음, 또는 내려가는 중 3번 잇달아 못 읽음 → `HandoffDescentError` (한두 번 끊겼다 다시 읽히면 계속 감)
  - 접촉 없이 목표 자세 전에 멈춤 (`robot.reach_tol_mm` / `reach_tol_deg` 기준) → `HandoffDescentError`
- `Handoff.recover_descent` (위 세 경우 모두): 그리퍼를 열지 않고 공구를 쥔 채 현재 x·y에서 z `scan_z_mm`까지 직선으로 올라간 뒤 home. 쥔 상태·정지·NORMAL을 다시 확인하고 `HANDOFF_RETRY_READY`(28)로 끝낸다. `reached_posx`는 실제 HOME 자세이며 세션은 `HOME`으로 남아 같은 job_id/tool_id로 APPROACH를 다시 받을 수 있다.
- 정지 요청·이동 명령 실패 같은 다른 하강 실패는 예전처럼 위로 빠진 뒤(`handoff_abort_up`) 중단하고 재시도하지 않는다.
- 복구 이동(위로 빠지기·home)이 실패하면 `HANDOFF_RETRY_READY`가 아니라 원래 실패 코드로 끝나고 세션을 지운다 → 관제는 재시도하지 않고 HOLD.
- 재시도 횟수(3회)는 관제(`work_control/tasks/handoff.py`의 `MAX_TRANSFER_ATTEMPTS`)가 센다.
