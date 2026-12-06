"""손 전달 마지막 하강 z 보정 (시험용, 기본 꺼짐).

참고: 팀원 강화학습 전달본 pegboard-handover-ppo-handoff-2026-12-04 (MuJoCo, 가상 손바닥).
 - 입력: 처음 잰 손 z (plan) 과 최근 잰 손 z 의 차이 delta (mm, 같은 base 좌표, 손이 높아지면 +)
 - 출력: 마지막 하강 목표 z 에 더할 보정 (mm, 한계 ±limit)
 - 전달본 평가: 고정 50/50, 직접 보정 50/50, PPO 50/50 (PPO 우위 없음, 실물 검증 없음)
mode: none = 보정 없음, direct = clip(delta, ±limit), ppo = 전달본 PPO (stable_baselines3 필요, 없으면 direct 로 대체)
"""
import math


class ZCorrection:
    def __init__(self, mode='none', model_path='', limit_mm=15.0):
        self.mode = mode if mode in ('none', 'direct', 'ppo') else 'none'
        self.limit = float(limit_mm)
        self.model = None
        self.note = ''
        if self.mode == 'ppo':
            try:
                from stable_baselines3 import PPO
                self.model = PPO.load(model_path, device='cpu')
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
