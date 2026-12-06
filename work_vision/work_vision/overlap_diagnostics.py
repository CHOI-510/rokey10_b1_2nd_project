"""Opt-in worktable diagnostics. Evidence is never used to authorize a grasp."""
import json
import os
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np


def diagnostic_directory():
    return os.environ.get('WORK_OVERLAP_DIAGNOSTICS_DIR')


def edge_evidence(mask, neighbor, height, radius, table_z, cfg):
    """Describe which part of a visible silhouette approaches another tool."""
    exclusive = mask & ~neighbor
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2)
    near = exclusive & cv2.dilate(neighbor.astype(np.uint8), kernel).astype(bool)
    points = np.column_stack(np.nonzero(exclusive)).astype(np.float32)
    if len(points) < 2 or not near.any():
        return {'end_fraction': None, 'edge_z_mm': None, 'depth_samples': 0}
    mean, axes = cv2.PCACompute(points, mean=None, maxComponents=1)
    along = (points - mean) @ axes[0]
    near_points = np.column_stack(np.nonzero(near)).astype(np.float32)
    near_along = (near_points - mean) @ axes[0]
    span = float(np.ptp(along))
    ends = (near_along <= along.min() + .2 * span) | (near_along >= along.max() - .2 * span)
    values = height[near]
    values = values[np.isfinite(values) & (values >= table_z + cfg.min_height_mm)
                    & (values <= table_z + cfg.max_surface_height_mm)]
    return {'end_fraction': float(ends.mean()) if span else None,
            'edge_z_mm': float(np.median(values)) if len(values) else None,
            'depth_samples': len(values)}


def save_overlap_failure(frame, detections, options, want, job_id, reason, log, *, hand_eye, table_z):
    directory = diagnostic_directory()
    if not directory:
        return
    try:
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        file = path / f'overlap-{uuid4().hex}.npz'
        masks = (np.stack([d.mask for d in detections]) if detections
                 else np.empty((0, *frame.color.shape[:2]), dtype=bool))
        metadata = {'job_id': str(job_id), 'reason': reason, 'class_filter': sorted(want),
                    'options': options, 'depth_scale_m': frame.depth_scale_m,
                    'table_z_mm': table_z,
                    'classes': [d.class_id for d in detections],
                    'confidence': [float(d.confidence) for d in detections]}
        np.savez_compressed(file, color=frame.color, depth=frame.depth if frame.depth is not None else np.empty(0),
                            hand_eye=np.asarray(hand_eye),
                            intrinsics=np.asarray(frame.K), capture_posx=np.asarray(frame.capture_posx),
                            masks=masks, metadata=json.dumps(metadata))
        log(f'  TABLE diagnostic saved: {file}')
    except (OSError, TypeError, ValueError) as error:
        log(f'  TABLE diagnostic save failed: {error}', 'WARN')
