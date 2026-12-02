# 설정값 채우기 (파트별)

원칙: **매번 바뀌는 좌표는 config 에 없다** (공구·후크·고리·걸쇠 위치는 비전이 재서 메시지로 보낸다).
config 에는 한 번 재면 안 바뀌는 값만 두고, 파일마다 담당이 한 명이다. 남의 파일 값은 대신 채우지 않는다.

상태: ✅ 채움 · ⚠️ 가정값 (실측 후 확인) · ⬜ 비어 있음 (비어 있으면 그 기능은 움직이기 전에 거절)

## 로봇 — `robot.yaml`, `poses.yaml`

| 값 | 상태 | 무엇 | 비어 있으면 |
|---|---|---|---|
| `robot.yaml workspace_mm` | ✅ | x 150~805, y ±300, z 20~650 (셀 실측) | 아예 안 움직임 |
| `robot.yaml grip.<공구>.width_mm` | ✅ | 잡는 부분 폭: 드라이버 24, 해머 12.5, 렌치 26, 커터 29 | 그 공구 안 집음 |
| `robot.yaml grip.<공구>.open_mm` | ✅ | 다가가기 전 벌림 = 폭 + 20 | 〃 |
| `robot.yaml grip.<공구>.command_mm` | ⚠️ | 잡을 때 보내는 폭 = 폭 − 10 (실제로 잡아 보고 조정) | 〃 |
| `robot.yaml grip.<공구>.force_n` | ✅ | 20 N | 〃 |
| `robot.yaml gripper.host` | ⬜ | RG2 IP (**커밋하지 않는다**) | 그리퍼 연결 안 됨 |
| `robot.yaml board.approach_mm`, `lift_mm` | ✅ | 꺼낼 때 공구 앞 100 mm 에서 들어감, 30 mm 들어 올려 뺌 | — |
| `robot.yaml hang_view.offset_mm`, `abc_deg` | ⬜ | 걸기 촬영 자세 = 후크 자리 + offset, 방향 abc. 공구를 쥔 채 고리·걸쇠가 손목 카메라 한 화면에 보이게 한 번 맞춤 | 정리(걸기) 안 함 |
| `poses.yaml tray` | ✅ | 매트 위 놓기 자세 (실측) | 건네기 안 함 |
| `poses.yaml home` | ⬜ | top_view·side_view 시야 밖 자세 | 실제 로봇이면 후크 확인·작업대 찾기 전에 비키지 못해 그 작업이 멈춤 |
| `poses.yaml view_assembly` | ⬜ | 조립 확인 손목 카메라 자세 (조립 중 머무는 자리) | 조립 판단 안 됨 |
| `poses.yaml view_table` | ⬜ | top_view 가 공구 위/아래를 모를 때 다시 보는 자세 | 방향 모르는 공구는 정리 안 함 |
| `calib/robot_view_hand_eye.yaml` | ⚠️ | 기존 손목 핸드-아이 (TCP Z 208.4). 통합 후 비전 좌표와 티칭 자세 2~3곳 비교 | 손목 카메라 좌표 없음 |

## 비전 — `cameras.yaml`, `calib/`

| 값 | 상태 | 무엇 | 비어 있으면 |
|---|---|---|---|
| `side_view.hook_rois.H01~H04` | ⬜ | 후크별 픽셀 영역 `[x0, y0, x1, y1]` | 후크 확인 안 됨 (시작 점검 FAIL) |
| `side_view.board_homography` | ⬜ | `calib/side_view_board.yaml`: 픽셀 → 타공판 앞면 (y, z) mm. 예시 `side_view_board.example.yaml` | 후크·공구 좌표 없음 → 타공판에서 꺼내기·걸기 안 함 |
| `side_view.board_x_mm` | ✅ | 판 앞면 x 818 (로봇 실측) | 〃 |
| `top_view.homography` + `table_z_mm` | ⬜ | `calib/top_view_homography.yaml` (예시 있음) + 작업대 높이 | 작업대 공구 좌표 없음 (시작 점검 FAIL) |
| `tray_half_mm` | ⚠️ | 트레이 칸 = `poses.yaml tray` ± 100 mm (매트 크기 실측 후 확정) | 공구 찾기 안 함 |
| `robot_view.depth_scale_m` | ✅ | 0.001 (cobot_camera 로그 값과 같은지 확인) | — |
| `robot_view.ignore_roi` | ✅ | 그리퍼 손가락 영역 | — |
| `tools.<공구>.handle_end` | ✅ | PCA 폭 비교 규칙 (wide/narrow) | — |
| `tools.<공구>.grasp_offset_mm` | ⬜ (선택) | 손잡이 끝에서 잡을 거리. 없으면 마스크 길이 25% | 잡는 위치가 공구 길이에 따라 달라짐 |
| `min_confidence` | ✅ | 검출 신뢰도 하한 0.5 | — |

## 로봇·비전 같이 — `tools.yaml`

| 값 | 상태 | 무엇 | 비어 있으면 |
|---|---|---|---|
| `tools.<공구>.thickness_mm` | ⬜ | 공구 두께 (실측). 비전 = top_view 높이, 로봇 = 타공판에서 잡는 깊이 | 작업대 좌표 없음, 타공판에서 안 꺼냄 |

## 관제 — `control.yaml`

전부 채워져 있음. 바꿀 때만: `fetch.trays`(칸을 늘리면 `poses.yaml` 자세도 추가), `views`(과정별 카메라), `timeouts_s`.

## 조립·음성 — `recipe.yaml`, `voice.yaml`, `llm.yaml`, `work_assembly/config/criteria.yaml`

| 값 | 상태 | 무엇 |
|---|---|---|
| `recipe.yaml` | ⚠️ | 예시 제품(demo_toy). 실제 조립 순서·안내·공구로 |
| `criteria.yaml` | ⚠️ | 예시. 단계별 판단 기준 문장, 정답 사진(`references`), `min_confidence` |
| `voice.yaml wakeword` | ⚠️ | '로키' (팀에서 확정) |
| `llm.yaml` | ✅ | gpt-4o, whisper-1 |

## 설정 파일 밖 (실행할 때)

| 값 | 어디 |
|---|---|
| 공구 모델 | `tool_model:=<경로>/tool_best.pt` (클래스 Cutter·Wrench·Screwdriver·Hammer → 소문자로 자동 매칭) |
| 걸기 모델 | `hang_model:=<경로>/hang_best.pt` (클래스 pin·ring) |
| OpenAI 키, MongoDB | 저장소 루트 `.env` (`.env.example` 참고, **커밋하지 않는다**) |

`.pt`, `.env`, 실제 IP 는 git 에 올리지 않는다.
