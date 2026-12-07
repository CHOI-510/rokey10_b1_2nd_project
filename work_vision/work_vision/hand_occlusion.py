"""Depth-aware ring ROI and observed palm target selection (no robot commands)."""
import time

import cv2
import numpy as np

from .hand_depth import palm_xyz
from .hand_surface import CENTER_RADIUS_PX, validate_surface

RING_DEPTH_SEPARATION_MM = 25.
RING_PALM_BAND_MM = 10.
MIN_RING_FOREGROUND = 7
MIN_REFERENCE_SUPPORT = 30
MIN_ALTERNATE_SEPARATION_PX = 12.
MAX_ALTERNATE_OFFSET_MM = 25.
KERNEL = np.ones((5, 5), np.uint8)


class ModelUnavailable(RuntimeError):
    pass


class ModelInferenceError(RuntimeError):
    pass


def mask_union(detections, shape, class_id=None):
    result = np.zeros(shape, dtype=bool)
    for d in detections:
        if class_id is not None and d.class_id != class_id:
            continue
        mask = np.asarray(d.mask)
        if mask.shape != shape or mask.dtype != np.bool_:
            raise ValueError('PALM_OCCLUDED: invalid tool/ring segmentation')
        result |= mask
    return result


def dilate(mask):
    return cv2.dilate(mask.astype(np.uint8), KERNEL).astype(bool)


def detect_occluders(node, frame, debug):
    """Both models receive the same cached wrist RGB; ring is an ROI, not solid."""
    shape = frame.color.shape[:2]
    for attr, key, cls in (('tool_det', 'tool', None), ('hang_det', 'ring', 'ring')):
        model = getattr(node, attr, None)
        if model is None or not model.ready:
            raise ModelUnavailable(f'{attr} not loaded for handoff')
        tick = time.monotonic()
        try:
            debug[key] = mask_union(model.run(frame.color), shape, cls)
        except ValueError:
            raise
        except Exception as exc:
            raise ModelInferenceError(f'{attr} inference failed: {exc}') from exc
        finally:
            debug[key + '_ms'] = (time.monotonic() - tick) * 1000.
    # This is provisional. No ring pixel is trusted until depth separation.
    debug['blocked'] = dilate(debug['tool'] | debug['ring'])
    return debug['blocked']


def depth_fields(frame, transform, min_z, max_z):
    depth = np.asarray(frame.depth, dtype=float) * float(frame.depth_scale_m) * 1000.
    K = np.asarray(frame.K, dtype=float).reshape(3, 3)
    if (depth.ndim != 2 or depth.shape != frame.color.shape[:2]
            or not np.isfinite(K).all() or K[0, 0] <= 0 or K[1, 1] <= 0
            or not np.isfinite(frame.depth_scale_m) or frame.depth_scale_m <= 0):
        raise ValueError('INSUFFICIENT_DEPTH: invalid aligned depth geometry')
    yy, xx = np.ogrid[:depth.shape[0], :depth.shape[1]]
    zbase = (transform[2, 0]*(xx-K[0, 2])*depth/K[0, 0]
             + transform[2, 1]*(yy-K[1, 2])*depth/K[1, 1]
             + transform[2, 2]*depth + transform[2, 3])
    observed = np.isfinite(depth) & (depth >= 100.) & (depth <= 1500.)
    foreground = observed & ((depth <= 250.) | (zbase > max_z))
    valid = observed & (depth > 250.) & (zbase > min_z) & (zbase <= max_z)
    return depth, foreground, valid, K


def separate_ring(frame, palm, transform, min_z, max_z, debug):
    """Recover only observed deeper pixels with independent palm reference.

    Filled ring masks may cover a hole. Require a distinct near layer in each
    connected ring ROI and a consistent observed palm layer outside all ROIs.
    Unknown/missing/ambiguous ROI pixels remain blocked; never inpaint depth.
    A tool-body mask always wins, even where it overlaps a ring hole.
    """
    depth, foreground, valid, _ = depth_fields(frame, transform, min_z, max_z)
    tool = dilate(debug['tool'])
    ring = debug['ring']
    ring_margin = dilate(ring)
    reference = depth[palm & valid & ~tool & ~ring_margin]
    recovered = np.zeros_like(palm)
    if reference.size >= MIN_REFERENCE_SUPPORT:
        lo, mid, hi = np.percentile(reference, [10, 50, 90])
        if hi-lo <= 20.:
            n, labels = cv2.connectedComponents(ring.astype(np.uint8), connectivity=8)
            for label in range(1, n):
                roi = labels == label
                near = roi & foreground
                if np.count_nonzero(near) < MIN_RING_FOREGROUND:
                    continue
                near_hi = float(np.percentile(depth[near], 90))
                if mid-near_hi < RING_DEPTH_SEPARATION_MM:
                    continue
                recovered |= (roi & palm & valid & ~tool & ~dilate(near)
                              & (np.abs(depth-mid) <= RING_PALM_BAND_MM)
                              & (depth-near_hi >= RING_DEPTH_SEPARATION_MM))
    # Expand observed/ambiguous ring boundary but preserve supported interior.
    ring_blocked = dilate(ring & ~recovered)
    blocked = tool | ring_blocked
    debug.update(ring_recovered=recovered & ~blocked, ring_blocked=ring_blocked,
                 blocked=blocked, tool_blocked=tool, clean=palm & ~blocked)
    return blocked, foreground


def candidate_points(palm, center, landmarks):
    """Exact five MediaPipe points (0,5,9,13,17) from the same stamped frame."""
    center = np.asarray(center, dtype=float)
    landmarks = np.asarray(landmarks, dtype=float)
    if (center.shape != (2,) or landmarks.size != 10 or not np.isfinite(landmarks).all()
            or not np.isfinite(center).all()):
        raise ValueError('PALM_OCCLUDED: invalid palm landmarks')
    landmarks = landmarks.reshape(5, 2)
    if np.linalg.norm(landmarks.mean(axis=0)-center) > .01:
        raise ValueError('PALM_OCCLUDED: landmark center mismatch')
    for u, v in np.rint(landmarks).astype(int):
        if not (0 <= u < palm.shape[1] and 0 <= v < palm.shape[0] and palm[v, u]):
            raise ValueError('PALM_OCCLUDED: landmark outside palm mask')
    return np.vstack([center, (landmarks+center)/2.])


def disk(shape, center):
    u, v = np.rint(center).astype(int)
    yy, xx = np.ogrid[:shape[0], :shape[1]]
    return (xx-u)**2 + (yy-v)**2 <= CENTER_RADIUS_PX**2


def visible_palm_xyz(frame, palm, center, xy, transform, min_z, max_z, blocked, debug,
                     *, landmarks, allow_alternate=False):
    """Prefer center; require two consistent visible alternate patches for fallback.

    Alternates are diagnostic-only unless explicitly enabled on the vision PC.
    No inferred center, no depth inpainting, no relaxation of palm geometry.
    """
    candidates = candidate_points(palm, center, landmarks)
    debug['candidates'] = candidates
    debug['candidate_valid'] = np.zeros(6, dtype=bool)
    blocked, foreground = separate_ring(frame, palm, transform, min_z, max_z, debug)
    clean = palm & ~blocked
    core = disk(palm.shape, center)
    debug['core'] = core
    # Unknown dense foreground at the original center must not be bypassed
    # by choosing another point, even when the alternate feature looks good.
    unknown = (core & palm & foreground & ~blocked).astype(np.uint8)
    if np.max(cv2.boxFilter(unknown, cv2.CV_32F, (7, 7), normalize=False,
                            borderType=cv2.BORDER_CONSTANT)) >= 30:
        raise ValueError('PALM_OCCLUDED: unknown nearer surface at original center')
    _, _, observed_valid, K = depth_fields(frame, transform, min_z, max_z)
    inverse = np.linalg.inv(transform)

    def measured(candidate, alternate=False):
        u, v = np.rint(candidate).astype(int)
        if not (0 <= u < palm.shape[1] and 0 <= v < palm.shape[0] and clean[v, u]):
            raise ValueError('PALM_OCCLUDED: candidate center blocked')
        if not observed_valid[v, u]:
            raise ValueError('INSUFFICIENT_DEPTH: candidate center has no usable depth')
        validate_surface(frame, clean, candidate, transform, min_z, max_z)
        in_hole = debug['ring_recovered'][v, u]
        point = palm_xyz(frame, xy, transform, min_z, max_z, palm_masks=[clean],
                         preferred_uv=candidate if alternate or in_hole else None,
                         verified_ring_hole=debug['ring_recovered'] if in_hole else None)
        cam = inverse @ np.r_[point, 1.]
        if not np.isfinite(cam).all() or cam[2] <= 0:
            raise ValueError('INSUFFICIENT_DEPTH: invalid reprojected point')
        pixel = (K @ cam[:3])[:2]/cam[2]
        if np.linalg.norm(pixel-center) > 25.:
            raise ValueError('PALM_OCCLUDED: depth point far from palm center')
        pu, pv = np.rint(pixel).astype(int)
        if not (0 <= pu < palm.shape[1] and 0 <= pv < palm.shape[0] and clean[pv, pu]):
            raise ValueError('PALM_OCCLUDED: selected pixel blocked')
        if in_hole and (not debug['ring_recovered'][pv, pu] or np.linalg.norm(pixel-candidate) > CENTER_RADIUS_PX):
            raise ValueError('PALM_OCCLUDED: selected point outside verified ring hole')
        if alternate:
            if np.linalg.norm(pixel-candidate) > CENTER_RADIUS_PX:
                raise ValueError('INSUFFICIENT_DEPTH: no observed local alternate surface')
            lateral = (pixel-center)*cam[2]/np.array([K[0, 0], K[1, 1]])
            if np.linalg.norm(lateral) > MAX_ALTERNATE_OFFSET_MM:
                raise ValueError('PALM_OCCLUDED: alternate too far from center')
        return point, pixel, float(cam[2])

    try:
        # Original center must be observed and not covered by blocked pixels.
        # The 65% denominator remains the original disk, not the clean area.
        if np.any(debug['tool_blocked'] & palm & core):
            raise ValueError('PALM_OCCLUDED: tool overlaps original center disk')
        point, pixel, _ = measured(candidates[0])
        debug['candidate_valid'][0] = True
        debug['candidate_id'], debug['selected_uv'] = 0, pixel
        return point
    except ValueError as exc:
        center_reason = str(exc)
    debug['center_reason'] = center_reason
    valid = []
    for index, candidate in enumerate(candidates[1:], 1):
        try:
            # Each local disk must be free of known occluders. No single-pixel depth.
            if np.any(debug['tool_blocked'] & palm & disk(palm.shape, candidate)):
                continue
            point, pixel, d = measured(candidate, alternate=True)
        except ValueError:
            continue
        debug['candidate_valid'][index] = True
        valid.append((index, point, pixel, d))
    # Both targets must be actual observed, spatially distinct samples on a
    # consistent depth layer. palm_xyz retains its single-component/15mm guard.
    _, components = cv2.connectedComponents((clean & observed_valid).astype(np.uint8), connectivity=8)
    def component(item):
        u, v = np.rint(item[2]).astype(int)
        return components[v, u]
    pairs = [(a, b) for i, a in enumerate(valid) for b in valid[i+1:]
             if component(a) != 0 and component(a) == component(b)
             and np.linalg.norm(a[2]-b[2]) >= MIN_ALTERNATE_SEPARATION_PX
             and abs(a[3]-b[3]) <= 20. and abs(a[1][2]-b[1][2]) <= 20.]
    if not pairs:
        raise ValueError(f'{center_reason}; no two consistent alternate patches')
    eligible = {item[0]: item for pair in pairs for item in pair}
    chosen = min(eligible.values(), key=lambda item: (np.linalg.norm(item[2]-center), item[0]))
    debug['candidate_id'], debug['selected_uv'] = chosen[0], chosen[2]
    debug['alternate_xyz'] = chosen[1]
    if not allow_alternate:
        raise ValueError(f'{center_reason}; alternate P{chosen[0]} measured, diagnostic only')
    return chosen[1]
