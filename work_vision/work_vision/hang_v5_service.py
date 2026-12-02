# STATUS: PARTIAL | 비전 | 실기 검증 및 통합 승인 필요
"""LocateHang 연결 어댑터. 팀 승인 후 기존 콜백에서 위임한다."""
import time

import numpy as np

from work_common import geometry as g
from work_common.errors import ErrorCode

from .cameras import FrameError, stamp_ns
from .hang_v5_board_depth import BoardDepthError
from .hang_v5_analyzer import analyze_hang, stabilize
from .hang_v5_ring_depth import RingDepthError
from . import hang_v5_config as c
from .hang_v5_geometry import HangCalibrationError, HangMeasurementError, array


def locate_hang_plane(node, req, res):
    view = req.view_id
    if req.hook_id not in node.cfg.hooks:
        return node._fail(res, ErrorCode.INVALID_REQUEST, f'unknown hook {req.hook_id}')
    if view not in node.cfg.cameras or not node.cfg.is_wrist(view):
        return node._fail(res, ErrorCode.VIEW_NOT_SUPPORTED, view)
    if view not in node.geometry or not hasattr(node.geometry[view], 'T_tcp_cam'):
        return node._fail(res, ErrorCode.NO_CALIBRATION, 'hand eye missing')
    if not node.hang_det.ready or not node.tool_det.ready:
        return node._fail(res, ErrorCode.NOT_IMPLEMENTED, 'hang_model and tool_model required')
    if not node.get_parameter('hang_geometry_validated').value:
        return node._fail(res, ErrorCode.NO_CALIBRATION, 'Hang V5 not enabled: validate with isolated vision node first')
    try:
        pose = array(req.capture_posx, (6,), 'capture_posx')
    except HangCalibrationError as exc:
        return node._fail(res, ErrorCode.INVALID_REQUEST, str(exc))
    try:
        # 기존 팀 설정 활용. 기본 자리 정책은 유지한다.
        if node.cfg.control['tidy'].get('any_hook', False):
            raise HangCalibrationError('tidy.any_hook must be false: request lacks held tool ID')
        expected_tool = node.cfg.hooks[req.hook_id].get('default_tool')
        if not expected_tool:
            raise HangCalibrationError('assigned hook has no default_tool')
        count, minimum, deviation, budget = c.FRAME_COUNT, c.MIN_SUCCESS_FRAMES, c.MAX_DEVIATION_MM, c.BUDGET_S
        deadline = time.monotonic() + budget
        # 기존 _frame과 동일한 요청 이후 시각/settle 정책. 공용 CameraHub 재사용.
        # 여러 번의 wait가 전체 예산을 넘지 않도록 남은 시간만 전달한다.
        after = node.get_clock().now().nanoseconds + int(node.settle_s * 1e9)
        results = []
        last_error = ''
        depth_failures = 0
        T_base_tcp = g.posx_to_matrix(pose)
        for _ in range(count):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                frame = node.hub.wait(view, after, min(remaining, node.settle_s + node.frame_timeout_s), depth=True)
            except FrameError as exc:
                if not results:
                    raise
                last_error = str(exc)
                if exc.code == ErrorCode.NO_DEPTH:
                    depth_failures += 1
                break
            stamp = stamp_ns(frame)
            if stamp < after:
                raise HangMeasurementError('stale or duplicate frame')
            # 다음 프레임은 현재 추론 이후에 도착한 새로운 영상만 허용.
            if frame.K is None:
                raise HangCalibrationError('CameraInfo.K missing')
            try:
                scale = float(frame.depth_scale_m)
                if not np.isfinite(scale) or scale <= 0:
                    raise HangCalibrationError("invalid depth_scale_m")
                if frame.depth is None:
                    raise FrameError(ErrorCode.NO_DEPTH, "aligned depth missing")
                depth_mm = np.asarray(frame.depth, dtype=float) * scale * 1000.0
                hang_dets = node.hang_det.run(frame.color)
                tool_dets = node.tool_det.run(frame.color)
                result = analyze_hang(hang_dets, tool_dets, frame.color.shape,
                                      frame.K, frame.D, frame.distortion_model,
                                      T_base_tcp, node.geometry[view].T_tcp_cam,
                                      node.cfg.tools, depth_mm=depth_mm,
                                      min_confidence=node.cfg.control['vision']['min_confidence'],
                                      expected_tool=expected_tool)
                results.append(result)
            except (BoardDepthError, RingDepthError) as exc:
                depth_failures += 1
                last_error = str(exc)
            except HangMeasurementError as exc:
                last_error = str(exc)
            after = max(stamp + 1, node.get_clock().now().nanoseconds)
        if time.monotonic() > deadline:
            raise HangMeasurementError('hang measurement exceeded time budget')
        if len(results) < minimum:
            if depth_failures:
                return node._fail(res, ErrorCode.NO_DEPTH, f'only {len(results)}/{minimum} valid frame pairs; depth failures={depth_failures}: {last_error}')
            raise HangMeasurementError(f'only {len(results)}/{minimum} valid frame pairs: {last_error}')
        result = stabilize(results, minimum, deviation)
        # 집계 후에도 기존 최대 거리 제한 유지.
        if np.linalg.norm(np.asarray(result.pin_mm) - result.ring_mm) > c.MAX_SEPARATION_MM:
            raise HangMeasurementError('aggregated ring/pin separation exceeds bound')
    except FrameError as exc:
        return node._fail(res, exc.code, exc.reason)
    except HangCalibrationError as exc:
        return node._fail(res, ErrorCode.NO_CALIBRATION, str(exc))
    except HangMeasurementError as exc:
        return node._fail(res, ErrorCode.HANG_NOT_SEEN, str(exc))
    except Exception as exc:
        return node._fail(res, ErrorCode.INTERNAL, f'hang: {exc}')
    res.ring_mm, res.pin_mm = result.ring_mm, result.pin_mm
    res.confidence = result.confidence
    return node._ok(res)
