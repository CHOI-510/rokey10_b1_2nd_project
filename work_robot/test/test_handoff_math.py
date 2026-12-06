"""손 건네기 자세 계산 (손 위 뎁스 측정 z 320, 수직으로 내려 건네기)."""
import numpy as np
import pytest

from work_robot.handoff_math import scan_pose, transfer_poses

BOUNDS = {'x': [150, 890], 'y': [-300, 300], 'z': [20, 650]}
CAM = [33.9, 77.8, -179.4]           # robot.yaml table.view_cam_in_tool_mm
DOWN = [0.0, 180.0, 90.0]


def test_hand_on_mat_without_camera_offset():
    """손을 매트에 올려 두고 측정 z 150, 오프셋 없음: TCP 가 상단 카메라 손 xy 위, 손 z 57 이면 하강 끝 57 + 24 + 30."""
    scan, cam = scan_pose([450.0, -180.0], 150.0, DOWN, [0.0, 0.0, 0.0], BOUNDS)
    assert scan[:3] == pytest.approx([450.0, -180.0, 150.0]) and cam == pytest.approx([0.0, 0.0, 0.0])
    over, down = transfer_poses([455.0, -170.0, 57.0], scan, cam, 27.2, 24.0, 30.0, 60.0, 100.0, BOUNDS,
                                min_hand_above_table_mm=10.0)
    assert over[:3] == pytest.approx([455.0, -170.0, 150.0]) and down[:3] == pytest.approx([455.0, -170.0, 111.0])
    with pytest.raises(ValueError):                                     # 작업대 + 10 안: 매트를 잰 것
        transfer_poses([455.0, -170.0, 35.0], scan, cam, 27.2, 24.0, 30.0, 60.0, 100.0, BOUNDS, min_hand_above_table_mm=10.0)
    with pytest.raises(ValueError):                                     # 공구 바닥(150 - 24)과 46 mm: 손이 너무 올라옴
        transfer_poses([455.0, -170.0, 80.0], scan, cam, 27.2, 24.0, 30.0, 60.0, 100.0, BOUNDS, min_hand_above_table_mm=10.0)


def test_scan_pose_puts_camera_over_hand_at_z320():
    pose, cam = scan_pose([450.0, -180.0], 320.0, DOWN, CAM, BOUNDS)
    assert cam == pytest.approx([77.8, 33.9, 179.4], abs=0.01)          # 그리퍼 아래면 카메라는 TCP 의 +x, +y, 위
    assert pose[:3] == pytest.approx([450.0 - 77.8, -180.0 - 33.9, 320.0], abs=0.01)
    assert pose[3:] == pytest.approx(DOWN)
    with pytest.raises(ValueError):
        scan_pose([1200.0, 0.0], 320.0, DOWN, CAM, BOUNDS)              # 작업영역 밖


def transfer(hand, scan_z=320.0):
    scan, cam = scan_pose([450.0, -180.0], scan_z, DOWN, CAM, BOUNDS)
    return transfer_poses(hand, scan, cam, 27.2, 24.0, 40.0, 60.0, 100.0, BOUNDS)


def test_transfer_goes_over_hand_then_down_to_clearance():
    over, down = transfer([455.0, -170.0, 177.0])
    assert over[:3] == pytest.approx([455.0, -170.0, 320.0])            # 같은 높이로 손 위
    assert down[:3] == pytest.approx([455.0, -170.0, 177.0 + 24 + 40])  # 공구 바닥이 손바닥 위 40
    assert np.allclose(over[3:], DOWN) and np.allclose(down[3:], DOWN)


@pytest.mark.parametrize('hand', [
    [600.0, -170.0, 177.0],          # 카메라 중심에서 100 mm 넘게 떨어짐
    [455.0, -170.0, 50.0],           # 작업대 + 30 mm 안: 매트를 잰 것 (기본 30)
    [455.0, -170.0, 250.0],          # 공구 바닥(320 - 24 = 296)과 46 mm: 손이 너무 올라옴
])
def test_transfer_refuses_before_moving(hand):
    with pytest.raises(ValueError):
        transfer(hand)
