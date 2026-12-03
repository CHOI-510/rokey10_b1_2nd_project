"""카메라 설정의 자동 로딩과 명시적 환경변수 우선순위를 검증한다."""
import os
import unittest
from unittest.mock import patch

from fast_api.integrations.camera_defaults import load_camera_defaults
from fast_api.services.camera_service import CameraSettings


class CameraDefaultsTests(unittest.TestCase):
    def test_packaged_defaults_apply_without_export_and_preserve_explicit_override(self):
        with patch.dict(os.environ, {}, clear=True):
            load_camera_defaults()
            self.assertEqual(os.environ['CAMERA_TRANSPORT'], 'auto')
            self.assertEqual(CameraSettings.from_env().transport, 'auto')
        with patch.dict(os.environ, {'CAMERA_TRANSPORT':'topic'}, clear=True):
            load_camera_defaults()
            self.assertEqual(CameraSettings.from_env().transport, 'topic')
