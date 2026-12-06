"""관제 탑뷰 사진과 기존 FastAPI의 보조 영상을 함께 검사한다."""
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import rclpy
import yaml
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from work_common import names
from work_common.config import Config
from work_common.errors import ErrorCode
from work_common.geometry import homography_apply
from work_common.types import Origin
from work_interfaces.srv import LocateHand, LocatePalmMask

from .palm import AmbiguousHands, PalmDetector
from .palm_service import locate_palm_mask
from .camera_client import CameraClient
from .multiview import Observation, VIEWS, fuse


def load_top_view(config_dir):
    config = Config(config_dir)
    camera = config.cameras['top_view']
    path = Path(config.dir) / camera['homography']
    with path.open(encoding='utf-8') as stream:
        matrix = np.asarray(yaml.safe_load(stream)['H'], dtype=float)
    if matrix.shape != (3, 3) or not np.isfinite(matrix).all() or np.linalg.matrix_rank(matrix) != 3:
        raise ValueError(f'유효한 3×3 호모그래피가 필요합니다 ({path})')
    plane_z_mm = float(camera['table_z_mm'])
    if not np.isfinite(plane_z_mm):
        raise ValueError('top_view.table_z_mm 값이 유한해야 합니다')
    return matrix, plane_z_mm


class WorkHand(Node):
    def __init__(self):
        super().__init__('work_hand')
        self.detector = None
        self.fetch_pool = None
        try:
            config_dir = self.declare_parameter('config_dir', '').value
            model_path = self.declare_parameter('model_path', '').value
            model_path = model_path or os.getenv('WORK_HAND_MODEL') or str(Path.home() / 'models' / 'hand_landmarker.task')
            self.image_width = self.declare_parameter('image_width', 640).value
            self.image_height = self.declare_parameter('image_height', 480).value
            min_hand = self.declare_parameter('min_hand_confidence', 0.5).value
            min_handedness = self.declare_parameter('min_handedness_confidence', 0.6).value
            fastapi_url = self.declare_parameter('fastapi_url', os.getenv('FASTAPI_URL', 'http://127.0.0.1:8000')).value
            timeout = self.declare_parameter('camera_timeout_s', .4).value
            self.max_age_s = self.declare_parameter('max_frame_age_s', 1.5).value
            self.max_skew_s = self.declare_parameter('max_camera_skew_s', .5).value
            self.min_views = self.declare_parameter('min_confirming_views', 2).value
            self.mirrored_views = set(self.declare_parameter('mirrored_views', ['']).value)-{''}
            if self.min_views not in (2, 3) or not self.mirrored_views.issubset(VIEWS):
                raise ValueError('min_confirming_views는 2 또는 3, mirrored_views는 카메라 ID 목록이어야 합니다')
            if not all(math.isfinite(v) and v > 0 for v in (timeout, self.max_age_s, self.max_skew_s)) or timeout > 1:
                raise ValueError('영상 시간 설정은 양수여야 하고 camera_timeout_s는 1초 이하여야 합니다')
            self.camera_client = CameraClient(fastapi_url, timeout, self.max_age_s)
            if min(self.image_width, self.image_height) <= 0:
                raise ValueError('보정 영상의 가로·세로 크기는 양수여야 합니다')
            if not (0.0 <= min_hand <= 1.0 and 0.0 <= min_handedness <= 1.0):
                raise ValueError('신뢰도 기준은 0과 1 사이여야 합니다')
            self.matrix, self.plane_z_mm = load_top_view(config_dir)
            reject_multiple = self.declare_parameter('reject_multiple', True).value
            if not reject_multiple:
                raise ValueError('다중 카메라 좌표 반환은 reject_multiple=true가 필요합니다')
            self.detector = PalmDetector(model_path, min_hand, min_handedness, reject_multiple)
            self.fetch_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='hand-camera')
            self.create_service(LocateHand, names.LOCATE_HAND_XY, self.locate)
            # The default mutually-exclusive callback group serializes both model users.
            self.create_service(LocatePalmMask, names.LOCATE_PALM_MASK, self.locate_palm_mask)
        except Exception:
            self.destroy_node()
            raise
        self.get_logger().info(f'세 카메라 손 검출 준비 완료 ({names.LOCATE_HAND_XY}); '
                               f'보조 영상={fastapi_url}, 펼침 확인={self.min_views}/3')

    def locate(self, request, response):
        received_at = time.monotonic()
        response.origin = Origin.REAL.value
        response.stamp = request.image.header.stamp
        if request.view_id != 'top_view' or not request.image.data:
            response.error_code = int(ErrorCode.INVALID_REQUEST)
            response.reason = 'view_id=top_view 및 압축 영상이 필요합니다'
            return response

        stamp = request.image.header.stamp
        if stamp.sec < 0 or not 0 <= stamp.nanosec < 1000000000 or (stamp.sec == 0 and stamp.nanosec == 0):
            response.error_code = int(ErrorCode.INVALID_REQUEST)
            response.reason = '유효한 영상 촬영 시각이 필요합니다'
            return response

        age = (self.get_clock().now().nanoseconds-(stamp.sec*1000000000+stamp.nanosec))/1e9
        if not 0 <= age <= self.max_age_s:
            response.error_code = int(ErrorCode.STALE_FRAME)
            response.reason = '탑뷰 사진이 오래되었거나 카메라와 시계가 일치하지 않습니다'
            return response

        try:
            image = cv2.imdecode(
                np.frombuffer(bytes(request.image.data), dtype=np.uint8),
                cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION,
            )
        except cv2.error:
            image = None
        if image is None or image.shape[:2] != (self.image_height, self.image_width):
            response.error_code = int(ErrorCode.INVALID_REQUEST)
            response.reason = f'보정 해상도와 같은 압축 영상이 필요합니다 ({self.image_width}×{self.image_height})'
            return response

        observations = []
        futures = {view: self.fetch_pool.submit(self.camera_client.fetch, view)
                   for view in ('side_view', 'robot_view')}
        observations.append(self.observe('top_view', image, received_at-age))
        for view, future in futures.items():
            frame = future.result()
            if frame.status != 'ok':
                observations.append(Observation(view, frame.captured_at, status=frame.status, reason=frame.reason))
            else:
                observations.append(self.observe(view, frame.image, frame.captured_at))
        decision = fuse(observations, time.monotonic(), self.min_views, self.max_age_s, self.max_skew_s)
        response.reason = decision.reason
        if observations[0].status == 'inference_error':
            response.error_code = int(ErrorCode.INTERNAL)
            return response

        response.success = True
        palm = decision.palm
        if palm is None:
            return response

        response.found = True
        response.palm_open = decision.approved
        response.confidence = palm.confidence
        response.pixel_uv = [palm.u, palm.v]
        if not decision.approved:
            return response

        with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
            xy = homography_apply(self.matrix, palm.u, palm.v)
        if not np.isfinite(xy).all():
            response.success = False
            response.error_code = int(ErrorCode.NO_CALIBRATION)
            response.reason = '손 중심 픽셀에서 호모그래피가 유효한 좌표를 반환하지 않았습니다'
            return response

        response.has_point = True
        response.point_mm = [float(xy[0]), float(xy[1]), self.plane_z_mm]
        return response

    def locate_palm_mask(self, request, response):
        return locate_palm_mask(self, request, response)

    def observe(self, view, image, captured_at):
        """동일 검출기로 순서대로 처리하며 카메라별 오류와 복수 손을 구분한다."""
        try:
            palm = self.detector.detect(image)
            if palm and view in self.mirrored_views and palm.handedness in ('Left', 'Right'):
                palm = replace(palm, handedness='Right' if palm.handedness == 'Left' else 'Left')
            return Observation(view, captured_at, palm)
        except AmbiguousHands as error:
            return Observation(view, captured_at, status='ambiguous', reason=str(error))
        except (ValueError, RuntimeError, cv2.error) as error:
            return Observation(view, captured_at, status='inference_error', reason=str(error)[:160])

    def destroy_node(self):
        if self.fetch_pool is not None:
            self.fetch_pool.shutdown(wait=True, cancel_futures=True)
            self.fetch_pool = None
        if self.detector is not None:
            self.detector.close()
            self.detector = None
        return super().destroy_node()


def main():
    rclpy.init()
    try:
        try:
            node = WorkHand()
        except (ImportError, KeyError, OSError, RuntimeError, TypeError, ValueError, yaml.YAMLError) as error:
            raise SystemExit(f'work_hand 초기화 실패: {error}') from error
        try:
            rclpy.spin(node)
        except (KeyboardInterrupt, ExternalShutdownException):
            pass
        finally:
            node.destroy_node()
    finally:
        rclpy.try_shutdown()
