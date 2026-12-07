"""Read-only wrist diagnostics. Raw RGB-D capture is opt-in and bounded."""
import os
import time
from pathlib import Path
import tempfile

import cv2
import numpy as np

from .hand_surface import CENTER_RADIUS_PX


def depth_diagnostics(frame, palm, center, transform, min_z, max_z, debug):
    depth = np.asarray(frame.depth, dtype=float) * float(frame.depth_scale_m) * 1000.
    u, v = np.rint(center).astype(int)
    yy, xx = np.ogrid[:depth.shape[0], :depth.shape[1]]
    core = (xx-u)**2 + (yy-v)**2 <= CENTER_RADIUS_PX**2
    clean = debug.get('clean', palm & ~debug.get('blocked', np.zeros_like(palm)))
    observed = np.isfinite(depth) & (depth >= 100.) & (depth <= 1500.)
    r, c = np.nonzero(observed & palm)
    z = depth[r, c]
    K = np.asarray(frame.K, dtype=float).reshape(3, 3)
    x, y = (c-K[0,2])*z/K[0,0], (r-K[1,2])*z/K[1,1]
    base_z = transform[2,0]*x + transform[2,1]*y + transform[2,2]*z + transform[2,3]
    foreground = np.zeros_like(palm)
    foreground[r, c] = (z <= 250.) | (base_z > max_z)
    valid = np.zeros_like(palm)
    valid[r, c] = (z > 250.) & (base_z > min_z) & (base_z <= max_z)
    valid &= clean
    missing = palm & ~observed
    n = max(1, np.count_nonzero(core))
    n_palm = max(1, np.count_nonzero(palm))
    d = depth[core & palm & observed]
    percentiles = '/'.join(f'{p:.1f}' for p in np.percentile(d, [10,50,90])) if d.size else '-'
    overlap = lambda key: 100*np.count_nonzero(palm & debug.get(key, np.zeros_like(palm)))/n_palm
    core_blocked = np.count_nonzero(core & palm & debug.get('blocked', np.zeros_like(palm)))
    debug.update(core=core, clean=clean, valid=valid, foreground=foreground, missing=missing)
    return (f'core={n} valid={np.count_nonzero(core & valid)}/{n} '
            f'({100*np.count_nonzero(core & valid)/n:.1f}%) '
            f'missing={np.count_nonzero(core & missing)} near250={np.count_nonzero(core & palm & observed & (depth <= 250.))} '
            f'foreground={np.count_nonzero(core & foreground)} blocked={core_blocked} '
            f'D10/50/90={percentiles}mm tool={overlap("tool"):.1f}% ring={overlap("ring"):.1f}% '
            f'recovered={np.count_nonzero(debug.get("ring_recovered", []))} '
            f'candidate=P{debug.get("candidate_id", "-")} '
            f'alternate_xyz={np.round(debug.get("alternate_xyz", []), 2).tolist()} '
            f'Z=[{min_z:.1f},{max_z:.1f}] tool_ms={debug.get("tool_ms",0):.1f} ring_ms={debug.get("ring_ms",0):.1f}')


def overlay_diagnostics(image, debug):
    """Preserve existing preview size and center; only tint pixels, never fill holes."""
    out = image.copy()
    for key, color in (('valid', (60,200,60)), ('missing', (160,160,160)),
                       ('foreground', (180,0,180)), ('tool', (255,100,0)), ('ring_blocked', (0,140,255)), ('ring_recovered', (60,220,60))):
        mask = debug.get(key)
        if mask is not None and mask.shape == image.shape[:2]:
            out[mask] = np.rint(.45*out[mask] + .55*np.asarray(color)).astype(np.uint8)
    for i, uv in enumerate(debug.get('candidates', [])):
        u, v = np.rint(uv).astype(int)
        valid = debug.get('candidate_valid', [False]*6)[i]
        color = (60,220,60) if valid else (40,40,230)
        cv2.circle(out, (u,v), 4, color, -1)
        cv2.putText(out, f'P{i}', (u+5,v-5), cv2.FONT_HERSHEY_SIMPLEX, .4, color, 1)
    if 'selected_uv' in debug:
        u, v = np.rint(debug['selected_uv']).astype(int)
        cv2.drawMarker(out, (u,v), (255,255,255), cv2.MARKER_CROSS, 13, 2)
    return out


class FailureCapture:
    """At most 12 rejected frames per node run, at most one per second.

    No capture by default. Debug only: no output participates in control.
    A new private directory per run prevents overwriting earlier experiments.
    """
    def __init__(self):
        self.root = os.environ.get('WORK_HAND_DEBUG_DIR', '')
        self.directory = None
        self.count = 0
        self.last = -float('inf')

    def save(self, frame, palm, center, pose, xy, transform, limits, reason, debug):
        now = time.monotonic()
        if not self.root or self.count >= 12 or now-self.last < 1.:
            return
        self.last = now
        if self.directory is None:
            root = Path(self.root).expanduser()
            root.mkdir(parents=True, exist_ok=True)
            self.directory = Path(tempfile.mkdtemp(prefix='handoff-', dir=root))
        self.count += 1
        masks = {key: debug[key] for key in ('tool','ring','blocked','clean','valid','foreground','missing','core','ring_blocked','ring_recovered','candidates','candidate_valid','selected_uv','alternate_xyz') if key in debug}
        stamp = getattr(getattr(frame, 'header', None), 'stamp', None)
        stamp_ns = getattr(stamp, 'sec', 0)*1_000_000_000 + getattr(stamp, 'nanosec', 0)
        np.savez(self.directory / f'{self.count:02d}.npz', rgb_bgr=frame.color,
                 depth=frame.depth, depth_scale_m=frame.depth_scale_m, K=frame.K,
                 palm=palm, center=center, pose=pose, xy=xy, transform=transform,
                 limits=limits, reason=reason, stamp_ns=stamp_ns, **masks)
