# STATUS: COMMON | 관제 | 좌표 규약 구현
"""좌표 규약 구현 (docs/INTERFACES.md).
- 위치: base 좌표계 mm
- 자세: 두산 posx [x, y, z, a, b, c], 각도 deg, ZYZ 오일러
- yaw: base z 축 기준 deg, +X 에서 반시계
ROS 의존 없음 -> 단독 테스트 가능."""
import math

import numpy as np


def rz(deg):
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def ry(deg):
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def posx_to_matrix(posx):
    """두산 posx(mm, deg, ZYZ) -> 4x4 동차변환."""
    x, y, z, a, b, c = posx
    T = np.eye(4)
    T[:3, :3] = rz(a) @ ry(b) @ rz(c)
    T[:3, 3] = [x, y, z]
    return T


def matrix_to_posx(T):
    """4x4 -> 두산 posx(mm, deg, ZYZ). b 는 [0, 180]."""
    R = T[:3, :3]
    b = math.degrees(math.atan2(math.hypot(R[0, 2], R[1, 2]), R[2, 2]))
    if abs(math.sin(math.radians(b))) < 1e-9:  # 특이점: a+c (또는 a-c) 만 정해짐
        a = 0.0
        if R[2, 2] > 0:
            c = math.degrees(math.atan2(R[1, 0], R[0, 0]))
        else:
            c = math.degrees(math.atan2(R[1, 0], -R[0, 0]))
    else:
        a = math.degrees(math.atan2(R[1, 2], R[0, 2]))
        c = math.degrees(math.atan2(R[2, 1], -R[2, 0]))
    return [float(T[0, 3]), float(T[1, 3]), float(T[2, 3]), a, b, c]


def deproject(u, v, z_mm, K):
    """픽셀 + 깊이(mm) -> 카메라 좌표(mm). K 는 CameraInfo.k (길이 9) 또는 3x3."""
    K = np.asarray(K, dtype=float).reshape(3, 3)
    return np.array([(u - K[0, 2]) * z_mm / K[0, 0], (v - K[1, 2]) * z_mm / K[1, 1], z_mm])


def transform(T, p):
    return (np.asarray(T) @ np.append(np.asarray(p, dtype=float), 1.0))[:3]


def yaw_deg(p_from, p_to):
    """base XY 평면에서 p_from -> p_to 방향, [0, 360)."""
    d = np.asarray(p_to) - np.asarray(p_from)
    return math.degrees(math.atan2(d[1], d[0])) % 360.0


def fold_axis(yaw):
    """방향(0~360) -> 축 각도 [-90, 90). 평행 그리퍼는 180° 대칭."""
    return ((yaw + 90.0) % 180.0) - 90.0


def homography_apply(H, u, v):
    """픽셀 -> 작업대 평면 XY(mm). H 는 3x3."""
    p = np.asarray(H, dtype=float) @ np.array([u, v, 1.0])
    return p[:2] / p[2]
