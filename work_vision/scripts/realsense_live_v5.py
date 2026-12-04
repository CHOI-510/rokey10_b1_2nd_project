#!/usr/bin/env python3
"""Live diagnostic viewer. No ROS node, robot connection or motion commands."""
import argparse
import json
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import cv2
import numpy as np
import yaml
from work_vision.detector_template import Detector
from work_vision.geometry import DepthGeometry
from work_vision.rgbd_grasp import inspect_rgbd
from work_vision.rgbd_overlap import base_height_map
from work_vision.area_overlap import AreaSettings

ALGORITHM_VERSION = 'V6.0-area-first'

COLORS={'CLEAR':(60,220,60),'UPPER':(255,150,0),'UNKNOWN':(0,220,255),'BLOCKED':(0,0,255)}
WINDOW='RealSense live V6.0 - diagnostic only'

def fit_plane(depth,K,scale,roi):
    x,y,w,h=map(int,roi)
    if w<20 or h<20: raise ValueError('Select a larger empty table ROI')
    v,u=np.mgrid[y:y+h:2,x:x+w:2]; z=depth[v,u].astype(float)*scale*1000
    good=np.isfinite(z)&(z>0)
    if good.sum()<100 or good.mean()<.6: raise ValueError('Insufficient valid table depth')
    z=z[good]; u=u[good]; v=v[good]
    pts=np.column_stack(((u-K[0,2])*z/K[0,0],(v-K[1,2])*z/K[1,1],z))
    rng=np.random.default_rng(42); best=None
    for _ in range(100):
        a,b,c=pts[rng.choice(len(pts),3,replace=False)]; n=np.cross(b-a,c-a); norm=np.linalg.norm(n)
        if norm<1e-8: continue
        n/=norm; inside=np.abs((pts-a)@n)<=3
        if best is None or inside.sum()>best.sum(): best=inside
    if best is None or best.mean()<.8: raise ValueError('ROI is not a clean plane (need 80% inliers)')
    p=pts[best]; center=p.mean(axis=0); _,_,vh=np.linalg.svd(p-center,full_matrices=False); n=vh[-1]
    if n[2]>0:n=-n
    if n[2]>-.85: raise ValueError('Camera must face approximately down toward table')
    residual=np.abs((p-center)@n)
    if np.percentile(residual,90)>3:raise ValueError('Unstable table plane')
    ex=np.array([1.,0.,0.]); ex-=n*(ex@n); ex/=np.linalg.norm(ex); ey=np.cross(n,ex)
    T=np.eye(4); T[:3,:3]=np.stack([ex,ey,n]); T[:3,3]=-T[:3,:3]@center
    return T, float(best.mean()),float(np.percentile(residual,90))

def rectify_maps(rs,intr,K):
    coeff=np.array(intr.coeffs,dtype=float)
    if np.max(np.abs(coeff))<1e-6 or intr.model==rs.distortion.none:return None
    if intr.model==rs.distortion.brown_conrady:
        return cv2.initUndistortRectifyMap(K,coeff,None,K,(intr.width,intr.height),cv2.CV_32FC1)
    if intr.model==rs.distortion.modified_brown_conrady:
        # SDK forward projection maps each rectified ray to its distorted pixel.
        uv=np.array([rs.rs2_project_point_to_pixel(intr,[(u-intr.ppx)/intr.fx,(v-intr.ppy)/intr.fy,1.]) for v in range(intr.height) for u in range(intr.width)],dtype=np.float32).reshape(intr.height,intr.width,2)
        return uv[:,:,0].copy(),uv[:,:,1].copy()
    raise ValueError(f'Unsupported color distortion {intr.model}; use rectified stream')

def paint(color,depth,scale,results,table_z,mode,fps,status,zmap=None):
    canvas=color.copy(); records=[]
    for c in results:
        d=c.detection; col=COLORS[c.state]; mask=d.mask.astype(np.uint8); on=mask.astype(bool)
        canvas[on]=(canvas[on]*.72+np.array(col)*.28).astype(np.uint8)
        contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE); cv2.drawContours(canvas,contours,-1,col,1)
        x,y,w,h=cv2.boundingRect(mask)
        if w and h: cv2.rectangle(canvas,(x,y),(x+w-1,y+h-1),col,1)
        loss=c.area_stats.get('loss_fraction'); loss_text='--' if loss is None else f'{loss:.0%}'
        cv2.putText(canvas,f'{c.rank} {d.class_id} {c.state} loss={loss_text}',(x,max(35,y-5)),0,.45,col,1,cv2.LINE_AA)
        if c.grasp_pixel is not None and c.axis_pixel is not None:
            uv=np.array(c.grasp_pixel); axis=np.array(c.axis_pixel); pt=lambda q:tuple(np.rint(q).astype(int)); cv2.circle(canvas,pt(uv),5,(0,0,255) if c.grasp_valid else (0,220,255),2); cv2.arrowedLine(canvas,pt(uv),pt(uv+axis*30),col,2)
            if c.surface_xyz_mm is not None:
                height=c.surface_xyz_mm[2]-table_z; cv2.putText(canvas,f'H={height:.1f}mm',(x,min(canvas.shape[0]-8,y+h+14)),0,.45,col,1,cv2.LINE_AA)
        rec={k:v for k,v in vars(c).items() if k!='detection'}; rec.update(mask_clear=c.bbox_clear,mask_clearance_px=c.bbox_clearance_px,mask_reason=c.bbox_reason,mask_blockers=c.bbox_blockers,class_id=d.class_id,confidence=float(d.confidence),height_mm=None if c.surface_xyz_mm is None else c.surface_xyz_mm[2]-table_z,visible_height_mm=None if c.visible_z_mm is None else c.visible_z_mm-table_z); records.append(rec)
    # Stable height palette after calibration; before calibration use actual distance.
    if zmap is not None:
        values=zmap-table_z; good=np.isfinite(values); gray=np.zeros(depth.shape,np.uint8); gray[good]=np.clip((values[good]+5)/85*255,0,255).astype(np.uint8); label='Height -5..80 mm'
    else:
        values=depth.astype(float)*scale*1000; good=values>0; gray=np.clip((values-150)/650*255,0,255).astype(np.uint8); label='Depth 150..800 mm'
    heat=cv2.applyColorMap(gray,cv2.COLORMAP_JET); heat[~good]=0
    cv2.putText(heat,label,(10,22),0,.55,(255,255,255),1,cv2.LINE_AA)
    panel=np.zeros((max(105,25+34*len(records)),canvas.shape[1]*2,3),np.uint8)
    cv2.putText(panel,f'{mode} | {fps:.1f} analysis FPS | {status}',(8,18),0,.48,(255,255,255),1,cv2.LINE_AA)
    for i,r in enumerate(records):
        a=r['area_stats']; loss=a.get('loss_fraction'); loss_txt='--' if loss is None else f'{loss:.1%}'
        txt=f"#{r['rank']} {r['class_id']} {r['state']} parts={a.get('grouped_fragment_count',1)} area={a.get('area_px')} loss={loss_txt} grasp={'OK' if r['grasp_valid'] else 'NO'} mask={'OK' if r['mask_clear'] else ('SKIP' if r['mask_reason']=='not_checked' else 'NO')} return={'YES' if r['return_allowed'] else 'NO'}"
        why=f"  area={a.get('reason')} | grasp={r['reason'] or '-'} | mask={r['mask_reason']} | return={r['return_reason'] or 'OK'}"
        cv2.putText(panel,txt[:155],(8,37+i*34),0,.43,COLORS[r['state']],1,cv2.LINE_AA)
        cv2.putText(panel,why[:175],(8,52+i*34),0,.38,COLORS[r['state']],1,cv2.LINE_AA)
    return np.vstack([np.hstack([canvas,heat]),panel]),records

def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('--model',required=True); ap.add_argument('--config',default='work_bringup/config/cameras.yaml'); ap.add_argument('--device',default='0'); ap.add_argument('--serial'); ap.add_argument('--posx',nargs=6,type=float); ap.add_argument('--out',default='results/live_v5'); ap.add_argument('--every',type=int,default=1); ap.add_argument('--fps',type=int,default=15,choices=(15,30)); a=ap.parse_args()
    if a.every<1:ap.error('--every must be >= 1')
    import pyrealsense2 as rs
    from work_common.geometry import posx_to_matrix
    path=Path(a.config); cfg=yaml.safe_load(path.read_text()); depth_cfg=AreaSettings(**((cfg.get('table_overlap') or {}).get('settings') or {})); table_z=0.; geo=None; pos=[0.]*6; mode='TABLE LOCAL (not BASE)'; T=None
    if a.posx is not None:
        if not np.isfinite(a.posx).all():ap.error('invalid pose')
        he=yaml.safe_load((path.parent/cfg['cameras']['robot_view']['hand_eye']).read_text())['T_tcp_cam']; geo=DepthGeometry(he); pos=a.posx; T=posx_to_matrix(pos)@geo.T_tcp_cam; table_z=float(cfg['cameras']['top_view']['table_z_mm']); mode='BASE diagnostic'
    detector=Detector(a.model,cfg['min_confidence'],device=int(a.device) if a.device.isdigit() else a.device,retina_masks=True)
    pipe=rs.pipeline(); conf=rs.config()
    if a.serial: conf.enable_device(a.serial)
    conf.enable_stream(rs.stream.color,640,480,rs.format.bgr8,a.fps); conf.enable_stream(rs.stream.depth,640,480,rs.format.z16,a.fps)
    profile=pipe.start(conf)
    try:
        scale=profile.get_device().first_depth_sensor().get_depth_scale(); align=rs.align(rs.stream.color); cv2.namedWindow(WINDOW,cv2.WINDOW_NORMAL)
        for _ in range(30):pipe.wait_for_frames()
        paused=False; frame_id=0; display=None; snapshot=None; maps=None; K=None; status='R: select empty table ROI' if geo is None else 'Ready'; fps=0.
        while True:
            if not paused or display is None:
                fs=align.process(pipe.wait_for_frames()); cf=fs.get_color_frame(); df=fs.get_depth_frame()
                if not cf or not df:continue
                color=np.asanyarray(cf.get_data()).copy(); depth=np.asanyarray(df.get_data()).copy()
                if K is None:
                    intr=cf.profile.as_video_stream_profile().intrinsics; K=np.array([[intr.fx,0,intr.ppx],[0,intr.fy,intr.ppy],[0,0,1.]]) ; maps=rectify_maps(rs,intr,K)
                if maps is not None:
                    color=cv2.remap(color,*maps,cv2.INTER_LINEAR); depth=cv2.remap(depth,*maps,cv2.INTER_NEAREST)
                frame_id+=1
                if frame_id%a.every==0 or display is None:
                    start=time.perf_counter(); results=[]; evidence=[]; zmap=None; detections=[]
                    if geo is not None:
                        try:
                            frame=SimpleNamespace(color=color,depth=depth,K=K,depth_scale_m=scale,capture_posx=pos)
                            detections=[d for d in detector.run(color) if d.class_id in cfg['tools']]
                            results,rel=inspect_rgbd(detections,frame,geo,cfg['tools'],table_z,cfg=depth_cfg)
                            ids={id(c.detection):c.rank for c in results}; evidence=[dict(e,i=ids[e['i']],j=ids[e['j']]) for e in rel.evidence]; zmap=base_height_map(depth,K,scale,T); status='S save | Space pause | Q quit'
                        except ValueError as e:status=str(e); results=[]; evidence=[]
                    else: status='R: select EMPTY table ROI before detection'
                    fps=1/max(time.perf_counter()-start,1e-6) if geo is not None else 0.
                    display,records=paint(color,depth,scale,results,table_z,mode,fps,status,zmap)
                    snapshot=(color.copy(),depth.copy(),display.copy(),dict(diagnostic_only=True,algorithm_version=ALGORITHM_VERSION,overlap_settings=vars(depth_cfg),coordinate_frame=mode,table_z_mm=table_z,candidates=records,pair_evidence_by_rank=evidence),None if T is None else T.copy(),detections)
            cv2.imshow(WINDOW,display); key=cv2.waitKey(1)&255
            if key in (ord('q'),27):break
            if key==32:paused=not paused
            if key==ord('r') and a.posx is None:
                roi=cv2.selectROI('Select EMPTY table only',snapshot[0],False,False); cv2.destroyWindow('Select EMPTY table only')
                if roi[2] and roi[3]:
                    try:
                        T,ratio,err=fit_plane(snapshot[1],K,scale,roi); geo=DepthGeometry(T); print(f'Table plane calibrated: distance={T[2,3]:.1f}mm, inliers={ratio:.1%}, P90 residual={err:.2f} mm'); paused=False; display=None
                    except ValueError as e:print('Calibration failed:',e)
            if key==ord('s') and snapshot is not None:
                co,de,img,payload,transform,detections=snapshot; out=Path(a.out)/datetime.now().strftime('%Y%m%d_%H%M%S_%f'); out.parent.mkdir(parents=True,exist_ok=True)
                cv2.imwrite(str(out.with_suffix('.jpg')),img); out.with_suffix('.json').write_text(json.dumps(payload,indent=2,allow_nan=False)); np.savez_compressed(out.with_suffix('.npz'),color=co,depth=de,K=K,depth_scale_m=scale,capture_posx=pos,coordinate_frame=mode,T_reference_cam=transform if transform is not None else np.empty((0,0)),masks=np.stack([d.mask for d in detections]).astype(bool) if detections else np.empty((0,*de.shape),bool),class_ids=np.asarray([d.class_id for d in detections],dtype=str),confidences=np.asarray([d.confidence for d in detections],dtype=float)); print('Saved:',out)
            if cv2.getWindowProperty(WINDOW,cv2.WND_PROP_VISIBLE)<1:break
    finally:pipe.stop(); cv2.destroyAllWindows()

if __name__=='__main__':main()
