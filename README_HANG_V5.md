# Hang V5 — 팀 공통 설정 기반, 별도 YAML 없음 (검토용)

원본: hang_board_depth_team_v4.zip. 팀 main의 CONTRIBUTING.md, docs/MERGE.md,
work_vision/README.md, cameras.py, vision_node.py, geometry.py, LocateHang.srv,
board.yaml/tools.yaml/cameras.yaml/control.yaml 기준. 기존 V4와 기존 팀 테스트는 덮어쓰지 않는
새 hang_v5_* 파일로 제공한다. 모델, 개인 데이터, 보정값, IP, YAML 없음.

## 알고리즘 및 조건
- 동일 RGB-D 프레임에서 팀 tool_det + HangDetector 호출. 모든 검출 마스크를 타공판 표본에서 제외.
- Ring은 최대 면적 우세 후보, 인접 공구 마스크를 거리로 연결. 후보 모호하면 실패.
  지정 후크의 default_tool과 실제 검출 공구 클래스가 일치해야 한다. any_hook=false 유지.
- Ring 2D는 기존 Distance Transform(채워진 외곽 라벨); 실제 내부 개구부 검증은 별도.
- Ring 3D: 인접 공구의 유효 Depth 표면 RANSAC/SVD, 보이는 면에서 뒤로 tools.yaml thickness_mm/2 이동한
  중앙면과 Ring 중심 광선 교차. 고리가 공구 중앙면과 일치하고 보이는 면이 대략 평면이라는 가정이다.
  비평면 손잡이/휘어진 고리/가림/잘못된 공구 선택은 오차 또는 실패를 일으킬 수 있다. 실측 필수.
  thickness_mm은 해당 장착부 표면의 실제 법선 두께와 맞아야 한다. 기존 다른 공정과 의미 충돌 시 팀 협의.
  기존 tools.yaml 값이 null이면 NO_CALIBRATION; 임의 두께나 직접 Ring Depth fallback 없음.
- Pin 2D: 영상 중앙에 가장 가까운 Pin, 상단 연속 지지행. 목표 Pin이 중앙에 오고 끝이 영상 위쪽인 자세로 티칭.
- Pin 3D: 영상 전체 20x16 분산 위치, 5x5 패치, 공구/Ring/Pin 검출 마스크 및 9x9 dilation 제외,
  RANSAC/SVD 타공판 평면, 카메라 방향 단위 법선 100mm 이동. 배경 벽면이 지배적이면 오인 가능.
- K,D,distortion_model은 동일 CameraInfo로부터 취득. cv2.undistortPoints 등으로 광선만 보정하며
  RGB/depth 배열은 재배열하지 않음. 실제 RGB-D의 픽셀 격자와 CameraInfo K,D가 일치해야 함.
  정류 영상이면 그 영상에 맞는 K와 0 또는 빈 D를 송신해야 함. 빈 D 자체로 정류 사실을 증명하지 않음.
- T_base_tcp = 팀 posx_to_matrix(capture_posx), T_tcp_cam = 기존 DepthGeometry.T_tcp_cam.
- 5장 중 3장 이상 성공, 최대 편차 5mm, 6초 예산(추론 한 회 자체를 강제 중단하지 않음). 실제 8초 SLA 검증 필요.
- ROI 없음, Board Check 없음. 전체 관제의 board_check/table_scan 요건은 그대로.
- 설정 파일 없이 hang_v5_config.py에서 초기값 관리. 100mm는 사용자 제공, 그 외 임계값은 시험용.
- 기존 LocateHang 요청/응답 타입 그대로. Pin은 중심 아닌 자유단, 다중 프레임 중앙값이며 confidence는 공구/고리/핀 최솟값.
  이 의미 변경은 로봇/관제 담당 승인 필요. 모듈은 로봇 제어 없음.

## 적용 (main 직접 push 금지)
저장소 루트에 ZIP 경로대로 복사. 신규 파일만 제공. 모듈/신규 테스트/이 문서를 먼저 별도 브랜치 PR로 공유.
공용 연결 수정은 관제 승인 후 별도 PR: apply_hang_v5_connection.py --check로 일치 여부 검사 후 --approved.
이 스크립트는 원본 구조가 다르면 중단. cameras.py에 D/모델 보존 및 Frame 전달만 추가하고,
vision_node.py의 HangDetector, 기본 false인 hang_geometry_validated ROS parameter, locate_hang 위임만 수정.
기존 공구/PCA/나머지 콜백은 변경하지 않음. git diff 확인. 기존 CameraHub의 timestamp/frame_id/shape 검사 유지.
신규 의존성 없음(numpy, opencv, ultralytics, pytest). 팀 setup.py의 패키지 경로에서 모듈 자동 포함.

## 필수 기존 설정
- cameras.yaml의 robot_view 및 실제 depth_scale_m, 실제 송신측 align_depth=true. topic 또는 real, UDP 불가.
- calib/robot_view_hand_eye.yaml의 실제 GripperDA_v1 기준 T_tcp_cam(mm). 예시 단위행렬 금지.
- tools.yaml의 지원 공구 thickness_mm(장착부 법선 두께); 실제 파지 및 걸기 설정은 기존 팀 요구대로 별도 작성.
- board.yaml 대상 hook default_tool, control.yaml tidy.any_hook=false. 목표 Pin을 중앙, 자유단을 위에 두는 hang_view_pose.
- tool_model과 hang_model의 .pt 경로. 공구 모델 클래스는 tools.yaml 키와 일치해야 함.
- 별도 hang_plane.yaml, test.yaml, hand_eye.yaml 생성 불필요. 기존 V4 YAML은 V5에서 읽지 않음.

## 검증
저장소 루트에서:
```
PYTHONPATH=work_common:work_vision:$PYTHONPATH python -m pytest -q work_vision/test/test_hang_v5.py
python apply_hang_v5_connection.py --check
```
연결 승인 후 --approved, colcon build --symlink-install --base-paths src/work_project (workspace 루트),
source install/setup.bash 및 팀 전체 pytest. 기존 팀 테스트 수정 금지, 실패 시 담당자와 논의.
V5 단위 테스트 25개 통과(합성 데이터), compileall 통과. 실제 ROS 노드, 연결 스크립트의 사용자 checkout 적용,
실제 모델/카메라 추론, 실제 걸기 오차, 전체 테스트, 서비스 시간은 미검증.

## 실기 검증용 (관제 및 로봇 노드 비활성, 물리적으로 정지)
팀 ROS 환경 source 후 카메라 송신 노드만 준비. 다른 vision_node 중복 금지.
```
ros2 run work_vision vision_node --ros-args -p camera_mode:=topic -p tool_model:=/절대경로/tool_best.pt -p hang_model:=/절대경로/hang_best.pt
```
config_dir 등은 팀 실행 설정과 일치시킬 것. 실제 정지 capture_posx를 펜던트에서 읽고,
ros2 node list로 이름 확인 후 고립된 시험용 노드에서만 `ros2 param set /work_vision hang_geometry_validated true`.
LocateHang 직접 호출 (hook_id 실제 대상, view_id robot_view, capture_posx 실제 6개 수치). 노드는 이동시키지 않는다.
측정 후 `ros2 param set /work_vision hang_geometry_validated false`. 팀 통합 실행 시 기본 false 유지;
실측 좌표/고리 변형/대상 식별/카메라 보정/응답시간 검증 및 팀 승인 후에만 활성화.
