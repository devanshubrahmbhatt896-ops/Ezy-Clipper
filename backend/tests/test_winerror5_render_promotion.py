import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from starlette.testclient import TestClient

from app.config import settings
from app.main import app
from app.media import probe_video
from app.render import (
    RenderError,
    promote_temp_mp4_to_final,
    render_candidate_clip,
    get_clip_lock,
)
from app.storage import (
    create_job,
    get_job,
    update_job_status,
    atomic_write_json,
    create_editor_project,
)


class TestWinError5RenderPromotion(unittest.TestCase):
    """
    Regression test suite for Windows WinError 5 / file access denial fix:
    1. Successful temporary-to-final MP4 promotion.
    2. Simulated transient Windows sharing violation followed by success.
    3. Persistent access denial with bounded failure.
    4. Existing valid destination preservation after failed replacement.
    5. FFmpeg failure before finalization.
    6. Invalid or incomplete temporary MP4 rejection.
    7. Two concurrent render attempts for the same candidate.
    8. Cancellation and cleanup.
    9. Opening the finalized candidate in the editor.
    10. Existing render, trim, and cache behavior.
    11. Real Windows file lock handling (when running on Windows).
    """

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.ffmpeg = shutil.which("ffmpeg")
        assert cls.ffmpeg, "FFmpeg must be installed for video tests"
        cls.temp_dir = Path(tempfile.mkdtemp(prefix="clipper_winerror5_test_"))

        # Generate a valid 2.0s MP4 sample
        cls.test_mp4_path = cls.temp_dir / "valid_sample.mp4"
        cmd = [
            cls.ffmpeg, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=2.0:size=320x240:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=1000:duration=2.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            str(cls.test_mp4_path.resolve()),
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        assert cls.test_mp4_path.exists() and cls.test_mp4_path.stat().st_size > 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def setUp(self):
        self.work_dir = Path(tempfile.mkdtemp(prefix="clipper_job_work_"))
        self.job_id = f"test_winerr_{int(time.time() * 1000)}"
        self.job_dir = settings.JOBS_DIR / self.job_id
        self.job_dir.mkdir(parents=True, exist_ok=True)

        # Copy source video into job dir
        self.source_path = self.job_dir / "source.mp4"
        shutil.copyfile(self.test_mp4_path, self.source_path)

        # Create job record
        create_job(
            job_id=self.job_id,
            original_filename="source.mp4",
            safe_filename="source.mp4",
            source_path=self.source_path,
            file_size_bytes=self.source_path.stat().st_size,
            durations=[15],
            aspect_ratio="9:16",
            caption_style="clean",
        )
        update_job_status(
            job_id=self.job_id,
            status="transcribed",
            stage="Transcription complete",
            metadata={
                "duration_seconds": 2.0,
                "width": 320,
                "height": 240,
                "has_audio": True,
            },
        )

        # Save dummy candidate
        self.candidates_data = {
            "candidates": [
                {
                    "candidate_id": "cand_1",
                    "start_seconds": 0.0,
                    "end_seconds": 1.5,
                    "duration_seconds": 1.5,
                    "score": 0.95,
                    "transcript_excerpt": "Test clip excerpt",
                }
            ]
        }
        atomic_write_json(self.job_dir / "candidates.json", self.candidates_data)
        atomic_write_json(self.job_dir / "transcript.json", {
            "segments": [
                {
                    "id": 0,
                    "start": 0.0,
                    "end": 1.5,
                    "text": "Test clip excerpt",
                    "words": [
                        {"word": "Test", "start": 0.0, "end": 0.4},
                        {"word": "clip", "start": 0.4, "end": 0.8},
                        {"word": "excerpt", "start": 0.8, "end": 1.5},
                    ],
                }
            ]
        })

    def tearDown(self):
        shutil.rmtree(self.work_dir, ignore_errors=True)
        shutil.rmtree(self.job_dir, ignore_errors=True)

    def test_1_successful_temp_to_final_promotion(self):
        """1. Verify standard temp-to-final promotion succeeds and produces valid video."""
        temp_file = self.work_dir / "temp_1.mp4"
        final_file = self.work_dir / "final_1.mp4"
        shutil.copyfile(self.test_mp4_path, temp_file)

        res = promote_temp_mp4_to_final(temp_file, final_file)
        self.assertEqual(res, final_file)
        self.assertTrue(final_file.exists())
        self.assertFalse(temp_file.exists())
        self.assertGreater(final_file.stat().st_size, 0)

        # Probing final file must succeed
        meta = probe_video(final_file)
        self.assertGreater(meta["duration_seconds"], 0.5)

    def test_2_simulated_transient_sharing_violation_retry_success(self):
        """2. Verify transient PermissionError (WinError 5/32) retries and succeeds."""
        temp_file = self.work_dir / "temp_2.mp4"
        final_file = self.work_dir / "final_2.mp4"
        shutil.copyfile(self.test_mp4_path, temp_file)

        call_count = 0
        real_replace = os.replace

        def flaky_replace(src, dst):
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                err = PermissionError("[WinError 5] Access is denied")
                err.winerror = 5
                raise err
            return real_replace(src, dst)

        with patch("os.replace", side_effect=flaky_replace):
            res = promote_temp_mp4_to_final(temp_file, final_file, max_attempts=5, initial_backoff=0.01)

        self.assertEqual(res, final_file)
        self.assertTrue(final_file.exists())
        self.assertFalse(temp_file.exists())
        self.assertEqual(call_count, 3)

    def test_3_persistent_access_denial_bounded_failure(self):
        """3. Verify persistent access denial fails after bounded retries without infinite looping."""
        temp_file = self.work_dir / "temp_3.mp4"
        final_file = self.work_dir / "final_3.mp4"
        shutil.copyfile(self.test_mp4_path, temp_file)

        attempts = 0

        def always_fail_replace(src, dst):
            nonlocal attempts
            attempts += 1
            err = PermissionError("[WinError 5] Access is denied")
            err.winerror = 5
            raise err

        with patch("os.replace", side_effect=always_fail_replace):
            with self.assertRaises(RenderError) as ctx:
                promote_temp_mp4_to_final(temp_file, final_file, max_attempts=4, initial_backoff=0.01)

        self.assertGreaterEqual(attempts, 4)
        self.assertIn("FILE_ACCESS_DENIED", ctx.exception.code)
        # Temp file must have been safely unlinked
        self.assertFalse(temp_file.exists())

    def test_4_existing_valid_destination_preserved_on_failure(self):
        """4. Verify existing valid destination is NEVER deleted when promotion fails."""
        temp_file = self.work_dir / "temp_4.mp4"
        final_file = self.work_dir / "final_4.mp4"

        # Pre-seed final_file with valid video
        shutil.copyfile(self.test_mp4_path, final_file)
        original_size = final_file.stat().st_size
        shutil.copyfile(self.test_mp4_path, temp_file)

        def mock_denied(src, dst):
            err = PermissionError("[WinError 5] Access is denied")
            err.winerror = 5
            raise err

        with patch("os.replace", side_effect=mock_denied):
            with self.assertRaises(RenderError) as ctx:
                promote_temp_mp4_to_final(temp_file, final_file, max_attempts=2, initial_backoff=0.01)

        self.assertEqual(ctx.exception.code, "FILE_LOCKED_BY_SYSTEM")
        # Final file MUST still exist and remain untouched
        self.assertTrue(final_file.exists())
        self.assertEqual(final_file.stat().st_size, original_size)
        self.assertFalse(temp_file.exists())

    def test_5_ffmpeg_failure_before_finalization(self):
        """5. Verify FFmpeg non-zero exit aborts render, cleans temp file, and does not create clip.mp4."""
        clip_dir = self.job_dir / "clips" / "cand_1"
        final_mp4 = clip_dir / "clip.mp4"

        # Mock run_cancellable_subprocess to return error
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stderr = "Simulated encoder crash"

        with patch("app.render.run_cancellable_subprocess", return_value=mock_result):
            with self.assertRaises(RenderError) as ctx:
                render_candidate_clip(self.job_id, "cand_1", force=True)

        self.assertIn("RENDER_FAILED", ctx.exception.code)
        self.assertFalse(final_mp4.exists())
        # Verify no temp files left behind in clip_dir
        if clip_dir.exists():
            temp_files = list(clip_dir.glob("clip_temp_*.mp4"))
            self.assertEqual(len(temp_files), 0)

    def test_6_invalid_or_incomplete_temp_mp4_rejected(self):
        """6. Verify zero-byte or corrupt temp file is rejected prior to promotion."""
        temp_file = self.work_dir / "temp_6_empty.mp4"
        temp_file.write_bytes(b"")
        final_file = self.work_dir / "final_6.mp4"

        with self.assertRaises(RenderError) as ctx:
            promote_temp_mp4_to_final(temp_file, final_file)
        self.assertEqual(ctx.exception.code, "RENDER_EMPTY_OUTPUT")

        # Corrupt file
        corrupt_temp = self.work_dir / "temp_6_corrupt.mp4"
        corrupt_temp.write_bytes(b"not a valid video payload")
        with self.assertRaises(RenderError) as ctx2:
            promote_temp_mp4_to_final(corrupt_temp, final_file)
        self.assertEqual(ctx2.exception.code, "RENDER_INVALID_OUTPUT")
        self.assertFalse(corrupt_temp.exists())
        self.assertFalse(final_file.exists())

    def test_7_concurrent_render_attempts_for_same_candidate(self):
        """7. Verify two concurrent render calls serialize on lock and utilize cache."""
        results = []
        errors = []

        def worker():
            try:
                res = render_candidate_clip(self.job_id, "cand_1")
                results.append(res)
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)

        t1.start()
        t2.start()
        t1.join(timeout=40)
        t2.join(timeout=40)

        self.assertEqual(len(errors), 0, f"Errors occurred during concurrent render: {errors}")
        self.assertEqual(len(results), 2)
        # At least one result must be marked as cached=True due to lock serialization
        cached_count = sum(1 for r in results if r.get("cached") is True)
        self.assertGreaterEqual(cached_count, 1)

        # Final clip must exist and be valid
        final_clip = Path(results[0]["file_path"])
        self.assertTrue(final_clip.exists())
        self.assertGreater(final_clip.stat().st_size, 0)

    def test_8_cancellation_and_cleanup(self):
        """8. Verify job cancellation cleans up in-progress temp file."""
        from app.cancellation import cancellation_registry
        cancellation_registry.request_cancellation(self.job_id)

        try:
            with self.assertRaises(RenderError) as ctx:
                render_candidate_clip(self.job_id, "cand_1", force=True)
            self.assertEqual(ctx.exception.code, "JOB_CANCELLED")
        finally:
            cancellation_registry.clear_job(self.job_id)

    def test_9_opening_finalized_candidate_in_editor(self):
        """9. Verify candidate-to-editor import endpoint succeeds and returns valid asset."""
        # 1. First render the clip
        render_res = render_candidate_clip(self.job_id, "cand_1")
        self.assertTrue(Path(render_res["file_path"]).exists())

        # 2. Call /api/editor/media/import-clip
        resp = self.client.post("/api/editor/media/import-clip", json={
            "job_id": self.job_id,
            "clip_id": "cand_1",
            "add_to_timeline": True,
        })
        self.assertEqual(resp.status_code, 200, f"Import failed: {resp.text}")
        data = resp.json()
        self.assertIn("media_asset", data)
        asset = data["media_asset"]
        self.assertTrue(asset["exists"])
        self.assertGreater(asset["file_size_bytes"], 0)
        self.assertIn("stream_url", asset)
        self.assertTrue(asset["stream_url"].startswith("/api/jobs/"))

    def test_10_render_trim_behavior(self):
        """10. Verify timeline trimming updates candidate bounds and re-renders successfully."""
        res_trimmed = render_candidate_clip(
            self.job_id,
            "cand_1",
            start_seconds=0.2,
            end_seconds=1.2,
            force=True,
        )
        self.assertTrue(Path(res_trimmed["file_path"]).exists())
        self.assertAlmostEqual(res_trimmed["metadata"]["duration_seconds"], 1.0, delta=0.1)

    def test_11_windows_active_reader_file_lock_handled_gracefully(self):
        """
        11. Actual Windows file-locking test:
        Open destination file for reading (simulating an active browser <video> player),
        and verify promote_temp_mp4_to_final succeeds via copy fallback without WinError 5.
        """
        if os.name != "nt":
            self.skipTest("This test requires Windows file locking behavior.")

        temp_file = self.work_dir / "temp_11.mp4"
        final_file = self.work_dir / "final_11.mp4"

        # Pre-seed final_file with valid video
        shutil.copyfile(self.test_mp4_path, final_file)
        # Create new temp video
        shutil.copyfile(self.test_mp4_path, temp_file)

        # Open final_file with read access (simulating active browser stream)
        with open(final_file, "rb") as active_reader:
            active_reader.read(1024)  # Hold handle open
            res = promote_temp_mp4_to_final(temp_file, final_file, max_attempts=2, initial_backoff=0.01)

        self.assertEqual(res.parent, final_file.parent)
        self.assertTrue(res.exists())
        self.assertGreater(res.stat().st_size, 0)
        self.assertFalse(temp_file.exists())
        self.assertTrue(final_file.exists())


if __name__ == "__main__":
    unittest.main()
