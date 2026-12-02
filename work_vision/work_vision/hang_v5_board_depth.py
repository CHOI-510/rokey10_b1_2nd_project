# STATUS: PARTIAL | 비전 | 실기 검증 및 통합 승인 필요
"""Fit visible board in aligned optical RGB-D, then offset toward camera (mm)."""
import numpy as np
import cv2
from .hang_v5_geometry import array, HangCalibrationError, HangMeasurementError, optical_rays


class BoardDepthError(HangMeasurementError):
    """No reliable board plane in the current aligned depth image."""

def fit_board(depth_mm, K, detections, cfg, shape, distortion=(), distortion_model=""):
    if depth_mm is None or np.shape(depth_mm) != shape:
        raise BoardDepthError('aligned board depth missing')
    if not isinstance(cfg, dict):
        raise HangCalibrationError('board_plane missing')
    def val(key, lo, hi):
        try: v = float(cfg[key])
        except (KeyError, TypeError, ValueError) as e: raise HangCalibrationError('board_plane.'+key) from e
        if not np.isfinite(v) or not lo <= v <= hi: raise HangCalibrationError('board_plane.'+key)
        return v
    h,w=shape
    rois=cfg.get('rois_px')
    # ROI 생략 시 영상 전체에서 격자 표본을 얻는다. 선택적 ROI는 유지.
    if rois is not None and (not isinstance(rois,list) or not rois):
        raise HangCalibrationError('board_plane.rois_px invalid')
    region=np.ones(shape,bool) if rois is None else np.zeros(shape,bool)
    for roi in rois or []:
        a=array(roi,(4,),'board ROI'); x0,y0,x1,y1=a.astype(int)
        if not np.array_equal(a,a.astype(int)) or not (0<=x0<x1<=w and 0<=y0<y1<=h): raise HangCalibrationError('invalid board ROI')
        region[y0:y1,x0:x1]=True
    blocked=np.zeros(shape,np.uint8)
    for d in detections:
        if d.mask.shape!=shape: raise BoardDepthError('mask shape mismatch')
        blocked |= d.mask.astype(np.uint8)
    blocked=cv2.dilate(blocked,np.ones((9,9),np.uint8)).astype(bool)
    z=np.asarray(depth_mm,float)
    low,high=array(cfg.get('depth_range_mm'),(2,),'board depth range')
    if not 0<low<high: raise HangCalibrationError('invalid board depth range')
    threshold=val('ransac_threshold_mm',.01,100)
    ratio=val('min_inlier_ratio',.5,1)
    minimum_value=val('min_valid_points',3,h*w)
    if not minimum_value.is_integer(): raise HangCalibrationError('board_plane.min_valid_points must be integer')
    minimum=int(minimum_value)
    span=val('min_span_mm',1,10000)
    normal_cos=val('min_facing_cos',.01,1)
    valid = region & ~blocked & np.isfinite(z) & (z>=low) & (z<=high)
    # 20 x 16 격자에서 각 중심 주변 5x5 패치를 측정.
    # 유효 깊이의 중앙값 주변에 충분한 지지가 있을 때 실제 픽셀 하나를 선택한다.
    # 배경 경계나 깊이 혼합 패치는 가능한 한 제거하고, RANSAC으로 남은 이상치를 처리한다.
    y, x = sample_depth_pixels(z, valid, cfg, threshold)
    if len(x)<minimum: raise BoardDepthError('insufficient distributed board depth samples')
    rays = optical_rays(np.c_[x, y], K, distortion, distortion_model)
    pts = rays * z[y,x,None]
    rng=np.random.default_rng(42)
    sample=pts
    best=None; score=0
    for _ in range(120):
        a,b,c=sample[rng.choice(len(sample),3,replace=False)]
        n=np.cross(b-a,c-a); norm=np.linalg.norm(n)
        if norm<1e-8: continue
        n/=norm
        if abs(n[2])<normal_cos: continue
        mask=np.abs(np.sum((sample-a)*n,axis=1))<=threshold
        if mask.sum()>score: best=(a,n); score=mask.sum()
    if best is None: raise BoardDepthError('board plane not found')
    a,n=best
    for _ in range(2):
        mask=np.abs(np.sum((pts-a)*n,axis=1))<=threshold
        if mask.sum()<minimum or mask.mean()<ratio: raise BoardDepthError('board plane support too low')
        selected=pts[mask]; a=selected.mean(axis=0)
        _,_,vh=np.linalg.svd((selected-a).T @ (selected-a)); n=vh[-1]
    mask=np.abs(np.sum((pts-a)*n,axis=1))<=threshold
    if mask.sum()<minimum or mask.mean()<ratio: raise BoardDepthError('refined plane support too low')
    selected=pts[mask]; local=(selected-a)@vh[:2].T
    if min(np.ptp(local,axis=0))<span: raise BoardDepthError('board plane coverage too small')
    if abs(n[2])<normal_cos: raise BoardDepthError('board plane angle invalid')
    # 한 구석의 작은 배경만 평면으로 선택되는 것을 막기 위한 분산 검사.
    # 선택된 inlier가 영상의 서로 다른 위치에 분포해야 한다.
    if np.ptp(x[mask]) < .15*w or np.ptp(y[mask]) < .15*h:
        raise BoardDepthError('board samples not distributed across image')
    if n@a>0: n=-n
    return a,n


def sample_depth_pixels(z, valid, cfg, threshold):
    """한 RGB-D 프레임에서 공간적으로 분산된 최대 rows*cols 개 실제 픽셀 선택."""
    h, w = z.shape
    def positive_int(key, default, upper):
        try:
            value = float(cfg.get(key, default))
        except (TypeError, ValueError) as exc:
            raise HangCalibrationError('board_plane.'+key) from exc
        if not np.isfinite(value) or not value.is_integer() or not 1 <= value <= upper:
            raise HangCalibrationError('board_plane.'+key)
        return int(value)
    rows = positive_int('sample_rows', 16, h)
    cols = positive_int('sample_cols', 20, w)
    radius = positive_int('sample_radius_px', 2, 10)
    ys = ((np.arange(rows)+.5)*h/rows).astype(int)
    xs = ((np.arange(cols)+.5)*w/cols).astype(int)
    out_y, out_x = [], []
    for cy in ys:
        for cx in xs:
            y0,y1=max(0,cy-radius),min(h,cy+radius+1)
            x0,x1=max(0,cx-radius),min(w,cx+radius+1)
            patch = valid[y0:y1,x0:x1]
            py,px=np.nonzero(patch)
            # 마스크/결측이 많은 위치는 표본을 생성하지 않는다.
            if len(px)<max(3, int(np.ceil(.6*patch.size))):
                continue
            values=z[py+y0,px+x0]
            median=np.median(values)
            close=np.abs(values-median)<=max(2*threshold, 8.)
            if close.sum()<max(3,int(np.ceil(.6*patch.size))):
                continue
            # 중앙값에 가까운 실제 depth 픽셀; 같은 값이면 패치 중심 우선.
            indices=np.flatnonzero(close)
            order=np.lexsort(((py[indices]+y0-cy)**2+(px[indices]+x0-cx)**2,
                              np.abs(values[indices]-median)))
            i=indices[order[0]]
            out_y.append(py[i]+y0); out_x.append(px[i]+x0)
    return np.asarray(out_y,dtype=int), np.asarray(out_x,dtype=int)
