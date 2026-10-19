"""
Unit and Integration Tests for Phase 8: System Capability Audit & Hardware Detection.
Covers:
- GPU present and healthy.
- NVIDIA GPU absent.
- NVIDIA utilities unavailable.
- NVENC unavailable or smoke test failure.
- Transcription GPU unavailable with CPU fallback available.
- Both GPU and CPU capability unavailable.
- Diagnostic timeout or unexpected exception.
- Centralized resolve_processing_capabilities decoupled selection.
- FastAPI /api/system/capabilities endpoint contract.
- Real hardware integration smoke check.
"""

import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


import os
import shutil
import subprocess
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.capabilities import (
    audit_ffmpeg_and_ffprobe,
    audit_gpu_and_driver,
    audit_nvenc,
    audit_storage,
    audit_system_capabilities,
    audit_transcription,
    invalidate_capabilities_cache,
    resolve_processing_capabilities,
)
from app.main import app
from app.schemas import SystemCapabilitiesResponse


class TestCapabilitiesAudit(unittest.TestCase):
    def setUp(self):
        invalidate_capabilities_cache()
        self.client = TestClient(app)

    def tearDown(self):
        invalidate_capabilities_cache()

    @patch("shutil.which")
    @patch("subprocess.run")
    def test_01_gpu_present_and_healthy(self, mock_run, mock_which):
        """Verify parsing when NVIDIA GPU is detected and healthy via nvidia-smi."""
        mock_which.return_value = "C:\\Windows\\System32\\nvidia-smi.exe"
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stdout = "NVIDIA GeForce RTX 4080, 550.54, 16384, 14200\n"
        mock_run.return_value = mock_proc

        gpu = audit_gpu_and_driver()
        self.assertEqual(gpu.status, "available")
        self.assertTrue(gpu.gpu_detected)
        self.assertEqual(gpu.gpu_name, "NVIDIA GeForce RTX 4080")
        self.assertEqual(gpu.driver_version, "550.54")
        self.assertEqual(gpu.vram_total_mb, 16384)
        self.assertEqual(gpu.vram_free_mb, 14200)
        self.assertIn("14200/16384 MB free", gpu.details)

    @patch("shutil.which")
    def test_02_nvidia_gpu_absent(self, mock_which):
        """Verify handling when nvidia-smi is absent and no NVIDIA device found."""
        mock_which.return_value = None
        with patch("subprocess.run") as mock_run:
            mock_proc = MagicMock()
            mock_proc.returncode = 0
            mock_proc.stdout = "Intel(R) Iris(R) Xe Graphics\n"
            mock_run.return_value = mock_proc

            gpu = audit_gpu_and_driver()
            self.assertEqual(gpu.status, "unavailable")
            self.assertFalse(gpu.gpu_detected)

    @patch("shutil.which")
    @patch("subprocess.run")
    def test_03_nvidia_utilities_unavailable(self, mock_run, mock_which):
        """Verify handling when nvidia-smi fails with non-zero code and CIM query fails."""
        mock_which.return_value = "nvidia-smi"
        mock_proc = MagicMock()
        mock_proc.returncode = 12
        mock_proc.stdout = ""
        mock_proc.stderr = "NVIDIA driver not running"
        mock_run.return_value = mock_proc

        gpu = audit_gpu_and_driver()
        self.assertEqual(gpu.status, "unavailable")
        self.assertFalse(gpu.gpu_detected)

    @patch("shutil.which")
    @patch("subprocess.run")
    def test_04_nvenc_unavailable_or_smoke_test_failure(self, mock_run, mock_which):
        """Verify handling when NVENC synthetic encode fails."""
        mock_which.return_value = "ffmpeg"
        mock_proc = MagicMock()
        mock_proc.returncode = 1
        mock_proc.stderr = "Cannot load nvcuda.dll: No NVENC capable devices found"
        mock_run.return_value = mock_proc

        nvenc = audit_nvenc(ffmpeg_available=True)
        self.assertEqual(nvenc.status, "unavailable")
        self.assertFalse(nvenc.test_passed)
        self.assertEqual(nvenc.fallback_encoder, "libx264")
        self.assertIn("No NVENC capable devices", nvenc.error_reason)

    @patch("shutil.which")
    def test_04b_nvenc_disabled_in_config(self, mock_which):
        """Verify handling when ENABLE_NVENC is explicitly disabled."""
        mock_which.return_value = "ffmpeg"
        from app.config import settings
        old_val = getattr(settings, "ENABLE_NVENC", True)
        try:
            settings.ENABLE_NVENC = False
            nvenc = audit_nvenc(ffmpeg_available=True)
            self.assertEqual(nvenc.status, "unavailable")
            self.assertFalse(nvenc.test_passed)
            self.assertEqual(nvenc.fallback_encoder, "libx264")
            self.assertIn("disabled by configuration", nvenc.details)
        finally:
            settings.ENABLE_NVENC = old_val

    def test_05_transcription_gpu_unavailable_with_cpu_fallback(self):
        """Verify transcription capability falls back cleanly to CPU int8 when GPU is unverified or unavailable."""
        with patch("app.cuda_manager.is_cuda_inference_ready", return_value=False):
            with patch("ctypes.windll.kernel32.LoadLibraryW", return_value=0):
                cap = audit_transcription(gpu_detected=True)
                self.assertEqual(cap.cpu_status, "available")
                self.assertEqual(cap.active_device, "cpu")
                self.assertEqual(cap.active_compute_type, "int8")

    def test_06_both_gpu_and_cpu_capability_unavailable(self):
        """Verify handling when both GPU and CPU transcription backends report error/unavailable."""
        with patch("app.cuda_manager.is_cuda_inference_ready", return_value=False):
            with patch("ctranslate2.get_supported_compute_types", side_effect=RuntimeError("CTranslate2 binary corrupted")):
                with patch("ctypes.windll.kernel32.LoadLibraryW", return_value=0):
                    cap = audit_transcription(gpu_detected=False)
                    self.assertEqual(cap.cpu_status, "unavailable")
                    self.assertEqual(cap.cuda_status, "unavailable")

    @patch("shutil.which")
    @patch("subprocess.run")
    def test_07_diagnostic_timeout_or_unexpected_exception(self, mock_run, mock_which):
        """Verify diagnostic timeouts return error status instead of hanging or crashing."""
        mock_which.return_value = "nvidia-smi"
        mock_run.side_effect = subprocess.TimeoutExpired(cmd=["nvidia-smi"], timeout=4)

        gpu = audit_gpu_and_driver()
        self.assertEqual(gpu.status, "error")
        self.assertIn("timeout", gpu.error_reason.lower())

        # Test NVENC timeout
        mock_which.return_value = "ffmpeg"
        mock_run.side_effect = subprocess.TimeoutExpired(cmd=["ffmpeg"], timeout=4)
        nvenc = audit_nvenc(ffmpeg_available=True)
        self.assertEqual(nvenc.status, "error")
        self.assertIn("timeout", nvenc.error_reason.lower())

    def test_08_overall_status_matrix(self):
        """Verify overall system capability resolution across various component states."""
        from app.schemas import (
            FFmpegCapability,
            GPUCapability,
            NVENCCapability,
            StorageCapability,
            TranscriptionCapability,
        )

        # Case A: Degraded (storage or FFmpeg unwritable/missing)
        with patch("app.capabilities.audit_storage") as mock_storage:
            mock_storage.return_value = StorageCapability(
                status="error",
                storage_writable=False,
                error_reason="Permission denied",
            )
            caps = audit_system_capabilities(force_refresh=True)
            self.assertEqual(caps.overall_status, "degraded")

        # Case B: CPU Fallback (GPU absent, CPU & FFmpeg ready)
        with patch("app.capabilities.audit_gpu_and_driver") as mock_gpu, \
             patch("app.capabilities.audit_nvenc") as mock_nvenc, \
             patch("app.capabilities.audit_transcription") as mock_transcribe, \
             patch("app.capabilities.audit_ffmpeg_and_ffprobe") as mock_ff, \
             patch("app.capabilities.audit_storage") as mock_st:
            mock_gpu.return_value = GPUCapability(status="unavailable", gpu_detected=False)
            mock_nvenc.return_value = NVENCCapability(status="unavailable", test_passed=False)
            mock_transcribe.return_value = TranscriptionCapability(cuda_status="unavailable", cpu_status="available")
            mock_ff.return_value = FFmpegCapability(status="available", ffmpeg_available=True)
            mock_st.return_value = StorageCapability(status="available", storage_writable=True)

            caps = audit_system_capabilities(force_refresh=True)
            self.assertEqual(caps.overall_status, "cpu_fallback")
            self.assertEqual(caps.recommended_mode, "cpu")

        # Case C: GPU Ready (both CUDA verified and NVENC available)
        with patch("app.capabilities.audit_gpu_and_driver") as mock_gpu, \
             patch("app.capabilities.audit_nvenc") as mock_nvenc, \
             patch("app.capabilities.audit_transcription") as mock_transcribe, \
             patch("app.capabilities.audit_ffmpeg_and_ffprobe") as mock_ff, \
             patch("app.capabilities.audit_storage") as mock_st:
            mock_gpu.return_value = GPUCapability(status="available", gpu_detected=True, gpu_name="RTX 4090")
            mock_nvenc.return_value = NVENCCapability(status="available", test_passed=True)
            mock_transcribe.return_value = TranscriptionCapability(cuda_status="available", cpu_status="available")
            mock_ff.return_value = FFmpegCapability(status="available", ffmpeg_available=True)
            mock_st.return_value = StorageCapability(status="available", storage_writable=True)

            caps = audit_system_capabilities(force_refresh=True)
            self.assertEqual(caps.overall_status, "gpu_ready")
            self.assertEqual(caps.recommended_mode, "gpu")

    def test_09_api_capabilities_endpoint(self):
        """Test GET /api/system/capabilities and POST /api/system/capabilities/refresh API endpoints."""
        resp = self.client.get("/api/system/capabilities")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        # Validate response schema
        validated = SystemCapabilitiesResponse(**data)
        self.assertIn(validated.overall_status, ["gpu_ready", "partial_gpu", "cpu_fallback", "degraded", "error"])
        self.assertIsNotNone(validated.checked_at)
        self.assertIsNotNone(validated.gpu)
        self.assertIsNotNone(validated.nvenc)
        self.assertIsNotNone(validated.transcription)
        self.assertIsNotNone(validated.ffmpeg)
        self.assertIsNotNone(validated.storage)

        # Test refresh endpoint
        ref_resp = self.client.post("/api/system/capabilities/refresh")
        self.assertEqual(ref_resp.status_code, 200)
        ref_data = ref_resp.json()
        self.assertIn("overall_status", ref_data)

    def test_10_resolve_processing_capabilities_decoupling(self):
        """Verify resolve_processing_capabilities decouples transcription from video encoding."""
        # Simulate partial acceleration: NVENC available, CUDA transcription unverified
        with patch("app.capabilities.audit_system_capabilities") as mock_audit:
            from app.schemas import (
                FFmpegCapability,
                GPUCapability,
                NVENCCapability,
                StorageCapability,
                SystemCapabilitiesResponse,
                TranscriptionCapability,
            )
            mock_audit.return_value = SystemCapabilitiesResponse(
                overall_status="partial_gpu",
                summary="Partial GPU acceleration",
                checked_at="2026-10-15T00:00:00Z",
                gpu=GPUCapability(status="available", gpu_detected=True, gpu_name="RTX 3050"),
                nvenc=NVENCCapability(status="available", encoder_name="h264_nvenc", test_passed=True),
                transcription=TranscriptionCapability(
                    cuda_status="not_tested",
                    cpu_status="available",
                    active_device="cpu",
                    active_compute_type="int8",
                    details="Unverified CUDA",
                ),
                ffmpeg=FFmpegCapability(status="available", ffmpeg_available=True, ffprobe_available=True),
                storage=StorageCapability(status="available", storage_writable=True),
                recommended_mode="auto",
            )

            # Auto mode: video uses NVENC, transcription safely uses CPU
            resolved_auto = resolve_processing_capabilities("auto")
            self.assertEqual(resolved_auto["video_encoder"], "h264_nvenc")
            self.assertEqual(resolved_auto["transcription_device"], "cpu")
            self.assertEqual(resolved_auto["transcription_compute"], "int8")

            # CPU mode: video uses libx264, transcription uses CPU
            resolved_cpu = resolve_processing_capabilities("cpu")
            self.assertEqual(resolved_cpu["video_encoder"], "libx264")
            self.assertEqual(resolved_cpu["transcription_device"], "cpu")

            # GPU mode when CUDA unverified: warns and falls back to CPU
            resolved_gpu = resolve_processing_capabilities("gpu")
            self.assertEqual(resolved_gpu["transcription_mode"], "gpu_unavailable")
            self.assertIsNotNone(resolved_gpu["warning"])

    def test_11_real_hardware_integration_smoke(self):
        """Integration test on real local environment without mocks."""
        caps = audit_system_capabilities(force_refresh=True)
        self.assertIsInstance(caps, SystemCapabilitiesResponse)
        self.assertTrue(caps.storage.storage_writable)
        self.assertTrue(caps.ffmpeg.ffmpeg_available)
        self.assertIn(caps.overall_status, ["gpu_ready", "partial_gpu", "cpu_fallback", "degraded"])


if __name__ == "__main__":
    unittest.main()
