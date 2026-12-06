"""LocateHang V4.1: bounded fresh-frame retries and job-scoped diagnostics."""
import time
import numpy as np
from work_common import geometry as g
from work_common.errors import ErrorCode
from .cameras import FrameError
from .hang_analyzer import analyze_hang
from .hang_board_depth import BoardDepthError
from .hang_geometry import HangCalibrationError, HangMeasurementError, array
from .hang_settings import hang_config


def locate_hang_offset(node, req, res):
    started = time.perf_counter()
    view = req.view_id
    def log(message, level='INFO'):
        from .vision_log_format import hang_message
        node.event(f'[HANG V4.1 | {req.hook_id}] {hang_message(message)}', level, 'VISION', req.job_id)
    def fail(code, reason):
        log(f'FAIL {ErrorCode(code).name} reason={reason} elapsed={time.perf_counter()-started:.3f}s', 'WARN')
        return node._fail(res, code, reason)
    log(f'START view={view} capture_posx={list(req.capture_posx)} model_ready={node.hang_det.ready}')
    if req.hook_id not in node.cfg.hooks:
        return fail(ErrorCode.INVALID_REQUEST, 'unknown hook')
    if view not in node.cfg.cameras or not node.cfg.is_wrist(view):
        return fail(ErrorCode.VIEW_NOT_SUPPORTED, view)
    if view not in node.geometry or not hasattr(node.geometry[view], 'T_tcp_cam'):
        return fail(ErrorCode.NO_CALIBRATION, 'hand eye missing')
    if not node.hang_det.ready:
        return fail(ErrorCode.NOT_IMPLEMENTED, 'hang_model not loaded')
    try:
        pose = array(req.capture_posx,(6,),'capture_posx')
    except HangCalibrationError as e:
        return fail(ErrorCode.INVALID_REQUEST,str(e))
    try:
        cfg = hang_config(node.cfg)
        if cfg['validated'] is not True or cfg['rectified_rgb'] is not True:
            raise HangCalibrationError('hang settings not validated / RGB geometry not verified')
        hook = array(node.cfg.hook_pos(req.hook_id),(3,),'hook position')
        tol = float(node.cfg.control['tidy']['pin_match_mm'])
        if not np.isfinite(tol) or tol<=0:
            raise HangCalibrationError('invalid pin_match_mm')
        # Retry only transient geometry/depth/frame errors, with a soft deadline.
        # GPU inference cannot be interrupted; late results are never returned as success.
        opts=cfg.get('mask_repair',{})
        enabled=opts.get('enabled',True) is True
        attempts=int(opts.get('max_attempts',3)); budget=float(opts.get('budget_s',6.0))
        if not 1<=attempts<=3 or not np.isfinite(budget) or not 0<budget<=6.0:
            raise HangCalibrationError('invalid Hang retry settings')
        deadline=started+budget
        log(f'CONFIG validated={cfg["validated"]} rectified={cfg["rectified_rgb"]} repair={enabled} attempts={attempts} budget={budget:.1f}s ring_plane={cfg["ring_plane_tcp"]} protrusion_mm={cfg["pin"]["protrusion_mm"]} hook_ref={hook.tolist()} yz_tol={tol}')
        last=(ErrorCode.HANG_NOT_SEEN,'no attempt completed')
        for attempt in range(1,attempts+1):
            if time.perf_counter()>=deadline: break
            log(f'ATTEMPT {attempt}/{attempts}')
            try:
                tick=time.perf_counter()
                if attempt==1:
                    frame=node._frame(view,depth=True)
                else:
                    # Fresh frame strictly after the preceding attempt; no robot move.
                    # ROS-less unit-test fixtures do not provide a CameraHub.
                    if not hasattr(node,'hub'): break
                    remaining=deadline-time.perf_counter()
                    if remaining<=0: break
                    after=node.get_clock().now().nanoseconds
                    frame=node.hub.wait(view,after,min(remaining,node.frame_timeout_s),depth=True)
                log(f'FRAME rgb={frame.color.shape} depth={frame.depth.shape} scale_m={frame.depth_scale_m} wait={time.perf_counter()-tick:.3f}s')
                if time.perf_counter()>=deadline: break
                tick=time.perf_counter()
                detections=list(node.hang_det.run(frame.color))
                log(f'YOLO count={len(detections)} inference={time.perf_counter()-tick:.3f}s retina={getattr(node.hang_det,"retina_masks","unknown")}')
                result=analyze_hang(detections,frame.color.shape,frame.K,
                    g.posx_to_matrix(pose),node.geometry[view].T_tcp_cam,req.hook_id,cfg,
                    depth=frame.depth,depth_scale_m=frame.depth_scale_m,log=log)
                delta=np.asarray(result.pin_mm)-hook
                off=float(np.linalg.norm(delta[1:]))
                log(f'HOOK_MATCH xyz_error={np.round(delta,2).tolist()} yz_error={off:.2f}mm limit={tol:.2f}mm')
                if off>tol:
                    raise HangMeasurementError('pin not at requested hook')
                if time.perf_counter()>=deadline:
                    return fail(ErrorCode.HANG_NOT_SEEN,'Hang measurement exceeded time budget')
                res.ring_mm,res.pin_mm,res.confidence=result.ring_mm,result.pin_mm,result.confidence
                log(f'SUCCESS attempt={attempt} ring={np.round(result.ring_mm,2).tolist()} pin={np.round(result.pin_mm,2).tolist()} offset={np.round(np.asarray(result.pin_mm)-result.ring_mm,2).tolist()} conf={result.confidence:.2f} elapsed={time.perf_counter()-started:.3f}s')
                publish = getattr(node, 'publish_preview', None)
                if publish is not None:
                    publish(view, frame, detections, set(), f'HANG {req.hook_id}', req.job_id,
                            marks=[(result.ring_uv, 'ring center', None, False),
                                   (result.pin_uv, 'hook tip', None, False)])
                return node._ok(res)
            except FrameError as e:
                last=(e.code,e.reason)
            except BoardDepthError as e:
                last=(ErrorCode.NO_DEPTH,str(e))
            except HangMeasurementError as e:
                last=(ErrorCode.HANG_NOT_SEEN,str(e))
            log(f'ATTEMPT_FAIL {attempt}/{attempts} {ErrorCode(last[0]).name}: {last[1]} elapsed={time.perf_counter()-started:.3f}s','WARN')
        return fail(*last)
    except HangCalibrationError as e:
        return fail(ErrorCode.NO_CALIBRATION,str(e))
    except Exception as e:
        return fail(ErrorCode.INTERNAL,f'hang: {e}')
