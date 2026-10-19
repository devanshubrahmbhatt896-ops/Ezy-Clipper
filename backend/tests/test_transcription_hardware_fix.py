import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import os
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.main import app
from app.config import settings
from app.hardware import (
    check_cuda_runtime_usable,
    probe_hardware_capabilities,
    resolve_hardware_mode,
)
from app.storage import init_db, create_job, update_job_status, get_job, count_active_jobs, get_db

class TestTranscriptionHardwareFix(unittest.TestCase):
    def setUp(self):
        init_db()
        self.client = TestClient(app)

    def test_cublas_dll_check(self):
        """Verify check_cuda_runtime_usable returns a boolean without throwing."""
        usable, reason = check_cuda_runtime_usable()
        self.assertIsInstance(usable, bool)
        if usable:
            self.assertIsNone(reason)
        else:
            self.assertIsInstance(reason, str)
        print(f"CUDA usable on this system: {usable} (Reason: {reason})")

    def test_resolve_hardware_mode_cpu(self):
        """CPU mode must always resolve to device=cpu and compute_type=int8."""
        mode, device, ctype, msg = resolve_hardware_mode("cpu")
        self.assertEqual(mode, "cpu")
        self.assertEqual(device, "cpu")
        self.assertEqual(ctype, "int8")
        self.assertIsNone(msg)

    def test_resolve_hardware_mode_auto_when_cuda_missing(self):
        """When CUDA runtime is not usable, Auto mode must select CPU int8."""
        with patch("app.hardware.check_cuda_runtime_usable", return_value=(False, "cublas64_12.dll missing")):
            with patch("app.hardware._cached_capabilities", None):
                mode, device, ctype, msg = resolve_hardware_mode("auto")
                self.assertEqual(mode, "auto")
                self.assertEqual(device, "cpu")
                self.assertEqual(ctype, "int8")
                self.assertIsNotNone(msg)

    def test_resolve_hardware_mode_gpu_when_cuda_missing(self):
        """When CUDA runtime is not usable, explicit GPU must return gpu_unavailable."""
        with patch("app.hardware.check_cuda_runtime_usable", return_value=(False, "cublas64_12.dll missing")):
            with patch("app.hardware._cached_capabilities", None):
                mode, device, ctype, msg = resolve_hardware_mode("gpu")
                self.assertEqual(mode, "gpu_unavailable")
                self.assertIsNotNone(msg)

    def test_hardware_endpoint_reports_cuda_availability(self):
        """GET /api/system/hardware must return cuda_available and active compute details."""
        res = self.client.get("/api/system/hardware")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("cuda_available", data)
        self.assertIn("active_device", data)
        self.assertIn("active_compute_type", data)
        self.assertIn("transcription_model", data)

    def test_terminal_state_protection(self):
        """Cancelled or failed jobs must not transition back to active or completed."""
        import time
        job_id = f"test_term_{int(time.time()*1000)}"
        dummy_path = Path("D:/Clipper Ai/test_speech.mp4")
        create_job(
            job_id=job_id,
            original_filename="test.mp4",
            safe_filename="test.mp4",
            source_path=dummy_path,
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean"
        )
        
        # Mark as cancelled
        update_job_status(job_id=job_id, status="cancelled", stage="Cancelled by user")
        job = get_job(job_id)
        self.assertEqual(job["status"], "cancelled")

        # Attempt to overwrite with transcribing
        update_job_status(job_id=job_id, status="transcribing", stage="Transcribing speech")
        job = get_job(job_id)
        self.assertEqual(job["status"], "cancelled", "Cancelled job should not be overwritten by transcribing")

        # Attempt to overwrite with completed
        update_job_status(job_id=job_id, status="completed", stage="Completed")
        job = get_job(job_id)
        self.assertEqual(job["status"], "cancelled", "Cancelled job should not be overwritten by completed")

    def test_stale_job_recovery(self):
        """Stale jobs older than 15 minutes in active states must be automatically failed."""
        import uuid
        job_id = f"test_stale_{uuid.uuid4().hex[:8]}"
        dummy_path = Path("D:/Clipper Ai/test_speech.mp4")
        create_job(
            job_id=job_id,
            original_filename="stale.mp4",
            safe_filename="stale.mp4",
            source_path=dummy_path,
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean"
        )
        update_job_status(job_id=job_id, status="transcribing", stage="Old job")

        # Artificially age updated_at to 25 minutes ago
        with get_db() as conn:
            conn.execute("UPDATE jobs SET updated_at = datetime('now', '-25 minutes') WHERE job_id = ?", (job_id,))
            conn.commit()

        # Calling count_active_jobs triggers the reaper
        count_active_jobs()

        job = get_job(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["error_code"], "JOB_TIMEOUT")

if __name__ == "__main__":
    unittest.main()
