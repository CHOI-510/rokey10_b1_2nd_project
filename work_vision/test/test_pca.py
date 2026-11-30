import numpy as np
import pytest

pytest.importorskip('rclpy')
from work_vision.vision_node import analyze  # noqa: E402  (연결된 코드: template 또는 팀원 코드)


def _tool(wide_left=True):
    m = np.zeros((100, 200), bool)
    m[45:55, 20:180] = True                      # 몸통
    if wide_left:
        m[35:65, 20:70] = True                   # 왼쪽이 두꺼움 (손잡이)
    else:
        m[35:65, 130:180] = True
    return m


def test_handle_wide_left():
    ax = analyze(_tool(True), handle_end='wide')
    assert ax.heading_known and ax.axis[0] > 0.9   # 손잡이(왼쪽) -> 머리(오른쪽)
    assert ax.grasp[0] < 100                     # 잡는 점은 손잡이 쪽


def test_loop_overrides_width():
    loop = np.zeros((100, 200), bool)
    loop[45:55, 182:195] = True                  # 고리는 오른쪽 끝
    ax = analyze(_tool(True), handle_end='wide', loop_mask=loop)
    assert ax.axis[0] < -0.9 and ax.grasp[0] > 100
