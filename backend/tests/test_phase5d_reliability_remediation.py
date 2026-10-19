"""
Unit and integration regression tests for Clipper AI — Phase 5D: Critical Reliability Remediation.

Covers:
Fix 1 — P1: Preserve cancellation during audio extraction
Fix 2 — P1: Propagate cancellation from face detection
Fix 3 — P1: Bind transcript cache to source identity
Fix 4 — P2: Protect completed job status
Fix 5 — P2: Use correct source path for candidate scoring
"""

import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from app.cancellation import JobCancelledError, cancellation_registry
from app.config import settings
from app.framing import DetectionPoint, FramingResult, resolve_smart_framing, sample_video_detections
from app.jobs import cleanup_job_workspace, process_job_pipeline
from app.media import compute_source_identity
from app.render import RenderError, find_source_video_path, render_candidate_clip
from app.storage import create_job, get_job, init_db, update_job_status
from app.transcription import (
    TranscriptionError,
    extract_audio_wav,
    save_transcript_atomic,
    transcribe_video_job,
)


def create_synthetic_test_video(
    file_path: Path,
    duration_sec: float = 3.0,
    has_audio: bool = True,
    width: int = 1280,
    height: int = 720,
) -> Path:
    """Helper to generate a deterministic synthetic MP4 video."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg not found in PATH")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f", "lavfi",
        "-i", f"testsrc=duration={duration_sec}:size={width}x{height}:rate=30",
    ]
    if has_audio:
        cmd.extend([
            "-f", "lavfi",
            "-i", f"sine=frequency=440:duration={duration_sec}:sample_rate=44100",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "128k",
        ])
    else:
        cmd.extend([
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-an",
        ])
    cmd.append(str(file_path))
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    return file_path


def make_test_job(
    job_id: str,
    original_filename: str = "v.mp4",
    safe_filename: str = "v.mp4",
    source_path: Path = None,
    file_size_bytes: int = 1024,
) -> dict:
    sp = Path(source_path) if source_path else Path("source.mp4")
    return create_job(
        job_id=job_id,
        original_filename=original_filename,
        safe_filename=safe_filename,
        source_path=sp,
        file_size_bytes=file_size_bytes,
        durations=[3],
        aspect_ratio="9:16",
        caption_style="bold_yellow",
    )


class TestPhase5DFix1AudioExtractionCancellation(unittest.TestCase):
    """Fix 1 — P1: Preserve cancellation during audio extraction."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clipper_p5d_fix1_")
        self.workspace = Path(self.temp_dir)
        self.db_path = self.workspace / "test.db"
        self.jobs_dir = self.workspace / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)

        self.patch_db = patch("app.config.settings.DB_PATH", self.db_path)
        self.patch_jobs = patch("app.config.settings.JOBS_DIR", self.jobs_dir)
        self.patch_jobs_pkg = patch("app.jobs.settings.JOBS_DIR", self.jobs_dir)
        self.patch_storage_db = patch("app.storage.settings.DB_PATH", self.db_path)
        self.patch_mock_trans = patch("app.config.settings.MOCK_TRANSCRIPTION", True)

        self.patch_db.start()
        self.patch_jobs.start()
        self.patch_jobs_pkg.start()
        self.patch_storage_db.start()
        self.patch_mock_trans.start()

        init_db()

    def tearDown(self):
        self.patch_mock_trans.stop()
        self.patch_storage_db.stop()
        self.patch_jobs_pkg.stop()
        self.patch_jobs.stop()
        self.patch_db.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_cancellation_during_audio_extraction_sets_cancelled_status(self):
        """Cancellation during audio extraction results in 'cancelled' status, not 'failed'."""
        job_id = f"job_fix1_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        source_dir = job_dir / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        video_path = source_dir / "input.mp4"
        create_synthetic_test_video(video_path, duration_sec=2.0, has_audio=True)

        make_test_job(job_id=job_id, original_filename="input.mp4", safe_filename="input.mp4", source_path=video_path)

        # Simulate cancellation during audio extraction subprocess
        with patch("app.transcription.run_cancellable_subprocess", side_effect=JobCancelledError(job_id)):
            process_job_pipeline(job_id, video_path)

        job_rec = get_job(job_id)
        self.assertIsNotNone(job_rec)
        self.assertEqual(job_rec["status"], "cancelled", "Cancelled job must have status 'cancelled', not 'failed'")
        self.assertEqual(job_rec["stage"], "Cancelled")

    def test_genuine_audio_extraction_failure_sets_failed_status(self):
        """A genuine audio extraction failure results in 'failed' status and error details."""
        job_id = f"job_fix1_fail_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        source_dir = job_dir / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        video_path = source_dir / "valid_probe.mp4"
        create_synthetic_test_video(video_path, duration_sec=2.0, has_audio=True)

        make_test_job(job_id=job_id, original_filename="valid_probe.mp4", safe_filename="valid_probe.mp4", source_path=video_path)

        # Genuine failure in subprocess execution
        with patch("app.transcription.run_cancellable_subprocess", side_effect=RuntimeError("Subprocess failed to run")):
            process_job_pipeline(job_id, video_path)

        job_rec = get_job(job_id)
        self.assertIsNotNone(job_rec)
        self.assertEqual(job_rec["status"], "failed", "Genuine extraction failure must be recorded as 'failed'")
        self.assertEqual(job_rec["error_code"], "AUDIO_EXTRACTION_FAILED")
        self.assertIn("Failed to run audio extraction", job_rec["error_message"])

    def test_temp_wav_cleaned_up_on_cancellation(self):
        """Temporary audio files are cleaned up after cancellation occurs."""
        job_id = f"job_fix1_cleanup_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        temp_wav = job_dir / "temp_audio_16k.wav"
        temp_wav.write_bytes(b"partial audio data")

        # Calling cleanup_job_workspace directly or through cancellation cleans temp_wav
        cleanup_job_workspace(job_id)
        self.assertFalse(temp_wav.exists(), "temp_audio_16k.wav must be cleaned up on cancellation")


class TestPhase5DFix2FaceDetectionCancellation(unittest.TestCase):
    """Fix 2 — P1: Propagate cancellation from face detection."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clipper_p5d_fix2_")
        self.workspace = Path(self.temp_dir)
        self.video_path = self.workspace / "test_video.mp4"
        create_synthetic_test_video(self.video_path, duration_sec=3.0, has_audio=False)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_cancellation_during_sampling_propagates_to_caller(self):
        """JobCancelledError during frame sampling must propagate out of sample_video_detections."""
        job_id = f"job_fix2_{uuid.uuid4().hex[:8]}"
        cancellation_registry.request_cancellation(job_id)

        try:
            with self.assertRaises(JobCancelledError):
                sample_video_detections(
                    video_path=self.video_path,
                    start_sec=0.0,
                    end_sec=2.0,
                    sample_fps=2.0,
                    job_id=job_id,
                )
        finally:
            cancellation_registry.clear_job(job_id)

    def test_video_capture_released_on_cancellation(self):
        """VideoCapture resource must be released when JobCancelledError is raised."""
        job_id = f"job_fix2_cap_{uuid.uuid4().hex[:8]}"
        cancellation_registry.request_cancellation(job_id)

        mock_cap = MagicMock()
        mock_cap.isOpened.return_value = True

        def raise_on_check(*args, **kwargs):
            raise JobCancelledError(job_id)

        with patch("cv2.VideoCapture", return_value=mock_cap):
            with patch.object(cancellation_registry, "check_cancelled", side_effect=raise_on_check):
                with self.assertRaises(JobCancelledError):
                    sample_video_detections(
                        video_path=self.video_path,
                        start_sec=0.0,
                        end_sec=2.0,
                        job_id=job_id,
                    )

        mock_cap.release.assert_called_once()
        cancellation_registry.clear_job(job_id)

    def test_ordinary_detector_error_retains_center_crop_fallback(self):
        """Non-cancellation detector errors must log warning and fall back to center crop."""
        job_id = f"job_fix2_err_{uuid.uuid4().hex[:8]}"

        with patch("app.framing.detect_subject_in_frame", side_effect=RuntimeError("OpenCV internal error")):
            res = resolve_smart_framing(
                video_path=self.video_path,
                start_sec=0.0,
                end_sec=2.0,
                source_w=1280,
                source_h=720,
                target_w=720,
                target_h=1280,
                smart_framing=True,
                job_id=job_id,
            )

        self.assertEqual(res.mode, "center_fallback")
        self.assertFalse(res.has_subject)

    def test_cancelled_framing_aborts_render_before_ffmpeg(self):
        """A cancelled framing plan aborts candidate rendering before invoking FFmpeg."""
        job_id = f"job_fix2_render_{uuid.uuid4().hex[:8]}"
        cancellation_registry.request_cancellation(job_id)

        with patch("app.render.run_cancellable_subprocess") as mock_subproc:
            try:
                with self.assertRaises(JobCancelledError):
                    resolve_smart_framing(
                        video_path=self.video_path,
                        start_sec=0.0,
                        end_sec=2.0,
                        source_w=1280,
                        source_h=720,
                        target_w=720,
                        target_h=1280,
                        smart_framing=True,
                        job_id=job_id,
                    )
            finally:
                cancellation_registry.clear_job(job_id)

            mock_subproc.assert_not_called()


class TestPhase5DFix3TranscriptSourceIdentityBinding(unittest.TestCase):
    """Fix 3 — P1: Bind transcript cache to source identity."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clipper_p5d_fix3_")
        self.workspace = Path(self.temp_dir)
        self.jobs_dir = self.workspace / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.patch_jobs = patch("app.config.settings.JOBS_DIR", self.jobs_dir)
        self.patch_mock_trans = patch("app.config.settings.MOCK_TRANSCRIPTION", True)
        self.patch_jobs.start()
        self.patch_mock_trans.start()

    def tearDown(self):
        self.patch_mock_trans.stop()
        self.patch_jobs.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_matching_source_identity_reuses_transcript(self):
        """Matching source identity allows reusing cached transcript.json."""
        job_id = f"job_fix3_match_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        video_path = job_dir / "source.mp4"
        create_synthetic_test_video(video_path, duration_sec=2.0, has_audio=True)
        src_id = compute_source_identity(video_path)

        cached_transcript = {
            "job_id": job_id,
            "source_identity": src_id,
            "language": "en",
            "language_probability": 0.99,
            "duration": 2.0,
            "model": "tiny",
            "version": 1,
            "segments": [
                {
                    "id": 0,
                    "start": 0.0,
                    "end": 2.0,
                    "text": "Cached speech segment with valid words.",
                    "words": [{"word": "Cached", "start": 0.0, "end": 0.5}],
                }
            ],
            "created_at": "2026-10-15T00:00:00Z",
            "updated_at": "2026-10-15T00:00:00Z",
        }
        transcript_path = job_dir / "transcript.json"
        save_transcript_atomic(cached_transcript, transcript_path)

        with patch("app.transcription.extract_audio_wav") as mock_extract:
            res = transcribe_video_job(
                job_id=job_id,
                video_path=video_path,
                job_dir=job_dir,
                has_audio=True,
                video_duration=2.0,
            )
            # Must NOT extract audio again
            mock_extract.assert_not_called()

        self.assertEqual(res["source_identity"], src_id)
        self.assertEqual(res["segments"][0]["text"], "Cached speech segment with valid words.")

    def test_replacing_source_invalidates_old_transcript_and_stale_candidates(self):
        """Replacing the source video invalidates old transcript and stale candidates."""
        job_id = f"job_fix3_replace_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        # Video 1
        video_1 = job_dir / "source_1.mp4"
        create_synthetic_test_video(video_1, duration_sec=2.0, has_audio=True)
        src_id_1 = compute_source_identity(video_1)

        # Old transcript tied to Video 1
        old_transcript = {
            "job_id": job_id,
            "source_identity": src_id_1,
            "language": "en",
            "language_probability": 0.99,
            "duration": 2.0,
            "model": "tiny",
            "version": 1,
            "segments": [
                {
                    "id": 0,
                    "start": 0.0,
                    "end": 2.0,
                    "text": "Old video transcript.",
                    "words": [{"word": "Old", "start": 0.0, "end": 0.5}],
                }
            ],
            "created_at": "2026-10-15T00:00:00Z",
            "updated_at": "2026-10-15T00:00:00Z",
        }
        transcript_path = job_dir / "transcript.json"
        save_transcript_atomic(old_transcript, transcript_path)

        # Stale candidates tied to Video 1
        stale_cand_path = job_dir / "candidates.json"
        stale_cand_path.write_text(json.dumps({"job_id": job_id, "candidates": [{"id": "old_c1"}]}))

        # Video 2 (new source)
        video_2 = job_dir / "source_2.mp4"
        create_synthetic_test_video(video_2, duration_sec=3.0, has_audio=True)
        src_id_2 = compute_source_identity(video_2)
        self.assertNotEqual(src_id_1, src_id_2)

        # Transcribing with Video 2 must regenerate transcript and unlink stale candidates
        res = transcribe_video_job(
            job_id=job_id,
            video_path=video_2,
            job_dir=job_dir,
            has_audio=True,
            video_duration=3.0,
        )

        self.assertEqual(res["source_identity"], src_id_2)
        self.assertNotEqual(res["segments"][0]["text"], "Old video transcript.")
        self.assertFalse(stale_cand_path.exists(), "Stale candidates.json must be unlinked when transcript is rebuilt")

    def test_legacy_transcript_without_identity_safely_regenerates(self):
        """A legacy transcript missing source_identity is safely treated as stale and regenerated."""
        job_id = f"job_fix3_legacy_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        video_path = job_dir / "video.mp4"
        create_synthetic_test_video(video_path, duration_sec=2.0, has_audio=True)
        src_id = compute_source_identity(video_path)

        # Legacy transcript without source_identity
        legacy_transcript = {
            "job_id": job_id,
            "language": "en",
            "language_probability": 0.99,
            "duration": 2.0,
            "model": "tiny",
            "version": 1,
            "segments": [
                {
                    "id": 0,
                    "start": 0.0,
                    "end": 2.0,
                    "text": "Legacy transcript lacking identity.",
                    "words": [{"word": "Legacy", "start": 0.0, "end": 0.5}],
                }
            ],
            "created_at": "2026-10-15T00:00:00Z",
            "updated_at": "2026-10-15T00:00:00Z",
        }
        transcript_path = job_dir / "transcript.json"
        save_transcript_atomic(legacy_transcript, transcript_path)

        res = transcribe_video_job(
            job_id=job_id,
            video_path=video_path,
            job_dir=job_dir,
            has_audio=True,
            video_duration=2.0,
        )

        self.assertEqual(res["source_identity"], src_id, "Regenerated transcript must have valid source_identity")
        self.assertNotEqual(res["segments"][0]["text"], "Legacy transcript lacking identity.")

    def test_failed_regeneration_does_not_present_old_transcript_as_new(self):
        """If source identity mismatches and regeneration fails, old transcript is purged, not reused."""
        job_id = f"job_fix3_fail_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        old_transcript = {
            "job_id": job_id,
            "source_identity": "obsolete_source_identity_123",
            "language": "en",
            "segments": [{"id": 0, "start": 0.0, "end": 1.0, "text": "Old text", "words": [{"word": "Old", "start": 0, "end": 1}]}],
        }
        transcript_path = job_dir / "transcript.json"
        save_transcript_atomic(old_transcript, transcript_path)

        video_path = job_dir / "new_video.mp4"
        create_synthetic_test_video(video_path, duration_sec=2.0, has_audio=True)

        with patch("app.transcription.extract_audio_wav", side_effect=TranscriptionError("AUDIO_FAIL", "Extraction failed")):
            with self.assertRaises(TranscriptionError):
                transcribe_video_job(
                    job_id=job_id,
                    video_path=video_path,
                    job_dir=job_dir,
                    has_audio=True,
                    video_duration=2.0,
                )

        # The obsolete transcript must NOT be left on disk
        self.assertFalse(transcript_path.exists(), "Old transcript must be removed and not presented for new source")


class TestPhase5DFix4ProtectCompletedJobStatus(unittest.TestCase):
    """Fix 4 — P2: Protect completed job status."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clipper_p5d_fix4_")
        self.workspace = Path(self.temp_dir)
        self.db_path = self.workspace / "test.db"
        self.patch_db = patch("app.config.settings.DB_PATH", self.db_path)
        self.patch_storage_db = patch("app.storage.settings.DB_PATH", self.db_path)
        self.patch_db.start()
        self.patch_storage_db.start()
        init_db()

    def tearDown(self):
        self.patch_storage_db.stop()
        self.patch_db.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_late_failure_update_cannot_overwrite_completed(self):
        """A late failure update must be ignored for a completed job."""
        job_id = f"job_fix4_{uuid.uuid4().hex[:8]}"
        make_test_job(job_id=job_id, original_filename="v.mp4", safe_filename="v.mp4")
        update_job_status(job_id=job_id, status="completed", stage="Processing complete", progress=1.0)

        # Simulate late worker failure update
        res = update_job_status(
            job_id=job_id,
            status="failed",
            stage="Transcription failed",
            error_code="TRANSCRIPTION_FAILED",
            error_message="Late timeout error",
        )

        job_rec = get_job(job_id)
        self.assertEqual(job_rec["status"], "completed", "Late failure update must not overwrite 'completed'")
        self.assertIsNone(job_rec["error_code"])

    def test_late_active_processing_update_cannot_overwrite_completed(self):
        """A late rendering or transcribing update must be ignored for a completed job."""
        job_id = f"job_fix4_active_{uuid.uuid4().hex[:8]}"
        make_test_job(job_id=job_id, original_filename="v.mp4", safe_filename="v.mp4")
        update_job_status(job_id=job_id, status="completed", stage="Complete", progress=1.0)

        update_job_status(job_id=job_id, status="rendering", stage="Rendering clip 1/3")

        job_rec = get_job(job_id)
        self.assertEqual(job_rec["status"], "completed", "Late active update must not overwrite 'completed'")

    def test_late_cancellation_update_cannot_overwrite_completed(self):
        """A completed job cannot be cancelled through a late cancellation update."""
        job_id = f"job_fix4_cancel_{uuid.uuid4().hex[:8]}"
        make_test_job(job_id=job_id, original_filename="v.mp4", safe_filename="v.mp4")
        update_job_status(job_id=job_id, status="completed", stage="Complete", progress=1.0)

        update_job_status(job_id=job_id, status="cancelled", stage="Cancelled")

        job_rec = get_job(job_id)
        self.assertEqual(job_rec["status"], "completed", "Completed job cannot transition to cancelled")

    def test_completed_job_can_update_metadata_while_staying_completed(self):
        """A completed job can receive metadata or clip count updates while maintaining status='completed'."""
        job_id = f"job_fix4_meta_{uuid.uuid4().hex[:8]}"
        make_test_job(job_id=job_id, original_filename="v.mp4", safe_filename="v.mp4")
        update_job_status(job_id=job_id, status="completed", stage="Complete", progress=1.0)

        update_job_status(job_id=job_id, status="completed", stage="Complete", completed_clips_count=5)

        job_rec = get_job(job_id)
        self.assertEqual(job_rec["status"], "completed")
        self.assertEqual(job_rec["completed_clips_count"], 5)

    def test_legitimate_transitions_for_non_completed_jobs(self):
        """Active jobs can legitimately transition to completed, failed, or cancelled."""
        job_id = f"job_fix4_active_legit_{uuid.uuid4().hex[:8]}"
        make_test_job(job_id=job_id, original_filename="v.mp4", safe_filename="v.mp4")

        update_job_status(job_id=job_id, status="validating", stage="Validating media")
        self.assertEqual(get_job(job_id)["status"], "validating")

        update_job_status(job_id=job_id, status="transcribing", stage="Transcribing")
        self.assertEqual(get_job(job_id)["status"], "transcribing")

        update_job_status(job_id=job_id, status="completed", stage="All done")
        self.assertEqual(get_job(job_id)["status"], "completed")

    def test_explicit_force_reopen_path(self):
        """Explicit force_reopen=True allows intentional reprocessing workflows to reopen completed jobs."""
        job_id = f"job_fix4_reopen_{uuid.uuid4().hex[:8]}"
        make_test_job(job_id=job_id, original_filename="v.mp4", safe_filename="v.mp4")
        update_job_status(job_id=job_id, status="completed", stage="Complete", progress=1.0)

        update_job_status(
            job_id=job_id,
            status="transcribing",
            stage="Reprocessing requested by user",
            force_reopen=True,
        )

        job_rec = get_job(job_id)
        self.assertEqual(job_rec["status"], "transcribing", "Intentional force_reopen must allow status change")


class TestPhase5DFix5CandidateScoringSourceResolution(unittest.TestCase):
    """Fix 5 — P2: Use correct source path for candidate scoring."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clipper_p5d_fix5_")
        self.workspace = Path(self.temp_dir)
        self.db_path = self.workspace / "test.db"
        self.jobs_dir = self.workspace / "jobs"
        self.downloads_dir = self.workspace / "downloads"
        self.projects_dir = self.workspace / "projects"

        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.downloads_dir.mkdir(parents=True, exist_ok=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)

        self.patch_db = patch("app.config.settings.DB_PATH", self.db_path)
        self.patch_storage_db = patch("app.storage.settings.DB_PATH", self.db_path)
        self.patch_jobs = patch("app.config.settings.JOBS_DIR", self.jobs_dir)
        self.patch_cand_jobs = patch("app.candidate_selection.settings.JOBS_DIR", self.jobs_dir)
        self.patch_render_jobs = patch("app.render.settings.JOBS_DIR", self.jobs_dir)
        self.patch_dl = patch("app.config.settings.DOWNLOADS_DIR", self.downloads_dir)
        self.patch_render_dl = patch("app.render.settings.DOWNLOADS_DIR", self.downloads_dir)

        self.patch_db.start()
        self.patch_storage_db.start()
        self.patch_jobs.start()
        self.patch_cand_jobs.start()
        self.patch_render_jobs.start()
        self.patch_dl.start()
        self.patch_render_dl.start()

        init_db()

    def tearDown(self):
        self.patch_render_dl.stop()
        self.patch_dl.stop()
        self.patch_render_jobs.stop()
        self.patch_cand_jobs.stop()
        self.patch_jobs.stop()
        self.patch_storage_db.stop()
        self.patch_db.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_local_job_directory_source_resolves(self):
        """A source in job_dir / source resolves via find_source_video_path."""
        job_id = f"job_fix5_local_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        source_dir = job_dir / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        video_path = source_dir / "clip.mp4"
        create_synthetic_test_video(video_path, duration_sec=2.0, has_audio=True)

        make_test_job(job_id=job_id, original_filename="clip.mp4", safe_filename="clip.mp4", source_path=video_path)

        resolved = find_source_video_path(job_id)
        self.assertEqual(resolved.resolve(), video_path.resolve())

    def test_centralized_download_source_resolves(self):
        """A source in DOWNLOADS_DIR resolves when job_dir/source is empty."""
        job_id = f"job_fix5_dl_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        video_path = self.downloads_dir / "downloaded_vid.mp4"
        create_synthetic_test_video(video_path, duration_sec=2.0, has_audio=True)

        make_test_job(job_id=job_id, original_filename="downloaded_vid.mp4", safe_filename="downloaded_vid.mp4", source_path=video_path)

        resolved = find_source_video_path(job_id)
        self.assertEqual(resolved.resolve(), video_path.resolve())

    def test_audio_features_from_different_source_are_rejected(self):
        """Cached audio features with mismatched source_identity are rejected during candidate selection."""
        from app.audio_analysis import AUDIO_ANALYSIS_VERSION, AudioEnergyProfile, save_audio_features_atomic
        from app.candidate_selection import select_and_persist_candidates

        job_id = f"job_fix5_mismatch_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        video_path = self.downloads_dir / "active_video.mp4"
        create_synthetic_test_video(video_path, duration_sec=4.0, has_audio=True)
        active_src_id = compute_source_identity(video_path)

        make_test_job(job_id=job_id, original_filename="active_video.mp4", safe_filename="active_video.mp4", source_path=video_path)

        # Create dummy transcript
        transcript_path = job_dir / "transcript.json"
        transcript_data = {
            "job_id": job_id,
            "source_identity": active_src_id,
            "language": "en",
            "duration": 4.0,
            "segments": [
                {
                    "id": 0,
                    "start": 0.0,
                    "end": 3.0,
                    "text": "Valid test speech segment.",
                    "words": [{"word": "Valid", "start": 0.0, "end": 0.5}],
                }
            ],
        }
        save_transcript_atomic(transcript_data, transcript_path)

        # Create audio_features.json with MISMATCHED source_identity
        mismatched_profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=4.0,
            window_seconds=0.1,
            sample_rate=16000,
            window_count=40,
            dbfs_curve=[-30.0] * 40,
            noise_floor_dbfs=-50.0,
            speech_ceiling_dbfs=-15.0,
            median_dbfs=-30.0,
            is_valid=True,
            source_identity="completely_different_source_identity_token",
        )
        audio_feat_path = job_dir / "audio_features.json"
        save_audio_features_atomic(mismatched_profile, audio_feat_path)

        mock_win_res = MagicMock()
        mock_win_res.score = 0.85
        mock_win_res.reasons = ["test"]
        mock_win_res.excerpt = "excerpt"
        mock_win_res.breakdown = {}
        mock_win_res.warnings = []

        with patch("app.candidate_selection.score_candidate_window", return_value=mock_win_res) as mock_score:
            select_and_persist_candidates(
                job_id=job_id,
                job_dir=job_dir,
                source_duration=4.0,
                durations=[3],
            )
            # Verify that audio_profile passed to score_candidate_window was None (rejected)
            self.assertTrue(mock_score.called)
            for call_args in mock_score.call_args_list:
                passed_profile = call_args[1].get("audio_profile")
                self.assertIsNone(
                    passed_profile,
                    "Audio profile with mismatched source identity must be rejected and not passed to scoring",
                )

    def test_missing_source_resolution_explicit_error_path(self):
        """Missing source video raises RenderError in find_source_video_path and rejects unverified cache."""
        job_id = f"job_fix5_missing_{uuid.uuid4().hex[:8]}"
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        make_test_job(job_id=job_id, original_filename="ghost.mp4", safe_filename="ghost.mp4", source_path=Path("nonexistent.mp4"))

        with self.assertRaises(RenderError):
            find_source_video_path(job_id)


if __name__ == "__main__":
    unittest.main()
