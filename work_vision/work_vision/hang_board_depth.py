"""Dynamic pin-neighborhood board measurement; no fixed distance or manual ROI."""
import cv2
import numpy as np
from .hang_geometry import array, HangCalibrationError, HangMeasurementError


class BoardDepthError(HangMeasurementError):
    pass


def exclusion_mask(detections, shape, cfg):
    from .hang_analyzer import integer
    margin = integer(cfg,'mask_margin_px',0,50)
    blocked = np.zeros(shape,np.uint8)
    for d in detections:
        m = np.asarray(d.mask)
        if m.shape != shape or m.dtype != bool:
            raise HangMeasurementError('invalid detection mask')
        blocked |= m.astype(np.uint8)
    if margin:
        blocked = cv2.dilate(blocked,np.ones((2*margin+1,2*margin+1),np.uint8))
    return blocked


def measure_board(depth, scale_m, shape, K, T, detections, pin_mask, cfg, *, log=lambda _: None, excluded=None, expected_offset=None):
    from .hang_analyzer import number, integer
    z = np.asarray(depth)
    try:
        scale = float(scale_m)*1000
    except (TypeError, ValueError) as e:
        raise BoardDepthError('invalid depth scale') from e
    if z.shape != shape or not np.issubdtype(z.dtype,np.number) or not np.isfinite(scale) or scale <= 0:
        raise BoardDepthError('invalid aligned depth or scale')
    h,w = shape
    # Candidate area follows the selected pin, clipped to the actual image.
    margin_bbox = integer(cfg,'bbox_margin_px',1,max(shape))
    ys,xs = np.nonzero(pin_mask)
    if not xs.size:
        raise BoardDepthError('empty pin mask')
    x0=max(0,int(xs.min())-margin_bbox); x1=min(w,int(xs.max())+1+margin_bbox)
    y0=max(0,int(ys.min())-margin_bbox); y1=min(h,int(ys.max())+1+margin_bbox)
    n = array(cfg.get('normal_base'), (3,), 'board.normal_base').copy()
    if np.linalg.norm(n)<1e-9:
        raise HangCalibrationError('invalid board normal')
    n /= np.linalg.norm(n)
    if n @ T[:3,2] <= .1:
        raise HangCalibrationError('board normal must point away from camera')
    stride = integer(cfg,'stride_px',1,32)
    blocked = exclusion_mask(detections, shape, cfg) if excluded is None else excluded
    yy,xx = np.mgrid[y0:y1:stride,x0:x1:stride]
    eligible = blocked[yy,xx]==0
    zz = z[yy,xx].astype(float)*scale
    good = eligible & np.isfinite(zz) & (zz>0)
    count = int(good.sum())
    log(f"DEPTH roi={[x0,y0,x1,y1]} stride={stride} eligible={int(eligible.sum())} valid={count} ratio={count/max(1,int(eligible.sum())):.3f}")
    min_samples = integer(cfg,'min_samples',3,h*w)
    if count < min_samples or count/max(1,int(eligible.sum())) < number(cfg,'min_valid_ratio',.01,1):
        raise BoardDepthError('insufficient board depth samples')
    u,v,d = xx[good],yy[good],zz[good]
    k = array(K,(3,3),'CameraInfo.K')
    if k[0,0]<=0 or k[1,1]<=0 or not np.allclose(k[2],[0,0,1]):
        raise HangCalibrationError('invalid camera intrinsics')
    try:
        rays = np.linalg.solve(k,np.vstack([u,v,np.ones(count)]))
    except np.linalg.LinAlgError as e:
        raise HangCalibrationError('singular camera intrinsics') from e
    points = T[:3,:3] @ (rays*d) + T[:3,3,None]
    values = n @ points
    if not np.isfinite(values).all():
        raise BoardDepthError('nonfinite board coordinates')
    # Histogram peak search without allocating bins across arbitrary depth range.
    # Two adjacent bins accommodate a plane straddling a bin boundary.
    width = number(cfg,'histogram_bin_mm',.001,1000)
    bins = np.floor(values/width)
    unique, counts = np.unique(bins,return_counts=True)
    occupancy = dict(zip(unique,counts))
    starts = set(unique) | {b-1 for b in unique}
    ranked = sorted(starts,key=lambda b:(-(occupancy.get(b,0)+occupancy.get(b+1,0)),b))
    best = ranked[0]
    best_count = occupancy.get(best,0)+occupancy.get(best+1,0)
    log(f"DEPTH_HIST bins={len(unique)} selected=[{best*width:.2f},{(best+2)*width:.2f}) support={best_count}/{count} ratio={best_count/count:.3f}")
    if best_count < min_samples or best_count/count < number(cfg,'min_plane_ratio',.5,1):
        raise BoardDepthError('no dominant board plane')
    # Reject similarly supported disjoint peaks rather than picking a wrong surface.
    if any(abs(b-best)>=2 and occupancy.get(b,0)+occupancy.get(b+1,0) >= .8*best_count for b in ranked[1:]):
        raise BoardDepthError('ambiguous board planes')
    inliers = (bins>=best)&(bins<=best+1)
    span = number(cfg,'min_span_px',1,max(shape))
    if np.ptp(u[inliers])<span or np.ptp(v[inliers])<span:
        raise BoardDepthError('insufficient spatial support on board')
    p10,med,p90 = np.percentile(values[inliers],[10,50,90])
    log(f"DEPTH_PLANE p10={p10:.2f} median={med:.2f} p90={p90:.2f} spread={p90-p10:.2f}mm span_px={[int(np.ptp(u[inliers])),int(np.ptp(v[inliers]))]}")
    if p90-p10 > number(cfg,'max_spread_mm',.001,1000):
        raise BoardDepthError('board surface depth inconsistent')
    if expected_offset is not None:
        error = float(abs(med - expected_offset))
        log(f'DEPTH_REFERENCE expected={expected_offset:.2f}mm measured={med:.2f}mm error={error:.2f}mm')
        if cfg.get('reference_tolerance_mm') is not None:
            limit = number(cfg, 'reference_tolerance_mm', .001, 1000)
            if error > limit:
                raise BoardDepthError('board plane outside calibrated reference')
    # This is a dominant plane hypothesis, not semantic board recognition.
    return n*med,n
