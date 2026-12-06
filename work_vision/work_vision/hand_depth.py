"""LocateHandDepth: synchronized wrist RGB-D, no robot commands or inter-node calls."""
import math
import os
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from work_common import geometry as g
from work_common.errors import ErrorCode
from work_common.types import Origin
from work_common.stamps import to_ns
from .cameras import FrameError
from .hand_mask import RgbPalmDetector


def finite(value, n):
    a = np.asarray(value, dtype=float)
    if a.shape != (n,) or not np.isfinite(a).all():
        raise ValueError('invalid vector')
    return a


def wrist_transform(capture_posx, T_tcp_cam):
    hand_eye = np.asarray(T_tcp_cam, dtype=float)
    if (hand_eye.shape != (4, 4) or not np.isfinite(hand_eye).all()
            or not np.allclose(hand_eye[3], [0, 0, 0, 1])
            or not np.allclose(hand_eye[:3, :3].T @ hand_eye[:3, :3], np.eye(3), atol=1e-3)
            or not np.isclose(np.linalg.det(hand_eye[:3, :3]), 1.0, atol=1e-3)):
        raise ValueError('invalid hand-eye transform')
    transform = g.posx_to_matrix(finite(capture_posx, 6)) @ hand_eye
    if transform[2, 2] > -0.95:
        raise ValueError('wrist camera must face down for hand depth')
    return transform


HAND_DEPTH_MIN_MM = 250.0
HAND_DEPTH_NEAR_PERCENTILE = 10.0
HAND_DEPTH_NEAR_BAND_MM = 10.0
HAND_DEPTH_SUPPORT_WINDOW = (7, 7)
HAND_DEPTH_SUPPORT_MIN = 30


def palm_xyz(frame, xy, transform, min_z, max_z, *, palm_masks=None):
    """RGB 손바닥 영역 안의 유효 깊이를 우선 측정한다. 영역 밖의 물체는 후보에서 제외한다."""
    xy = finite(xy, 2)
    depth = np.asarray(frame.depth, dtype=float)
    if depth.ndim != 2 or depth.shape != frame.color.shape[:2]:
        raise ValueError('aligned depth required')
    scale = float(frame.depth_scale_m) * 1000.
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError('invalid depth scale')
    K = np.asarray(frame.K, dtype=float).reshape(3, 3)
    if not np.isfinite(K).all() or K[0,0] <= 0 or K[1,1] <= 0:
        raise ValueError('invalid intrinsics')
    depth_mm = depth * scale
    valid = np.isfinite(depth_mm) & (depth_mm >= 100) & (depth_mm <= 1500)
    rows, cols = np.nonzero(valid)
    z = depth_mm[rows, cols]
    x = (cols - K[0, 2]) * z / K[0, 0]
    y = (rows - K[1, 2]) * z / K[1, 1]
    base_x, base_y, base_z = (
        rx * x + ry * y + rz * z + offset for rx, ry, rz, offset in transform[:3]
    )
    distance = np.hypot(base_x - xy[0], base_y - xy[1])
    in_palm = np.ones(z.shape, dtype=bool)
    if palm_masks is not None:
        matching = []
        for palm_mask in palm_masks:
            palm_mask = np.asarray(palm_mask)
            if palm_mask.shape != depth.shape or palm_mask.dtype != np.bool_:
                raise ValueError('aligned RGB palm mask required')
            inside = palm_mask[rows, cols]
            # 높이로 손을 고르지 않는다. 가까운 물체에 가려진 손을 먼저 배제하면
            # 뒤에 있는 다른 손이나 배경으로 대상을 바꿀 수 있다.
            if np.count_nonzero(inside & (distance <= 65.)) >= 30:
                matching.append(inside)
        if len(matching) != 1:
            raise ValueError('multiple RGB palm candidates near top-view XY' if matching
                             else 'no RGB palm near top-view XY')
        in_palm = matching[0]

    # Without RGB, retain the original conservative check. With a matched
    # palm mask, require dense foreground support; a thin rim or isolated
    # depth return may overlap the mask without obscuring the palm surface.
    closer = in_palm & (distance <= 25.) & (base_z > max_z)
    if closer.any():
        if palm_masks is None:
            raise ValueError('hand target obscured by closer depth')
        close_rows, close_cols = rows[closer], cols[closer]
        close_rows = close_rows - close_rows.min()
        close_cols = close_cols - close_cols.min()
        foreground = np.zeros((close_rows.max() + 1, close_cols.max() + 1), dtype=np.uint8)
        foreground[close_rows, close_cols] = 1
        # Use the same local sample support as the valid palm depth band.
        support = cv2.boxFilter(foreground, cv2.CV_32F, HAND_DEPTH_SUPPORT_WINDOW, normalize=False,
                                borderType=cv2.BORDER_CONSTANT)
        if np.any(support[close_rows, close_cols] >= HAND_DEPTH_SUPPORT_MIN):
            raise ValueError('hand target obscured by closer depth')

    # 최소 촬영 거리와 높이 범위는 손 영역을 얻은 뒤에도 완화하지 않는다.
    near = (in_palm & (z > HAND_DEPTH_MIN_MM) & (distance <= 65.)
            & (base_z > min_z) & (base_z <= max_z))
    if not near.any():
        raise ValueError('no palm-sized depth surface near top-view XY')
    mask = np.zeros(depth.shape, dtype=np.uint8)
    mask[rows[near], cols[near]] = 1
    # Only use pixels at least 15 mm inside a candidate silhouette, away from
    # depth edges, fingers and thin tool features. Require one such region.
    padded = np.pad(mask, 1)
    interior_px = cv2.distanceTransform(padded, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[1:-1, 1:-1]
    radius_mm = interior_px[rows, cols] * z / max(K[0, 0], K[1, 1])
    supported = near & (radius_mm >= 15.)
    if not supported.any():
        raise ValueError('no palm-sized depth surface near top-view XY')
    _, labels = cv2.connectedComponents(mask, connectivity=8)
    indices = np.flatnonzero(supported)
    if np.unique(labels[rows[indices], cols[indices]]).size != 1:
        raise ValueError('multiple depth candidates near top-view XY')
    # A low percentile avoids choosing an isolated minimum-depth pixel.
    near_depth = float(np.percentile(z[indices], HAND_DEPTH_NEAR_PERCENTILE))
    lower = near_depth - HAND_DEPTH_NEAR_BAND_MM
    upper = near_depth + HAND_DEPTH_NEAR_BAND_MM
    band = indices[(z[indices] >= lower) & (z[indices] <= upper)]
    band_mask = np.zeros(depth.shape, dtype=np.uint8)
    in_band = near & (z >= lower) & (z <= upper)
    band_mask[rows[in_band], cols[in_band]] = 1
    counts = cv2.boxFilter(band_mask, cv2.CV_32F, HAND_DEPTH_SUPPORT_WINDOW,
                           normalize=False, borderType=cv2.BORDER_CONSTANT)
    band = band[counts[rows[band], cols[band]] >= HAND_DEPTH_SUPPORT_MIN]
    if not band.size:
        raise ValueError('no supported near-depth band')
    i = band[np.argmin(distance[band])]
    row, col = rows[i], cols[i]
    label = labels[row, col]
    window = np.s_[max(0, row - 3):row + 4, max(0, col - 3):col + 4]
    local_depth = depth_mm[window]
    depths = local_depth[(labels[window] == label)
                         & (local_depth >= lower) & (local_depth <= upper)]
    if depths.size < HAND_DEPTH_SUPPORT_MIN or np.ptp(depths) > 35.:
        raise ValueError('insufficient or discontinuous palm depth')
    point = g.transform(transform, g.deproject(col, row, float(np.median(depths)), K))
    if not min_z < point[2] <= max_z:
        raise ValueError('measured point outside palm height range')
    return finite(point, 3)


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
    def __init__(self, node, palm_detector=None):
        self.node = node
        self.lock = threading.Lock()
        self.palm_detector = palm_detector
        self.model_path = os.getenv('WORK_HAND_MODEL', str(Path.home()/'models'/'hand_landmarker.task'))
        robot = node.cfg.load('robot')
        table = robot['table']
        handoff = robot.get('handoff') or {}
        table_z = float(node.cfg.cameras['top_view']['table_z_mm'])
        # Use the same hand-specific height limit as work_robot, not the tool height limit.
        min_hand = float(handoff.get('min_hand_above_table_mm', 10.))
        if not math.isfinite(min_hand) or min_hand <= 0:
            raise ValueError('invalid minimum hand height above table')
        self.min_z = table_z + min_hand
        self.tool_gap = float(handoff.get('tool_below_mm', table['grasp_dz_mm'])) + float(handoff.get('min_gap_mm', 60.))
        if not math.isfinite(self.min_z) or not math.isfinite(self.tool_gap) or self.tool_gap <= 0:
            raise ValueError('invalid hand depth height limits')

    def locate(self, req, res):
        n = self.node
        res.origin = Origin.REAL.value
        def fail(code, msg):
            res.success, res.error_code, res.reason = False, int(code), msg
            return res
        if req.view_id != 'robot_view' or not req.job_id:
            return fail(ErrorCode.INVALID_REQUEST, 'robot_view and job_id required')
        try:
            xy = finite(req.xy_mm, 2)
            pose = finite(req.capture_posx, 6)
            geo = n.geometry.get(req.view_id)
            if geo is None or not hasattr(geo,'T_tcp_cam'):
                return fail(ErrorCode.NO_CALIBRATION,'hand-eye calibration required')
            transform = wrist_transform(pose, geo.T_tcp_cam)
            max_z = pose[2] - self.tool_gap
            if max_z <= self.min_z:
                raise ValueError('capture pose leaves no hand depth height range')
        except ValueError as e:
            return fail(ErrorCode.INVALID_REQUEST,str(e))
        if not self.lock.acquire(blocking=False):
            return fail(ErrorCode.INVALID_REQUEST,'hand depth request already active')
        try:
            # 깊이 요청이 있을 때만 모델을 연다. 초기화 실패 시 깊이만으로 손을 추정하지 않는다.
            if self.palm_detector is None:
                try:
                    self.palm_detector = RgbPalmDetector(self.model_path)
                except (ImportError, OSError, ValueError, RuntimeError) as error:
                    return fail(ErrorCode.NOT_IMPLEMENTED, f'손목 RGB 손 검출 초기화 실패: {error}')
            # Existing contract asks for a stable measurement; one service call, bounded internal sampling.
            after = n.get_clock().now().nanoseconds + int(n.settle_s*1e9)
            deadline = time.monotonic() + 5.0
            samples = []
            last_error = ''
            while time.monotonic() < deadline:
                try:
                    frame = n.hub.wait(req.view_id, after, min(n.frame_timeout_s, max(.01,deadline-time.monotonic())), True)
                except FrameError as e:
                    if last_error and e.code == ErrorCode.STALE_FRAME and time.monotonic() >= deadline:
                        break
                    return fail(e.code,e.reason)
                stamp = to_ns(frame.header.stamp)
                if stamp < after:
                    return fail(ErrorCode.STALE_FRAME,'old RGB-D frame')
                after = stamp + 1
                try:
                    palm_masks = self.palm_detector.detect(frame.color)
                    p = palm_xyz(frame, xy, transform, self.min_z, max_z, palm_masks=palm_masks)
                except RuntimeError as e:
                    return fail(ErrorCode.INTERNAL, f'손목 RGB 손 검출 실패: {e}')
                except (ValueError, cv2.error) as e:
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
            return fail(ErrorCode.NO_DEPTH, 'no stable palm RGB-D: ' + (last_error or 'insufficient stable frames'))
        finally:
            self.lock.release()

    def close(self):
        """서비스 콜백 종료 후 노드를 정리할 때 모델을 닫는다."""
        with self.lock:
            if self.palm_detector is not None:
                self.palm_detector.close()
                self.palm_detector = None
