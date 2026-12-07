"""Capture and consume one synchronized wrist RGB-D pair, without MediaPipe or ROS client calls."""
import math
import os
import threading
import time
from dataclasses import dataclass
from uuid import uuid4

import cv2
import numpy as np
from sensor_msgs.msg import CompressedImage
from work_common.errors import ErrorCode
from work_common.stamps import to_ns
from work_common.types import Origin
from .cameras import FrameError
from .hand_depth import finite, wrist_transform, stable_xyz
from .hand_surface import CENTER_RADIUS_PX
from .hand_occlusion import detect_occluders, visible_palm_xyz, ModelUnavailable, ModelInferenceError
from .hand_debug import depth_diagnostics, overlay_diagnostics, FailureCapture

MAX_FRAME_AGE_S = 1.5


@dataclass(frozen=True)
class SavedFrame:
    job_id: str
    view_id: str
    token: str
    frame: object
    saved_at: float


def decode_masks(messages, frame):
    if len(messages) > 2:
        raise ValueError('at most two palm masks are supported')
    masks = []
    for msg in messages:
        if (msg.format != 'png' or not msg.data
                or to_ns(msg.header.stamp) != to_ns(frame.header.stamp)
                or msg.header.frame_id != frame.header.frame_id):
            raise ValueError('palm mask header or format mismatch')
        mask = cv2.imdecode(np.frombuffer(bytes(msg.data), np.uint8), cv2.IMREAD_UNCHANGED)
        if (mask is None or mask.dtype != np.uint8 or mask.shape != frame.color.shape[:2]
                or not np.all((mask == 0) | (mask == 255)) or not mask.any()):
            raise ValueError('aligned binary palm PNG required')
        masks.append(mask == 255)
    return masks


def draw_hand_preview(color, masks, center, ok, status, title, radius=CENTER_RADIUS_PX, diagnostics=None):
    """MediaPipe palm mask + center + depth verdict over the wrist RGB frame (BGR)."""
    image = np.ascontiguousarray(color, dtype=np.uint8).copy()
    tint = (60, 200, 60) if ok else (40, 40, 230)          # BGR: green accepted, red rejected
    for mask in masks:
        mask = np.asarray(mask, dtype=bool)
        if mask.shape != image.shape[:2]:
            continue
        layer = image.copy()
        layer[mask] = tint
        image = cv2.addWeighted(layer, .35, image, .65, 0)
        contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(image, contours, -1, tint, 2)
    if diagnostics is not None:
        image = overlay_diagnostics(image, diagnostics)
    if center is not None and np.all(np.isfinite(center)):
        u, v = (int(round(float(c))) for c in center[:2])
        cv2.circle(image, (u, v), int(radius), (0, 220, 255), 1)   # validate_surface central disk
        cv2.drawMarker(image, (u, v), (0, 220, 255), cv2.MARKER_CROSS, 14, 2)
    lines = [title, status]
    if diagnostics is not None and diagnostics.get('summary'):
        lines.append(diagnostics['summary'].split(' D10/')[0])
    if diagnostics is not None and "candidate_id" in diagnostics:
        lines.append(f"candidate P{diagnostics['candidate_id']}")
    cv2.rectangle(image, (0, 0), (image.shape[1], 6+20*len(lines)), (0, 0, 0), -1)
    for i, line in enumerate(lines):
        cv2.putText(image, line, (6, 18 + 20*i), cv2.FONT_HERSHEY_SIMPLEX, .5,
                    (255, 255, 255) if i == 0 else tint, 1, cv2.LINE_AA)
    return image


class HandFrames:
    def __init__(self, node):
        self.node = node
        self.lock = threading.Lock()
        # Bounded memory: one pending token, consumed exactly once or replaced/expired.
        self.pending = None
        self.session = None
        self.failure_capture = FailureCapture()
        self.allow_alternate = os.environ.get("WORK_HAND_ALLOW_ALTERNATE", "0") == "1"
        robot = node.cfg.load('robot')
        table = robot['table']
        handoff = robot.get('handoff') or {}
        table_z = float(node.cfg.cameras['top_view']['table_z_mm'])
        min_hand = float(handoff.get('min_hand_above_table_mm', 10.))
        if not math.isfinite(min_hand) or min_hand <= 0:
            raise ValueError('invalid minimum hand height above table')
        self.min_z = table_z + min_hand
        self.tool_gap = float(handoff.get('tool_below_mm', table['grasp_dz_mm'])) + float(handoff.get('min_gap_mm', 60.))
        if not math.isfinite(self.min_z) or not math.isfinite(self.tool_gap) or self.tool_gap <= 0:
            raise ValueError('invalid hand depth height limits')

    @staticmethod
    def fail(res, code, reason):
        res.origin = Origin.REAL.value
        res.success, res.error_code, res.reason = False, int(code), reason
        return res

    def reject_session(self, reason, job_id):
        """Invalidate every previous sample when a new observation is unusable."""
        if self.session is not None and self.session["key"][0] == job_id:
            self.session["samples"].clear()
            self.session["stamp"] = None
            self.session["reason"] = reason
        self.log(reason, job_id)

    def frame_failure(self, res, code, reason, job_id):
        self.reject_session(reason, job_id)
        return self.fail(res, code, reason)

    def fresh(self, frame):
        stamp = to_ns(frame.header.stamp)
        age = (self.node.get_clock().now().nanoseconds - stamp) / 1e9
        return stamp > 0 and 0 <= frame.header.stamp.nanosec < 1_000_000_000 and 0 <= age <= MAX_FRAME_AGE_S

    def capture(self, req, res):
        n = self.node
        res.origin = Origin.REAL.value
        if req.view_id != 'robot_view' or not req.job_id or not 0 <= req.settled_at_ns <= req.after_ns:
            return self.fail(res, ErrorCode.INVALID_REQUEST, 'robot_view, job_id and valid after_ns required')
        if not self.lock.acquire(blocking=False):
            return self.fail(res, ErrorCode.INVALID_REQUEST, 'hand frame request already active')
        try:
            if req.after_ns == req.settled_at_ns:
                self.pending = None
                self.session = {"key": (req.job_id, req.view_id, req.settled_at_ns),
                                "samples": [], "pose": None, "xy": None, "stamp": None,
                                "reason": "INSUFFICIENT_DEPTH: no samples", "last_capture": req.after_ns}
            elif (self.session is None or self.session["key"] != (req.job_id, req.view_id, req.settled_at_ns)
                  or self.session["last_capture"] != req.after_ns):
                return self.frame_failure(res, ErrorCode.STALE_FRAME, "INSUFFICIENT_DEPTH: capture sequence mismatch", req.job_id)
            # An abandoned mask/measurement (e.g. expired MediaPipe reply) must
            # not leave any prior stable samples eligible for finalization.
            if self.pending is not None:
                self.pending = None
                self.reject_session("INSUFFICIENT_DEPTH: previous frame not measured", req.job_id)
            now = n.get_clock().now().nanoseconds
            if req.after_ns > now:
                return self.frame_failure(res, ErrorCode.STALE_FRAME, 'INSUFFICIENT_DEPTH: capture after_ns is in the future', req.job_id)
            # Settle once after APPROACH; repeating the full delay per sample
            # can make the existing <=1 s inter-frame stability limit impossible.
            delay = n.settle_s if req.after_ns == req.settled_at_ns else 0.0
            after = max(req.after_ns + 1, now + int(delay * 1e9))
            try:
                frame = n.hub.wait(req.view_id, after, delay + n.frame_timeout_s, True)
            except FrameError as e:
                return self.frame_failure(res, e.code, "INSUFFICIENT_DEPTH: " + e.reason, req.job_id)
            if to_ns(frame.header.stamp) < after or not self.fresh(frame):
                return self.frame_failure(res, ErrorCode.STALE_FRAME, 'INSUFFICIENT_DEPTH: old or future RGB-D frame', req.job_id)
            if frame.depth is None or frame.depth.shape != frame.color.shape[:2]:
                return self.frame_failure(res, ErrorCode.NO_DEPTH, 'INSUFFICIENT_DEPTH: aligned RGB-D required', req.job_id)
            try:
                ok, data = cv2.imencode('.png', frame.color)
            except cv2.error as e:
                return self.fail(res, ErrorCode.INTERNAL, str(e))
            if not ok or not self.fresh(frame):
                return self.frame_failure(res, ErrorCode.STALE_FRAME if ok else ErrorCode.INTERNAL,
                                          'INSUFFICIENT_DEPTH: RGB encoding failed or frame expired', req.job_id)
            token = uuid4().hex
            # CameraHub.wait returns a new Frame with independently decoded arrays.
            self.pending = SavedFrame(req.job_id, req.view_id, token, frame, time.monotonic())
            self.session["last_capture"] = to_ns(frame.header.stamp)
            res.frame_token = token
            res.image = CompressedImage(header=frame.header, format='png', data=data.tobytes())
            res.success, res.error_code = True, int(ErrorCode.OK)
            return res
        finally:
            self.lock.release()

    def measure(self, req, res):
        res.origin = Origin.REAL.value
        if not self.lock.acquire(blocking=False):
            return self.fail(res, ErrorCode.INVALID_REQUEST, 'hand frame request already active')
        preview = {}
        try:
            saved = self.pending
            if (saved is None or not req.frame_token or req.frame_token != saved.token
                    or req.job_id != saved.job_id or req.view_id != saved.view_id):
                return self.frame_failure(res, ErrorCode.STALE_FRAME, 'INSUFFICIENT_DEPTH: unknown, replaced or consumed hand frame token', req.job_id)
            self.pending = None  # consume before all further validation (including invalid masks)
            frame = saved.frame
            preview["frame"] = frame
            stamp = to_ns(frame.header.stamp)
            if (to_ns(req.stamp) != stamp or not 0 <= req.stamp.nanosec < 1_000_000_000
                    or time.monotonic() - saved.saved_at > MAX_FRAME_AGE_S or not self.fresh(frame)):
                return self.frame_failure(res, ErrorCode.STALE_FRAME, 'INSUFFICIENT_DEPTH: hand frame stamp mismatch or expired', req.job_id)
            try:
                xy = finite(req.xy_mm, 2)
                pose = finite(req.capture_posx, 6)
                geo = self.node.geometry.get(req.view_id)
                if geo is None or not hasattr(geo, 'T_tcp_cam'):
                    return self.fail(res, ErrorCode.NO_CALIBRATION, 'hand-eye calibration required')
                transform = wrist_transform(pose, geo.T_tcp_cam)
                max_z = pose[2] - self.tool_gap
                if max_z <= self.min_z:
                    raise ValueError('capture pose leaves no hand depth height range')
                masks = decode_masks(req.palm_masks, frame)
                preview["masks"] = masks
                session = self.session
                if session is None or session["key"][:2] != (req.job_id, req.view_id):
                    raise ValueError("measurement session mismatch")
                if session["pose"] is None:
                    session["pose"], session["xy"] = pose.copy(), xy.copy()
                elif not (np.array_equal(pose, session["pose"]) and np.array_equal(xy, session["xy"])):
                    raise ValueError("measurement pose or XY changed")
                if req.palm_status not in (0, 1, 2, 3) or len(masks) != int(req.palm_status == 1):
                    raise ValueError("palm status/mask count mismatch")
            except (ValueError, TypeError, cv2.error) as e:
                return self.frame_failure(res, ErrorCode.INVALID_REQUEST, str(e), req.job_id)
            res.stamp = frame.header.stamp
            def reject(reason):
                self.reject_session(reason, req.job_id)
                res.success, res.error_code, res.reason = True, int(ErrorCode.OK), reason
                return res
            if req.palm_status != 1:
                return reject({0: "PALM_NOT_DETECTED", 2: "MULTIPLE_HANDS", 3: "INVALID_PALM"}[req.palm_status])
            try:
                center = finite(req.center_uv, 2)
                preview["center"] = center
                mask = masks[0]
                blocked = detect_occluders(self.node, frame, preview)
                point = visible_palm_xyz(frame, mask, center, xy, transform,
                                         self.min_z, max_z, blocked, preview,
                                         landmarks=req.palm_landmarks_uv,
                                         allow_alternate=self.allow_alternate)
            except ModelUnavailable as e:
                return self.frame_failure(res, ErrorCode.NOT_IMPLEMENTED, str(e), req.job_id)
            except ModelInferenceError as e:
                return self.frame_failure(res, ErrorCode.INTERNAL, str(e), req.job_id)
            except (ValueError, cv2.error) as e:
                reason = str(e)
                if not reason.startswith(("PALM_OCCLUDED", "INSUFFICIENT_DEPTH")):
                    reason = ("PALM_OCCLUDED: " if "obscured" in reason or "multiple" in reason else
                              "PALM_NOT_DETECTED: " if "no RGB palm" in reason else "INSUFFICIENT_DEPTH: ") + reason
                # Diagnostics must never convert a rejection into a valid sample.
                self.diagnose(req, frame, masks[0], preview, pose, xy, transform, max_z, reason)
                return reject(reason)
            if getattr(self.node, 'preview_publishers', {}).get(req.view_id) is not None:
                self.diagnose(req, frame, masks[0], preview, pose, xy, transform, max_z, '')
            if not self.fresh(frame):
                return self.frame_failure(res, ErrorCode.STALE_FRAME, 'INSUFFICIENT_DEPTH: hand frame expired during measurement', req.job_id)
            samples = session["samples"]
            candidate_id = preview["candidate_id"]
            if samples and session.get("candidate_id") != candidate_id:
                samples.clear()
                self.log("UNSTABLE_PALM: measurement candidate changed", req.job_id)
            session["candidate_id"] = candidate_id
            if samples and (stamp <= samples[-1][0] or stamp-samples[-1][0] > 1_000_000_000
                            or any(np.linalg.norm(point-q)>10. for _,q in samples)):
                samples.clear()
                self.log("UNSTABLE_PALM: sample gap or position changed", req.job_id)
            samples.append((stamp, point))
            samples[:] = [s for s in samples if stamp-s[0] <= 2_000_000_000]
            session["stamp"] = frame.header.stamp
            session["reason"] = "UNSTABLE_PALM: insufficient stable samples"
            res.success, res.error_code, res.valid = True, int(ErrorCode.OK), True
            res.stable = stable_xyz(samples) is not None
            res.point_mm = point.tolist()
            return res
        finally:
            if preview.get("frame") is not None:
                self.publish_preview(req, res, preview)
            self.lock.release()

    def diagnose(self, req, frame, palm, preview, pose, xy, transform, max_z, reason):
        if 'center' not in preview:
            return
        try:
            summary = depth_diagnostics(frame, palm, preview['center'], transform, self.min_z, max_z, preview)
            preview['summary'] = summary
            if reason:
                self.log('HAND_DEPTH_DEBUG ' + summary, req.job_id)
                self.failure_capture.save(frame, palm, preview['center'], pose, xy, transform,
                                          [self.min_z, max_z], reason, preview)
        except Exception as error:
            self.log(f'hand diagnostics failed: {error}', req.job_id)

    def publish_preview(self, req, res, preview):
        """Show the MediaPipe palm result on the GUI's last-vision panel. Never affects the measurement."""
        publisher = getattr(self.node, 'preview_publishers', {}).get(req.view_id)
        if publisher is None:
            return
        try:
            ok = bool(res.success and getattr(res, 'valid', False))
            if ok:
                x, y, z = (float(v) for v in res.point_mm)
                status = f'OK xyz=[{x:.0f}, {y:.0f}, {z:.0f}]' + (' stable' if res.stable else '')
            else:
                status = (res.reason or 'rejected')[:70]
            frame = preview["frame"]
            title = f'HANDOFF palm | {req.view_id} | {req.job_id or "-"}'
            image = draw_hand_preview(frame.color, preview.get("masks", []), preview.get("center"),
                                      ok, status, title, diagnostics=preview)
            done, jpg = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if done:
                publisher.publish(CompressedImage(header=frame.header, format='jpeg', data=jpg.tobytes()))
        except Exception as error:  # preview only: never break handoff
            self.node.get_logger().warning(f'hand preview failed: {error}')

    def log(self, reason, job_id):
        if hasattr(self.node, 'event'):
            self.node.event(reason, 'WARN', 'HANDOFF', job_id)

    def locate(self, req, res):
        """Original public service finalizes only the current measured sequence, once."""
        res.origin = Origin.REAL.value
        with self.lock:
            session = self.session
            if session is None or session["key"][:2] != (req.job_id, req.view_id):
                reason = 'INSUFFICIENT_DEPTH: no matching wrist sequence'
                self.log(reason, req.job_id)
                return self.fail(res, ErrorCode.NO_DEPTH, reason)
            incomplete = self.pending is not None
            self.session = self.pending = None
            reason = session["reason"]
            if incomplete or (session["stamp"] is not None and to_ns(session["stamp"]) != session["last_capture"]):
                session["samples"].clear()
                if incomplete:
                    reason += "; last capture not measured or expired"
            if session["pose"] is not None and not (np.array_equal(req.capture_posx, session["pose"])
                                                      and np.array_equal(req.xy_mm, session["xy"])):
                reason = 'INVALID_REQUEST: final XY or pose mismatch'
                self.log(reason, req.job_id)
                return self.fail(res, ErrorCode.INVALID_REQUEST, reason)
            point = stable_xyz(session["samples"])
            stamp = session["stamp"]
            if point is not None and stamp is not None:
                ns = to_ns(stamp)
                age = (self.node.get_clock().now().nanoseconds - ns) / 1e9
                if ns > session["key"][2] and 0 <= age <= MAX_FRAME_AGE_S:
                    res.success, res.error_code = True, int(ErrorCode.OK)
                    res.stamp, res.point_mm = stamp, point.tolist()
                    return res
                reason = 'UNSTABLE_PALM: final sample expired'
            self.log(reason, req.job_id)
            return self.fail(res, ErrorCode.NO_DEPTH, reason)

    def close(self):
        with self.lock:
            self.pending = self.session = None
