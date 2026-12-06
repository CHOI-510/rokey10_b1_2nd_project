"""BASE mm / Doosan ZYZ. Pure calculations, never sends robot commands."""
import math
import numpy as np

PALM = [0, 5, 9, 13, 17]

def vec(value, n):
    p = np.asarray(value, dtype=float)
    if p.shape != (n,) or not np.isfinite(p).all():
        raise ValueError('invalid vector')
    return p

def center(landmarks):
    p = np.asarray(landmarks, dtype=float)
    if p.shape != (21, 2) or not np.isfinite(p).all():
        raise ValueError('invalid landmarks')
    return p[PALM].mean(axis=0)

def xy_from_pixel(H, uv):
    H = np.asarray(H, dtype=float)
    if H.shape != (3, 3) or not np.isfinite(H).all() or np.linalg.matrix_rank(H) != 3:
        raise ValueError('invalid homography')
    p = H @ np.r_[vec(uv, 2), 1.]
    if abs(p[2]) < 1e-9:
        raise ValueError('invalid projection')
    return vec(p[:2]/p[2], 2)

def stable(samples, duration=.5, tolerance=10., minimum=3, max_gap=1.5):
    """Samples: (capture seconds, same-hand label, coordinates). No reuse of frames."""
    if len(samples) < minimum:
        return None
    times = np.array([s[0] for s in samples]); gaps = np.diff(times)
    if not np.isfinite(times).all() or times[-1]-times[0] < duration or np.any(gaps <= 0) or np.any(gaps > max_gap):
        return None
    if len({s[1] for s in samples}) != 1:
        return None
    p = np.array([s[2] for s in samples], dtype=float)
    if p.ndim != 2 or not np.isfinite(p).all():
        return None
    if np.max(np.linalg.norm(p[:,None]-p[None,:], axis=2)) > tolerance:
        return None
    return np.median(p, axis=0)

def rz(deg):
    a=math.radians(deg); c,s=math.cos(a),math.sin(a)
    return np.array([[c,-s,0],[s,c,0],[0,0,1.]])

def ry(deg):
    a=math.radians(deg); c,s=math.cos(a),math.sin(a)
    return np.array([[c,0,s],[0,1,0],[-s,0,c]])

def rx(deg):
    a=math.radians(deg); c,s=math.cos(a),math.sin(a)
    return np.array([[1,0,0],[0,c,-s],[0,s,c]])

def rotation(abc):
    a,b,c=vec(abc,3); return rz(a)@ry(b)@rz(c)

def zyz(R):
    b=math.atan2(math.hypot(R[0,2],R[1,2]),R[2,2])
    if abs(math.sin(b)) < 1e-9:
        a=0.; c=math.atan2(R[1,0],R[0,0]) if R[2,2]>0 else math.atan2(R[1,0],-R[0,0])
    else:
        a=math.atan2(R[1,2],R[0,2]); c=math.atan2(R[2,1],-R[2,0])
    return np.degrees([a,b,c])

def workspace_check(pose, bounds):
    p=vec(pose,6)
    for v,k in zip(p[:3],'xyz'):
        lo,hi=vec(bounds[k],2)
        if not lo <= v <= hi: raise ValueError(f'TCP 가 작업영역 밖: {k} {v:.1f} (범위 {bounds[k]})')
    return p

def scan_pose(hand_xy, z, abc, cam_in_tool, bounds):
    """손 뎁스 측정 자세: 손목 카메라가 손(위 카메라 xy) 바로 위에 오도록 TCP 를 옮긴다 (작업대 _table_view 와 같은 계산).
    z = TCP 높이 (robot.yaml handoff.scan_z_mm, 320: 손이 매트 위 약 150 mm 일 때 카메라~손 약 320 mm,
    쥔 공구 바닥~손 약 120 mm). abc = 그리퍼 아래 방향."""
    xy = vec(hand_xy, 2); cam = rotation(abc) @ vec(cam_in_tool, 3)
    return workspace_check([xy[0] - cam[0], xy[1] - cam[1], float(z), *vec(abc, 3)], bounds), cam


def transfer_poses(hand, scan_posx, cam_offset, table_z, tool_below_mm, clearance_mm, min_gap_mm,
                   xy_tol_mm, bounds, min_hand_above_table_mm=30.0):
    """손 위에서 수직으로 내려 건네기 위한 (손 위 자세, 내려갈 끝 자세). 움직이기 전에 거절할 조건은 ValueError.
    - 손 xy 가 측정 기준 xy (TCP + cam_offset, 오프셋이 0 이면 TCP = 상단 카메라 손 xy) 에서 xy_tol_mm 넘게 떨어짐: 다른 것을 잰 것
    - 손 z 가 작업대보다 min_hand_above_table_mm 안 높음: 작업대 · 매트를 잰 것
    - 측정 자세의 공구 바닥(TCP - tool_below_mm)과 손 사이가 min_gap_mm 안: 손이 이미 공구 가까이 올라옴
    끝 자세 TCP z = 손 z + tool_below_mm + clearance_mm (공구 바닥이 손바닥 위 clearance_mm). 방향은 측정 자세 그대로."""
    hand = vec(hand, 3); scan = vec(scan_posx, 6); cam = vec(cam_offset, 3)
    cam_xy = scan[:2] + cam[:2]
    if np.linalg.norm(hand[:2] - cam_xy) > float(xy_tol_mm):
        raise ValueError(f'손 xy {hand[:2].round(1).tolist()} 가 측정 기준 xy {cam_xy.round(1).tolist()} 에서 {np.linalg.norm(hand[:2] - cam_xy):.0f} mm 떨어짐 (허용 {float(xy_tol_mm):.0f})')
    if hand[2] < float(table_z) + float(min_hand_above_table_mm):
        raise ValueError(f'손 z {hand[2]:.1f} 가 작업대 {float(table_z):.1f} 에 너무 가까움 (depth 오류?)')
    gap = scan[2] - float(tool_below_mm) - hand[2]
    if gap < float(min_gap_mm):
        raise ValueError(f'손이 쥔 공구 바닥보다 {gap:.0f} mm 아래뿐 (최소 {float(min_gap_mm):.0f}): 손이 너무 올라옴')
    z = hand[2] + float(tool_below_mm) + float(clearance_mm)
    over = workspace_check([hand[0], hand[1], scan[2], *scan[3:]], bounds)
    down = workspace_check([hand[0], hand[1], z, *scan[3:]], bounds)
    return over, down
