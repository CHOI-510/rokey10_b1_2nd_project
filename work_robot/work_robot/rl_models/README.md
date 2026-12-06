# 도구 걸기·손 전달 보정 모델

공용 launch의 기본 보정은 direct다. 실험 모델은 `rl_hang:=qtable` 또는 `rl_handoff:=ppo`로 선택한다.

팀원 전달본을 복사한 것이다. 수정하지 않았다. 사용: `work_robot/correction.py`

| 파일 | 출처 | 알고리즘 | 용도 |
|:---|:---|:---|:---|
| `q_learning_100mm_hook_eval2000.npz` | `rokey2_hang_rl_handoff/models/` | Q-learning (표 7×17×17×9), 비전 오차 0 으로 학습 | 걸기 y, z 보정 (`rl_hang:=qtable` 선택 시 기본 모델) |
| `q_learning_100mm_hook_bias6_eval2000.npz` | 같음 | 같음, 비전 오차 ±6 mm 로 학습 | 같음 (`hang_model` 로 지정) |
| `ppo_handover.zip` | `pegboard-handover-ppo-handoff-2026-12-04/run/` | PPO (Stable-Baselines3, 2,048 스텝) | 손 전달 마지막 하강 z 보정 (`rl_handoff:=ppo` 선택 시 기본 모델) |

sha256 (복사본):
```
a6e35ab0ac94faf1a65c38a1a9c936f71ae9ce19b093fb3bd8a73c59d6a3ba3e  ppo_handover.zip
cc5fee52a1944ffd904a0cb00eaf62e90439317741af0acf30ece0ba4edecb2f  q_learning_100mm_hook_bias6_eval2000.npz
a7c4939000b37705d2116656d3d7046a5a8efa59b90f9252c9aa6c78f5ef010a  q_learning_100mm_hook_eval2000.npz
```
(전달본 `SHA256SUMS.txt` 의 `run/ppo_handover.zip` 은 a6e35ab0… 로 같다.)

## 알아둘 것
- 모두 MuJoCo 시뮬레이션(가상 손바닥 · 단순 걸쇠 · 가정한 치수)에서 학습했고 실물 검증은 없다.
- 걸기 Q-table 은 오차 ±12 mm 안에서만 학습됐다 (표 2023 칸 중 457 칸). 밖에서는 `HangCorrection` 이 직접 보정으로 바꾼다.
- 손 전달 PPO 는 시뮬레이션에서 고정 · 직접 보정과 성공률이 같았다 (50/50).
- `ppo_handover.zip` 은 Stable-Baselines3 가 pickle 로 읽는다. 믿을 수 있는 출처(팀원 전달본)의 파일만 넣을 것. 실행에는 `stable_baselines3` + `torch` 가 필요하다 (없으면 직접 보정으로 대체).
- `.npz` 는 numpy 만 있으면 된다 (`allow_pickle=False` 로 읽음).
