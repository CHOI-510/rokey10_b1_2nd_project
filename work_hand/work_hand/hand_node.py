"""Detect a palm in top-view or wrist RGB; only top-view has a planar BASE estimate."""
import os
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
from work_interfaces.srv import LocateHand

from .palm import AmbiguousHands, PalmDetector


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
        try:
            config_dir = self.declare_parameter('config_dir', '').value
            model_path = self.declare_parameter('model_path', os.getenv('WORK_HAND_MODEL', '')).value
            self.image_width = self.declare_parameter('image_width', 640).value
            self.image_height = self.declare_parameter('image_height', 480).value
            min_hand = self.declare_parameter('min_hand_confidence', 0.5).value
            min_handedness = self.declare_parameter('min_handedness_confidence', 0.6).value
            if min(self.image_width, self.image_height) <= 0:
                raise ValueError('보정 영상의 가로·세로 크기는 양수여야 합니다')
            if not (0.0 <= min_hand <= 1.0 and 0.0 <= min_handedness <= 1.0):
                raise ValueError('신뢰도 기준은 0과 1 사이여야 합니다')
            self.matrix, self.plane_z_mm = load_top_view(config_dir)
            reject_multiple = self.declare_parameter('reject_multiple', True).value
            self.detector = PalmDetector(model_path, min_hand, min_handedness, reject_multiple)
            self.create_service(LocateHand, names.LOCATE_HAND_XY, self.locate)
        except Exception:
            self.destroy_node()
            raise
        self.get_logger().info(f'탑뷰 손 검출 서비스 준비 완료 ({names.LOCATE_HAND_XY})')

    def locate(self, request, response):
        response.origin = Origin.REAL.value
        response.stamp = request.image.header.stamp
        if request.view_id not in ('top_view', 'robot_view') or not request.image.data:
            response.error_code = int(ErrorCode.INVALID_REQUEST)
            response.reason = 'view_id=top_view 또는 robot_view 및 압축 영상이 필요합니다'
            return response

        stamp = request.image.header.stamp
        if stamp.sec < 0 or not 0 <= stamp.nanosec < 1000000000 or (stamp.sec == 0 and stamp.nanosec == 0):
            response.error_code = int(ErrorCode.INVALID_REQUEST)
            response.reason = '유효한 영상 촬영 시각이 필요합니다'
            return response

        try:
            image = cv2.imdecode(
                np.frombuffer(bytes(request.image.data), dtype=np.uint8),
                cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION,
            )
        except cv2.error:
            image = None
        if image is None or (request.view_id == 'top_view' and image.shape[:2] != (self.image_height, self.image_width)):
            response.error_code = int(ErrorCode.INVALID_REQUEST)
            response.reason = f'보정 해상도와 같은 압축 영상이 필요합니다 ({self.image_width}×{self.image_height})'
            return response

        try:
            palm = self.detector.detect(image)
        except AmbiguousHands as error:
            response.success = True
            response.reason = str(error)
            return response
        except (ValueError, RuntimeError, cv2.error) as error:
            response.error_code = int(ErrorCode.INTERNAL)
            response.reason = f'MediaPipe 손 검출 실패: {error}'
            return response

        response.success = True
        if palm is None:
            response.reason = '영상에서 손을 검출하지 못했습니다'
            return response

        response.found = True
        response.palm_open = palm.is_open
        response.confidence = palm.confidence
        response.pixel_uv = [palm.u, palm.v]
        if not palm.is_open:
            response.reason = '손가락이 충분히 펴지지 않았습니다'
            return response

        if request.view_id == 'robot_view':
            # Native wrist RGB pixel coordinates; no top-view homography.
            response.has_point = False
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

    def destroy_node(self):
        if self.detector is not None:
            self.detector.close()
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
