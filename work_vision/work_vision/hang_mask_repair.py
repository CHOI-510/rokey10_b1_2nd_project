"""Conservative, non-mutating Hang mask repair. All limits are native-image pixels.
Experimental: validate on recorded frames before enabling automatic motion.
"""
import cv2
import numpy as np
from .hang_geometry import HangMeasurementError
from .hang_masks import ring_center, pin_tip

MAX_RING_NOISE_PX = 50
MAX_RING_NOISE_RATIO = .005
MAX_PIN_NOISE_PX = 4
MAX_PIN_NOISE_RATIO = .02
PIN_RING_BOUNDARY_PX = 5  # trial native-image pixels, not measured material thickness
KERNELS = (3, 5)
MAX_ADDED_RATIO = .05
MAX_CENTER_SHIFT = 2.


def components(mask):
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    areas = stats[1:, cv2.CC_STAT_AREA].astype(int)
    order = np.argsort(-areas, kind='stable')
    return labels, [int(i)+1 for i in order], [int(areas[i]) for i in order]


def describe(mask):
    _, _, areas = components(np.asarray(mask, dtype=bool))
    return f'components={len(areas)} areas={areas} dominant={areas[0]/sum(areas):.3f}' if areas else 'components=0 areas=[]'


def repair_mask(mask, other, name, args, *, enabled=True, log=lambda _: None):
    """Return (mask, reference pixel, mode). Never invent a Pin tip.
    Ring B/C repair requires a valid stable reference on the original major component.
    Pin B/C repair requires an observed, unchanged upper tip and a narrow internal gap.
    Filled Ring masks do not prove physical occlusion; C is only overlap evidence.
    """
    m = np.asarray(mask, dtype=bool).copy()
    other = np.asarray(other, dtype=bool)
    if name not in ('ring', 'pin') or m.ndim != 2 or other.shape != m.shape:
        raise HangMeasurementError(f'{name}: invalid repair input')
    fn = ring_center if name == 'ring' else pin_tip
    def reject(reason):
        raise HangMeasurementError(f'{name}: {reason}')
    def reference(x):
        try:
            return fn(x, *args)
        except HangMeasurementError as e:
            reject(str(e))
    labels, ids, areas = components(m)
    log(f'{name} original {describe(m)}')
    if not areas:
        reject('empty mask')
    def pin_visible(uv):
        x, y = map(int, np.rint(uv))
        # The filled Ring interior is not evidence of physical occlusion.
        # Experimental boundary proxy: validate material thickness on real frames.
        if not m[y,x]:
            reject('pin tip not present in original mask')
        y0,y1=max(0,y-8),min(m.shape[0],y+2)
        x0,x1=max(0,x-2),min(m.shape[1],x+3)
        region = other[y0:y1,x0:x1]
        if region.any():
            dist = cv2.distanceTransform(np.pad(other.astype(np.uint8), 1),
                                         cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[1:-1, 1:-1]
            boundary = region & (dist[y0:y1,x0:x1] <= PIN_RING_BOUNDARY_PX)
            log(f'pin overlap | filled={int(region.sum())} boundary={int(boundary.sum())} '
                f'boundary_width={PIN_RING_BOUNDARY_PX}px')
            if boundary.any():
                reject('pin tip near estimated ring boundary')
    if len(areas) == 1 or not enabled:
        uv = reference(m)
        if name == 'pin' and enabled:
            pin_visible(uv)
        log(f'{name} mode=NONE uv={uv.tolist()}')
        return m, uv, 'NONE'
    total = sum(areas)
    major = labels == ids[0]
    # A: class-specific tiny islands; never discard a potential upper Pin tip.
    max_noise_px = MAX_RING_NOISE_PX if name == 'ring' else MAX_PIN_NOISE_PX
    max_noise_ratio = MAX_RING_NOISE_RATIO if name == 'ring' else MAX_PIN_NOISE_RATIO
    noise_px = max(areas[1:])
    noise_ratio = sum(areas[1:])/total
    eligible = (noise_px <= max_noise_px and noise_ratio <= max_noise_ratio)
    log(f'{name} Case A | 최대 분리 성분 {noise_px}/{max_noise_px}px | '
        f'전체 노이즈 {noise_ratio:.4%}/{max_noise_ratio:.4%} | '
        f'면적 조건 {"통과" if eligible else "실패"}')
    if eligible:
        uv = reference(major)
        removed = m & ~major
        if name == 'pin':
            if np.nonzero(removed)[0].min() <= int(uv[1])+max(2,int(args[2])):
                reject('noise candidate near observed pin tip')
            pin_visible(uv)
        else:
            # Protect the estimated opening, not the entire bounding box.
            dist = cv2.distanceTransform(np.pad(major.astype(np.uint8), 1),
                                         cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[1:-1, 1:-1]
            x, y = map(int, np.rint(uv))
            radius = float(dist[y, x])
            ry, rx = np.nonzero(removed)
            nearest = float(np.min(np.hypot(rx-x, ry-y)))
            log(f'{name} Case A | 분리 성분 최소 거리 {nearest:.2f}px | 보호 반경 {radius+2:.2f}px')
            if nearest <= radius + 2:
                reject('noise candidate near estimated ring opening')
        log(f'{name} mode=A removed={sum(areas[1:])} uv={uv.tolist()}')
        return major, uv, 'A'
    # B/C: a single narrow break between two components only. No long-gap bridge.
    if len(areas) != 2:
        reject('multiple substantial fragments')
    if name == 'ring':
        # A ring split through its opening cannot be recovered reliably.
        baseline = reference(major)
    else:
        # Upper component must independently contain a supported tip.
        upper = min(ids, key=lambda i: int(np.nonzero(labels==i)[0].min()))
        upper_mask = labels == upper
        baseline = reference(upper_mask)
        pin_visible(baseline)
        # Require vertically ordered, horizontally overlapping fragments.
        y1,x1=np.nonzero(upper_mask); y2,x2=np.nonzero(m & ~upper_mask)
        if y1.max() >= y2.min() or max(x1.min(),x2.min()) > min(x1.max(),x2.max()):
            reject('pin fragments not aligned in vertical order')
        if y2.min()-y1.max()-1 > 3:
            reject('pin gap exceeds 3 px')
    for size in KERNELS:
        kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(size,size))
        closed=cv2.morphologyEx(m.astype(np.uint8),cv2.MORPH_CLOSE,kernel)>0
        candidate=m|closed  # original pixels are never removed by closing
        added=candidate & ~m
        if not added.any() or int(added.sum())/total > MAX_ADDED_RATIO:
            continue
        if len(components(candidate)[2]) != 1:
            continue
        try:
            uv = reference(candidate)
        except HangMeasurementError:
            continue
        if name == 'pin':
            # Exact preservation of the observed tip, and no bridge in its top band.
            if not np.array_equal(uv,baseline) or np.nonzero(added)[0].min() <= int(baseline[1])+max(2,int(args[2])):
                continue
            pin_visible(uv)
        else:
            if np.linalg.norm(uv-baseline)>MAX_CENTER_SHIFT:
                continue
            # A bridge near the estimated opening is unsafe. Preserve its support.
            dist=cv2.distanceTransform(np.pad(major.astype(np.uint8),1),cv2.DIST_L2,cv2.DIST_MASK_PRECISE)[1:-1,1:-1]
            x,y=map(int,np.rint(baseline)); radius=float(dist[y,x])
            yy,xx=np.nonzero(added)
            if np.min(np.hypot(xx-x,yy-y)) <= radius+2:
                continue
            # A reconstructed point must stay within the observed major component.
            x,y=map(int,np.rint(uv))
            if not major[y,x]:
                continue
        mode='C' if (added & other).any() else 'B'
        log(f'{name} mode={mode} kernel={size} added={int(added.sum())} uv={uv.tolist()} overlap={int((added & other).sum())}')
        return candidate, uv, mode
    reject('fragmented mask: bounded repair rejected')
