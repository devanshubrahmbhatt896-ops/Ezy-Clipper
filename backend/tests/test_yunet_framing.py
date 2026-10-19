"""
Unit and integration tests for Phase 3B YuNet face detection and stable framing.
Covers:
- YuNet initialization and successful detections
- Missing model and corrupt/incompatible model fallback
- Haar fallback when YuNet is unavailable
- Center fallback when neither detector finds a face
- Multiple detections avoiding midpoint collapse between speakers
- Stable framing for stationary single subject
- Sustained movement without crop jitter
- Empty, corrupted, or unusable frames
- Backward compatibility of FramingResult
- Valid crop boundaries and even-coordinate alignment
"""

import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

from app.config import (
    YUNET_MODEL_PATH,
    YUNET_SCORE_THRESHOLD,
    YUNET_NMS_THRESHOLD,
)
from app.framing import (
    DetectionPoint,
    FramingResult,
    build_framing_filter,
    cluster_horizontal_positions,
    compute_crop_offsets,
    detect_subject_in_frame,
    get_yunet_detector,
    invalidate_detector_cache,
    resolve_smart_framing,
    smooth_trajectory,
)


class TestYuNetDetectionAndFraming(unittest.TestCase):
    """Test suite for Phase 3B layered detection, YuNet loading, and stable framing."""

    def setUp(self):
        invalidate_detector_cache()

    def tearDown(self):
        invalidate_detector_cache()

    # 1. Model initialization and validation
    def test_yunet_initialization_with_real_model(self):
        """When the real YuNet model exists, it initializes cv2.FaceDetectorYN successfully."""
        if not YUNET_MODEL_PATH.exists():
            self.skipTest("Real YuNet model file not found at " + str(YUNET_MODEL_PATH))

        detector = get_yunet_detector(YUNET_MODEL_PATH)
        self.assertIsNotNone(detector)
        self.assertTrue(hasattr(detector, "detect"))
        self.assertTrue(hasattr(detector, "setInputSize"))

    def test_yunet_fallback_when_model_missing(self):
        """When model file is missing, get_yunet_detector safely returns None without raising."""
        missing_path = Path("nonexistent_path/fake_yunet.onnx")
        detector = get_yunet_detector(missing_path)
        self.assertIsNone(detector)

    def test_yunet_fallback_when_model_corrupt(self):
        """When model file is corrupt or truncated, get_yunet_detector catches error and returns None."""
        with tempfile.NamedTemporaryFile(suffix=".onnx", delete=False) as tmp:
            tmp.write(b"NOT_A_VALID_ONNX_MODEL_HEADER_CORRUPTED_BYTES_1234567890")
            corrupt_path = Path(tmp.name)

        try:
            detector = get_yunet_detector(corrupt_path)
            self.assertIsNone(detector)
        finally:
            if corrupt_path.exists():
                corrupt_path.unlink()

    # 2. Layered detection hierarchy
    def test_layered_detection_yunet_preferred(self):
        """Tier 1: When YuNet finds a face, it is returned without checking Haar cascades."""
        mock_yunet = MagicMock()
        # Mock detection: face at [x=100, y=80, w=60, h=80, ..., score=0.92]
        fake_face = np.array([
            [100.0, 80.0, 60.0, 80.0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0.92]
        ], dtype=np.float32)
        mock_yunet.detect.return_value = (None, fake_face)

        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        mock_haar = MagicMock()

        res = detect_subject_in_frame(
            frame,
            face_cascade=mock_haar,
            body_cascade=mock_haar,
            yunet_detector=mock_yunet,
        )

        self.assertIsNotNone(res)
        norm_x, norm_y, stype = res
        self.assertEqual(stype, "face")
        # center x = (100 + 30) / 480 (due to 480 downscale max dim)
        self.assertAlmostEqual(norm_x, (100 + 30) / 480, delta=0.05)
        # Haar cascade should not be invoked when YuNet succeeds
        mock_haar.detectMultiScale.assert_not_called()

    def test_layered_detection_haar_face_fallback(self):
        """Tier 2a: When YuNet is unavailable or yields no detections, Haar face cascade is used."""
        mock_haar_face = MagicMock()
        mock_haar_face.detectMultiScale.return_value = np.array([[120, 100, 50, 50]])
        mock_haar_body = MagicMock()

        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        res = detect_subject_in_frame(
            frame,
            face_cascade=mock_haar_face,
            body_cascade=mock_haar_body,
            yunet_detector=None,
        )

        self.assertIsNotNone(res)
        norm_x, norm_y, stype = res
        self.assertEqual(stype, "face")
        mock_haar_face.detectMultiScale.assert_called_once()
        mock_haar_body.detectMultiScale.assert_not_called()

    def test_layered_detection_upper_body_fallback(self):
        """Tier 2b: When both YuNet and Haar face find nothing, Upper Body cascade is used."""
        mock_haar_face = MagicMock()
        mock_haar_face.detectMultiScale.return_value = ()
        mock_haar_body = MagicMock()
        mock_haar_body.detectMultiScale.return_value = np.array([[100, 150, 120, 160]])

        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        res = detect_subject_in_frame(
            frame,
            face_cascade=mock_haar_face,
            body_cascade=mock_haar_body,
            yunet_detector=None,
        )

        self.assertIsNotNone(res)
        norm_x, norm_y, stype = res
        self.assertEqual(stype, "body")
        mock_haar_face.detectMultiScale.assert_called_once()
        mock_haar_body.detectMultiScale.assert_called_once()

    def test_layered_detection_center_fallback_when_none_found(self):
        """Tier 3: When all detectors find nothing, detect_subject_in_frame returns None."""
        mock_haar_face = MagicMock()
        mock_haar_face.detectMultiScale.return_value = ()
        mock_haar_body = MagicMock()
        mock_haar_body.detectMultiScale.return_value = ()

        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        res = detect_subject_in_frame(
            frame,
            face_cascade=mock_haar_face,
            body_cascade=mock_haar_body,
            yunet_detector=None,
        )
        self.assertIsNone(res)

    # 3. Framing resilience on unusable frames
    def test_empty_or_unusable_frames(self):
        """Empty, zero-dimension, or None frames return None safely without crashing."""
        self.assertIsNone(detect_subject_in_frame(None))
        self.assertIsNone(detect_subject_in_frame(np.zeros((0, 0, 3), dtype=np.uint8)))
        self.assertIsNone(detect_subject_in_frame(np.zeros((1, 1, 3), dtype=np.uint8)))

    # 4. Multi-person spatial stability & avoiding midpoint collapse
    def test_multi_speaker_alternating_avoids_midpoint_collapse(self):
        """
        When detections alternate between two distinct speakers (X=0.25 vs X=0.75),
        the framing must anchor firmly to a speaker and NOT collapse to the empty midpoint X=0.50.
        """
        detections = [
            DetectionPoint(time_offset=0.0, norm_x=0.25, norm_y=0.45, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=1.0, norm_x=0.75, norm_y=0.45, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=2.0, norm_x=0.25, norm_y=0.45, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=3.0, norm_x=0.75, norm_y=0.45, confidence=0.9, subject_type="face"),
        ]
        rep_x, rep_y, spread, stype, keyframes = smooth_trajectory(detections, 10.0)

        # Must NOT average into empty center 0.50
        self.assertGreater(abs(rep_x - 0.50), 0.15)
        # Must produce a static anchor rather than wild camera whip
        self.assertEqual(keyframes[0][1], keyframes[-1][1])
        self.assertLess(spread, 0.07)

    def test_sustained_speaker_transition(self):
        """
        When there is a sustained shift (> 2.0s continuously with >= 3 samples on the new speaker),
        the framing smoothly shifts from speaker 1 to speaker 2.
        """
        detections = [
            DetectionPoint(time_offset=0.0, norm_x=0.25, norm_y=0.45, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=1.0, norm_x=0.25, norm_y=0.45, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=2.0, norm_x=0.26, norm_y=0.45, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=4.0, norm_x=0.75, norm_y=0.45, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=5.0, norm_x=0.74, norm_y=0.45, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=6.0, norm_x=0.75, norm_y=0.45, confidence=0.9, subject_type="face"),
        ]
        rep_x, rep_y, spread, stype, keyframes = smooth_trajectory(detections, 10.0)

        self.assertGreater(spread, 0.20)
        self.assertGreater(len(keyframes), 2)
        # Keyframe start is on speaker 1, end is on speaker 2
        self.assertAlmostEqual(keyframes[0][1], 0.25, delta=0.05)
        self.assertAlmostEqual(keyframes[-1][1], 0.75, delta=0.05)

    def test_stationary_single_subject_stability(self):
        """Single stationary subject with tiny micro-jitter locks into smart_static mode."""
        detections = [
            DetectionPoint(time_offset=0.0, norm_x=0.51, norm_y=0.5, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=1.0, norm_x=0.49, norm_y=0.5, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=2.0, norm_x=0.50, norm_y=0.5, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=3.0, norm_x=0.52, norm_y=0.5, confidence=0.9, subject_type="face"),
        ]
        rep_x, rep_y, spread, stype, keyframes = smooth_trajectory(detections, 10.0)
        self.assertLess(spread, 0.07)
        self.assertEqual(keyframes[0][1], keyframes[-1][1])

    def test_moving_single_subject_pan(self):
        """Subject translating smoothly across screen generates smart_pan mode."""
        detections = [
            DetectionPoint(time_offset=0.0, norm_x=0.20, norm_y=0.5, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=3.0, norm_x=0.45, norm_y=0.5, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=6.0, norm_x=0.75, norm_y=0.5, confidence=0.9, subject_type="face"),
        ]
        rep_x, rep_y, spread, stype, keyframes = smooth_trajectory(detections, 10.0)
        self.assertGreaterEqual(spread, 0.08)
        self.assertGreater(len(keyframes), 1)

    # 5. Backward compatibility and contracts
    def test_framing_result_fields_and_contract(self):
        """FramingResult dataclass preserves all required fields and attribute access."""
        res = FramingResult(
            mode="smart_static",
            has_subject=True,
            subject_type="face",
            norm_x=0.5,
            norm_y=0.5,
            crop_x=200,
            crop_y=0,
            filter_string="scale=2276:1280,crop=720:1280:200:0",
            sample_count=5,
            movement_spread=0.02,
            cached=False,
        )

        self.assertEqual(res.mode, "smart_static")
        self.assertTrue(res.has_subject)
        self.assertEqual(res.subject_type, "face")
        self.assertEqual(res.norm_x, 0.5)
        self.assertEqual(res.norm_y, 0.5)
        self.assertEqual(res.crop_x, 200)
        self.assertEqual(res.crop_y, 0)
        self.assertEqual(res.filter_string, "scale=2276:1280,crop=720:1280:200:0")
        self.assertEqual(res.sample_count, 5)
        self.assertEqual(res.movement_spread, 0.02)
        self.assertFalse(res.cached)

    def test_even_pixel_alignment_and_valid_bounds(self):
        """Ensure all crop parameters are strictly even integers within scaled frame boundaries."""
        source_w, source_h = 1920, 1080
        target_w, target_h = 720, 1280

        # Test across multiple subject positions
        for norm_x in [0.0, 0.123, 0.50, 0.879, 1.0]:
            scaled_w, scaled_h, crop_x, crop_y = compute_crop_offsets(
                source_w, source_h, target_w, target_h, norm_x=norm_x, norm_y=0.50
            )
            # Even coordinates for YUV420p / H.264 compliance
            self.assertEqual(crop_x % 2, 0, f"crop_x {crop_x} must be even")
            self.assertEqual(crop_y % 2, 0, f"crop_y {crop_y} must be even")
            self.assertEqual(scaled_w % 2, 0, f"scaled_w {scaled_w} must be even")
            self.assertEqual(scaled_h % 2, 0, f"scaled_h {scaled_h} must be even")

            # Within bounds
            self.assertGreaterEqual(crop_x, 0)
            self.assertGreaterEqual(crop_y, 0)
            self.assertLessEqual(crop_x, scaled_w - target_w)
            self.assertLessEqual(crop_y, scaled_h - target_h)

    def test_cluster_horizontal_positions(self):
        """Spatial clustering accurately groups nearby detections."""
        pts = [(0.0, 0.22), (1.0, 0.24), (2.0, 0.78), (3.0, 0.80)]
        clusters = cluster_horizontal_positions(pts, distance_threshold=0.20)
        self.assertEqual(len(clusters), 2)
        self.assertEqual(len(clusters[0]), 2)
        self.assertEqual(len(clusters[1]), 2)


if __name__ == "__main__":
    unittest.main()
