"""손 전달 마지막 하강 z 보정 (시험용, 기본 꺼짐).

참고: 팀원 강화학습 전달본 pegboard-handover-ppo-handoff-2026-12-04 (MuJoCo, 가상 손바닥).
 - 입력: 처음 잰 손 z (plan) 과 최근 잰 손 z 의 차이 delta (mm, 같은 base 좌표, 손이 높아지면 +)
 - 출력: 마지막 하강 목표 z 에 더할 보정 (mm, 한계 ±limit)
 - 전달본 평가: 고정 50/50, 직접 보정 50/50, PPO 50/50 (PPO 우위 없음, 실물 검증 없음)
mode: none = 보정 없음, direct = clip(delta, ±limit), ppo = 전달본 PPO (stable_baselines3 필요, 없으면 direct 로 대체)
"""
import math
from pathlib import Path

MODEL_DIR = Path(__file__).resolve().parent / 'rl_models'      # 팀원 전달본 복사 (README.md 참고)
DEFAULT_HANDOVER_MODEL = MODEL_DIR / 'ppo_handover.zip'
DEFAULT_HANG_MODEL = MODEL_DIR / 'q_learning_100mm_hook_eval2000.npz'


class ZCorrection:
    def __init__(self, mode='none', model_path='', limit_mm=15.0):
        self.mode = mode if mode in ('none', 'direct', 'ppo') else 'none'
        self.limit = float(limit_mm)
        self.model = None
        self.note = ''
        if self.mode == 'ppo':
            try:
                from stable_baselines3 import PPO
                self.model = PPO.load(str(model_path or DEFAULT_HANDOVER_MODEL), device='cpu')
            except Exception as e:      # 모델 · 패키지 없음 -> 직접 보정으로 (PPO 와 같은 입력 · 한계)
                self.note = f'PPO 모델을 못 불러와 직접 보정으로 대체 ({type(e).__name__}: {e})'
                self.mode = 'direct'

    def offset(self, delta_mm):
        """처음 잰 z 에 더할 보정 (mm). delta 가 유한하지 않으면 0."""
        d = float(delta_mm)
        if self.mode == 'none' or not math.isfinite(d):
            return 0.0
        if self.mode == 'direct':
            return max(-self.limit, min(self.limit, d))
        import numpy as np
        obs = np.asarray([max(-1.0, min(1.0, d / self.limit))], dtype=np.float32)
        action, _ = self.model.predict(obs, deterministic=True)
        return self.limit * max(-1.0, min(1.0, float(action[0])))

    def point(self, plan_mm, latest_mm):
        """z 만 보정한 손 좌표. plan 이 없으면 latest 그대로 (xy 는 항상 latest)."""
        p = [float(v) for v in latest_mm]
        if self.mode == 'none' or len(plan_mm) != 3:
            return p
        p[2] = float(plan_mm[2]) + self.offset(p[2] - float(plan_mm[2]))
        return p


class HangCorrection:
    """걸기 y, z 보정 (시험용, 기본 꺼짐). 참고: 팀원 걸기 강화학습 rokey2_hang_rl_handoff (MuJoCo, Q-learning).
 - d = pin - ring (y, z) = 공구를 옮길 양. 처음 잰 값(plan) 과 최근 잰 값(latest) 두 개를 받는다.
 - direct: 최근 값을 쓰되 처음 값에서 축마다 ±limit 안으로만 (한 번 튄 측정을 막음)
 - qtable: direct 결과를 Q-learning 정책(6 스텝, 스텝당 최대 4 mm, 4 mm 격자)으로 풀어 낸 총 이동량.
   시뮬레이션 평가 (비전 오차 ±6 mm): 직접 보정 743/2000, Q-learning 727/2000 (전달본 results.csv) -> 이득 없음, 실물 검증 없음
 - 모델 파일은 np.savez 의 values (7, 17, 17, 9), actions (9, 2). 없으면 direct 로 대체."""
    STEP_MM, STEPS, SPAN_MM = 4.0, 6, 30.0
    TRAINED_MM = 12.0     # 전달본은 오차 ±12 mm 안에서만 학습 (표 2023 칸 중 457 칸만 방문). 밖에서는 정책이 움직이지 않거나 넘쳐서 직접 보정으로 대체

    def __init__(self, mode='none', model_path='', limit_mm=6.0):
        self.mode = mode if mode in ('none', 'direct', 'qtable') else 'none'
        self.limit = float(limit_mm)
        self.values = self.actions = None
        self.note = ''
        if self.mode == 'qtable':
            try:
                import numpy as np
                data = np.load(str(model_path or DEFAULT_HANG_MODEL), allow_pickle=False)
                self.values, self.actions = data['values'], data['actions']
                if self.values.shape != (self.STEPS + 1, 17, 17, 9) or self.actions.shape != (9, 2):
                    raise ValueError(f'모양이 다름 {self.values.shape} {self.actions.shape}')
            except Exception as e:
                self.note = f'Q-table 을 못 불러와 직접 보정으로 대체 ({type(e).__name__}: {e})'
                self.mode = 'direct'

    def _guard(self, plan_yz, latest_yz):
        out = []
        for p, v in zip(plan_yz, latest_yz):
            p, v = float(p), float(v)
            out.append(v if not math.isfinite(p) else p + max(-self.limit, min(self.limit, v - p)))
        return out

    def _policy(self, d_yz):
        import numpy as np
        e = np.clip(-np.asarray(d_yz, dtype=float), -self.SPAN_MM, self.SPAN_MM)     # 시뮬레이션의 offset (공구가 목표에서 벗어난 양)
        total = np.zeros(2)
        for remaining in range(self.STEPS, 0, -1):
            grid = np.clip(np.rint(e / self.STEP_MM).astype(int), -8, 8) + 8
            move = self.STEP_MM * self.actions[int(self.values[remaining, grid[0], grid[1]].argmax())]
            e = np.clip(e + move, -self.SPAN_MM, self.SPAN_MM)
            total += move
        return [float(v) for v in total]

    def yz(self, plan_yz, latest_yz):
        """공구를 옮길 (dy, dz) mm. plan 이 없으면 (비었으면) latest 를 그대로 (none 도 같음)."""
        latest = [float(v) for v in latest_yz]
        if self.mode == 'none':
            return latest
        used = self._guard(plan_yz, latest) if len(plan_yz) == 2 else latest
        if self.mode == 'qtable' and len(plan_yz) == 2:
            # 정책 입력은 "목표에서 벗어난 작은 오차" (±12 mm) 다. d 자체는 촬영 자세에서 후크까지 옮길 전체 양(수십 mm)이라
            # 처음 값(plan) 에서 벗어난 양만 정책에 넣고, 처음 값에 더한다.
            delta = [u - float(p) for u, p in zip(used, plan_yz)]
            if max(abs(v) for v in delta) <= self.TRAINED_MM:
                corrected = [float(p) + m for p, m in zip(plan_yz, self._policy(delta))]
                return self._guard(plan_yz, corrected)
        return used
