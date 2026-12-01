import numpy as np
import pytest

pytest.importorskip('rclpy')
from work_vision.vision_node import analyze  # noqa: E402  (연결된 코드: template 또는 팀원 코드)


# 기존 테스트 보존: 공구별 합성 마스크로 변경
# def _tool(wide_left=True):
#     m = np.zeros((100, 200), bool)
#     m[45:55, 20:180] = True                      # 몸통
#     if wide_left:
#         m[35:65, 20:70] = True                   # 왼쪽이 두꺼움 (손잡이)
#     else:
#         m[35:65, 130:180] = True
#     return m

def _tool(class_id, reverse=False):
    """공구별 합성 마스크 (실물 영상이 아닌 단위 테스트용). 손잡이는 왼쪽."""
    m = np.zeros((100, 240), bool)
    m[45:55, 20:220] = True
    if class_id == 'hammer':
        m[30:70, 180:220] = True                # 망치 머리
    elif class_id == 'wrench':
        m[32:68, 175:220] = True                # 렌치 머리
        m[43:57, 205:220] = False               # 열린 턱
    elif class_id == 'screwdriver':
        m[35:65, 20:110] = True                 # 넓은 손잡이
    elif class_id == 'cutter':
        m[36:64, 20:140] = True                 # 넓은 손잡이, 좁은 끝
    else:
        raise ValueError(class_id)
    return m[:, ::-1].copy() if reverse else m


TOOLS = [('hammer', 'narrow', (21, 179)),
         ('wrench', 'narrow', (21, 174)),
         ('screwdriver', 'wide', (21, 109)),
         ('cutter', 'wide', (118, 121))]


# 기존 테스트 보존: class_id 및 공구별 파지 규칙 검증
# def test_handle_wide_left():
#     ax = analyze(_tool(True), handle_end='wide')
#     assert ax.heading_known and ax.axis[0] > 0.9   # 손잡이(왼쪽) -> 머리(오른쪽)
#     assert ax.grasp[0] < 100                     # 잡는 점은 손잡이 쪽

@pytest.mark.parametrize('class_id,handle_end,grasp_range', TOOLS)
@pytest.mark.parametrize('reverse', [False, True])
def test_tool_grasp_and_heading(class_id, handle_end, grasp_range, reverse):
    mask = _tool(class_id, reverse)
    ax = analyze(mask, handle_end=handle_end, loop_mask=None, class_id=class_id)
    assert ax.heading_known
    assert np.all(np.isfinite([*ax.axis, *ax.grasp, *ax.handle_end, *ax.head_point]))
    assert np.linalg.norm(ax.axis) == pytest.approx(1.0)
    sign = -1 if reverse else 1
    assert sign * ax.axis[0] > .9
    assert sign * (ax.head_point[0] - ax.handle_end[0]) > 0
    x, y = np.rint(ax.grasp).astype(int)
    assert 0 <= x < mask.shape[1] and 0 <= y < mask.shape[0] and mask[y, x]
    original_x = mask.shape[1] - 1 - ax.grasp[0] if reverse else ax.grasp[0]
    assert grasp_range[0] <= original_x <= grasp_range[1]


def test_mirror_preserves_grasp():
    for class_id, handle_end, _ in TOOLS:
        a = analyze(_tool(class_id), handle_end, None, class_id=class_id)
        b = analyze(_tool(class_id, True), handle_end, None, class_id=class_id)
        assert b.grasp[0] == pytest.approx(239 - a.grasp[0], abs=1)
        assert b.grasp[1] == pytest.approx(a.grasp[1], abs=1)


# 기존 테스트 보존: 고리 우선 판정 미사용, 방향 불명확 시 거부
# def test_loop_overrides_width():
#     loop = np.zeros((100, 200), bool)
#     loop[45:55, 182:195] = True                  # 고리는 오른쪽 끝
#     ax = analyze(_tool(True), handle_end='wide', loop_mask=loop)
#     assert ax.axis[0] < -0.9 and ax.grasp[0] > 100

def test_loop_does_not_override_width():
    mask = _tool('screwdriver')
    loop = np.zeros_like(mask)
    loop[45:55, 222:235] = True                 # 머리 쪽에 잘못 매칭된 고리
    a = analyze(mask, 'wide', None, class_id='screwdriver')
    b = analyze(mask, 'wide', loop, class_id='screwdriver')
    assert b.heading_known and b.axis[0] > .9
    np.testing.assert_allclose(a.grasp, b.grasp)
    np.testing.assert_allclose(a.axis, b.axis)


def _even():
    mask = np.zeros((100, 240), bool)
    mask[45:55, 20:220] = True                  # 양 끝 폭이 동일
    return mask


# 방향에 따라 잡을 점이 달라지는 공구는 폭·고리 모두 없으면 거부
@pytest.mark.parametrize('class_id,handle_end', [('hammer', 'narrow'), ('wrench', 'narrow'),
                                                 ('screwdriver', 'wide')])
def test_ambiguous_heading_is_rejected(class_id, handle_end):
    with pytest.raises(ValueError, match='ambiguous broad-end direction'):
        analyze(_even(), handle_end, None, class_id=class_id)


# 커터는 가운데를 잡으므로 잡을 점은 내보내고 heading_known=False (관제가 손목 카메라로 재확인)
def test_ambiguous_cutter_returns_grasp_without_heading():
    mask = _even()
    ax = analyze(mask, 'wide', None, class_id='cutter')
    assert not ax.heading_known
    x, y = np.rint(ax.grasp).astype(int)
    assert mask[y, x] and 110 <= ax.grasp[0] <= 130


# 새 규칙이 없는 공구(spanner)는 기존 template 규칙으로 좌표를 낸다
def test_spanner_falls_back_to_template():
    mask = _even()
    mask[38:62, 20:50] = True
    mask[38:62, 190:220] = True                    # 양쪽 링
    ax = analyze(mask, 'narrow', None, class_id='spanner')
    assert np.all(np.isfinite([*ax.axis, *ax.grasp, *ax.handle_end, *ax.head_point]))


def test_missing_class_id_is_rejected():
    with pytest.raises(ValueError, match='class_id required'):
        analyze(_tool('hammer'), 'narrow', None)
