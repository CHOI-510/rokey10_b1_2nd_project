# 작업 규칙

```
최신 main → 내 브랜치 → 작업·테스트 → push → PR
          → 최신 main 을 가져와 다시 테스트 → 관제 담당 확인 → main 에 합치기 → 브랜치 삭제
```
어떤 파일을 보고 어디에 코드를 넣는지는 **[docs/MERGE.md](docs/MERGE.md)** 에 있다.

## 꼭 지킬 것
- **`main` 에 바로 push 하지 않는다. `git push --force` 도 쓰지 않는다.** 모든 변경은 PR 로 합친다.
- **공개 저장소다.** `.env`, API 키, 실제 IP, 얼굴·개인정보가 나온 사진, 공개하면 안 되는 자료를 올리지 않는다.
  지워도 Git 기록에 남는다. **키를 올렸다면 바로 폐기하고 새로 발급**한 뒤 팀에 알린다.
- 팀 네트워크의 실제 IP(카메라 `udp.targets`, 개인 PC 주소 등)는 커밋하지 않는다. 장비 공장 기본 주소(RG2 툴체인저 `192.168.1.1`)는 괜찮다.
- **맡은 파트만 바꾼다.** 아래 공통 부분은 먼저 관제 담당과 상의하고, **따로 PR 을 만들어 먼저 합친다.**
  `work_interfaces`, `work_common`, `work_control`, `work_fake`, launch, 설정 항목(키) 이름, `*_template.py` 가 아닌 통신·안전 검사 코드
  (표시된 import 한 줄을 바꾸는 것은 괜찮다)
- 메시지가 바뀌면 모두 최신 `main` 을 가져와 다시 빌드한다.
- 설정 파일은 파일마다 담당이 있다 (`robot.yaml`·`poses.yaml` 로봇, `cameras.yaml` 비전, `control.yaml` 관제, `tools.yaml`·`board.yaml` 공통). 맡은 파일의 값만 바꾼다 ([work_bringup/config/README.md](work_bringup/config/README.md)).
- PR 은 작게 나누고, **한 번에 하나씩** 합친다. 권장 순서: 비전 → 로봇 → 조립 판단 → 음성 → DB·UI (먼저 끝난 파트부터 합쳐도 된다).

## 처음 한 번
```bash
cd ~/cobot2_ws/src                       # work_project 폴더가 이미 있으면 이름을 바꿔 보관한다
git clone https://github.com/CHOI-510/rokey10_b1_2nd_project.git work_project
cd work_project
cp .env.example .env && chmod 600 .env   # API 키는 각자 입력하고 커밋하지 않는다
```
공개 커밋에는 이메일이 보인다. 숨기려면 **커밋하거나 PR 을 만들기 전에 두 가지를 모두** 한다.
1. GitHub **Settings → Emails** 에서 **Keep my email addresses private** 와
   **Block command line pushes that expose my email** 을 켠다.
   Squash and merge 는 GitHub 가 커밋을 새로 만들기 때문에, **PC 의 Git 설정만 바꾸면 이메일이 공개될 수 있다.**
2. 같은 화면에 나오는 noreply 주소를 이 저장소에 설정한다.
   ```bash
   git config user.email "<내 noreply 주소>"
   git config user.email               # noreply 주소가 나오는지 확인
   ```
이 설정은 앞으로 만드는 커밋에만 적용된다. 이미 올라간 커밋은 바뀌지 않는다.

빌드와 실행은 [README](README.md) 를 따른다.

## 작업 순서
### 1. 브랜치 만들기
```bash
git switch main
git pull
git switch -c feat/vision-grasp
```
| 종류 | 이름 예시 |
|---|---|
| 파트 작업 | `feat/vision-grasp`, `feat/robot-dsr`, `feat/assembly-judge`, `feat/hands`, `feat/voice-stt`, `feat/db-ui` |
| 버그 수정 · 공통 변경 · 문서 | `fix/<내용>` · `common/<내용>` · `docs/<내용>` |

### 2. 작업하고 테스트하기
1. [README](README.md) 대로 빌드하고 **테스트**를 모두 통과시킨다.
2. `mode:=fake handoff:=true` 로 전체 흐름(공구 전달 → 조립 → 정리)을 확인한다. 관제는 켜지면 스스로 점검하고 `READY` 가 된다 (`cli status` 로 확인).
3. **새로 만든 코드를 실제로 켜서** 시험한다. 비전·로봇·조립 판단은 `mode:=fake` 만으로는 fake 가 대신해서 **내 코드가 실행되지 않는다.**

| 파트 | 내 코드를 켜는 인자 |
|---|---|
| 비전 | `vision:=true` + 맞는 `camera_mode` (모델을 쓰면 `tool_model` 도) |
| 조립 판단 | `vision:=true assembly:=true` + 맞는 `camera_mode`와 판정 모델 설정 (기본 SmolVLM2) |
| 손으로 공구 전달 | `handoff:=true handoff_hand:=true` (실제 손 검출 노드와 FastAPI 영상 필요) |
| 로봇 | `robot:=true` (**실제로 움직일 수 있다.** [MERGE.md](docs/MERGE.md) 의 안전 순서대로) |
| 음성 | TTS 는 기본으로 켜짐, 마이크는 `voice_input:=mic` |
| DB · UI | DB 는 기본으로 켜짐. 웹 화면은 rosbridge(기본 켜짐, 9090)에 붙고 웹 서버는 따로 실행 ([work_ui/README.md](work_ui/README.md)) |

### 3. 올리고 PR 만들기
```bash
git status                        # .env 나 모르는 파일이 없는지 확인
git add <올릴 파일>
git diff --cached                 # API 키, IP, 공개하면 안 되는 사진이 없는지 확인
git commit -m "비전: 파지 코드 연결"
git push -u origin feat/vision-grasp
```
GitHub 에서 PR 을 만들고 나오는 확인 목록을 채운다. **시험하지 못한 것도 꼭 적는다.**

### 4. 합치기 직전
```bash
git fetch origin
git merge origin/main
```
충돌이 나면 다른 사람 코드를 마음대로 지우지 말고 그 파트 담당과 같이 해결한다.
**다시 빌드하고 테스트한 뒤** `git push` 한다.

### 5. 합친 뒤
GitHub 에서 합쳐진 것을 확인하고, 올리지 않은 작업이 없을 때만 내 브랜치를 지운다.
```bash
git switch main
git pull
git branch -D feat/vision-grasp   # Squash 로 합치면 -d 로는 안 지워질 수 있다
```
다음 작업은 **최신 `main` 에서 새 브랜치**를 만들어 시작한다.

## 관제 담당이 합칠 때
1. **Files changed** 에서 다른 파트·공통 파일이 바뀌지 않았는지, 키·IP·사진이 없는지 본다.
2. 브랜치를 받아 빌드하고 테스트한다: `git fetch origin && git switch <브랜치> && git pull`
3. PR 을 만든 사람과 합치는 사람이 이메일을 숨기려면 위의 GitHub 이메일 설정을 켰는지 확인한다.
   **Squash and merge** → **Delete branch** → 팀에 알린다.
4. 합친 뒤 문제가 생기면 `main` 에서 직접 고치지 않고, PR 의 **Revert** 나 새 `fix/` 브랜치로 고친다.
