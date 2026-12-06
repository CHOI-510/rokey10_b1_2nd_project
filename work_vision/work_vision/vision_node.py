# STATUS: DONE | 관제 | 통신·검사 (교체하지 않음). 검출은 detector_template.py, 축 계산은 pca_template.py
"""비전 노드 (real). 카메라는 요청의 view_id 로 고른다. 세 서비스 모두 어떤 카메라든 쓸 수 있다.
  InspectBoard : 후크 ROI 별 점유·공구 종류 (cameras.yaml <카메라>.hook_rois 필요) + 그 후크의 고정 위치 (board.yaml)
  LocateTools  : 검출 -> 축 계산 -> base 좌표 -> 트레이 제외 -> GraspTarget[] + 공구가 든 트레이 칸 (그 카메라의 좌표 보정값 필요)
  LocateHang   : 걸기 직전 손목 카메라. 걸기 모델(ring·pin) -> 같은 프레임의 고리·걸쇠 중심 -> base 좌표
  CaptureImage : 요청 이후에 찍힌 사진 1장
  CheckVision  : 관제 시작 점검. 카메라별 영상·depth·보정값·후크 ROI 와 모델 상태 (로봇은 움직이지 않음)"""

import os
import time

import cv2
import numpy as np
import yaml
from rclpy.callback_groups import ReentrantCallbackGroup
from sensor_msgs.msg import CompressedImage
from work_common import names
from work_common.camera_topics import camera_topics
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.qos import STATUS_QOS
from work_common.types import Origin
from work_interfaces.msg import GraspTarget, HookState, ViewCheck
from work_interfaces.srv import (CaptureImage, CheckVision, InspectBoard, LocateHang, LocateTools,
                                 LocateHandDepth, CaptureHandFrame, MeasureHandFrame)
from .hand_frames import HandFrames

from .hang_settings import hang_ready
from .board import hook_states
from .cameras import CameraHub, FrameError
from .data import LOOP_CLASS, PIN_CLASS, RING_CLASS
from .detector_template import Detector      # <- 팀원 코드로 교체할 곳
from .geometry import DepthGeometry, HomographyGeometry, MissingCalibration
from .geometry_local import to_target
from .depth_quality import grasp_projector
from .preview import draw_preview
from .detection_refinement import refine
from .coarse_detection import coarse_point
from .rgbd_grasp import inspect_rgbd, is_table_capture
from .area_overlap import AreaSettings, require_references
from .pick_priority import guard_area_candidates
from .overlap_diagnostics import save_overlap_failure
from .pca_grasp import analyze            # <- 팀원 코드로 교체할 곳
from .hang_settings import hang_ready


class VisionNode(WorkNode):
    def __init__(self):
        super().__init__('work_vision')
        self.declare_parameter('tool_model', '')       # 공구 seg 모델 (.pt)
        conf = self.cfg.load('cameras')['min_confidence']
        device = self.declare_parameter('device', '0').value
        self.tool_det = Detector(self.get_parameter('tool_model').value, conf, device=device, retina_masks=True)
        self.declare_parameter('hang_model', '')       # 걸기 seg 모델 (.pt): ring, pin 두 클래스
        self.hang_det = Detector(self.get_parameter('hang_model').value, conf, device=device, retina_masks=True)
        cams = self.cfg.cameras
        ccfg = self.cfg.load('cameras')
        mode = self.declare_parameter('camera_mode', 'topic').value
        fmt = self.declare_parameter('topic_format', 'raw').value
        self.settle_s = ccfg['udp']['settle_s'] if mode == 'udp' else ccfg['settle_s']
        self.frame_timeout_s = ccfg['frame_timeout_s']
        self.hub = CameraHub(self, camera_topics(cams, mode, fmt))
        self.geometry = {}
        self._load_geometry(cams)
        self.preview_publishers = {}
        if self.declare_parameter('vision_preview', False).value:
            self.preview_publishers = {
                view: self.create_publisher(CompressedImage, names.vision_preview_topic(view), STATUS_QOS)
                for view in cams
            }

        g = ReentrantCallbackGroup()
        self.create_service(InspectBoard, names.INSPECT_BOARD, self.inspect_board, callback_group=g)
        self.create_service(LocateTools, names.LOCATE_TOOLS, self.locate, callback_group=g)
        self.create_service(LocateHang, names.LOCATE_HANG, self.locate_hang, callback_group=g)
        self.create_service(CaptureImage, names.CAPTURE_IMAGE, self.capture_image, callback_group=g)
        self.create_service(CheckVision, names.CHECK_VISION, self.check, callback_group=g)
        self.hand_depth = None
        if (isinstance(self.geometry.get('robot_view'), DepthGeometry)
                and self.hub.cfg.get('robot_view', {}).get('depth')):
            try:
                self.hand_depth = HandFrames(self)
                self.create_service(LocateHandDepth, names.LOCATE_HAND_DEPTH, self.hand_depth.locate, callback_group=g)
                self.create_service(CaptureHandFrame, names.CAPTURE_HAND_FRAME, self.hand_depth.capture, callback_group=g)
                self.create_service(MeasureHandFrame, names.MEASURE_HAND_FRAME, self.hand_depth.measure, callback_group=g)
            except (KeyError, TypeError, ValueError, OSError) as error:
                self.event(f'hand depth unavailable: {error}', 'WARN', 'VISION')
        self.event(f'vision ready camera={mode} tool_model={self.tool_det.ready} '
                   f'hang_model={self.hang_det.ready} geometry={list(self.geometry)}')

    def destroy_node(self):
        """실행기가 서비스 콜백을 마친 뒤 보관된 RGB-D를 정리한다."""
        if getattr(self, 'hand_depth', None) is not None:
            self.hand_depth.close()
        return super().destroy_node()

    def publish_preview(self, view, frame, detections, selected, operation, job_id, regions=(), marks=()):
        publisher = getattr(self, 'preview_publishers', {}).get(view)
        if publisher is None:
            return
        try:
            title = f'{operation} | {view} | {job_id or "-"}'
            image = draw_preview(frame.color, detections, selected, title, regions, marks)
            ok, jpg = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if ok:
                publisher.publish(CompressedImage(header=frame.header, format='jpeg', data=jpg.tobytes()))
        except (ValueError, RuntimeError, cv2.error) as error:
            self.get_logger().warning(f'검출 미리보기 생성 실패: {error}')

    def _calib(self, rel):
        path = rel if os.path.isabs(rel) else os.path.join(self.cfg.dir, rel)
        if not os.path.exists(path):
            return None
        with open(path, encoding='utf-8') as f:
            return yaml.safe_load(f)

    def _load_geometry(self, cams):
        """카메라마다 있는 보정값으로 만든다. 보정값이 없는 카메라는 사진·후크 확인에만 쓸 수 있다."""
        for view, c in cams.items():
            if self.cfg.is_wrist(view):
                he = self._calib(c['hand_eye']) if c.get('hand_eye') else None
                if he is not None:
                    self.geometry[view] = DepthGeometry(he['T_tcp_cam'])
            elif c.get('homography') and c.get('table_z_mm') is not None:
                H = self._calib(c['homography'])
                if H is not None:
                    self.geometry[view] = HomographyGeometry(H['H'], c['table_z_mm'])

    # ------------------------------------------------------------
    def _fail(self, res, code, reason):
        res.success, res.error_code, res.reason = False, int(code), reason
        res.origin, res.stamp = Origin.REAL.value, self.now_msg()
        self.event(f'{ErrorCode(code).name}: {reason}', 'WARN', 'VISION')
        return res

    def _ok(self, res):
        res.success, res.error_code = True, int(ErrorCode.OK)
        res.origin, res.stamp = Origin.REAL.value, self.now_msg()
        return res

    def _ignore(self, view, det_list):
        roi = self.cfg.cameras.get(view, {}).get('ignore_roi')
        if roi:
            x0, y0, x1, y1 = roi
            for d in det_list:
                d.mask[y0:y1, x0:x1] = False
        return [d for d in det_list if d.mask.sum() > 50]

    def _frame(self, view, depth=False):
        """지금 이후에 찍힌 프레임. settle_s 는 카메라 지연 여유 (시각은 영상을 받은 순간에 찍히므로)."""
        after = self.get_clock().now().nanoseconds + int(self.settle_s * 1e9)
        return self.hub.wait(view, after, self.settle_s + self.frame_timeout_s, depth)

    def inspect_board(self, req, res):
        started = time.perf_counter()
        if req.view_id != 'side_view':
            return self._inspect_board_original(req, res)
        from .board import board_options, deduplicate, temporal_state, validate_rois
        view = req.view_id
        if view not in self.cfg.cameras:
            return self._fail(res, ErrorCode.VIEW_NOT_SUPPORTED, view)
        if not self.tool_det.ready:
            return self._fail(res, ErrorCode.NOT_IMPLEMENTED, 'tool_model not loaded')
        rois = self._hook_rois(view)
        if not rois:
            return self._fail(res, ErrorCode.NO_CALIBRATION, f'cameras.yaml {view}.hook_rois')
        opts = self.cfg.cameras[view].get('board_detection') or {}
        try:
            count, iou, in_hook, blocked, conf = board_options(opts, float(self.cfg.load('cameras')['min_confidence']))
            budget = float(opts.get('budget_s', 7.0))
            if not np.isfinite(budget) or budget <= 0:
                raise ValueError('board budget_s must be positive')
        except (ValueError, TypeError) as e:
            return self._fail(res, ErrorCode.NO_CALIBRATION, str(e))
        histories = {key: [] for key in rois}
        deadline = time.monotonic() + budget
        after = self.get_clock().now().nanoseconds + int(self.settle_s * 1e9)
        try:
            for i in range(count):
                left = deadline - time.monotonic()
                if left <= 0:
                    raise FrameError(ErrorCode.STALE_FRAME, 'InspectBoard budget exceeded')
                frame = self.hub.wait(view, after, min(left, self.frame_timeout_s + (self.settle_s if i == 0 else 0)))
                stamp = frame.header.stamp.sec * 1000000000 + frame.header.stamp.nanosec
                if stamp < after:
                    raise FrameError(ErrorCode.STALE_FRAME, 'InspectBoard stale/duplicate frame')
                after = stamp + 1
                if i == 0:
                    validate_rois(rois, frame.color.shape)
                if frame.color.shape[:2] != (480, 640):
                    raise ValueError('Side View ROI requires 640x480 image')
                dets = self._ignore(view, self.tool_det.run(frame.color))
                dets = deduplicate([d for d in dets if d.confidence >= conf], iou)
                for key, state in hook_states(rois, dets, LOOP_CLASS, in_hook, blocked).items():
                    histories[key].append(state)
                if time.monotonic() > deadline:
                    raise FrameError(ErrorCode.STALE_FRAME, 'InspectBoard inference budget exceeded')
        except FrameError as e:
            return self._fail(res, e.code, e.reason)
        except ValueError as e:
            return self._fail(res, ErrorCode.NO_CALIBRATION, str(e))
        for hook_id, history in histories.items():
            occupied, class_id, conf = temporal_state(history, count)
            state = HookState(hook_id=hook_id, occupied=occupied, class_id=class_id, confidence=conf)
            pos = self.cfg.hook_pos(hook_id)
            if pos and (class_id or not occupied):
                state.point_mm, state.has_point = pos, True
            res.hooks.append(state)
        regions = [(rois[hook.hook_id], f'{hook.hook_id}: {hook.class_id or ("occupied" if hook.occupied else "empty")}')
                   for hook in res.hooks]
        self.publish_preview(view, frame, dets, set(), f'BOARD {count} frames', req.job_id, regions)
        lines = [f'타공판 검사 | {req.view_id} | {count}프레임 | 작업 {req.job_id}',
                 '----------------------------------------']
        for h in res.hooks:
            state = _tool_name(h.class_id) if h.class_id else ('점유 / 종류 불명' if h.occupied else '비어 있음')
            confidence = f'{float(h.confidence)*100:.1f}%' if h.class_id else '-'
            point = _xyz(h.point_mm) if h.has_point else '미확정'
            lines.append(f'  {h.hook_id} : {state} | 신뢰도 {confidence} | BASE {point}')
        lines.append(f'검사 완료: {len(res.hooks)}개 후크 / {time.perf_counter()-started:.3f}초')
        self.event('\n' + '\n'.join(lines), 'INFO', 'VISION', req.job_id)
        return self._ok(res)

    def _inspect_board_original(self, req, res):
        if req.view_id not in self.cfg.cameras:
            return self._fail(res, ErrorCode.VIEW_NOT_SUPPORTED, req.view_id)
        if not self.tool_det.ready:
            return self._fail(res, ErrorCode.NOT_IMPLEMENTED, 'tool_model not loaded')
        rois = self._hook_rois(req.view_id)
        if not rois:
            return self._fail(res, ErrorCode.NO_CALIBRATION, f'cameras.yaml {req.view_id}.hook_rois')
        try:
            dets = self._ignore(req.view_id, self.tool_det.run(self._frame(req.view_id).color))
        except FrameError as e:
            return self._fail(res, e.code, e.reason)
        for hook_id, (occupied, class_id, conf) in hook_states(rois, dets, LOOP_CLASS).items():
            state = HookState(hook_id=hook_id, occupied=occupied, class_id=class_id, confidence=conf)
            pos = self.cfg.hook_pos(hook_id)
            if pos and (class_id or not occupied):      # 종류를 모르는 공구는 잡지 않으므로 위치를 주지 않음
                state.point_mm, state.has_point = pos, True
            res.hooks.append(state)
        return self._ok(res)

    def _hook_rois(self, view):
        """cameras.yaml <view>.hook_rois 중 board.yaml hooks 에 있고 값이 있는 것."""
        rois = self.cfg.cameras.get(view, {}).get('hook_rois') or {}
        return {h: rois[h] for h in self.cfg.hooks if rois.get(h)}

    def locate(self, req, res):
        started = time.perf_counter()
        view = req.view_id
        if view not in self.cfg.cameras:
            return self._fail(res, ErrorCode.VIEW_NOT_SUPPORTED, view)
        if view not in self.geometry:
            return self._fail(res, ErrorCode.NO_CALIBRATION, f'{view} 좌표 보정값')
        if not self.tool_det.ready:
            return self._fail(res, ErrorCode.NOT_IMPLEMENTED, 'tool_model not loaded')
        geo = self.geometry[view]
        if geo.needs_depth and not req.has_capture_posx:
            return self._fail(res, ErrorCode.INVALID_REQUEST, f'{view} 는 capture_posx 가 필요함')
        try:
            frame = self._frame(view, depth=geo.needs_depth)
        except FrameError as e:
            return self._fail(res, e.code, e.reason)
        frame.capture_posx = list(req.capture_posx)
        self.event(f'공구 탐색 시작 | {view} | 요청: {", ".join(map(_tool_name, req.class_filter)) or "전체"} | '
                   f'좌표 방식: {"RGB-D" if geo.needs_depth else "Homography"}', 'INFO', 'VISION', req.job_id)
        failed, calib = self._find_targets(view, geo, frame, set(req.class_filter), res, job_id=req.job_id)
        if failed and not res.targets:
            if any(reason.startswith("table_overlap_guard:") for reason in failed):
                return self._fail(res, ErrorCode.INTERNAL, "; ".join(failed))
            code = ErrorCode.NO_CALIBRATION if calib else ErrorCode.NO_DEPTH if geo.needs_depth else ErrorCode.INTERNAL
            return self._fail(res, code, '; '.join(failed))
        if failed:
            self.event(f'좌표 계산 실패: {"; ".join(failed)}', 'WARN', 'VISION', req.job_id)
        lines = [f'공구 탐색 결과 | {view} | 작업 {req.job_id}',
                 '----------------------------------------']
        for t in res.targets:
            lines.append(f'  {_tool_name(t.class_id)} | 신뢰도 {float(t.confidence)*100:.1f}%')
            lines.append(f'    파지점 BASE: {_xyz(t.point_mm)} | Yaw {float(t.yaw_deg):.1f}°')
        lines.append(f'탐색 완료: 유효 공구 {len(res.targets)}개 / {time.perf_counter()-started:.3f}초')
        self.event('\n' + '\n'.join(lines), 'INFO', 'VISION', req.job_id)
        return self._ok(res)

    def _find_table_overlap(self, geo, frame, dets, want, res, log, *, job_id="", preview=None):
        """V6.0 area-first for downward wrist RGB-D. None = legacy path (e.g. hook view)."""
        opts = self.cfg.load('cameras').get('table_overlap') or {}
        mode = opts.get('mode', 'off')
        if mode == 'off':
            return None
        if mode not in ('guard', 'observe'):
            return ['table_overlap_guard: invalid table_overlap.mode'], False
        table_z = None
        try:
            if not is_table_capture(frame, geo):
                return None
            table_z = float(self.cfg.cameras['top_view']['table_z_mm'])
            settings = AreaSettings(**(opts.get('settings') or {}))
            configs = {key: self.cfg.vision_tool(key) for key in self.cfg.tools}
            if mode == 'guard':
                require_references(settings, configs)
            candidates, relations = inspect_rgbd(
                dets, frame, geo, configs, table_z, cfg=settings,
                log=log if mode == 'guard' else lambda _: None,
                allow_unknown_fallback=not want)
        except (ValueError, TypeError, AttributeError, KeyError, cv2.error) as e:
            log(f'  TABLE overlap V6.0 failed: {e}', 'WARN')
            if mode == 'observe':
                return None  # diagnostic only, never use observe for real motion
            save_overlap_failure(frame, dets, opts, want, job_id, str(e), log,
                                 hand_eye=geo.T_tcp_cam, table_z=table_z)
            return [f'table_overlap_guard: {e}'], False
        log(f'  TABLE overlap V6.0 | mode={mode} | {len(candidates)} candidates')
        ids = {id(c.detection): c.instance_id for c in candidates}
        for c in candidates:
            a = c.area_stats
            loss = a['loss_fraction']
            loss_text = '--' if loss is None else f'{loss:.1%}'
            log(f'    #{c.rank} {c.instance_id} {c.state} | area={a["area_px"]}px ref={a["reference_px"]} '
                f'loss={loss_text} ({a["reason"]}) | blocked_by={",".join(c.blocked_by) or "-"} | '
                f'parts={a.get("grouped_fragment_count", 1)} | '
                f'grasp_valid={c.grasp_valid} mask_clear={c.bbox_clear} | '
                f'unknown_fallback={a.get("unknown_fallback_eligible", False)} | '
                f'return={c.return_allowed} {c.return_reason or "OK"}')
            log(f'      grasp_reason={c.reason or "-"} | mask_reason={c.bbox_reason} | '
                f'clearance_px={c.bbox_clearance_px} | depth={c.visible_depth_quality}')
        for e in relations.evidence:
            log(f'    pair {ids[e["i"]]} / {ids[e["j"]]} | {e["reason"]} | '
                f'loss={e["loss_i"]}/{e["loss_j"]} | '
                f'shared={e["shared_fraction"]:.1%} | touching={e["touching"]}'
                + (f' | edge={e["edge_evidence"]}' if 'edge_evidence' in e else ''))
        if mode == 'observe':
            return None  # old outputs unchanged; stopped-robot bench diagnostics only
        # Analyze all detections first, then restrict by class_filter. Keep the
        # final vision order; confidence retains its original meaning.
        accepted, rejected = guard_area_candidates(candidates, want)
        if rejected or not accepted:
            save_overlap_failure(frame, dets, opts, want, job_id,
                                 '; '.join(rejected) or 'no eligible target', log,
                                 hand_eye=geo.T_tcp_cam, table_z=table_z)
        for c in candidates:
            if want and c.detection.class_id not in want:
                continue
            a = c.area_stats
            log(f'  TABLE decision {c.instance_id} {c.state} | '
                f'area={a["area_px"]}px normal={a["normal_low_px"]}..{a["normal_high_px"]} | '
                f'clearance={c.bbox_clearance_px}px | {c.return_reason or "accepted"}')
        for c in accepted:
            res.targets.append(GraspTarget(
                class_id=c.detection.class_id, point_mm=[float(v) for v in c.surface_xyz_mm],
                yaw_deg=float(c.yaw_deg), heading_known=bool(c.heading_known),
                confidence=float(c.detection.confidence)))
        if preview is not None:
            preview.extend((c.detection, c.grasp_pixel, c.axis_pixel, c.heading_known)
                           for c in accepted)
        res.tray_occupied = []
        # A successful unfiltered scan with no permitted target is not a
        # sensor/calibration error: TIDY can inspect another coarse aim.
        # Filtered requests retain the strict V5.4 return policy.
        if not want and not res.targets:
            if rejected:
                log('  TABLE no eligible target: ' + '; '.join(rejected), 'WARN')
            return [], False
        return [f'table_overlap_guard: {reason}' for reason in rejected], False

    def _find_targets(self, view, geo, frame, want, res, *, job_id=""):
        """res.targets 를 채우고, (좌표를 못 구한 이유들, 모두 설정 누락인지) 를 돌려준다.
        트레이(놓는 자리) 안의 공구도 다른 공구와 똑같이 찾는다 (예전 '트레이 칸 점유' 규칙은 없앰).
        tray_occupied 필드는 인터페이스 호환용으로 남기고 항상 비워 둔다."""
        def log(message, level='INFO'):
            self.event(message, level, 'VISION', job_id)
        tick = time.perf_counter()
        raw = list(self.tool_det.run(frame.color))
        before = {id(d): int(d.mask.sum()) for d in raw}
        dets, failed, calib = self._ignore(view, raw), [], True
        selected = set()
        roi = self.cfg.cameras.get(view, {}).get('ignore_roi')
        log(f'  영상 {frame.color.shape[1]}×{frame.color.shape[0]} | YOLO {len(raw)}개 / {time.perf_counter()-tick:.3f}초 | '
            f'제외 ROI: {roi if roi else "없음"}')
        kept = {id(d) for d in dets}
        for d in raw:
            log(f'  검출: {_tool_name(d.class_id)} | 신뢰도 {float(d.confidence)*100:.1f}% | '
                f'마스크 {before[id(d)]} → {int(d.mask.sum())} px | '
                f'{"유지" if id(d) in kept else "면적 부족으로 제외"}')
        # Top View is a camera aiming stage, never a grasp pose. Keep fragmented
        # masks for rough localization; the wrist stage decides overlap and PCA.
        if view == 'top_view':
            for d in dets:
                if d.class_id not in self.cfg.tools or (want and d.class_id not in want):
                    continue
                try:
                    point = coarse_point(d, frame, geo)
                    res.targets.append(GraspTarget(class_id=d.class_id, point_mm=point,
                                                   yaw_deg=0.0, heading_known=False,
                                                   confidence=float(d.confidence)))
                    selected.add(id(d))
                    log(f'  {_tool_name(d.class_id)} | COARSE XY: {point[:2]} mm (촬영 위치 전용)')
                except ValueError as e:
                    failed.append(f'{d.class_id}: coarse: {e}')
                    calib = False
            res.tray_occupied = []
            self.publish_preview(view, frame, raw, selected, 'TOOL SCAN', job_id)
            return failed, calib and bool(failed)
        # Table and hook refinement share robot_view; only a downward capture
        # enters the table guard. Analyze masks before class_filter and grasp refinement.
        if view == 'robot_view' and geo.needs_depth:
            approved = []
            overlap = self._find_table_overlap(
                geo, frame, dets, want, res, log, job_id=job_id, preview=approved)
            if overlap is not None:
                masks = [d for d, *_ in approved]
                marks = [(pixel, f'{d.class_id} grasp', axis, heading)
                         for d, pixel, axis, heading in approved if pixel is not None]
                self.publish_preview(view, frame, masks or raw, {id(d) for d in masks},
                                     'RGB-D GUARD', job_id, marks=marks)
                return overlap
        marks = []
        rejected = refine([d for d in dets if d.class_id in self.cfg.tools], frame.color.shape, view)
        for d in dets:
            if d.class_id not in self.cfg.tools:
                continue
            if want and d.class_id not in want:
                continue
            if id(d) in rejected:
                failed.append(f"{d.class_id}: mask: {rejected[id(d)]}")
                log(f'  {_tool_name(d.class_id)} | 마스크 검사 실패: {rejected[id(d)]}', 'WARN')
                calib = False
                continue
            tool = self.cfg.vision_tool(d.class_id)
            stage = 'PCA / 손잡이 방향'
            try:
                ax = analyze(d.mask, tool.get('handle_end'), None, class_id=d.class_id, log=log)
                log(f'  {_tool_name(d.class_id)} | PCA 통과 | 파지 픽셀 {_xyz(ax.grasp, "px")}')
                stage = 'Depth / 3D 좌표' if geo.needs_depth else 'Homography / 좌표'
                project = grasp_projector(geo, d, frame, tool, log=log)
                res.targets.append(to_target(d, ax, project, tool.get('grasp_offset_mm')))
                selected.add(id(d))
                marks.append((ax.grasp, f'{d.class_id} grasp', ax.axis, ax.heading_known))
            except ValueError as e:
                failed.append(f'{d.class_id}: {stage}: {e}')
                log(f'  {_tool_name(d.class_id)} | {stage} 실패: {e}', 'WARN')
                calib = calib and isinstance(e, MissingCalibration)
        res.tray_occupied = []
        self.publish_preview(view, frame, raw, selected, 'TOOL REFINE', job_id, marks=marks)
        return failed, calib and bool(failed)

    def locate_hang(self, req, res):
        """Ring opening and pin free end, one synchronized RGB-D frame."""
        from .hang_service import locate_hang_offset
        return locate_hang_offset(self, req, res)

    def capture_image(self, req, res):
        started = time.perf_counter()
        if req.view_id not in self.cfg.cameras:
            return self._fail(res, ErrorCode.VIEW_NOT_SUPPORTED, req.view_id)
        try:
            frame = self._frame(req.view_id)
        except FrameError as e:
            return self._fail(res, e.code, e.reason)
        ok, jpg = cv2.imencode('.jpg', frame.color, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok:
            return self._fail(res, ErrorCode.INTERNAL, 'jpeg 변환 실패')
        res.image = CompressedImage(header=frame.header, format='jpeg', data=jpg.tobytes())
        self.event(
            f'capture_image {req.view_id}: '
            f'size={frame.color.shape[1]}x{frame.color.shape[0]} '
            f'jpeg_bytes={len(jpg)} '
            f'elapsed={time.perf_counter() - started:.3f}s',
            'INFO', 'VISION', req.job_id
        )
        return self._ok(res)


    def check(self, req, res):
        """관제 시작 점검. 카메라마다 최근 영상(1초 이내)이 오는지, 손목 카메라는 depth 까지, 보정값·ROI 가 있는지."""
        res.model_ready = self.tool_det.ready
        res.hang_model_ready = self.hang_det.ready and hang_ready(self.cfg)   # 모델 + cameras.yaml hang 실측 확인 (validated·rectified_rgb)
        res.tray_areas_set = True                          # 트레이 칸 규칙 없음 (필드는 호환용). 놓는 자세는 관제가 검사
        recent = max(1.0, self.settle_s + 0.5)                     # udp 는 받은 시각이라 조금 더 넓게
        for view in list(req.view_ids) or list(self.cfg.cameras):
            v = ViewCheck(view_id=view, depth_ok=True)
            if view not in self.cfg.cameras:
                v.detail = 'cameras.yaml 에 없는 카메라'
                res.views.append(v)
                continue
            v.calibrated = view in self.geometry
            v.hook_rois = len(self._hook_rois(view))
            after = self.get_clock().now().nanoseconds - int(recent * 1e9)
            try:
                self.hub.wait(view, after, self.frame_timeout_s)
                v.frame_ok = True
                if self.cfg.is_wrist(view):
                    self.hub.wait(view, after, self.frame_timeout_s, depth=True)
            except FrameError as e:
                v.depth_ok = not (v.frame_ok and self.cfg.is_wrist(view))
                v.detail = e.reason
            res.views.append(v)
        return self._ok(res)


def _tool_name(name):
    return {'hammer': '망치', 'screwdriver': '드라이버', 'wrench': '렌치', 'cutter': '커터'}.get(name, name)


def _xyz(values, unit='mm'):
    return '[' + ', '.join(f'{float(v):.1f}' for v in values) + '] ' + unit


def _centroid(mask):
    ys, xs = np.nonzero(mask)
    return np.array([xs.mean(), ys.mean()])


def main():
    run_node(VisionNode, threads=4)
