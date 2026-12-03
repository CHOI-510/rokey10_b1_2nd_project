"""Existing LocateHang callback adapter. No new ROS interface."""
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
    if req.hook_id not in node.cfg.hooks:
        return node._fail(res, ErrorCode.INVALID_REQUEST, 'unknown hook')
    if view not in node.cfg.cameras or not node.cfg.is_wrist(view):
        return node._fail(res, ErrorCode.VIEW_NOT_SUPPORTED, view)
    if view not in node.geometry or not hasattr(node.geometry[view],'T_tcp_cam'):
        return node._fail(res, ErrorCode.NO_CALIBRATION, 'hand eye missing')
    if not node.hang_det.ready:
        return node._fail(res, ErrorCode.NOT_IMPLEMENTED, 'hang_model not loaded')
    try:
        pose = array(req.capture_posx,(6,),'capture_posx')
    except HangCalibrationError as e:
        return node._fail(res, ErrorCode.INVALID_REQUEST,str(e))
    try:
        cfg = hang_config(node.cfg)
        if not cfg['validated'] or not cfg['rectified_rgb']:
            raise HangCalibrationError('hang settings not validated / RGB geometry not verified')
        frame = node._frame(view,depth=True)
        detections = list(node.hang_det.run(frame.color))
        result = analyze_hang(detections,frame.color.shape,frame.K,
                              g.posx_to_matrix(pose),node.geometry[view].T_tcp_cam,
                              req.hook_id,cfg,depth=frame.depth,depth_scale_m=frame.depth_scale_m)
        # Match the intended hook using the existing control tolerance and coordinate.
        hook = array(node.cfg.hook_pos(req.hook_id),(3,),'hook position')
        tol = float(node.cfg.control['tidy']['pin_match_mm'])
        if not np.isfinite(tol) or tol<=0:
            raise HangCalibrationError('invalid pin_match_mm')
        if np.linalg.norm(np.asarray(result.pin_mm)[1:]-hook[1:])>tol:
            raise HangMeasurementError('pin not at requested hook')
    except FrameError as e:
        return node._fail(res,e.code,e.reason)
    except HangCalibrationError as e:
        return node._fail(res,ErrorCode.NO_CALIBRATION,str(e))
    except BoardDepthError as e:
        return node._fail(res,ErrorCode.NO_DEPTH,str(e))
    except HangMeasurementError as e:
        return node._fail(res,ErrorCode.HANG_NOT_SEEN,str(e))
    except Exception as e:
        return node._fail(res,ErrorCode.INTERNAL,f'hang: {e}')
    res.ring_mm,res.pin_mm,res.confidence = result.ring_mm,result.pin_mm,result.confidence
    node.event(
        f'locate_hang {view} {req.hook_id}: '
        f'detections={len(detections)} '
        f'ring={np.round(result.ring_mm, 1).tolist()} '
        f'pin={np.round(result.pin_mm, 1).tolist()} '
        f'conf={result.confidence:.2f} '
        f'elapsed={time.perf_counter() - started:.3f}s',
        'INFO', 'VISION', req.job_id
    )
    return node._ok(res)
