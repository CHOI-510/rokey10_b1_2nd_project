# work_hands — 작업자 손 찾기 (실험 기능)

공구를 트레이에 내려놓는 대신 **작업자 손에 직접 건네기** 위한 패키지. 지금은 1단계: 사진에서 손을 찾는 서비스까지만 있고,
관제 작업 순서(`fetch`)와 로봇 동작에는 **아직 연결하지 않았다.** 켜지 않으면(`hands:=false`, 기본) 다른 파트에 영향이 없다.

## 구조 (work_assembly 와 같은 방식)
- **카메라를 직접 열지 않는다.** 관제가 `CaptureImage` 로 사진을 받아 `LocateHand` 로 넘긴다.
- 좌표는 OpenCV 결과(픽셀)에 고정 카메라 보정값(`cameras.yaml` 의 `homography` + `table_z_mm`, 비전 담당 파일)을 **읽기만** 해서 계산한다.
- GPT-4o 는 좌표에 쓰지 않는다 (5~15초, 부정확). `hands.yaml llm_confirm: true` 면 "손바닥을 펴고 받을 준비가 됐나"만 한 번 묻는다.
- 손은 **작업대 위에 펴서 올려 둔다**고 가정한다 → z = 작업대 윗면. 로봇은 손까지 내려가지 않고 그 위 정해진 높이에서 멈춰
  사람이 잡아 당기면 놓는다 (2단계, 로봇 담당).

| 파일 | 상태 | 내용 |
|---|---|---|
| `hand_detector.py` | **채울 것** | 사진(BGR) → `Hand(u, v, palm_open, confidence)` 또는 `None`. 파일 안에 MediaPipe 예시 |
| `confirm_template.py` | 바꿔도 됨 | GPT-4o 확인 프롬프트 (`llm_confirm: true` 일 때만) |
| `hand_point.py` | 그대로 | 검출 결과 검사, 신뢰도 기준, 픽셀 → base 좌표 |
| `hands_node.py` | 그대로 | 서비스 `/work/hands/locate`(`LocateHand`), 점검 `/work/hands/check`(`SelfCheck`) |
| `try_hand.py` | 그대로 | ROS 없이 사진 파일로 시험 |
| `config/hands.yaml` | 조정 | `min_confidence`, `llm_confirm` |

## 시험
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
