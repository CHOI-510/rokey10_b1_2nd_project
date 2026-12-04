"""LocateHandDepth: synchronized wrist RGB-D; work_hand performs RGB detection."""
import math
import time
import threading
import cv2
import numpy as np
from rclpy.callback_groups import ReentrantCallbackGroup
from sensor_msgs.msg import CompressedImage
from work_interfaces.srv import LocateHand
from work_common import names
from work_common import geometry as g
from work_common.errors import ErrorCode
from work_common.types import Origin
from work_common.stamps import to_ns
from .cameras import FrameError


def finite(value, n):
    a = np.asarray(value, dtype=float)
    if a.shape != (n,) or not np.isfinite(a).all():
        raise ValueError('invalid vector')
    return a


def palm_xyz(frame, uv, capture_posx, T_tcp_cam, radius=3):
    """Median of valid center-window samples; reject discontinuities, never fill from background."""
    u, v = finite(uv, 2)
    depth = np.asarray(frame.depth, dtype=float)
    if depth.ndim != 2 or depth.shape != frame.color.shape[:2]:
        raise ValueError('aligned depth required')
    if not (0 <= u < depth.shape[1] and 0 <= v < depth.shape[0]):
        raise ValueError('pixel outside depth')
    x, y = int(round(u)), int(round(v))
    if not (0 <= x < depth.shape[1] and 0 <= y < depth.shape[0]):
        raise ValueError('rounded pixel outside depth')
    win = depth[max(0,y-radius):y+radius+1, max(0,x-radius):x+radius+1]
    scale = float(frame.depth_scale_m) * 1000.
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError('invalid depth scale')
    mm = win * scale
    valid = mm[np.isfinite(mm) & (mm >= 100) & (mm <= 1500)]
    if valid.size < max(10, math.ceil(win.size * .6)) or np.ptp(valid) > 35:
        raise ValueError('insufficient or discontinuous palm depth')
    K = np.asarray(frame.K, dtype=float).reshape(3,3)
    if not np.isfinite(K).all() or K[0,0] <= 0 or K[1,1] <= 0:
        raise ValueError('invalid intrinsics')
    T = np.asarray(T_tcp_cam, dtype=float)
    if T.shape != (4,4) or not np.isfinite(T).all() or not np.allclose(T[3], [0,0,0,1]) or not np.allclose(T[:3,:3].T @ T[:3,:3], np.eye(3), atol=.01) or np.linalg.det(T[:3,:3]) < .99:
        raise ValueError('invalid hand-eye transform')
    return finite(g.transform(g.posx_to_matrix(finite(capture_posx,6)) @ T, g.deproject(u,v,float(np.median(valid)),K)),3)


def stable_xyz(samples, tolerance=10., duration=.5, minimum=3):
    if len(samples) < minimum:
        return None
    t = np.array([s[0] for s in samples], dtype=np.int64)
    if np.any(np.diff(t) <= 0) or np.any(np.diff(t) > 1_000_000_000) or t[-1]-t[0] < duration*1e9:
        return None
    p = np.array([finite(s[1],3) for s in samples])
    if np.max(np.linalg.norm(p[:,None]-p[None,:],axis=2)) > tolerance:
        return None
    # Return the actual latest observed point, not a synthetic point with a misleading stamp.
    return p[-1]


class HandDepth:
    def __init__(self, node):
        self.node = node
        self.client_group = ReentrantCallbackGroup()
        self.client = node.create_client(
            LocateHand, names.LOCATE_HAND_XY, callback_group=self.client_group)
        self.lock = threading.Lock()

    def close(self):
        self.node.destroy_client(self.client)

    def detect(self, frame, job_id, deadline):
        # Keep the exact RGB-D frame locally until the matching RGB result returns.
        if not self.client.service_is_ready():
            raise RuntimeError('work_hand service unavailable')
        ok, encoded = cv2.imencode('.png', frame.color)
        if not ok:
            raise ValueError('wrist RGB encoding failed')
        image = CompressedImage(header=frame.header, format='png', data=encoded.tobytes())
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('hand depth deadline exceeded')
        future = self.client.call_async(LocateHand.Request(
            job_id=job_id, view_id='robot_view', image=image))
        done = threading.Event()
        future.add_done_callback(lambda _: done.set())
        # VisionNode uses a four-thread executor. Never spin the same node here.
        if not done.wait(min(remaining, 2.0)):
            self.client.remove_pending_request(future)
            future.cancel()
            raise RuntimeError('work_hand response timeout')
        reply = future.result()
        if (reply is None or not reply.success or reply.origin != Origin.REAL.value
                or to_ns(reply.stamp) != to_ns(frame.header.stamp)
                or not reply.found or not reply.palm_open):
            raise ValueError('valid wrist palm with matching frame required')
        return finite(reply.pixel_uv, 2)

    def locate(self, req, res):
        n = self.node
        res.origin = Origin.REAL.value
        def fail(code, msg):
            res.success, res.error_code, res.reason = False, int(code), msg
            return res
        if req.view_id != 'robot_view' or not req.job_id:
            return fail(ErrorCode.INVALID_REQUEST, 'robot_view and job_id required')
        try:
            xy = finite(req.xy_mm,2); pose = finite(req.capture_posx,6)
            geo = n.geometry.get(req.view_id)
            if geo is None or not hasattr(geo,'T_tcp_cam'):
                return fail(ErrorCode.NO_CALIBRATION,'hand-eye calibration required')
        except ValueError as e:
            return fail(ErrorCode.INVALID_REQUEST,str(e))
        if not self.client.service_is_ready():
            return fail(ErrorCode.INVALID_REQUEST, 'work_hand service unavailable')
        if not self.lock.acquire(blocking=False):
            return fail(ErrorCode.INVALID_REQUEST,'hand depth request already active')
        try:
            # Existing contract asks for a stable measurement; one service call, bounded internal sampling.
            after = n.get_clock().now().nanoseconds + int(n.settle_s*1e9)
            deadline = time.monotonic() + 5.0
            samples = []
            last_error = 'hand not detected'
            while time.monotonic() < deadline:
                try:
                    frame = n.hub.wait(req.view_id, after, min(n.frame_timeout_s, max(.01,deadline-time.monotonic())), True)
                except FrameError as e:
                    return fail(e.code,e.reason)
                stamp = to_ns(frame.header.stamp)
                if stamp < after:
                    return fail(ErrorCode.STALE_FRAME,'old RGB-D frame')
                after = stamp + 1
                try:
                    uv = self.detect(frame, req.job_id, deadline)
                    p = palm_xyz(frame, uv, pose, geo.T_tcp_cam)
                    if np.linalg.norm(p[:2]-xy) > 120:
                        raise ValueError('wrist hand not near top-view estimate')
                except (ValueError, RuntimeError) as e:
                    samples.clear(); last_error = str(e); continue
                if samples and (stamp-samples[-1][0] > 1_000_000_000 or any(np.linalg.norm(p-q)>10 for _,q in samples)):
                    samples.clear()
                samples.append((stamp,p))
                samples = [s for s in samples if stamp-s[0] <= 2_000_000_000]
                result = stable_xyz(samples)
                if result is not None and time.monotonic() <= deadline:
                    res.success, res.error_code = True, int(ErrorCode.OK)
                    res.point_mm = result.tolist(); res.stamp = frame.header.stamp
                    return res
            return fail(ErrorCode.NO_DEPTH, 'no stable palm RGB-D: '+last_error)
        finally:
            self.lock.release()
