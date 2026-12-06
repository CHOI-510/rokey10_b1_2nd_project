"""ROS 노드나 로봇을 실행하지 않고 실제 서비스 콜백의 응답을 검사한다."""
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np

from work_hand.camera_client import CameraFrame
from work_hand.palm import AmbiguousHands, Palm

try:
    from work_hand.hand_node import WorkHand
    from work_interfaces.srv import LocateHand
except ModuleNotFoundError:
    WorkHand = None


@unittest.skipIf(WorkHand is None, 'ROS 및 빌드된 work_interfaces 환경에서 실행')
class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.image = np.zeros((12, 16, 3), np.uint8)
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.addCleanup(self.pool.shutdown)
        self.hand = Palm(4., 6., .9, True, 'Left', 'open')
        self.state = SimpleNamespace(
            image_width=16, image_height=12, max_age_s=1.5, max_skew_s=.5,
            min_views=2, mirrored_views=set(), fetch_pool=self.pool,
            detector=Mock(), camera_client=Mock(), plane_z_mm=700.,
            matrix=np.diag([2., 3., 1.]),
            get_clock=lambda: SimpleNamespace(now=lambda: SimpleNamespace(nanoseconds=1_000_000_000_000)),
        )
        self.state.observe = lambda *args: WorkHand.observe(self.state, *args)
        self.state.camera_client.fetch.side_effect = lambda view: CameraFrame(view, self.image, time.monotonic(), 'ok')
        self.state.detector.detect.return_value = self.hand
        self.request = LocateHand.Request(view_id='top_view')
        self.request.image.header.stamp.sec = 1000
        self.request.image.data = cv2.imencode('.jpg', self.image)[1].tobytes()

    def locate(self):
        return WorkHand.locate(self.state, self.request, LocateHand.Response())

    def test_three_detections_preserve_top_stamp_and_xy(self):
        reply = self.locate()
        self.assertTrue(reply.success and reply.found and reply.palm_open and reply.has_point)
        self.assertEqual(list(reply.point_mm), [8., 18., 700.])
        self.assertEqual(reply.stamp, self.request.image.header.stamp)
        self.assertEqual(self.state.detector.detect.call_count, 3)
        self.assertEqual({c.args[0] for c in self.state.camera_client.fetch.call_args_list}, {'side_view', 'robot_view'})

    def test_conflict_never_returns_coordinate(self):
        closed = Palm(4., 6., .9, False, 'Left', 'closed')
        self.state.detector.detect.side_effect = [self.hand, self.hand, closed]
        reply = self.locate()
        self.assertTrue(reply.success and reply.found)
        self.assertFalse(reply.palm_open or reply.has_point)

    def test_api_outage_does_not_silently_use_only_top(self):
        self.state.camera_client.fetch.side_effect = lambda view: CameraFrame(view, reason='HTTP 503')
        reply = self.locate()
        self.assertFalse(reply.has_point)
        self.assertIn('HTTP 503', reply.reason)

    def test_ambiguous_auxiliary_blocks_coordinate(self):
        self.state.detector.detect.side_effect = [self.hand, self.hand, AmbiguousHands('여러 손')]
        self.assertFalse(self.locate().has_point)

    def test_mirrored_label_correction(self):
        right = Palm(4., 6., .9, True, 'Right', 'open')
        self.state.mirrored_views = {'side_view'}
        self.state.detector.detect.side_effect = [self.hand, right, self.hand]
        self.assertTrue(self.locate().has_point)

    def test_expired_top_fails_before_api_request(self):
        self.request.image.header.stamp.sec = 998
        reply = self.locate()
        self.assertFalse(reply.success or reply.has_point)
        self.state.camera_client.fetch.assert_not_called()

    def test_no_top_does_not_replace_it_with_auxiliary_xy(self):
        self.state.detector.detect.side_effect = [None, self.hand, self.hand]
        reply = self.locate()
        self.assertFalse(reply.found or reply.has_point)

    def test_inference_error_is_not_no_hand(self):
        self.state.detector.detect.side_effect = [RuntimeError('추론 실패'), self.hand, self.hand]
        reply = self.locate()
        self.assertFalse(reply.success or reply.has_point)
        self.assertIn('inference_error', reply.reason)
