import os

import numpy as np
import pytest

import math

from work_robot.correction import HangCorrection, ZCorrection


def test_none_does_nothing():
    c = ZCorrection('none')
    assert c.offset(40.) == 0.
    assert c.point([1, 2, 50.], [4, 5, 90.]) == [4., 5., 90.]


def test_direct_clips_to_limit():
    c = ZCorrection('direct', limit_mm=15.)
    assert c.offset(6.) == 6. and c.offset(-6.) == -6.
    assert c.offset(40.) == 15. and c.offset(-40.) == -15.
    assert c.offset(math.nan) == 0.


def test_point_uses_plan_z_plus_clipped_offset_and_latest_xy():
    c = ZCorrection('direct', limit_mm=15.)
    assert c.point([400, -100, 50.], [410, -90, 58.]) == [410., -90., 58.]      # 한계 안 -> 잰 값 그대로
    assert c.point([400, -100, 50.], [410, -90, 90.]) == [410., -90., 65.]      # 40 mm 튐 -> plan + 15
    assert c.point([], [410, -90, 90.]) == [410., -90., 90.]                    # plan 없음 -> 보정 안 함


def test_ppo_without_model_falls_back_to_direct():
    c = ZCorrection('ppo', model_path='/nonexistent/ppo.zip')
    assert c.mode == 'direct' and c.note
    assert c.offset(40.) == 15.


ACTIONS = np.array([(0, 0), (0, -1), (0, 1), (-1, 0), (1, 0), (-1, -1), (-1, 1), (1, -1), (1, 1)], dtype=np.float32)
from work_robot.correction import DEFAULT_HANDOVER_MODEL, DEFAULT_HANG_MODEL
REAL_Q = str(DEFAULT_HANG_MODEL)


def _toy_table(path):
    """각 격자에서 |offset + 4 * action| 이 가장 작아지는 행동을 고르는 표 (시뮬레이션 부호 규칙과 같음)."""
    values = np.zeros((7, 17, 17, 9), dtype=np.float32)
    for y in range(17):
        for z in range(17):
            for a, act in enumerate(ACTIONS):
                values[:, y, z, a] = -np.hypot((y - 8) + act[0], (z - 8) + act[1])
    np.savez_compressed(path, values=values, actions=ACTIONS)


def test_hang_none_returns_latest():
    assert HangCorrection('none').yz([1., 1.], [5., -3.]) == [5., -3.]


def test_hang_direct_limits_jump_from_plan():
    c = HangCorrection('direct', limit_mm=6.)
    assert c.yz([2., 0.], [5., -3.]) == [5., -3.]               # 한계 안: 최근 값
    assert c.yz([2., 0.], [20., -20.]) == [8., -6.]             # 처음 값 ± 6
    assert c.yz([], [20., -20.]) == [20., -20.]                  # plan 없음


def test_hang_qtable_without_model_falls_back():
    c = HangCorrection('qtable', model_path='/nonexistent.npz')
    assert c.mode == 'direct' and c.note


def test_hang_qtable_applies_policy_to_deviation_from_plan(tmp_path):
    path = tmp_path / 'toy.npz'
    _toy_table(path)
    c = HangCorrection('qtable', str(path), limit_mm=100.)
    plan = [-12., 31.]                                          # 처음 잰 d: 촬영 자세에서 후크까지 옮길 전체 양 (수십 mm)
    dy, dz = c.yz(plan, [-9., 28.])                              # 최근 값이 (+3, -3) 어긋남 -> 4 mm 격자로 풀어 plan 에 더함
    assert abs(dy - (-9.)) <= 2. and abs(dz - 28.) <= 2.
    assert c.yz(plan, plan) == plan
    assert c.yz([], [12., -8.]) == [12., -8.]                    # plan 없음 -> 정책을 쓰지 않고 최근 값


def test_hang_qtable_with_team_model():
    c = HangCorrection('qtable', limit_mm=100.)                 # 모델 경로 없이 -> 함께 들어 있는 기본 모델
    assert c.mode == 'qtable'
    rng = np.random.default_rng(0)
    plan = [-12., 31.]
    for dev in rng.uniform(-12., 12., size=(200, 2)):
        out = c.yz(plan, [plan[0] + dev[0], plan[1] + dev[1]])
        assert abs(out[0] - plan[0] - dev[0]) <= 2.5 and abs(out[1] - plan[1] - dev[1]) <= 2.5, (dev, out)
    far = [plan[0] + 20., plan[1] - 15.]
    assert c.yz(plan, far) == c._guard(plan, far)                 # 학습 범위(±12 mm) 밖은 직접 보정


def test_bundled_models_exist():
    assert DEFAULT_HANG_MODEL.exists() and DEFAULT_HANDOVER_MODEL.exists()


def test_ppo_default_model_loads_when_sb3_installed():
    pytest.importorskip('stable_baselines3')
    c = ZCorrection('ppo')
    assert c.mode == 'ppo' and abs(c.offset(40.)) <= 15.


def test_bundled_qtable_output_stays_within_limit():
    correction = HangCorrection('qtable')
    assert correction.mode == 'qtable'
    plan = [-12., 31.]
    corrected = correction.yz(plan, [-18., 36.])
    assert all(abs(result - initial) <= correction.limit for result, initial in zip(corrected, plan))
