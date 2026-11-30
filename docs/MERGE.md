# 팀원 코드 합치기

## 규칙
- **`*_template.py` 만 교체한다.** 나머지 파일은 통신·안전 검사라 그대로 둔다.
- 팀원 코드는 내용을 알 수 있는 새 파일로 넣고(예: `dsr_motion.py`), 노드에서 `# <- 팀원 코드로 교체할 곳` 이라고 적힌 import 를 바꾼다.
  template 은 참고용으로 남겨도 된다. 함수 이름이나 결과 형식이 다르면 **새 파일 안에서** 맞춘다.
- 노드·실행 파일·토픽 이름은 바꾸지 않는다. `work_interfaces`, `work_common`, `work_bringup/config` 의 키는 관제와 상의해서 바꾸고, 메시지가 바뀌면 모두 다시 빌드한다.
- 파일 첫 줄에 `# STATUS: TEMPLATE | DONE | COMMON` 을 적는다 (만드는 중이면 PARTIAL).
- `rclpy.init` / `spin` 은 노드에 이미 있으니 팀원 코드에 넣지 않는다. 새 의존성은 `package.xml` 이나 `requirements.txt` 에 적는다.
- `.env`(API 키)는 주고받지 않는다.

## 교체할 파일
| 파트 | 교체할 파일 | 지킬 것 | 채울 설정 |
|---|---|---|---|
| 비전 | `detector_template.py` | `Detector(model_path, conf)`, `ready`, `run(bgr) -> [Detection]` | `cameras.yaml`, `calib/*.yaml`, `board.yaml` rois·tray_areas_mm |
| | `pca_template.py` | `analyze(mask, handle_end, loop_mask) -> AxisResult`, 못 잡으면 `ValueError` | `tools.yaml` thickness_mm·grasp_offset_mm·handle_end |
| 로봇 | `dsr_motion_template.py` | `class DsrMotion(Motion)`, `motion.py` 의 함수 전부 | `robot.yaml` workspace_mm 등, `poses.yaml`, `board.yaml` default_grasp_posx, `tools.yaml` grip_command_mm·grip_width_mm |
| 조립 판단 | `judge_template.py` | `Judge(llm, criteria, ref_dir)`, `judge(step_id, jpeg) -> Judgement` | `work_assembly/config/criteria.yaml`, `references/` |
| 음성 | `mic_template.py` | `listen(node)` 에서 `node.send_text(문장)` 반복 | `voice.yaml` |
| | `tts_template.py` | `Speaker(node)`, `say(text)` | |
| DB | `storage_template.py` | `Storage(data_dir)`, `save(table, row)` | 노드 파라미터 `data_dir` |
| UI | `screen_template.py` | `Screen(node)`, `show(status)`(끊기면 `None`), `notice(text)`, `run(running)` | - |
| 관제 | - | - | `recipe.yaml`, `control.yaml` views |

각 패키지 `test/` 의 `connected ...` 테스트는 **지금 연결된 코드**를 검사한다. import 를 바꾼 뒤 그대로 돌리면 된다.
(모든 동작을 확인하지는 못한다. 장비 시험은 따로 한다)

## 파트별 확인
- **비전:** 응답이 8초 안에 와야 한다 (`control.yaml` service. UDP 는 영상을 기다리는 데만 최대 4초). 마스크는 입력 사진과 같은 크기의 bool 배열이다.
  `grasp_offset_mm` 을 넣으면 pca 의 `grasp` 대신 **`handle_end` 에서 잰 거리**로 잡는다. 고정 동작으로 걸려면 어느 끝에서 재는지 로봇 담당과 맞춘다.
  `heading_known=False` 인 공구는 집을 수는 있지만 걸 수 없다 (커터처럼 구분이 어려운 공구는 다른 방법 필요).
- **로봇:** `stop()` 은 동작 중에 다른 스레드에서 불려도 바로 멈춰야 한다. 각 동작은 먼저 `check_abort()` 를 부른다.
  `state()` 는 실제 정지·파지 상태와 **장비에서 읽은 순간의** `time.monotonic()` 을 준다. 저장해 둔 값이면 저장할 때의 시각을 준다. 모르면 `UNKNOWN`.
  관제 연결이 끊기면 감시 스레드가 `stop()` 을 부른다. 실패하면 예외를 내야 다시 시도하고, 여러 번 불려도 괜찮아야 한다.
  노드가 꺼질 때도 동작 중이면 `stop()` 을 부르지만 이때는 ROS 통신이 이미 끊겼을 수 있다. 이것만 믿지 않는다.
  로봇만 시험할 때도 관제를 켜 둔다 (관제 신호가 없으면 goal 을 받지 않는다).
  z 는 공구 윗면, posx 는 모두 같은 TCP 기준이다.
- **조립 판단:** 사진은 실제 시연과 같은 손목 카메라·`view_assembly` 자세·해상도·조명으로 모은다 ([references/README.md](../work_assembly/references/README.md)).
  알 수 없으면 추측하지 말고 `UNSURE`. API 오류(`LlmUnavailable`)는 잡지 말고 그대로 올린다.
  프롬프트용 사진과 시험용 사진을 나누고, **미완성을 PASS 로 판단한 횟수**를 단계별로 센다. GPT 의 confidence 는 정확한 확률이 아니다.
  사진 수를 정하면 걸리는 시간을 재서 `llm.yaml judge_timeout_s` 와 `control.yaml timeouts_s.judge` 를 맞춘다.
- **음성:** 해석·실행·되묻기는 관제가 한다. TTS 중에도 정지 말은 보내야 한다. `node.question` 이 있으면 wakeword 없이 답을 받는다.
- **UI:** `allowed_commands` 로 버튼을 켜고 끈다. `confirm_question` 이 있으면 네·아니요를 보여준다. STOP 은 항상 누를 수 있게 한다.
  `show(None)` 이면 "연결 끊김"을 크게 보여주고, `notice()` 는 눈에 띄게 띄운다 (STOP 이 전달되지 않았을 때 불린다).
  "직접 확인 후 통과"(`CONFIRM_STEP`)는 관제 모니터에만 둔다.

## 순서
1. 지금 상태를 저장(커밋 또는 복사)한다.
2. **한 파트씩** 합치고, 매번 빌드 → 테스트 → fake `normal` 실행까지 확인한다.
3. 비전: `tray_areas_mm` 와 후크 ROI 를 먼저 정하고 단독으로 확인한다 (로봇은 움직이지 않음).
4. 조립 판단: 시험용 사진으로 단계별 정확도를 확인한다.
5. 로봇: 저속·빈 그리퍼로 **동작 중 STOP**, **동작 중 관제 강제 종료**(로봇이 스스로 멈추는지), RobotState 부터 확인하고, 티칭한 위치에서 공구 하나로 시험한다.
6. 실제 비전 + 로봇은 공구 1개·후크 1개로 시작한다: 후크 → 트레이 → 작업자가 작업대에 놓음 → 같은 후크.
7. 음성 → DB·UI → 공구 추가 → 조립 전체 순으로 넓힌다.

## 나중에 추가할 수 있는 것: 로봇이 조립품을 잡아 주기 (미구현)
마지막 단계 뒤에 사람이 든 조립품을 그리퍼로 잡아 주고, 사람이 볼트·너트를 조립한다.
- 구조: `JobKind` 하나 + `tasks/` 파일 하나 + 새 로봇 Action (예: `HoldPart`). 시작과 놓기는 관제가 결정한다. 강화학습 코드는 그 Action 안에만 둔다.
- 먼저 정할 것: **STOP 때 그리퍼를 유지할지 놓을지.** 지금 관제는 그리퍼가 비어 있어야 새 동작과 재개를 허용하므로,
  "일부러 잡고 있는 상태"를 따로 만들고 놓기 확인 순서를 정해야 한다.
- 사람 손 가까이에서 움직이므로 안전 검토가 먼저다 (손 끼임, 속도·힘 제한, 접촉하면 정지, 물리 비상정지).
  정해진 자세 + 저속 + 힘 제어로 먼저 만들어 보고, 부족한 부분에만 강화학습을 쓰는 것을 권한다. 학습한 동작에도 로봇 쪽 제한을 똑같이 적용한다.
