"""
Phase 8 Release Checks & Reliability Suite.

Verifies:
1. Clean startup when no database exists.
2. SQLite initialization, migrations, and restart recovery with existing jobs intact.
3. Storage directory creation and write permissions.
4. FFmpeg / FFprobe availability, detection, and error handling.
5. Configuration defaults, local binding, and CORS headers.
6. TLS certificate enforcement in SafeHTTPSConnection.
7. End-to-end release pipeline smoke test (synthetic upload -> process -> render -> download -> restart).
"""

import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


import os
import shutil
import ssl
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app, is_executable_available, is_storage_writable
from app.storage import (
    get_db,
    init_db,
    create_job,
    get_job,
    recover_interrupted_jobs,
)
from app.media import probe_video
from app.url_import import SafeHTTPSConnection


class TestPhase8ReleaseVerification(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.temp_dir = tempfile.mkdtemp()
        self.old_data_dir = settings.DATA_DIR
        self.old_jobs_dir = settings.JOBS_DIR
        self.old_db_path = settings.DB_PATH
        self.old_models_dir = settings.WHISPER_MODELS_DIR

        # Point settings to isolated temp directory for test isolation
        test_path = Path(self.temp_dir)
        settings.DATA_DIR = test_path
        settings.JOBS_DIR = test_path / "jobs"
        settings.DB_PATH = test_path / "clipper.db"
        settings.WHISPER_MODELS_DIR = self.old_models_dir
        settings.MOCK_TRANSCRIPTION = True

    def tearDown(self):
        # Restore settings
        settings.DATA_DIR = self.old_data_dir
        settings.JOBS_DIR = self.old_jobs_dir
        settings.DB_PATH = self.old_db_path
        settings.WHISPER_MODELS_DIR = self.old_models_dir
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_clean_startup_initializes_db_and_directories(self):
        """Verify clean startup creates database and all directories if none exist."""
        self.assertFalse(settings.DB_PATH.exists())
        self.assertFalse(settings.JOBS_DIR.exists())

        init_db()

        self.assertTrue(settings.DB_PATH.exists())
        self.assertTrue(settings.DATA_DIR.exists())

        # Test write permissions
        settings.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        test_file = settings.JOBS_DIR / ".write_test"
        test_file.write_text("ok", encoding="utf-8")
        self.assertEqual(test_file.read_text(encoding="utf-8"), "ok")
        test_file.unlink()

    def test_02_restart_preserves_completed_jobs_and_recovers_interrupted(self):
        """Verify restart marks interrupted jobs as failed but preserves ready jobs."""
        init_db()

        # Job 1: Completed before restart
        ready_job = create_job(
            job_id="job_ready_01",
            original_filename="ready.mp4",
            safe_filename="ready.mp4",
            source_path=settings.JOBS_DIR / "ready.mp4",
            file_size_bytes=1024,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="ready",
            stage="Ready",
            message="Processing complete",
        )
        self.assertEqual(ready_job["status"], "ready")

        # Job 2: Interrupted during transcription
        interrupted_job = create_job(
            job_id="job_interrupted_02",
            original_filename="interrupted.mp4",
            safe_filename="interrupted.mp4",
            source_path=settings.JOBS_DIR / "interrupted.mp4",
            file_size_bytes=2048,
            durations=[15],
            aspect_ratio="9:16",
            caption_style="clean",
            status="transcribing",
            stage="Transcribing audio",
            message="Model working...",
        )
        self.assertEqual(interrupted_job["status"], "transcribing")

        # Simulate server restart recovery
        recover_interrupted_jobs()

        # Ready job must remain ready and intact
        j1 = get_job("job_ready_01")
        self.assertEqual(j1["status"], "ready")
        self.assertEqual(j1["stage"], "Ready")

        # Interrupted job must be cleanly marked failed with stable error code
        j2 = get_job("job_interrupted_02")
        self.assertEqual(j2["status"], "failed")
        self.assertEqual(j2["error_code"], "SERVER_INTERRUPTED")

    def test_03_ffmpeg_ffprobe_detection(self):
        """Verify FFmpeg and FFprobe availability check."""
        ffmpeg_ok = is_executable_available("ffmpeg")
        ffprobe_ok = is_executable_available("ffprobe")
        self.assertTrue(ffmpeg_ok, "FFmpeg should be available in PATH")
        self.assertTrue(ffprobe_ok, "FFprobe should be available in PATH")

        # Check response from /api/health
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["ffmpeg_available"])
        self.assertTrue(data["ffprobe_available"])
        self.assertTrue(data["storage_writable"])

    def test_04_tls_certificate_verification_enforced(self):
        """Verify SafeHTTPSConnection explicitly enables check_hostname and CERT_REQUIRED."""
        conn = SafeHTTPSConnection(host="example.com", port=443, resolved_ip="93.184.216.34")
        self.assertIsNotNone(conn._context)
        self.assertTrue(conn._context.check_hostname)
        self.assertEqual(conn._context.verify_mode, ssl.CERT_REQUIRED)

    def test_05_configuration_and_cors_defaults(self):
        """Verify settings enforce local-only default and CORS header allowances."""
        self.assertEqual(settings.APP_HOST, "127.0.0.1")
        self.assertIn(".mp4", settings.ALLOWED_EXTENSIONS)
        self.assertIn("9:16", settings.ALLOWED_ASPECT_RATIOS)

        # CORS options preflight
        resp = self.client.options(
            "/api/health",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("access-control-allow-origin", resp.headers)

    def test_06_path_traversal_rejection(self):
        """Verify preview and download endpoints reject path traversal attacks."""
        init_db()
        # Invalid job ID
        resp = self.client.get("/api/jobs/../../etc/passwd/clips/cand_01")
        self.assertIn(resp.status_code, (400, 404))

        # Invalid candidate ID
        resp = self.client.get("/api/jobs/job_123/clips/../../shadow")
        self.assertIn(resp.status_code, (400, 404))

    def test_07_full_pipeline_smoke_test(self):
        """
        Complete offline smoke test:
        1. Generate synthetic video with audio via ffmpeg
        2. Upload through /api/jobs
        3. Verify job processing reaches ready
        4. Render clip
        5. Verify preview streaming and download headers
        """
        init_db()

        # Step 1: Create synthetic test video (12 seconds with tone)
        test_video = Path(self.temp_dir) / "smoke_test.mp4"
        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=12:size=320x240:rate=25",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=12",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            str(test_video),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"FFmpeg synthetic video generation failed: {res.stderr}")
        self.assertTrue(test_video.exists())

        # Step 2: Upload through /api/jobs
        with open(test_video, "rb") as f:
            upload_resp = self.client.post(
                "/api/jobs",
                data={
                    "durations": "10",
                    "aspect_ratio": "9:16",
                    "caption_style": "clean",
                    "instructions": "find the best hook",
                },
                files={"file": ("smoke_test.mp4", f, "video/mp4")},
            )

        self.assertIn(upload_resp.status_code, (200, 202), upload_resp.text)
        job_data = upload_resp.json()
        job_id = job_data["job_id"]
        self.assertTrue(job_id.startswith("job_"))

        # Step 3: Wait for job to reach completed
        import time
        max_wait = 20
        start_time = time.time()
        final_job = None
        while time.time() - start_time < max_wait:
            poll_resp = self.client.get(f"/api/jobs/{job_id}")
            self.assertEqual(poll_resp.status_code, 200)
            final_job = poll_resp.json()
            if final_job["status"] in ("completed", "failed"):
                break
            time.sleep(0.5)

        self.assertEqual(final_job["status"], "completed", f"Job failed: {final_job.get('error_message')}")
        self.assertIsNotNone(final_job.get("candidates"))
        self.assertTrue(final_job["candidates"]["has_candidates"])

        # Step 4: Check candidate clips endpoint
        cand_resp = self.client.get(f"/api/jobs/{job_id}/candidates")
        self.assertEqual(cand_resp.status_code, 200)
        candidates_data = cand_resp.json()
        self.assertGreater(len(candidates_data["candidates"]), 0)
        candidate_id = candidates_data["candidates"][0]["candidate_id"]

        # Step 5: Verify stream/render endpoint
        stream_resp = self.client.get(f"/api/jobs/{job_id}/clips/{candidate_id}/stream")
        self.assertIn(stream_resp.status_code, (200, 206))
        self.assertEqual(stream_resp.headers.get("content-type"), "video/mp4")

        # Step 6: Verify download endpoint with attachment header
        download_resp = self.client.get(f"/api/jobs/{job_id}/clips/{candidate_id}/download")
        self.assertEqual(download_resp.status_code, 200)
        content_disp = download_resp.headers.get("content-disposition", "")
        self.assertIn("attachment", content_disp)
        self.assertIn(".mp4", content_disp)

        # Step 7: Verify data persistence across simulated restart
        recover_interrupted_jobs()
        job_after_restart = get_job(job_id)
        self.assertEqual(job_after_restart["status"], "completed")

        clips_resp = self.client.get(f"/api/jobs/{job_id}/clips")
        self.assertEqual(clips_resp.status_code, 200)
        clips_data = clips_resp.json()
        matching_clip = next(c for c in clips_data["clips"] if c["clip_id"] == candidate_id)
        self.assertTrue(matching_clip["is_rendered"])


if __name__ == "__main__":
    unittest.main()
