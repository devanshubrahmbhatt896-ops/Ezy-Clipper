import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

import numpy as np

from app.candidate_selection import (
    extract_all_words,
    generate_candidate_clips,
    snap_speech_boundaries,
)
from app.framing import (
    DetectionPoint,
    FramingResult,
    build_framing_filter,
    compute_crop_offsets,
    detect_subject_in_frame,
    resolve_smart_framing,
    smooth_trajectory,
)
from app.render import (
    build_scale_crop_filter,
    get_target_dimensions,
    render_candidate_clip,
    RenderError,
)
from app.storage import create_job, get_db, init_db, recover_interrupted_jobs, update_job_status
from app.cancellation import cancellation_registry, JobCancelledError


class TestSmartReframing(unittest.TestCase):
    """Unit tests for smart vertical reframing, subject positioning, and temporal smoothing."""

    def test_off_center_subject_positioning(self):
        """Verify off-center subjects shift crop window correctly while staying clamped."""
        source_w, source_h = 1280, 720
        target_w, target_h = 720, 1280  # 9:16 vertical crop
        scaled_w = int(round(1280 * (1280 / 720) / 2.0)) * 2  # 2276
        max_crop = scaled_w - target_w

        # Center subject (norm_x = 0.5)
        _, _, cx_center, cy_center = compute_crop_offsets(source_w, source_h, target_w, target_h, 0.5, 0.5)
        self.assertEqual(cy_center, 0)
        self.assertEqual(cx_center % 2, 0)  # Must be even for codec alignment
        self.assertAlmostEqual(cx_center, max_crop // 2, delta=2)

        # Subject on the left (norm_x = 0.15)
        _, _, cx_left, _ = compute_crop_offsets(source_w, source_h, target_w, target_h, 0.15, 0.5)
        self.assertEqual(cx_left % 2, 0)
        self.assertLess(cx_left, cx_center)
        self.assertGreaterEqual(cx_left, 0)

        # Subject on the right (norm_x = 0.85)
        _, _, cx_right, _ = compute_crop_offsets(source_w, source_h, target_w, target_h, 0.85, 0.5)
        self.assertEqual(cx_right % 2, 0)
        self.assertGreater(cx_right, cx_center)
        self.assertLessEqual(cx_right, max_crop)

    def test_detection_failure_fallback_to_center(self):
        """When detection finds no subjects, resolve_smart_framing must fall back safely to center crop."""
        temp_dir = Path(tempfile.mkdtemp(prefix="clipper_framing_test_"))
        dummy_video = temp_dir / "empty.mp4"
        dummy_video.write_bytes(b"\x00" * 100)

        try:
            # Resolving framing on video where sampling returns 0 detections
            res = resolve_smart_framing(
                video_path=dummy_video,
                start_sec=0.0,
                end_sec=10.0,
                source_w=1280,
                source_h=720,
                target_w=720,
                target_h=1280,
                smart_framing=True,
            )
            self.assertEqual(res.mode, "center_fallback")
            self.assertFalse(res.has_subject)
            self.assertEqual(res.norm_x, 0.5)
            self.assertEqual(res.norm_y, 0.5)
            self.assertIn("crop=720:1280", res.filter_string)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_disabled_smart_framing_returns_center(self):
        """When smart_framing is explicitly disabled, returns center crop without detection overhead."""
        dummy_video = Path("dummy.mp4")
        res = resolve_smart_framing(
            video_path=dummy_video,
            start_sec=0.0,
            end_sec=10.0,
            source_w=1280,
            source_h=720,
            target_w=720,
            target_h=1280,
            smart_framing=False,
        )
        self.assertEqual(res.mode, "center_fallback")
        self.assertFalse(res.has_subject)
        self.assertEqual(res.sample_count, 0)

    def test_smooth_trajectory_jitter_prevention(self):
        """Small micro-movements must be locked to median static crop to prevent camera jitter."""
        # Detections with slight breathing/head movement (< 7% spread)
        detections = [
            DetectionPoint(time_offset=0.0, norm_x=0.48, norm_y=0.5, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=1.0, norm_x=0.52, norm_y=0.5, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=2.0, norm_x=0.49, norm_y=0.5, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=3.0, norm_x=0.51, norm_y=0.5, confidence=0.9, subject_type="face"),
        ]
        rep_x, rep_y, spread, stype, keyframes = smooth_trajectory(detections, 10.0)
        self.assertLess(spread, 0.07)
        self.assertAlmostEqual(rep_x, 0.5, delta=0.02)
        # Verify keyframes evaluate to static anchors
        self.assertEqual(keyframes[0][1], keyframes[-1][1])

    def test_smooth_trajectory_significant_pan(self):
        """Significant horizontal subject movement must generate smooth pan keyframes."""
        detections = [
            DetectionPoint(time_offset=0.0, norm_x=0.20, norm_y=0.5, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=3.0, norm_x=0.45, norm_y=0.5, confidence=0.9, subject_type="face"),
            DetectionPoint(time_offset=6.0, norm_x=0.75, norm_y=0.5, confidence=0.9, subject_type="face"),
        ]
        rep_x, rep_y, spread, stype, keyframes = smooth_trajectory(detections, 10.0)
        self.assertGreaterEqual(spread, 0.08)
        self.assertGreater(len(keyframes), 1)

        # Filter should use dynamic panning expression
        filter_str, mode = build_framing_filter(
            source_w=1280,
            source_h=720,
            target_w=720,
            target_h=1280,
            crop_x=200,
            crop_y=0,
            keyframes=keyframes,
            clip_duration=10.0,
        )
        self.assertEqual(mode, "smart_pan")
        self.assertIn("crop=720:1280:x='min(max(0,", filter_str)

    def test_all_supported_aspect_ratios(self):
        """Verify reframing behavior across 9:16, 1:1, and 16:9 target exports."""
        source_w, source_h = 1280, 720

        # 9:16 vertical
        w_916, h_916 = get_target_dimensions("9:16")
        self.assertEqual((w_916, h_916), (720, 1280))
        _, _, cx_916, cy_916 = compute_crop_offsets(source_w, source_h, w_916, h_916, 0.5, 0.5)
        self.assertEqual(cy_916, 0)
        self.assertGreater(cx_916, 0)
        self.assertEqual(cx_916 % 2, 0)

        # 1:1 square
        w_11, h_11 = get_target_dimensions("1:1")
        self.assertEqual((w_11, h_11), (720, 720))
        _, _, cx_11, cy_11 = compute_crop_offsets(source_w, source_h, w_11, h_11, 0.5, 0.5)
        self.assertEqual(cy_11, 0)
        self.assertEqual(cx_11, 280)  # (1280 - 720) / 2 = 280
        self.assertEqual(cx_11 % 2, 0)

        # 16:9 landscape match
        w_169, h_169 = get_target_dimensions("16:9")
        self.assertEqual((w_169, h_169), (1280, 720))
        _, _, cx_169, cy_169 = compute_crop_offsets(source_w, source_h, w_169, h_169, 0.5, 0.5)
        self.assertEqual(cx_169, 0)
        self.assertEqual(cy_169, 0)

    def test_detect_subject_in_frame_empty_or_solid(self):
        """Solid single-color frame should cleanly return None without crashing."""
        blank_frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        det = detect_subject_in_frame(blank_frame)
        self.assertIsNone(det)


class TestSpeechBoundaryQuality(unittest.TestCase):
    """Unit tests for word-level speech boundary quality, snapping, and truncation warning."""

    def setUp(self):
        self.sample_words = [
            {"word": "Welcome", "start": 1.0, "end": 1.5},
            {"word": "to", "start": 1.55, "end": 1.7},
            {"word": "the", "start": 1.75, "end": 1.9},
            {"word": "podcast.", "start": 1.95, "end": 2.5},
            {"word": "Today", "start": 3.2, "end": 3.6},
            {"word": "we", "start": 3.65, "end": 3.8},
            {"word": "discuss", "start": 3.85, "end": 4.4},
            {"word": "AI.", "start": 4.45, "end": 4.8},
            {"word": "Thanks", "start": 9.5, "end": 9.9},
            {"word": "for", "start": 9.95, "end": 10.15},
            {"word": "watching!", "start": 10.2, "end": 10.7},
        ]

    def test_extract_all_words_from_segments(self):
        """Extract and sort words from nested segments."""
        segments = [
            {
                "id": 1,
                "start": 1.0,
                "end": 2.5,
                "text": "Welcome to the podcast.",
                "words": [
                    {"word": "Welcome", "start": 1.0, "end": 1.5},
                    {"word": "to", "start": 1.55, "end": 1.7},
                ],
            },
            {
                "id": 2,
                "start": 3.0,
                "end": 4.8,
                "text": "Today we discuss AI.",
                "words": [
                    {"word": "Today", "start": 3.0, "end": 3.5},
                ],
            },
        ]
        words = extract_all_words(segments)
        self.assertEqual(len(words), 3)
        self.assertEqual(words[0]["word"], "Welcome")
        self.assertEqual(words[2]["word"], "Today")

    def test_mid_word_cut_at_start_snapped_before_word(self):
        """If a candidate start cuts midway through a word, snaps before word with pre-roll."""
        # Candidate starts at 1.25s (inside "Welcome" which spans 1.0 to 1.5s)
        s, e, quality, warning, notes = snap_speech_boundaries(
            start_t=1.25,
            end_t=4.8,
            target_dur=3,
            words=self.sample_words,
            source_duration=15.0,
        )
        self.assertLessEqual(s, 1.0)
        self.assertEqual(quality, "adjusted")
        self.assertIsNone(warning)
        self.assertTrue(any("mid-word cut" in n.lower() for n in notes))

    def test_mid_word_cut_at_end_extended_past_word(self):
        """If a candidate end cuts midway through a word, extends past word with trail-off."""
        # Candidate ends at 4.1s (inside "discuss" which spans 3.85 to 4.4s)
        s, e, quality, warning, notes = snap_speech_boundaries(
            start_t=1.0,
            end_t=4.1,
            target_dur=3,
            words=self.sample_words,
            source_duration=15.0,
        )
        self.assertGreaterEqual(e, 4.4)
        self.assertEqual(quality, "adjusted")
        self.assertIsNone(warning)
        self.assertTrue(any("complete utterance" in n.lower() for n in notes))

    def test_sentence_boundary_snapping(self):
        """Candidate end near sentence punctuation snaps to cleanly finish the thought."""
        # Ideal end at 2.3s, but "podcast." ends at 2.5s with sentence period
        s, e, quality, warning, notes = snap_speech_boundaries(
            start_t=1.0,
            end_t=2.3,
            target_dur=2,
            words=self.sample_words,
            source_duration=15.0,
        )
        self.assertGreaterEqual(e, 2.5)
        self.assertEqual(quality, "adjusted")
        self.assertTrue(any("sentence boundary" in n.lower() or "pause" in n.lower() for n in notes))

    def test_source_duration_limit_respected(self):
        """Speech boundary snapping must never exceed source video duration."""
        words_near_eof = [
            {"word": "Closing", "start": 9.5, "end": 10.3},
        ]
        s, e, quality, warning, notes = snap_speech_boundaries(
            start_t=8.0,
            end_t=10.0,
            target_dur=2,
            words=words_near_eof,
            source_duration=10.0,  # Video ends at 10.0s exactly
        )
        self.assertLessEqual(e, 10.0)
        # Should flag truncation risk because the word couldn't be extended past video EOF
        self.assertEqual(quality, "truncation_risk")
        self.assertIsNotNone(warning)

    def test_silence_and_missing_audio_cases(self):
        """When words are empty (silence or non-speech), returns unmodified boundaries without false warnings."""
        s, e, quality, warning, notes = snap_speech_boundaries(
            start_t=5.0,
            end_t=15.0,
            target_dur=10,
            words=[],
            source_duration=20.0,
        )
        self.assertEqual(s, 5.0)
        self.assertEqual(e, 15.0)
        self.assertEqual(quality, "safe")
        self.assertIsNone(warning)

    def test_candidate_generation_includes_boundary_metadata(self):
        """Generated candidates must include speech_boundary_quality and warnings."""
        segments = [
            {
                "id": 1,
                "start": 1.0,
                "end": 2.5,
                "text": "Welcome to the podcast.",
                "words": [
                    {"word": "Welcome", "start": 1.0, "end": 1.5},
                    {"word": "to", "start": 1.55, "end": 1.7},
                    {"word": "the", "start": 1.75, "end": 1.9},
                    {"word": "podcast.", "start": 1.95, "end": 2.5},
                ],
            },
            {
                "id": 2,
                "start": 3.0,
                "end": 11.0,
                "text": "Today we discuss technology and AI advancements in great detail.",
                "words": [
                    {"word": "Today", "start": 3.0, "end": 3.5},
                    {"word": "we", "start": 3.55, "end": 3.8},
                    {"word": "discuss", "start": 3.85, "end": 4.4},
                    {"word": "technology", "start": 4.45, "end": 5.2},
                    {"word": "advancements.", "start": 5.25, "end": 6.5},
                ],
            },
        ]
        candidates = generate_candidate_clips(
            job_id="test_bound_job",
            segments=segments,
            source_duration=15.0,
            target_durations=[10],
            target_clip_count=1,
        )
        self.assertGreater(len(candidates), 0)
        cand = candidates[0]
        self.assertIn(cand.speech_boundary_quality, ("safe", "adjusted", "truncation_risk"))


class TestRenderingAndCancellation(unittest.TestCase):
    """Integration tests for rendering pipeline, smart framing metadata, and cancellation."""

    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp(prefix="clipper_phase3_render_"))
        self.db_path = self.test_dir / "test_clipper.db"

        # Patch paths
        self.patch_db = patch("app.config.settings.DB_PATH", self.db_path)
        self.patch_jobs = patch("app.render.settings.JOBS_DIR", self.test_dir / "jobs")
        self.patch_cfg_jobs = patch("app.config.settings.JOBS_DIR", self.test_dir / "jobs")

        self.patch_db.start()
        self.patch_jobs.start()
        self.patch_cfg_jobs.start()

        init_db()

    def tearDown(self):
        self.patch_db.stop()
        self.patch_jobs.stop()
        self.patch_cfg_jobs.stop()
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_cancellation_during_render_cleans_up_temp_files(self):
        """Cancelled render job raises RenderError and cleans up temporary MP4 file."""
        job_id = "job_cancel_render_test"
        cand_id = "cand_1"
        job_dir = self.test_dir / "jobs" / job_id
        clip_dir = job_dir / "clips" / cand_id
        clip_dir.mkdir(parents=True, exist_ok=True)

        # Create dummy source and candidate
        source_file = job_dir / "source" / "test.mp4"
        source_file.parent.mkdir(parents=True, exist_ok=True)
        source_file.write_bytes(b"\x00" * 50)

        create_job(
            job_id=job_id,
            original_filename="test.mp4",
            safe_filename="test.mp4",
            source_path=source_file,
            file_size_bytes=50,
            durations=[10],
            aspect_ratio="9:16",
            caption_style="clean",
        )
        update_job_status(
            job_id=job_id,
            status="rendering",
            stage="Rendering",
            metadata={"duration_seconds": 10.0, "width": 1280, "height": 720, "has_audio": True},
        )

        cand_json = job_dir / "candidates.json"
        with open(cand_json, "w", encoding="utf-8") as f:
            json.dump({
                "candidates": [{
                    "candidate_id": cand_id,
                    "start_seconds": 0.0,
                    "end_seconds": 5.0,
                    "duration_seconds": 5.0,
                    "aspect_ratio": "9:16",
                }]
            }, f)

        # Mock run_cancellable_subprocess to raise JobCancelledError
        with patch("app.render.run_cancellable_subprocess", side_effect=JobCancelledError(job_id)):
            with self.assertRaises(RenderError) as cm:
                render_candidate_clip(job_id, cand_id, aspect_ratio="9:16")
            self.assertEqual(cm.exception.code, "JOB_CANCELLED")

        # Verify no orphaned temp files remained
        temp_files = list(clip_dir.glob("clip_temp_*.mp4"))
        self.assertEqual(len(temp_files), 0)

    def test_render_candidate_clip_metadata_and_framing(self):
        """Successful render candidate clip writes framing details into clip.json."""
        job_id = "job_framing_meta_test"
        cand_id = "cand_1"
        job_dir = self.test_dir / "jobs" / job_id
        clip_dir = job_dir / "clips" / cand_id
        clip_dir.mkdir(parents=True, exist_ok=True)

        source_file = job_dir / "source" / "test.mp4"
        source_file.parent.mkdir(parents=True, exist_ok=True)
        source_file.write_bytes(b"\x00" * 50)

        create_job(
            job_id=job_id,
            original_filename="test.mp4",
            safe_filename="test.mp4",
            source_path=source_file,
            file_size_bytes=50,
            durations=[10],
            aspect_ratio="9:16",
            caption_style="clean",
        )
        update_job_status(
            job_id=job_id,
            status="rendering",
            stage="Rendering",
            metadata={"duration_seconds": 10.0, "width": 1280, "height": 720, "has_audio": True},
        )

        cand_json = job_dir / "candidates.json"
        with open(cand_json, "w", encoding="utf-8") as f:
            json.dump({
                "candidates": [{
                    "candidate_id": cand_id,
                    "start_seconds": 0.0,
                    "end_seconds": 5.0,
                    "duration_seconds": 5.0,
                    "aspect_ratio": "9:16",
                }]
            }, f)

        mock_result = MagicMock()
        mock_result.returncode = 0

        def fake_subprocess(cmd, **kwargs):
            # Write a non-empty fake output file to the target path
            target_path = Path(cmd[-1])
            target_path.write_bytes(b"\x00" * 1024)
            return mock_result

        with patch("app.render.run_cancellable_subprocess", side_effect=fake_subprocess):
            with patch("app.render.extract_clip_thumbnail", return_value=True):
                with patch("app.render.probe_video", return_value={"duration_seconds": 5.0, "width": 1080, "height": 1920, "has_audio": True}):
                    res = render_candidate_clip(job_id, cand_id, aspect_ratio="9:16", smart_framing=True)

        self.assertFalse(res["cached"])
        self.assertTrue(res["file_path"].exists())
        meta = res["metadata"]
        self.assertTrue(meta["smart_framing"])
        self.assertIn("framing", meta)
        self.assertIn("mode", meta["framing"])
        self.assertIn("crop_x", meta["framing"])

    def test_backward_compatibility_with_projects_and_captions(self):
        """Verifies ASS subtitle chain integrates with scale_crop without breaking filter order."""
        scale_crop = build_scale_crop_filter(720, 1280)
        ass_filename = "captions.ass"
        vf_filter = f"{scale_crop},subtitles={ass_filename}"
        self.assertTrue(vf_filter.startswith("scale="))
        self.assertIn("crop=720:1280", vf_filter)
        self.assertTrue(vf_filter.endswith(",subtitles=captions.ass"))


if __name__ == "__main__":
    unittest.main()
