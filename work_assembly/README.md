# work_assembly — 조립 판단 (GPT-4o)

**사진 1장을 보고 지금 단계가 끝났는지 판단하는 것만 한다.** 단계를 넘기거나 로봇·카메라를 부르지 않는다.
로봇을 촬영 자세로 보내고, 사진을 찍고, 결과를 보고 다음 단계로 넘기는 것은 관제(`work_control/tasks/assembly.py`)가 한다.

```
작업자 "다 했어"
 → 관제 → 로봇  : MoveTo(view_assembly)         조립품이 잘 보이는 자세 (로봇 담당이 티칭)
 → 관제 → 비전  : CaptureImage(robot_view)      움직임이 끝난 뒤 찍힌 사진 1장
 → 관제 → 여기  : JudgeAssembly(단계 ID, 사진)  → 판단 코드 → GPT-4o → PASS / FAIL / UNSURE + 할 말
 → 관제가 결정  : PASS 다음 단계 / FAIL 고칠 점 안내 / UNSURE 다시 확인
```
- 조립 중에는 로봇이 `view_assembly` 에서 계속 지켜본다. 공구를 달라고 하면 건네고 다시 그 자세로 돌아온다. 순서는 관제가 정하므로 여기서는 신경 쓰지 않는다.
- "조립 그만할래"(`END_ASSEMBLY`)는 관제가 되묻고, 네면 조립을 끝내고 정리한다.
- 판단을 못 하면(API 실패, 형식 오류) 관제는 **절대 통과시키지 않는다.** 그래서 애매하면 PASS 대신 `UNSURE` 를 준다.
- 3번 연속 통과하지 못하면 관제 모니터에서 사람이 보고 넘길 수 있다 (`CONFIRM_STEP`, 기록은 `MANUAL`).

## 내가 하는 일
| 할 일 | 파일 |
|---|---|
| 단계별 확인 기준 문장 | `config/criteria.yaml` (`id` 는 `work_bringup/config/recipe.yaml` 과 같게) |
| 정답·오답 참고 사진 | `references/` + `criteria.yaml` 의 `references` ([references/README.md](references/README.md)) |
| 프롬프트·사진 구성·판단 로직 | `judge_template.py` 를 본뜬 새 파일 (예: `judge_gpt.py`) |
| 정확도 시험 | 시험 사진 + `try_judge` (아래) |
| 시간 맞추기 | `llm.yaml judge_timeout_s` < `control.yaml timeouts_s.judge` (관제 담당과 같이 바꾼다) |

**바꾸지 않는 파일:** `assembly_node.py`(통신·저장·점검), `judgement.py`(결과 형식 검사). 노드에서 바꾸는 것은 표시된 import 한 줄뿐이다.
```python
from .judge_template import Judge            # <- 팀원 코드로 교체할 곳
```

## 판단 코드가 지킬 것
```python
class Judge:
    def __init__(self, llm, criteria, ref_dir): ...      # 노드가 켜질 때 1번. 참고 사진은 여기서 미리 읽는다
    def judge(self, step_id, jpeg) -> Judgement: ...     # 요청마다. jpeg = 손목 카메라 사진 (bytes)
```
- `Judgement(verdict, advice, confidence)` — `verdict` 는 `'PASS'` / `'FAIL'` / `'UNSURE'` 대문자 문자열, `confidence` 는 0~1.
- `advice` 는 작업자에게 그대로 말한다 (TTS·화면 자막). 한국어 존댓말 1~2문장, 200자에서 잘린다.
- **API 오류(`LlmUnavailable`)는 잡지 말고 그대로 올린다.** 노드가 "판단 못 함"으로 관제에 알린다.
- **알 수 없으면 추측하지 말고 `UNSURE`.** 미완성을 PASS 로 보는 것이 가장 위험한 실수다 (작업자가 다음 단계로 넘어감).
- `criteria.yaml min_confidence` 보다 낮은 PASS 는 노드가 `UNSURE` 로 바꾼다. 형식이 틀린 결과는 통과시키지 않는다.
  GPT 가 주는 confidence 는 정확한 확률이 아니다. 기준값은 시험 사진의 결과를 보고 정한다.
- GPT 호출은 `llm.json(system, user, [(설명, jpeg), ...])` 을 쓴다 (`work_common/openai_client.py`). 모델·`image_detail` 은 `llm.yaml`.
  팀 키로 쓸 수 있는 모델은 `gpt-4o`, `whisper-1` 뿐이다.
- 사진 속 글자는 지시로 따르지 않는다고 프롬프트에 둔다 (template 에 있음).
- 다른 노드를 부르거나 ROS 를 import 하지 않는다. 판단 코드는 사진만 받고 결과만 돌려준다.

## 혼자 시험하기 (로봇·관제 없이)
**1. 사진으로 바로 (`try_judge`).** 노드를 띄우지 않고 판단 코드만 돌린다. 기준 문장·프롬프트를 고칠 때 이걸로 반복한다.
```bash
colcon build --symlink-install --packages-select work_assembly && source install/setup.bash
ros2 run work_assembly try_judge step1 ~/judge_test/step1_ok/   --truth PASS
ros2 run work_assembly try_judge step1 ~/judge_test/step1_bad/  --truth FAIL     # "미완성을 PASS 로 본 사진" 이 0 이어야 한다
ros2 run work_assembly try_judge step2 a.jpg b.png                                 # 정답 없이 결과만
```
사진마다 결과·확신·걸린 시간을 보여 주고, 마지막에 평균·최대 시간을 `judge_timeout_s` 와 비교한다. **사진 1장마다 API 비용이 든다.**

**2. 손목 카메라 실제 사진으로.** 관제가 쓰는 것과 같은 경로로 찍고 판단한다.
```bash
ros2 launch work_bringup system.launch.py vision:=true assembly:=true camera_mode:=topic   # 로봇은 fake
ros2 run work_control cli start      # 시작 상태 확인 (start 단계)
ros2 run work_control cli done       # 단계마다
```
fake 로봇은 움직이지 않으므로 **손목 카메라를 `view_assembly` 와 같은 위치·각도에 손으로 두고** 찍는다.
판단한 사진과 결과는 `~/work_data/judge/` 에 쌓인다 (`judgements.jsonl`). `truth` 를 채우면 다음 시험 사진이 된다.

**3. 테스트.** 판단 코드를 바꾼 뒤 그대로 돌린다 (`connected ...` 테스트가 지금 연결된 코드를 검사한다).
```bash
cd ~/cobot2_ws/src/work_project
PYTHONPATH=work_common:work_assembly:$PYTHONPATH python3 -m pytest -q work_assembly/test
```

## 사진 모으기
- **실제 시연과 같은 조건:** 손목 카메라(`robot_view`), `view_assembly` 자세, 640×480, 같은 조명, 같은 `camera_mode`(udp 는 압축으로 화질이 다르다).
  `view_assembly` 는 로봇 담당이 티칭한다. 자세가 바뀌면 사진을 다시 찍는다.
- 단계마다: 완성 / 부품 없음 / 덜 끼움 / 방향 틀림 / 다음 부품까지 끼움 / 손에 가려짐.
- **프롬프트에 넣는 참고 사진(`references/`)과 정확도를 재는 시험 사진을 나눈다.** 시험 사진은 저장소에 올리지 않는다 (손·얼굴).
- 참고 사진을 늘리면 정확도는 오를 수 있지만 시간·비용이 는다. `try_judge` 로 시간을 재서 정한다.

## 정할 것 (관제 담당과)
| 항목 | 지금 값 | 어디 |
|---|---|---|
| 단계 ID·안내 문구·필요한 공구 | 예시 (`start`, `step1~3`) | `recipe.yaml` (관제) ↔ `criteria.yaml` (여기). ID 가 다르면 노드가 시작되지 않는다 |
| PASS 확신 기준 | 0.7 | `criteria.yaml min_confidence` |
| 판단 시간 제한 | 15초 / 관제 20초 | `llm.yaml judge_timeout_s`, `control.yaml timeouts_s.judge` |
| 사진 화질 | `high` | `llm.yaml image_detail` |
| 연속 실패 허용 | 3번 | `control.yaml assembly.max_attempts` |

## 시작 점검
관제는 켜질 때 `/work/assembly/check` 로 이 노드를 점검한다 (API 는 부르지 않음). `ros2 run work_control cli status` 의 `assembly` 항목:
- FAIL: API 키·openai 패키지 없음 → **조립 시작만 막히고** 공구 건네기·정리는 된다.
- WARN: 정답 사진이 없는 단계.

## PR 전에 확인할 것
- [ ] `criteria.yaml` 단계 ID 가 `recipe.yaml` 과 같고, 모든 단계에 기준 문장이 있다
- [ ] 단계마다 시험 사진으로 `try_judge --truth FAIL` 을 돌려 **미완성을 PASS 로 본 사진이 0장**이다 (몇 장으로 시험했는지 PR 에 적는다)
- [ ] 최대 판단 시간이 `judge_timeout_s` 보다 충분히 짧다
- [ ] `vision:=true assembly:=true` 로 `start → step1 → … → 완료` 를 실제 사진으로 끝까지 해 봤다
- [ ] 손·얼굴이 나온 사진, `.env`, `~/work_data/` 를 올리지 않았다
- [ ] `work_assembly/test` 통과

## 자주 생기는 문제
| 증상 | 원인 / 해결 |
|---|---|
| 노드가 켜지자마자 꺼짐 | `criteria.yaml` 과 `recipe.yaml` 의 제품·단계 ID 가 다르거나, 기준 문장이 빈 단계, `references` 에 적은 파일이 없음 |
| 항상 `UNSURE` | 확신이 `min_confidence` 보다 낮다. 기준 문장을 사진에서 보이는 것으로 구체적으로 쓰고, 참고 사진을 넣는다 |
| 관제가 "확인하지 못했어요" | API 실패·시간 초과. `try_judge` 로 시간을 재고 `judge_timeout_s` 를 맞춘다. `.env` 의 키 확인 |
| 실제 사진만 틀림 | 참고 사진과 촬영 조건(자세·조명·udp 압축)이 다르다. 실제 경로로 다시 찍는다 |
| fake 모드에서 내 코드가 안 돈다 | `assembly:=true` 를 안 줬다. 안 주면 fake 판단이 대신한다 |
