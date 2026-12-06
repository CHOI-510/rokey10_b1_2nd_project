"""Conservative, non-mutating Hang mask repair. All limits are native-image pixels.
Experimental: validate on recorded frames before enabling automatic motion.
"""
import cv2
import numpy as np
from .hang_geometry import HangMeasurementError
from .hang_masks import components, noise_size, ring_center, pin_tip

PIN_RING_BOUNDARY_PX = 5  # trial native-image pixels, not measured material thickness
KERNELS = (3, 5)
MAX_ADDED_RATIO = .05
MAX_CENTER_SHIFT = 2.
RING_MIN_MAJOR_RATIO = .90  # trial; repair only, not ROI selection



def ring_edge_distances(mask):
    return cv2.distanceTransform(np.pad(mask.astype(np.uint8), 1),
                                 cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[1:-1, 1:-1]


def repair_mask(mask, other, name, args, *, enabled=True, log=lambda _: None, other_rim=None):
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
    def reference(x, *, known_single=True):
        try:
            return fn(x, *args, known_single=known_single)
        except HangMeasurementError as e:
            reject(str(e))
    labels, ids, areas = components(m)
    log(f'{name} original components={len(areas)} areas={areas}')
    if not areas:
        reject('empty mask')
    def pin_visible(uv):
        x, y = map(int, np.rint(uv))
        # The filled Ring interior is not evidence of physical occlusion.
        # Experimental boundary proxy: validate material thickness on real frames.
        if not m[y,x]:
            reject('pin tip not present in original mask')
        # Check the observed tip itself against the silhouette rim. A nearby
        # rim pixel alone does not establish that this endpoint is covered.
        if other[y, x]:
            dist = ring_edge_distances(other) if other_rim is None else other_rim
            distance = float(dist[y, x])
            log(f'pin overlap | tip_distance_to_ring_edge={distance:.2f}px')
            if distance <= PIN_RING_BOUNDARY_PX:
                reject('pin tip near estimated ring boundary')
    if len(areas) == 1 or not enabled:
        uv = reference(m, known_single=len(areas) == 1)
        if name == 'pin' and enabled:
            pin_visible(uv)
        log(f'{name} mode=NONE uv={uv.tolist()}')
        return m, uv, 'NONE'
    total = sum(areas)
    major = labels == ids[0]
    # A: Ring uses relative dominance; Pin keeps its strict existing limits.
    if name == 'ring':
        major_ratio = areas[0] / total
        eligible = major_ratio >= RING_MIN_MAJOR_RATIO
        log(f'{name} Case A | 주 연결 성분 {major_ratio:.4%}/{RING_MIN_MAJOR_RATIO:.4%} | '
            f'분리 면적 {total - areas[0]}px | 전체 노이즈 {(total - areas[0]) / total:.4%} | '
            f'면적 조건 {"통과" if eligible else "실패"}')
    else:
        eligible, noise_px, max_noise_px, noise_ratio, max_noise_ratio = noise_size(areas, name)
        log(f'{name} Case A | 최대 분리 성분 {noise_px}/{max_noise_px}px | '
            f'전체 노이즈 {noise_ratio:.4%}/{max_noise_ratio:.4%} | '
            f'면적 조건 {"통과" if eligible else "실패"}')
    if eligible:
        uv = reference(major)
        removed = m & ~major
        if name == 'pin':
            ry, rx = np.nonzero(removed)
            yy, xx = np.nonzero(major)
            top = yy <= int(uv[1]) + max(2, int(args[2]))
            if np.any((ry <= int(uv[1]) + max(2, int(args[2])))
                      & (rx >= xx[top].min() - 2) & (rx <= xx[top].max() + 2)):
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
        added_count = int(added.sum())
        added_ratio = added_count / total
        if not added_count or added_ratio > MAX_ADDED_RATIO:
            log(f'{name} Case B/C | kernel={size} | reject: added={added_count}px ratio={added_ratio:.4%}')
            continue
        component_count = len(components(candidate)[2])
        if component_count != 1:
            log(f'{name} Case B/C | kernel={size} | reject: components={component_count}')
            continue
        try:
            uv = reference(candidate)
        except HangMeasurementError as e:
            log(f'{name} Case B/C | kernel={size} | reject: {e}')
            continue
        if name == 'pin':
            # Exact preservation of the observed tip, and no bridge in its top band.
            if not np.array_equal(uv,baseline) or np.nonzero(added)[0].min() <= int(baseline[1])+max(2,int(args[2])):
                continue
            pin_visible(uv)
        else:
            shift = float(np.linalg.norm(uv-baseline))
            if shift > MAX_CENTER_SHIFT:
                log(f'{name} Case B/C | kernel={size} | reject: center shift={shift:.2f}px')
                continue
            # A bridge near the estimated opening is unsafe. Preserve its support.
            dist=cv2.distanceTransform(np.pad(major.astype(np.uint8),1),cv2.DIST_L2,cv2.DIST_MASK_PRECISE)[1:-1,1:-1]
            x,y=map(int,np.rint(baseline)); radius=float(dist[y,x])
            yy,xx=np.nonzero(added)
            if np.min(np.hypot(xx-x,yy-y)) <= radius+2:
                log(f'{name} Case B/C | kernel={size} | reject: opening protection')
                continue
            # A reconstructed point must stay within the observed major component.
            x,y=map(int,np.rint(uv))
            if not major[y,x]:
                log(f'{name} Case B/C | kernel={size} | reject: center outside major component')
                continue
        mode='C' if (added & other).any() else 'B'
        log(f'{name} mode={mode} kernel={size} added={int(added.sum())} uv={uv.tolist()} overlap={int((added & other).sum())}')
        return candidate, uv, mode
    reject('fragmented mask: bounded repair rejected')
