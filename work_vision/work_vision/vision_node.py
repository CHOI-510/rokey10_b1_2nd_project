# STATUS: DONE | 관제 | 통신·검사 (교체하지 않음). 검출은 detector_template.py, 축 계산은 pca_template.py
"""비전 노드 (real). 카메라는 요청의 view_id 로 고른다. 세 서비스 모두 어떤 카메라든 쓸 수 있다.
  InspectBoard : 후크 ROI 별 점유·공구 종류 (cameras.yaml <카메라>.hook_rois 필요)
                 + 타공판 좌표 (차 있으면 공구 seg 중앙, 비었으면 후크 자리. board_homography 가 있을 때)
  LocateTools  : 검출 -> 축 계산 -> base 좌표 -> 트레이 제외 -> GraspTarget[] + 공구가 든 트레이 칸 (그 카메라의 좌표 보정값 필요)
  LocateHang   : 걸기 직전 손목 카메라. 걸기 모델(ring·pin) -> 같은 프레임의 고리·걸쇠 중심 -> base 좌표
  CaptureImage : 요청 이후에 찍힌 사진 1장
  CheckVision  : 관제 시작 점검. 카메라별 영상·depth·보정값·후크 ROI 와 모델 상태 (로봇은 움직이지 않음)"""

import os

import cv2
import numpy as np
import yaml
from rclpy.callback_groups import ReentrantCallbackGroup
from sensor_msgs.msg import CompressedImage
from work_common import names
from work_common.camera_topics import camera_topics
from work_common.errors import ErrorCode
from work_common.node_base import WorkNode, run_node
from work_common.types import Origin
from work_interfaces.msg import HookState, ViewCheck
from work_interfaces.srv import CaptureImage, CheckVision, InspectBoard, LocateHang, LocateTools

from .board import hook_pixel, hook_state
from .cameras import CameraHub, FrameError
from .data import LOOP_CLASS, PIN_CLASS, RING_CLASS
from .detector_template import Detector      # <- 팀원 코드로 교체할 곳
from .geometry import BoardGeometry, DepthGeometry, HomographyGeometry, MissingCalibration, areas_at
from .geometry_local import to_target
from .depth_quality import grasp_projector
from .detection_refinement import refine
from .pca_grasp import analyze            # <- 팀원 코드로 교체할 곳


class VisionNode(WorkNode):
    def __init__(self):
        super().__init__('work_vision')
        self.declare_parameter('tool_model', '')       # 공구 seg 모델 (.pt)
        conf = self.cfg.load('cameras')['min_confidence']
        self.tool_det = Detector(self.get_parameter('tool_model').value, conf, retina_masks=True)
        self.declare_parameter('hang_model', '')       # 걸기 seg 모델 (.pt): ring, pin 두 클래스
        self.hang_det = Detector(self.get_parameter('hang_model').value, conf)   # <- 팀원 검출기로 바꿔도 됨
        cams = self.cfg.cameras
        ccfg = self.cfg.load('cameras')
        mode = self.declare_parameter('camera_mode', 'topic').value
        fmt = self.declare_parameter('topic_format', 'raw').value
        self.settle_s = ccfg['udp']['settle_s'] if mode == 'udp' else ccfg['settle_s']
        self.frame_timeout_s = ccfg['frame_timeout_s']
        self.hub = CameraHub(self, camera_topics(cams, mode, fmt))
        self.geometry, self.board_geometry = {}, {}
        self._load_geometry(cams)

        g = ReentrantCallbackGroup()
        self.create_service(InspectBoard, names.INSPECT_BOARD, self.inspect_board, callback_group=g)
        self.create_service(LocateTools, names.LOCATE_TOOLS, self.locate, callback_group=g)
        self.create_service(LocateHang, names.LOCATE_HANG, self.locate_hang, callback_group=g)
        self.create_service(CaptureImage, names.CAPTURE_IMAGE, self.capture_image, callback_group=g)
        self.create_service(CheckVision, names.CHECK_VISION, self.check, callback_group=g)
        self.event(f'vision ready camera={mode} tool_model={self.tool_det.ready} '
                   f'hang_model={self.hang_det.ready} geometry={list(self.geometry)}')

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
            if c.get('board_homography') and c.get('board_x_mm') is not None:
                H = self._calib(c['board_homography'])
                if H is not None:
                    self.board_geometry[view] = BoardGeometry(H['H'], c['board_x_mm'])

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
        if req.view_id not in self.cfg.cameras:
            return self._fail(res, ErrorCode.VIEW_NOT_SUPPORTED, req.view_id)
        if not self.tool_det.ready:
            return self._fail(res, ErrorCode.NOT_IMPLEMENTED, 'tool_model not loaded')
        rois = self._hook_rois(req.view_id)
        if not rois:
            return self._fail(res, ErrorCode.NO_CALIBRATION, f'cameras.yaml {req.view_id}.hook_rois')
        board = self.board_geometry.get(req.view_id)
        try:
            dets = self._ignore(req.view_id, self.tool_det.run(self._frame(req.view_id).color))
        except FrameError as e:
            return self._fail(res, e.code, e.reason)
        for hook_id, roi in rois.items():      # ROI 를 안 정한 후크는 보고하지 않음 -> 관제가 쓰지 않음
            occupied, class_id, conf = hook_state(roi, dets, LOOP_CLASS)
            state = HookState(hook_id=hook_id, occupied=occupied, class_id=class_id, confidence=conf)
            if board is not None and (class_id or not occupied):      # 종류를 모르는 공구는 잡지 않으므로 좌표 없음
                try:
                    state.point_mm = [float(v) for v in board.point(hook_pixel(roi, dets, class_id))]
                    state.has_point = True
                except ValueError as e:
                    self.event(f'{hook_id} 좌표 실패: {e}', 'WARN', 'VISION', req.job_id)
            res.hooks.append(state)
        return self._ok(res)

    def _hook_rois(self, view):
        """cameras.yaml <view>.hook_rois 중 board.yaml hooks 에 있고 값이 있는 것."""
        rois = self.cfg.cameras.get(view, {}).get('hook_rois') or {}
        return {h: rois[h] for h in self.cfg.hooks if rois.get(h)}

    def locate(self, req, res):
        view, tray = req.view_id, self.cfg.tray_areas()
        if view not in self.cfg.cameras:
            return self._fail(res, ErrorCode.VIEW_NOT_SUPPORTED, view)
        if view not in self.geometry:
            return self._fail(res, ErrorCode.NO_CALIBRATION, f'{view} 좌표 보정값')
        if tray is None:
            return self._fail(res, ErrorCode.NO_CALIBRATION, 'cameras.yaml tray_half_mm')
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
        failed, calib = self._find_targets(view, geo, frame, tray, set(req.class_filter), res)
        if failed and not res.targets:
            code = ErrorCode.NO_CALIBRATION if calib else ErrorCode.NO_DEPTH if geo.needs_depth else ErrorCode.INTERNAL
            return self._fail(res, code, '; '.join(failed))
        if failed:
            self.event(f'좌표 계산 실패: {"; ".join(failed)}', 'WARN', 'VISION', req.job_id)
        return self._ok(res)

    def _find_targets(self, view, geo, frame, tray, want, res):
        """res.targets·tray_occupied 를 채우고, (좌표를 못 구한 이유들, 모두 설정 누락인지) 를 돌려준다.
        트레이 칸 점유는 class_filter 와 상관없이 모든 공구로 본다 (빈 칸에만 놓기 위해)."""
        dets, failed, calib, occupied = self._ignore(view, self.tool_det.run(frame.color)), [], True, set()
        rejected = refine([d for d in dets if d.class_id in self.cfg.tools], frame.color.shape, view)
        for d in dets:
            if d.class_id not in self.cfg.tools:
                continue
            ys, xs = np.nonzero(d.mask)
            try:
                inside = areas_at(geo.plane_projector(d, frame)((xs.mean(), ys.mean())), tray)
            except ValueError:
                inside = []
            if inside:                                                   # 트레이 공구: 작업자가 쓰는 중
                occupied.update(inside)
                continue
            if want and d.class_id not in want:
                continue
            if id(d) in rejected:
                failed.append(f"{d.class_id}: {rejected[id(d)]}")
                calib = False
                continue
            tool = self.cfg.vision_tool(d.class_id)
            try:
                # Compute PCA first; do not initialize depth projection for invalid masks.
                ax = analyze(d.mask, tool.get('handle_end'), None, class_id=d.class_id)
                project = grasp_projector(geo, d, frame, tool)
                target = to_target(d, ax, project, tool.get('grasp_offset_mm'))
                if areas_at(target.point_mm, tray):                      # 잡을 점이 트레이 안
                    occupied.update(areas_at(target.point_mm, tray))
                else:
                    res.targets.append(target)
            except ValueError as e:
                failed.append(f'{d.class_id}: {e}')
                calib = calib and isinstance(e, MissingCalibration)
        res.tray_occupied = sorted(i for i in occupied if i)
        return failed, calib and bool(failed)

    def locate_hang(self, req, res):
        """고리(ring)·걸쇠(pin) 중심을 같은 프레임에서 base 좌표로. 로봇이 둘의 차이로 걸기 자세를 보정한다.
        고르는 규칙: ring = 신뢰도 최고, pin = 화면 가운데에 가장 가까운 것 (촬영 자세가 그 후크를 보게 robot.yaml hang_view 를 맞춤)."""
        view = req.view_id
        if req.hook_id not in self.cfg.hooks:
            return self._fail(res, ErrorCode.INVALID_REQUEST, f'unknown hook {req.hook_id}')
        if view not in self.cfg.cameras or not self.cfg.is_wrist(view):
            return self._fail(res, ErrorCode.VIEW_NOT_SUPPORTED, f'{view} (손목 카메라만)')
        if view not in self.geometry:
            return self._fail(res, ErrorCode.NO_CALIBRATION, f'{view} 좌표 보정값')
        if not self.hang_det.ready:
            return self._fail(res, ErrorCode.NOT_IMPLEMENTED, 'hang_model not loaded')
        try:
            frame = self._frame(view, depth=True)
        except FrameError as e:
            return self._fail(res, e.code, e.reason)
        frame.capture_posx = list(req.capture_posx)
        dets = [d for d in self.hang_det.run(frame.color) if d.mask.sum() > 20]   # ignore_roi 는 쓰지 않음 (공구를 쥔 화면)
        rings = [d for d in dets if d.class_id == RING_CLASS]
        pins = [d for d in dets if d.class_id == PIN_CLASS]
        if not rings or not pins:
            return self._fail(res, ErrorCode.HANG_NOT_SEEN, f'ring {len(rings)}개, pin {len(pins)}개')
        h, w = frame.color.shape[:2]
        ring = max(rings, key=lambda d: d.confidence)
        pin = min(pins, key=lambda d: float(np.hypot(*(_centroid(d.mask) - (w / 2, h / 2)))))
        geo = self.geometry[view]
        try:
            res.ring_mm = [float(v) for v in geo.projector(ring, frame, {})(_centroid(ring.mask))]
            res.pin_mm = [float(v) for v in geo.projector(pin, frame, {})(_centroid(pin.mask))]
        except ValueError as e:
            return self._fail(res, ErrorCode.NO_DEPTH, str(e))
        if not np.all(np.isfinite([*res.ring_mm, *res.pin_mm])):
            return self._fail(res, ErrorCode.NO_DEPTH, '좌표가 유효하지 않음')
        res.confidence = float(min(ring.confidence, pin.confidence))
        return self._ok(res)

    def capture_image(self, req, res):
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
        return self._ok(res)


    def check(self, req, res):
        """관제 시작 점검. 카메라마다 최근 영상(1초 이내)이 오는지, 손목 카메라는 depth 까지, 보정값·ROI 가 있는지."""
        res.model_ready = self.tool_det.ready
        res.hang_model_ready = self.hang_det.ready
        res.tray_areas_set = self.cfg.tray_areas() is not None
        recent = max(1.0, self.settle_s + 0.5)                     # udp 는 받은 시각이라 조금 더 넓게
        for view in list(req.view_ids) or list(self.cfg.cameras):
            v = ViewCheck(view_id=view, depth_ok=True)
            if view not in self.cfg.cameras:
                v.detail = 'cameras.yaml 에 없는 카메라'
                res.views.append(v)
                continue
            v.calibrated = view in self.geometry or view in self.board_geometry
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


def _centroid(mask):
    ys, xs = np.nonzero(mask)
    return np.array([xs.mean(), ys.mean()])


def main():
    run_node(VisionNode, threads=4)
