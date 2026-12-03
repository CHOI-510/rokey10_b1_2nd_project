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
        if not lo <= v <= hi: raise ValueError('TCP outside workspace: '+k)
    return p

def scan_candidate(xy, reference_xyz, tilt_deg, bounds):
    """Keep taught reference XYZ, vary view azimuth towards detected hand.
    Reference is a candidate, not a verified robot pose. TOOL +Y stays above.
    """
    xy=vec(xy,2); xyz=vec(reference_xyz,3); d=xy-xyz[:2]
    if np.linalg.norm(d)<1e-6: raise ValueError('undefined view azimuth')
    a=math.degrees(math.atan2(d[1],d[0]))
    return workspace_check([*xyz,a,90+float(tilt_deg),90],bounds)

def presentation_candidate(hand, scan_posx, pitch_deg, handle_offset, clearance, bounds):
    """Local X rotation (physical pitch for TOOL +Y handle / +Z forward).
    Positive angle rotates +Y towards +Z. Validate sign against operator direction.
    No path, contact, gripper, or safety authority is implied.
    """
    hand=vec(hand,3); scan=vec(scan_posx,6); offset=vec(handle_offset,3); clear=vec(clearance,3)
    if offset[1]<=0 or np.linalg.norm(clear)<=0: raise ValueError('measured handle offset and nonzero clearance required')
    R=rotation(scan[3:])@rx(float(pitch_deg))
    direction=hand-scan[:3]
    if np.dot(R[:,1],direction)<=0: raise ValueError('handle does not face target')
    tcp=hand+clear-R@offset
    return workspace_check([*tcp,*zyz(R)],bounds)
