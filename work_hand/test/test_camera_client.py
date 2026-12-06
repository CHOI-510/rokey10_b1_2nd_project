import io
import time
import unittest
from email.message import Message
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import cv2
import numpy as np

from work_hand.camera_client import CameraClient, MAX_BYTES


class Response(io.BytesIO):
    status = 200

    def __init__(self, data, age='.05', content_type='image/jpeg'):
        super().__init__(data)
        self.headers = Message()
        self.headers['Content-Type'] = content_type
        self.headers['X-Camera-Age-S'] = age


class CameraTests(unittest.TestCase):
    def setUp(self):
        self.client = CameraClient('http://127.0.0.1:8000')
        self.jpeg = cv2.imencode('.jpg', np.zeros((12, 16, 3), np.uint8))[1].tobytes()

    def fetch(self, response):
        opener = Mock()
        opener.open.return_value = response
        with patch('work_hand.camera_client.build_opener', return_value=opener):
            frame = self.client.fetch('robot_view')
        return frame, opener

    def test_jpeg_and_existing_camera_name(self):
        frame, opener = self.fetch(Response(self.jpeg))
        self.assertEqual(frame.status, 'ok')
        self.assertEqual(frame.image.shape, (12, 16, 3))
        self.assertGreater(time.monotonic()-frame.captured_at, .049)
        self.assertIn('ROBOT%20GRIPPER/frame', opener.open.call_args.args[0].full_url)

    def test_invalid_age_is_not_used(self):
        for age in ('nan', '-1', 'inf', 'invalid'):
            with self.subTest(age=age):
                self.assertEqual(self.fetch(Response(self.jpeg, age))[0].status, 'unavailable')

    def test_old_cache_is_excluded(self):
        self.assertEqual(self.fetch(Response(self.jpeg, '2'))[0].status, 'stale')

    def test_corrupt_and_oversized_jpeg(self):
        for body in (b'bad', b'\xff\xd8invalid\xff\xd9', b'\xff\xd8'+b'x'*MAX_BYTES):
            self.assertEqual(self.fetch(Response(body))[0].status, 'unavailable')

    def test_wrong_content_type(self):
        self.assertEqual(self.fetch(Response(self.jpeg, content_type='application/json'))[0].status, 'unavailable')

    def test_503_and_timeout_are_distinct_from_detection(self):
        for error in (HTTPError('http://localhost', 503, 'No signal', {}, None), TimeoutError('timeout')):
            with patch('work_hand.camera_client.build_opener') as build:
                build.return_value.open.side_effect = error
                frame = self.client.fetch('side_view')
            self.assertEqual(frame.status, 'unavailable')
            self.assertIsNone(frame.image)

    def test_bad_base_url(self):
        for url in ('ws://localhost', 'http://', 'http://localhost?x=y'):
            with self.assertRaises(ValueError):
                CameraClient(url)


if __name__ == '__main__':
    unittest.main()
