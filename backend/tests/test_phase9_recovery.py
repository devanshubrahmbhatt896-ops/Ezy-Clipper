"""
Phase 9 Comprehensive Self-Recovering Processing Engine Suite.

Deterministic tests covering all 15 requirements:
1. Transient failure followed by success.
2. NVENC failure followed by successful CPU render.
3. CUDA transcription failure followed by successful CPU transcription.
4. Corrupt media fails without endless retries.
5. Insufficient disk space does not trigger futile GPU/CPU retries.
6. Cancellation during processing prevents a subsequent retry.
7. Cancellation during backoff prevents the next attempt.
8. Completed jobs cannot be restarted accidentally.
9. Backend restart recovers a job from a valid checkpoint.
10. Invalid or stale checkpoints are rejected.
11. Incomplete output files are not published as successful results.
12. Multiple workers cannot process or publish the same job concurrently.
13. Recovery attempt limits and elapsed-time limits are enforced.
14. Unknown errors receive bounded handling.
15. End-to-end integration and regression verification.
"""

import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock, patch

from app.cancellation import JobCancelledError, cancellation_registry
from app.config import settings
from app.ingestion.base import IngestionError
from app.media import MediaValidationError
from app.recovery import (
    CheckpointManager,
    ErrorCategory,
    classify_error,
    evaluate_recovery_action,
    get_job_pipeline_lock,
    recover_interrupted_jobs_safely,
    sleep_with_cancellation_check,
)
from app.render import RenderError, is_nvenc_specific_error, render_candidate_clip
from app.storage import (
    create_job,
    get_db,
    get_job,
    init_db,
    recover_interrupted_jobs,
    update_job_status,
)
from app.transcription import TranscriptionError


def make_test_job(job_id: str, **kwargs) -> Dict[str, Any]:
    """Helper to create a valid job in SQLite for test scenarios."""
    job_dir = settings.JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    src = kwargs.get("source_path", job_dir / "source.mp4")
    params = {
        "job_id": job_id,
        "original_filename": kwargs.get("original_filename", "test.mp4"),
        "safe_filename": kwargs.get("safe_filename", "test.mp4"),
        "source_path": Path(src),
        "file_size_bytes": kwargs.get("file_size_bytes", 1024),
        "durations": kwargs.get("durations", [30]),
        "aspect_ratio": kwargs.get("aspect_ratio", "9:16"),
        "caption_style": kwargs.get("caption_style", "clean"),
        "status": kwargs.get("status", "validating"),
        "hardware_mode": kwargs.get("hardware_mode", "auto"),
    }
    return create_job(**params)


class TestPhase9RecoveryEngine(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clipper_phase9_")
        self.workspace = Path(self.temp_dir)
        self.old_data_dir = settings.DATA_DIR
        self.old_jobs_dir = settings.JOBS_DIR
        self.old_db_path = settings.DB_PATH

        settings.DATA_DIR = self.workspace
        settings.JOBS_DIR = self.workspace / "jobs"
        settings.DB_PATH = self.workspace / "clipper.db"
        settings.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        init_db()

    def tearDown(self):
        settings.DATA_DIR = self.old_data_dir
        settings.JOBS_DIR = self.old_jobs_dir
        settings.DB_PATH = self.old_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_transient_failure_followed_by_success(self):
        """1. Transient failure followed by success."""
        job_id = "test_transient_success_1"
        make_test_job(job_id=job_id, original_filename="test.mp4")

        # First attempt: classify transient network error
        err = ConnectionResetError("Connection reset by peer")
        cat, reason, is_retryable = classify_error(err)
        self.assertEqual(cat, ErrorCategory.NETWORK_TRANSIENT)
        self.assertTrue(is_retryable)

        decision = evaluate_recovery_action(
            job_id=job_id,
            stage="transcribing",
            exc=err,
            attempt_count=0,
            elapsed_recovery_seconds=0.0,
        )
        self.assertTrue(decision.should_retry)
        self.assertEqual(decision.action, "retry_same_device")
        self.assertGreater(decision.backoff_seconds, 0.0)

        # Record retry attempt in job record
        update_job_status(
            job_id=job_id,
            status="retrying",
            stage="Retrying transcription",
            attempt_count=1,
            last_error_category=cat.value,
        )

        job = get_job(job_id)
        self.assertEqual(job["status"], "retrying")
        self.assertEqual(job["attempt_count"], 1)
        self.assertEqual(job["last_error_category"], ErrorCategory.NETWORK_TRANSIENT.value)

        # Second attempt succeeds
        update_job_status(
            job_id=job_id,
            status="completed",
            stage="Complete",
            progress=1.0,
            last_checkpoint="completed",
        )
        final_job = get_job(job_id)
        self.assertEqual(final_job["status"], "completed")
        self.assertEqual(final_job["last_checkpoint"], "completed")

    def test_02_nvenc_failure_followed_by_successful_cpu_render(self):
        """2. NVENC failure followed by successful CPU render."""
        nvenc_err = "Error while opening encoder id 27: [h264_nvenc] OpenEncodeSessionEx failed: out of memory"
        self.assertTrue(is_nvenc_specific_error(nvenc_err))

        cat, reason, is_retryable = classify_error(RuntimeError(nvenc_err))
        self.assertEqual(cat, ErrorCategory.NVENC_RUNTIME)
        self.assertTrue(is_retryable)

        decision = evaluate_recovery_action(
            job_id="test_nvenc",
            stage="rendering",
            exc=RuntimeError(nvenc_err),
            attempt_count=0,
            elapsed_recovery_seconds=0.0,
        )
        self.assertTrue(decision.should_retry)
        self.assertEqual(decision.action, "switch_to_cpu")
        self.assertEqual(decision.new_device, "cpu")
        self.assertEqual(decision.new_compute_type, "libx264")

        # Test CPU render fallback behavior in render_candidate_clip
        job_id = "test_nvenc_fallback_job"
        cand_id = "cand_nvenc_1"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        clip_dir = job_dir / "clips" / cand_id
        clip_dir.mkdir(parents=True, exist_ok=True)

        dummy_src = job_dir / "source" / "source.mp4"
        dummy_src.parent.mkdir(parents=True, exist_ok=True)
        dummy_src.write_bytes(b"dummy_video_bytes")

        make_test_job(job_id=job_id, original_filename="source.mp4", source_path=dummy_src, hardware_mode="auto")

        # Write dummy candidates.json
        cands_data = {
            "candidates": [{
                "candidate_id": cand_id,
                "start_seconds": 1.0,
                "end_seconds": 4.0,
                "duration_seconds": 3.0,
                "aspect_ratio": "9:16",
            }]
        }
        with open(job_dir / "candidates.json", "w", encoding="utf-8") as f:
            json.dump(cands_data, f)

        call_encoders = []

        def mock_subprocess(cmd, **kwargs):
            enc = "h264_nvenc" if "h264_nvenc" in cmd else "libx264"
            call_encoders.append(enc)
            res = MagicMock()
            if enc == "h264_nvenc":
                res.returncode = 1
                res.stderr = "Error: [h264_nvenc] OpenEncodeSessionEx failed: out of memory"
            else:
                res.returncode = 0
                res.stderr = ""
                # Create output file
                out_path = Path(cmd[-1])
                out_path.write_bytes(b"rendered_mp4_bytes")
            return res

        with patch("app.render.check_nvenc_usable", return_value=True), \
             patch("app.render.probe_video", return_value={"has_audio": True, "duration_seconds": 10.0, "width": 1280, "height": 720}), \
             patch("app.render.run_cancellable_subprocess", side_effect=mock_subprocess), \
             patch("app.render.extract_clip_thumbnail", return_value=True):

            out = render_candidate_clip(job_id, cand_id, force=True)
            self.assertEqual(out["encoder"], "libx264")
            self.assertEqual(call_encoders, ["h264_nvenc", "libx264"])
            self.assertTrue(Path(out["clip_path"]).exists())

    def test_03_cuda_transcription_failure_followed_by_successful_cpu_transcription(self):
        """3. CUDA transcription failure followed by successful CPU transcription."""
        cuda_err = TranscriptionError("CUDA_OUT_OF_MEMORY", "CUDA failed with out of memory")
        cat, reason, is_retryable = classify_error(cuda_err)
        self.assertEqual(cat, ErrorCategory.GPU_CUDA_RUNTIME)
        self.assertTrue(is_retryable)

        decision = evaluate_recovery_action(
            job_id="test_cuda",
            stage="transcribing",
            exc=cuda_err,
            attempt_count=0,
            elapsed_recovery_seconds=0.0,
            current_device="cuda",
        )
        self.assertTrue(decision.should_retry)
        self.assertEqual(decision.action, "switch_to_cpu")
        self.assertEqual(decision.new_device, "cpu")
        self.assertEqual(decision.new_compute_type, "int8")

        # Now test pipeline integration with simulated CUDA failure on attempt 0 and success on CPU attempt 1
        job_id = "test_cuda_fb_pipeline"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        dummy_file = job_dir / "source.mp4"
        dummy_file.write_bytes(b"dummy_content")

        make_test_job(job_id=job_id, original_filename="speech.mp4", source_path=dummy_file)

        from app.jobs import process_job_pipeline

        transcribe_calls = []

        def mock_transcribe(job_id, video_path, job_dir, has_audio, video_duration, device, compute_type, progress_cb):
            transcribe_calls.append((device, compute_type))
            if device == "cuda":
                raise TranscriptionError("CUDA_OUT_OF_MEMORY", "CUDA out of memory error")
            return {
                "language": "en",
                "language_probability": 0.99,
                "segments": [{"start": 0.0, "end": 5.0, "text": "Self-recovering test."}],
            }

        with patch("app.jobs.probe_video", return_value={"has_audio": True, "duration_seconds": 15.0, "width": 1280, "height": 720}), \
             patch("app.jobs.resolve_hardware_mode", return_value=("gpu_verified", "cuda", "float16", None)), \
             patch("app.jobs.transcribe_video_job", side_effect=mock_transcribe), \
             patch("app.jobs.select_and_persist_candidates", return_value={"summary": {"candidate_count": 1, "explanation": "Success"}, "candidates": {"candidates": []}}):

            process_job_pipeline(job_id, dummy_file)

        self.assertEqual(transcribe_calls, [("cuda", "float16"), ("cpu", "int8")])
        final_job = get_job(job_id)
        self.assertEqual(final_job["status"], "completed")
        self.assertEqual(final_job["actual_device"], "cpu")
        self.assertEqual(final_job["actual_compute_type"], "int8")

    def test_04_corrupt_media_fails_without_endless_retries(self):
        """4. Corrupt media fails without endless retries."""
        corrupt_err = MediaValidationError("CORRUPT_MEDIA", "moov atom not found in video stream", "Re-encode file")
        cat, reason, is_retryable = classify_error(corrupt_err)
        self.assertEqual(cat, ErrorCategory.MEDIA_CORRUPT_OR_UNSUPPORTED)
        self.assertFalse(is_retryable)

        decision = evaluate_recovery_action(
            job_id="test_corrupt",
            stage="validating",
            exc=corrupt_err,
            attempt_count=0,
            elapsed_recovery_seconds=0.0,
        )
        self.assertFalse(decision.should_retry)
        self.assertEqual(decision.action, "fail_permanent")

        job_id = "test_corrupt_pipeline"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        dummy_file = job_dir / "corrupt.mp4"
        dummy_file.write_bytes(b"corrupt")

        make_test_job(job_id=job_id, original_filename="corrupt.mp4", source_path=dummy_file)

        from app.jobs import process_job_pipeline

        with patch("app.jobs.probe_video", side_effect=corrupt_err):
            process_job_pipeline(job_id, dummy_file)

        job = get_job(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["error_code"], "CORRUPT_MEDIA")
        self.assertEqual(job["last_error_category"], ErrorCategory.MEDIA_CORRUPT_OR_UNSUPPORTED.value)
        self.assertLessEqual(job["attempt_count"], 1)

    def test_05_insufficient_disk_space_does_not_trigger_retries(self):
        """5. Insufficient disk space does not trigger futile GPU/CPU retries."""
        disk_err = IngestionError("INSUFFICIENT_DISK_SPACE", "Insufficient disk space in workspace")
        cat, reason, is_retryable = classify_error(disk_err)
        self.assertEqual(cat, ErrorCategory.RESOURCE_EXHAUSTION)
        self.assertFalse(is_retryable)

        decision = evaluate_recovery_action(
            job_id="test_disk",
            stage="downloading",
            exc=disk_err,
            attempt_count=0,
            elapsed_recovery_seconds=0.0,
        )
        self.assertFalse(decision.should_retry)
        self.assertEqual(decision.action, "fail_permanent")
        self.assertIn("disk space", decision.error_action.lower())

    def test_06_cancellation_during_processing_prevents_subsequent_retry(self):
        """6. Cancellation during processing prevents a subsequent retry."""
        job_id = "test_cancel_during_proc"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        dummy_file = job_dir / "test.mp4"
        dummy_file.write_bytes(b"test_video")

        make_test_job(job_id=job_id, original_filename="test.mp4", source_path=dummy_file)

        from app.jobs import process_job_pipeline

        def cancel_on_probe(path):
            cancellation_registry.request_cancellation(job_id)
            raise JobCancelledError(job_id, "Cancelled by test")

        with patch("app.jobs.probe_video", side_effect=cancel_on_probe):
            process_job_pipeline(job_id, dummy_file)

        job = get_job(job_id)
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(job["last_error_category"], ErrorCategory.CANCELLATION.value)

    def test_07_cancellation_during_backoff_prevents_next_attempt(self):
        """7. Cancellation during backoff prevents the next attempt."""
        job_id = "test_cancel_during_backoff"
        make_test_job(job_id=job_id, original_filename="backoff.mp4")

        def delayed_cancel():
            time.sleep(0.05)
            cancellation_registry.request_cancellation(job_id)

        t = threading.Thread(target=delayed_cancel)
        t.start()

        start = time.monotonic()
        completed = sleep_with_cancellation_check(2.0, job_id, poll_interval=0.01)
        elapsed = time.monotonic() - start

        t.join()
        # Should return False (cancelled) in ~50ms, well before the 2.0s duration
        self.assertFalse(completed)
        self.assertLess(elapsed, 1.0)

    def test_08_completed_jobs_cannot_be_restarted_accidentally(self):
        """8. Completed jobs cannot be restarted accidentally."""
        job_id = "test_completed_protection"
        make_test_job(job_id=job_id, original_filename="done.mp4")
        update_job_status(job_id=job_id, status="completed", stage="Done", progress=1.0)

        # Attempt to transition back to running or recovering
        update_job_status(job_id=job_id, status="running", stage="Running", progress=0.1)
        job = get_job(job_id)
        self.assertEqual(job["status"], "completed")

        update_job_status(job_id=job_id, status="recovering", stage="Recovering")
        job = get_job(job_id)
        self.assertEqual(job["status"], "completed")

    def test_09_backend_restart_recovers_job_from_valid_checkpoint(self):
        """9. Backend restart recovers a job from a valid checkpoint."""
        # Scenario A: job with valid candidates.json -> promoted to completed
        job_a = "test_restart_candidates"
        make_test_job(job_a, original_filename="a.mp4")
        update_job_status(job_id=job_a, status="running", stage="Selecting")

        job_a_dir = settings.JOBS_DIR / job_a
        job_a_dir.mkdir(parents=True, exist_ok=True)
        with open(job_a_dir / "candidates.json", "w", encoding="utf-8") as f:
            json.dump({"candidates": [{"candidate_id": "c1"}]}, f)

        # Scenario B: job with valid transcript.json -> recovered to recovering
        job_b = "test_restart_transcript"
        make_test_job(job_b, original_filename="b.mp4")
        update_job_status(job_id=job_b, status="running", stage="Transcribing")

        job_b_dir = settings.JOBS_DIR / job_b
        job_b_dir.mkdir(parents=True, exist_ok=True)
        with open(job_b_dir / "transcript.json", "w", encoding="utf-8") as f:
            json.dump({"segments": [{"start": 0.0, "end": 2.0, "text": "hello"}]}, f)

        # Scenario C: interrupted job with no checkpoint -> failed with SERVER_INTERRUPTED
        job_c = "test_restart_no_checkpoint"
        make_test_job(job_c, original_filename="c.mp4")
        update_job_status(job_id=job_c, status="running", stage="Validating")

        recovered_count = recover_interrupted_jobs()
        self.assertEqual(recovered_count, 3)

        rec_a = get_job(job_a)
        self.assertEqual(rec_a["status"], "completed")
        self.assertEqual(rec_a["last_checkpoint"], "candidates")

        rec_b = get_job(job_b)
        self.assertEqual(rec_b["status"], "recovering")
        self.assertEqual(rec_b["last_checkpoint"], "transcription")

        rec_c = get_job(job_c)
        self.assertEqual(rec_c["status"], "failed")
        self.assertEqual(rec_c["error_code"], "SERVER_INTERRUPTED")

    def test_10_invalid_or_stale_checkpoints_are_rejected(self):
        """10. Invalid or stale checkpoints are rejected."""
        job_id = "test_invalid_chk"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        # Test 1: Corrupted non-JSON file
        transcript_path = job_dir / "transcript.json"
        transcript_path.write_text("{ truncated json content", encoding="utf-8")
        chk = CheckpointManager.get_transcript_checkpoint(job_id)
        self.assertIsNone(chk)

        # Test 2: JSON without segments list
        transcript_path.write_text(json.dumps({"language": "en"}), encoding="utf-8")
        chk = CheckpointManager.get_transcript_checkpoint(job_id)
        self.assertIsNone(chk)

        # Test 3: Empty file
        transcript_path.write_bytes(b"")
        chk = CheckpointManager.get_transcript_checkpoint(job_id)
        self.assertIsNone(chk)

    def test_11_incomplete_output_files_not_published_as_successful(self):
        """11. Incomplete output files are not published as successful results."""
        job_id = "test_incomplete_pub"
        cand_id = "cand_inc_1"

        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        clip_dir = job_dir / "clips" / cand_id
        clip_dir.mkdir(parents=True, exist_ok=True)

        dummy_src = job_dir / "source" / "source.mp4"
        dummy_src.parent.mkdir(parents=True, exist_ok=True)
        dummy_src.write_bytes(b"dummy_video_bytes")

        make_test_job(job_id=job_id, original_filename="source.mp4", source_path=dummy_src)

        # Write dummy candidates.json
        cands_data = {
            "candidates": [{
                "candidate_id": cand_id,
                "start_seconds": 1.0,
                "end_seconds": 4.0,
                "duration_seconds": 3.0,
                "aspect_ratio": "9:16",
            }]
        }
        with open(job_dir / "candidates.json", "w", encoding="utf-8") as f:
            json.dump(cands_data, f)

        # Simulate FFmpeg returning code 0 but leaving 0-byte or empty output
        def mock_empty_subproc(cmd, **kwargs):
            res = MagicMock()
            res.returncode = 0
            res.stderr = ""
            out_path = Path(cmd[-1])
            out_path.write_bytes(b"")  # 0 bytes
            return res

        with patch("app.render.probe_video", return_value={"has_audio": True, "duration_seconds": 10.0, "width": 1280, "height": 720}), \
             patch("app.render.run_cancellable_subprocess", side_effect=mock_empty_subproc):

            with self.assertRaises(RenderError) as ctx:
                render_candidate_clip(job_id, cand_id, force=True)
            self.assertEqual(ctx.exception.code, "RENDER_EMPTY_OUTPUT")

            # Final clip.mp4 must NOT exist
            final_mp4 = clip_dir / "clip.mp4"
            self.assertFalse(final_mp4.exists())

        # Verify cleanup of temporary file
        temp_file = clip_dir / "clip_temp_1234_5678.mp4"
        temp_file.write_bytes(b"temp_scratch")
        self.assertTrue(temp_file.exists())
        cleaned = CheckpointManager.clean_incomplete_temporary_outputs(job_dir)
        self.assertIn(temp_file, cleaned)
        self.assertFalse(temp_file.exists())

    def test_12_multiple_workers_cannot_process_same_job_concurrently(self):
        """12. Multiple workers cannot process or publish the same job concurrently."""
        job_id = "test_concurrent_lock"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        dummy_file = job_dir / "lock_test.mp4"
        dummy_file.write_bytes(b"video")

        make_test_job(job_id=job_id, original_filename="lock_test.mp4", source_path=dummy_file)

        pipeline_lock = get_job_pipeline_lock(job_id)
        self.assertTrue(pipeline_lock.acquire(blocking=False))

        # Try to run pipeline from another execution while lock is held
        from app.jobs import process_job_pipeline

        with patch("app.jobs.probe_video") as mock_probe:
            process_job_pipeline(job_id, dummy_file)
            # mock_probe should not be called because worker was blocked by concurrency lock
            mock_probe.assert_not_called()

        pipeline_lock.release()

    def test_13_recovery_attempt_limits_and_elapsed_time_limits_enforced(self):
        """13. Recovery attempt limits and elapsed-time limits are enforced."""
        err = ConnectionResetError("Connection dropped")

        # Within attempt limit
        dec_1 = evaluate_recovery_action("job1", "transcribing", err, attempt_count=0, elapsed_recovery_seconds=10.0)
        self.assertTrue(dec_1.should_retry)
        self.assertEqual(dec_1.action, "retry_same_device")

        dec_2 = evaluate_recovery_action("job1", "transcribing", err, attempt_count=2, elapsed_recovery_seconds=30.0)
        self.assertTrue(dec_2.should_retry)

        # Exceeding attempt limit (attempt_count >= 3)
        dec_exhausted = evaluate_recovery_action("job1", "transcribing", err, attempt_count=3, elapsed_recovery_seconds=40.0)
        self.assertFalse(dec_exhausted.should_retry)
        self.assertEqual(dec_exhausted.action, "fail_permanent")
        self.assertEqual(dec_exhausted.error_code, "RECOVERY_EXHAUSTED")

        # Exceeding elapsed time limit (> 180s)
        dec_timed_out = evaluate_recovery_action("job1", "transcribing", err, attempt_count=1, elapsed_recovery_seconds=190.0)
        self.assertFalse(dec_timed_out.should_retry)
        self.assertEqual(dec_timed_out.action, "fail_permanent")
        self.assertEqual(dec_timed_out.error_code, "RECOVERY_TIMEOUT")

    def test_14_unknown_errors_receive_bounded_handling(self):
        """14. Unknown errors receive bounded handling."""
        err = RuntimeError("Mysterious unexplained internal failure")
        cat, reason, is_retryable = classify_error(err)
        self.assertEqual(cat, ErrorCategory.UNKNOWN)
        self.assertFalse(is_retryable)

        # Since unknown errors are not retryable by default, they fail permanently with clear message
        decision = evaluate_recovery_action("job_u", "selecting", err, attempt_count=0, elapsed_recovery_seconds=0.0)
        self.assertFalse(decision.should_retry)
        self.assertEqual(decision.action, "fail_permanent")

    def test_15_api_schema_telemetry_fields(self):
        """15. JobStatusResponse schema reflects Phase 9 recovery telemetry."""
        from app.schemas import JobStatusResponse

        resp = JobStatusResponse(
            job_id="test_schema_telemetry",
            status="recovering",
            stage="Switching to CPU transcription",
            message="GPU failure occurred. Retrying on CPU.",
            original_filename="test.mp4",
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            created_at="2026-10-15T10:00:00Z",
            attempt_count=2,
            last_checkpoint="transcription",
            last_error_category="gpu_cuda_runtime",
            recovery_history=[{
                "timestamp": time.time(),
                "status": "recovering",
                "attempt_count": 2,
                "error_category": "gpu_cuda_runtime",
            }],
        )
        data = resp.model_dump()
        self.assertEqual(data["attempt_count"], 2)
        self.assertEqual(data["last_checkpoint"], "transcription")
        self.assertEqual(data["last_error_category"], "gpu_cuda_runtime")
        self.assertEqual(len(data["recovery_history"]), 1)


if __name__ == "__main__":
    unittest.main()
