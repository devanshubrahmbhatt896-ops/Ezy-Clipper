import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import hashlib
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.config import settings
from app.cuda_manager import (
    CUDADependencyStatus,
    OFFICIAL_CUDA_COMPONENTS,
    check_cuda_dependencies,
    clear_active_dll_directory_handles_for_test,
    compute_file_sha256,
    find_existing_cudnn,
    get_active_dll_directory_handles,
    get_last_verification_result,
    install_cuda_components,
    invalidate_inference_ready,
    is_cuda_inference_ready,
    load_cuda_manifest,
    register_cuda_dll_directory,
    set_cuda_inference_ready,
    verify_cuda_inference,
    write_cuda_manifest,
)
from app.hardware import probe_hardware_capabilities, resolve_hardware_mode


def create_dummy_archive(dest_path: Path, files: dict[str, bytes]) -> str:
    """Create a deterministic mock ZIP archive containing dummy files and return its SHA256."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest_path, "w") as zf:
        for arcname, data in files.items():
            zinfo = zipfile.ZipInfo(filename=arcname, date_time=(2026, 1, 1, 0, 0, 0))
            zf.writestr(zinfo, data)
    return compute_file_sha256(dest_path)


class TestCUDADependencyManager(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp(prefix="clipper_cuda_test_"))
        self.cuda_dir = self.test_dir / "bin" / "cuda"
        self.cuda_dir.mkdir(parents=True, exist_ok=True)
        clear_active_dll_directory_handles_for_test()

    def tearDown(self):
        clear_active_dll_directory_handles_for_test()
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_first_check_with_missing_runtime_components(self):
        """Status check on an empty directory reports missing components and triggers zero downloads."""
        status = check_cuda_dependencies(self.cuda_dir, verify_load=False)
        self.assertFalse(status.is_complete)
        self.assertIn("cublas", status.missing_components)
        self.assertIn("cublasLt", status.missing_components)
        self.assertFalse(status.components["cublas"].installed)
        self.assertFalse(status.components["cublasLt"].installed)
        self.assertFalse(status.manifest_exists)
        self.assertFalse(status.inference_ready)
        self.assertIn("missing", status.message.lower())

    def test_status_checks_do_not_trigger_downloads(self):
        """Calling check_cuda_dependencies repeatedly never writes or downloads files."""
        initial_files = list(self.cuda_dir.glob("*"))
        self.assertEqual(len(initial_files), 0)

        for _ in range(3):
            status = check_cuda_dependencies(self.cuda_dir, verify_load=False)
            self.assertFalse(status.is_complete)

        after_files = list(self.cuda_dir.glob("*"))
        self.assertEqual(len(after_files), 0)

    def test_second_check_with_all_valid_components_produces_zero_downloads(self):
        """When all components are valid and present, install_cuda_components produces zero downloads."""
        # Create valid mock binaries
        cublas_file = self.cuda_dir / "cublas64_12.dll"
        cublas_file.write_bytes(b"A" * 15_000_000)

        cublaslt_file = self.cuda_dir / "cublasLt64_12.dll"
        cublaslt_file.write_bytes(b"B" * 15_000_000)

        write_cuda_manifest(
            self.cuda_dir,
            {
                "cublas64_12.dll": {"name": "cublas", "version": "12.6.4.1", "size_bytes": 15_000_000, "verified": True},
                "cublasLt64_12.dll": {"name": "cublasLt", "version": "12.6.4.1", "size_bytes": 15_000_000, "verified": True},
            },
        )

        mock_downloader = MagicMock()
        result = install_cuda_components(self.cuda_dir, download_func=mock_downloader)

        self.assertTrue(result["success"])
        self.assertEqual(result["downloaded_count"], 0)
        self.assertEqual(len(result["repaired_components"]), 0)
        mock_downloader.assert_not_called()

    def test_only_missing_component_is_repaired(self):
        """If one component exists and is valid, only the missing component is downloaded and repaired."""
        # Pre-install valid cublas
        cublas_file = self.cuda_dir / "cublas64_12.dll"
        cublas_file.write_bytes(b"C" * 15_000_000)

        # Mock download function that simulates extracting the archive
        def mock_downloader(url, dest, cb):
            dummy_data = {
                "bin/cublas64_12.dll": b"C" * 15_000_000,
                "bin/cublasLt64_12.dll": b"D" * 15_000_000,
            }
            # Create archive and overwrite the expected sha256 in OFFICIAL_CUDA_COMPONENTS for this test
            create_dummy_archive(dest, dummy_data)

        # Patch the archive sha256 to match our dummy archive
        temp_arch = self.test_dir / "temp_mock.zip"
        dummy_sha = create_dummy_archive(
            temp_arch,
            {
                "bin/cublas64_12.dll": b"C" * 15_000_000,
                "bin/cublasLt64_12.dll": b"D" * 15_000_000,
            },
        )
        temp_arch.unlink(missing_ok=True)

        with patch.object(OFFICIAL_CUDA_COMPONENTS["cublasLt"], "source_archive_sha256", dummy_sha):
            with patch.object(OFFICIAL_CUDA_COMPONENTS["cublasLt"], "component_sha256", hashlib.sha256(b"D" * 15_000_000).hexdigest()):
                with patch.object(OFFICIAL_CUDA_COMPONENTS["cublas"], "source_archive_sha256", dummy_sha):
                    res = install_cuda_components(self.cuda_dir, download_func=mock_downloader)

        self.assertTrue(res["success"])
        self.assertIn("cublasLt", res["repaired_components"])
        self.assertTrue((self.cuda_dir / "cublasLt64_12.dll").is_file())

    def test_corrupt_or_incomplete_files_are_rejected_safely(self):
        """Files smaller than min_size_bytes or marked corrupt in manifest are detected and marked invalid."""
        truncated_file = self.cuda_dir / "cublas64_12.dll"
        truncated_file.write_bytes(b"small_junk")  # smaller than min_size_bytes (10 MB)

        status = check_cuda_dependencies(self.cuda_dir, verify_load=False)
        self.assertFalse(status.is_complete)
        self.assertIn("cublas", status.corrupted_components)
        self.assertFalse(status.components["cublas"].is_valid)
        self.assertIn("below minimum threshold", status.components["cublas"].error)

    def test_interrupted_downloads_leave_no_falsely_valid_installation(self):
        """If a download fails mid-stream or raises an error, temporary files are removed and target files are untouched."""
        def failing_downloader(url, dest, cb):
            dest.write_bytes(b"half_downloaded_junk")
            raise ConnectionResetError("Connection lost during download")

        with self.assertRaises(ConnectionResetError):
            install_cuda_components(self.cuda_dir, download_func=failing_downloader)

        # Verify no corrupted DLL was written into the target cuda_dir
        self.assertFalse((self.cuda_dir / "cublas64_12.dll").exists())
        self.assertFalse((self.cuda_dir / "cublasLt64_12.dll").exists())

    def test_failed_installation_preserves_existing_working_runtime(self):
        """If an update/reinstall fails, existing valid DLL files in cuda_dir are not destroyed."""
        working_file = self.cuda_dir / "cublas64_12.dll"
        working_file.write_bytes(b"KNOWN_GOOD_CONTENT" * 1_000_000)

        def bad_hash_downloader(url, dest, cb):
            # Write archive with wrong content / hash mismatch
            create_dummy_archive(dest, {"bin/cublas64_12.dll": b"X" * 12_000_000})

        with self.assertRaises(ValueError) as ctx:
            install_cuda_components(self.cuda_dir, download_func=bad_hash_downloader, force=True)

        self.assertIn("Integrity verification failed", str(ctx.exception))
        # Ensure the previous working file was preserved intact
        self.assertEqual(working_file.read_bytes(), b"KNOWN_GOOD_CONTENT" * 1_000_000)

    def test_cudnn_reuse_from_ctranslate2(self):
        """Existing cudnn64_9.dll in ctranslate2 package is detected and marked valid without download."""
        cudnn_path = find_existing_cudnn()
        if cudnn_path:
            status = check_cuda_dependencies(self.cuda_dir, verify_load=False)
            cudnn_stat = status.components.get("cudnn")
            self.assertIsNotNone(cudnn_stat)
            self.assertTrue(cudnn_stat.installed)
            self.assertTrue(cudnn_stat.is_valid)
            self.assertEqual(cudnn_stat.source_type, "site_packages")

    def test_dll_directory_handles_remain_alive(self):
        """register_cuda_dll_directory retains handle in _ACTIVE_DLL_HANDLES across GC."""
        clear_active_dll_directory_handles_for_test()
        self.assertEqual(len(get_active_dll_directory_handles()), 0)

        registered = register_cuda_dll_directory(self.cuda_dir)
        if os.name == "nt":
            self.assertTrue(registered)
            handles = get_active_dll_directory_handles()
            self.assertEqual(len(handles), 1)

            # Idempotent call doesn't duplicate handle
            register_cuda_dll_directory(self.cuda_dir)
            self.assertEqual(len(get_active_dll_directory_handles()), 1)

    def test_unsupported_versions_and_missing_manifest_entries_are_reported_clearly(self):
        """Unsupported CUDA versions in manifest and missing manifest entries are reported with explicit errors."""
        # 1. Unsupported CUDA version in manifest (e.g. 11.8)
        (self.cuda_dir / "cublas64_12.dll").write_bytes(b"A" * 15_000_000)
        (self.cuda_dir / "cublasLt64_12.dll").write_bytes(b"B" * 15_000_000)

        write_cuda_manifest(
            self.cuda_dir,
            {
                "cublas64_12.dll": {"name": "cublas", "version": "11.8", "size_bytes": 15_000_000, "verified": True},
            },
            cuda_version="11.8",
        )

        status = check_cuda_dependencies(self.cuda_dir, verify_load=False)
        self.assertFalse(status.is_complete)
        self.assertIn("Unsupported CUDA version", status.message)
        self.assertIn("11.8", status.message)

        # 2. Manifest exists for CUDA 12.6, but cublasLt64_12.dll is missing an entry in the manifest
        write_cuda_manifest(
            self.cuda_dir,
            {
                "cublas64_12.dll": {"name": "cublas", "version": "12.6.4.1", "size_bytes": 15_000_000, "verified": True},
                # cublasLt64_12.dll is omitted
            },
            cuda_version="12.6",
        )

        status2 = check_cuda_dependencies(self.cuda_dir, verify_load=False)
        self.assertFalse(status2.is_complete)
        cublaslt_stat = status2.components["cublasLt"]
        self.assertFalse(cublaslt_stat.is_valid)
        self.assertIn("Missing manifest entry", cublaslt_stat.error)

    def test_cpu_fallback_remains_unchanged(self):
        """When CUDA components are missing, resolve_hardware_mode cleanly defaults to CPU int8."""
        mode, device, compute, msg = resolve_hardware_mode("auto")
        self.assertEqual(mode, "auto")
        self.assertEqual(device, "cpu")
        self.assertEqual(compute, "int8")

        mode, device, compute, msg = resolve_hardware_mode("cpu")
        self.assertEqual(mode, "cpu")
        self.assertEqual(device, "cpu")
        self.assertEqual(compute, "int8")

        mode, device, compute, msg = resolve_hardware_mode("gpu")
        # GPU mode requested while CUDA is missing reports gpu_unavailable and falls back to CPU
        self.assertEqual(mode, "gpu_unavailable")
        self.assertEqual(device, "cpu")
        self.assertEqual(compute, "int8")
        self.assertIsNotNone(msg)


    def test_zip_slip_and_path_traversal_are_rejected(self):
        """Archives containing zip-slip or illegal path traversal members are rejected with ValueError."""
        # Create malicious archive with path traversal in member name
        malicious_archive = self.test_dir / "malicious.zip"
        dummy_sha = create_dummy_archive(
            malicious_archive,
            {
                "../evil_cublas64_12.dll": b"EVIL" * 3_000_000,
            },
        )
        malicious_archive.unlink(missing_ok=True)

        def mock_malicious_downloader(url, dest, cb):
            create_dummy_archive(dest, {"../evil_cublas64_12.dll": b"EVIL" * 3_000_000})

        with patch.object(OFFICIAL_CUDA_COMPONENTS["cublas"], "source_archive_sha256", dummy_sha):
            with patch.object(OFFICIAL_CUDA_COMPONENTS["cublasLt"], "source_archive_sha256", dummy_sha):
                with self.assertRaises((ValueError, FileNotFoundError)) as ctx:
                    install_cuda_components(self.cuda_dir, download_func=mock_malicious_downloader)

        self.assertTrue(
            "Security error" in str(ctx.exception) or "not found" in str(ctx.exception)
        )

    def test_extracted_component_sha256_mismatch_fails_cleanly(self):
        """If an extracted component binary has unexpected SHA256, it is rejected before move."""
        dummy_data = {
            "bin/cublas64_12.dll": b"TAMPERED_DATA" * 1_000_000,
            "bin/cublasLt64_12.dll": b"TAMPERED_DATA2" * 1_000_000,
        }
        temp_arch = self.test_dir / "temp_tampered.zip"
        dummy_sha = create_dummy_archive(temp_arch, dummy_data)
        temp_arch.unlink(missing_ok=True)

        def mock_tampered_downloader(url, dest, cb):
            create_dummy_archive(dest, dummy_data)

        # Archive hash matches, but component hash does not match expected
        with patch.object(OFFICIAL_CUDA_COMPONENTS["cublas"], "source_archive_sha256", dummy_sha):
            with patch.object(OFFICIAL_CUDA_COMPONENTS["cublasLt"], "source_archive_sha256", dummy_sha):
                with patch.object(OFFICIAL_CUDA_COMPONENTS["cublas"], "component_sha256", "expected_hash_00000000000000000000000000000000"):
                    with self.assertRaises(ValueError) as ctx:
                        install_cuda_components(self.cuda_dir, download_func=mock_tampered_downloader)

        self.assertIn("integrity verification failed", str(ctx.exception).lower())
        self.assertFalse((self.cuda_dir / "cublas64_12.dll").exists())

    def test_cancellation_stops_download_and_cleans_temporary_files(self):
        """Signaling cancel_event raises InstallationCancelledError and cleans temporary files."""
        import threading
        cancel_evt = threading.Event()
        cancel_evt.set()  # Cancelled before start

        with self.assertRaises(Exception) as ctx:
            install_cuda_components(self.cuda_dir, cancel_event=cancel_evt)

        self.assertIn("cancelled", str(ctx.exception).lower())
        # Target directory remains clean
        self.assertFalse((self.cuda_dir / "cublas64_12.dll").exists())

    def test_coordinator_prevents_concurrent_runs(self):
        """CUDAInstallationCoordinator prevents starting multiple simultaneous installation threads."""
        from app.cuda_manager import CUDAInstallationCoordinator
        coordinator = CUDAInstallationCoordinator(cuda_dir=self.cuda_dir)

        # Mock download that hangs until release
        import threading
        import time
        hang_event = threading.Event()

        def hanging_downloader(url, dest, cb):
            hang_event.wait(timeout=2.0)
            create_dummy_archive(dest, {"bin/cublas64_12.dll": b"X" * 12_000_000})

        temp_arch = self.test_dir / "temp_mock_coord.zip"
        dummy_sha = create_dummy_archive(
            temp_arch,
            {
                "bin/cublas64_12.dll": b"X" * 12_000_000,
                "bin/cublasLt64_12.dll": b"Y" * 12_000_000,
            },
        )
        temp_arch.unlink(missing_ok=True)

        with patch.object(OFFICIAL_CUDA_COMPONENTS["cublas"], "source_archive_sha256", dummy_sha):
            with patch.object(OFFICIAL_CUDA_COMPONENTS["cublasLt"], "source_archive_sha256", dummy_sha):
                try:
                    res1 = coordinator.start_installation(download_func=hanging_downloader)
                    self.assertTrue(res1["started"])
                    self.assertFalse(res1["already_running"])

                    # Immediate second trigger must report already_running: True
                    res2 = coordinator.start_installation(download_func=hanging_downloader)
                    self.assertFalse(res2["started"])
                    self.assertTrue(res2["already_running"])
                finally:
                    hang_event.set()
                    coordinator.reset_for_test()

    def test_cuda_api_endpoints_status_install_and_cancel(self):
        """FastAPI endpoints /api/system/cuda/status, /install, /install-status, and /cancel work properly."""
        from fastapi.testclient import TestClient
        from app.main import app
        from app.cuda_manager import cuda_installer

        client = TestClient(app)
        cuda_installer.reset_for_test()

        # 1. GET /api/system/cuda/status (read-only)
        resp = client.get("/api/system/cuda/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("hardware_detected", data)
        self.assertIn("missing_components", data)
        self.assertIn("components", data)
        self.assertFalse(data["inference_ready"])

        # 2. GET /api/system/cuda/install-status
        resp_status = client.get("/api/system/cuda/install-status")
        self.assertEqual(resp_status.status_code, 200)
        status_data = resp_status.json()
        self.assertIn(status_data["status"], ("not_installed", "completed"))
        self.assertFalse(status_data["is_running"])

        # 3. POST /api/system/cuda/cancel when idle
        resp_cancel = client.post("/api/system/cuda/cancel")
        self.assertEqual(resp_cancel.status_code, 200)
        self.assertFalse(resp_cancel.json()["success"])

        cuda_installer.reset_for_test()

    def test_verification_rejects_during_active_jobs(self):
        """Verification must refuse to run if concurrent jobs are active."""
        with patch("app.storage.count_active_jobs", return_value=1):
            res = verify_cuda_inference()
            self.assertFalse(res["success"])
            self.assertFalse(res["inference_ready"])
            self.assertIn("active", res["error"].lower())

    def test_verification_concurrency_lock(self):
        """Verification cannot be invoked concurrently."""
        from app.cuda_manager import _VERIFY_LOCK
        self.assertTrue(_VERIFY_LOCK.acquire(blocking=False))
        try:
            res = verify_cuda_inference()
            self.assertFalse(res["success"])
            self.assertFalse(res["inference_ready"])
            self.assertIn("progress", res["error"].lower())
        finally:
            _VERIFY_LOCK.release()

    def test_verification_fails_safely_when_dlls_missing(self):
        """If runtime dependencies are not complete, verification safely fails without crashing."""
        with patch("app.cuda_manager.check_cuda_dependencies") as mock_check:
            mock_status = MagicMock()
            mock_status.is_complete = False
            mock_status.missing_components = ["cublas"]
            mock_status.message = "Missing cublas64_12.dll"
            mock_check.return_value = mock_status

            res = verify_cuda_inference()
            self.assertFalse(res["success"])
            self.assertFalse(res["inference_ready"])
            self.assertFalse(res["synthetic_compute_passed"])
            self.assertFalse(res["whisper_gpu_transcription_passed"])
            self.assertIn("missing", res["error"].lower())

    def test_verification_fails_when_synthetic_compute_fails(self):
        """Synthetic CTranslate2 tensor computation failure is cleanly reported and does not mark inference_ready."""
        with patch("app.cuda_manager.check_cuda_dependencies") as mock_check:
            mock_status = MagicMock()
            mock_status.is_complete = True
            mock_check.return_value = mock_status

            with patch("ctranslate2.StorageView.from_array", side_effect=RuntimeError("CUDA error: out of memory")):
                res = verify_cuda_inference()
                self.assertFalse(res["success"])
                self.assertFalse(res["inference_ready"])
                self.assertFalse(res["synthetic_compute_passed"])
                self.assertIn("cuda", res["error"].lower())

    def test_verification_fails_when_whisper_allocates_on_cpu(self):
        """A CPU fallback cannot falsely mark GPU verification successful."""
        with patch("app.cuda_manager.check_cuda_dependencies") as mock_check:
            mock_status = MagicMock()
            mock_status.is_complete = True
            mock_check.return_value = mock_status

            with patch("ctranslate2.StorageView.from_array") as mock_sv:
                mock_sv_inst = MagicMock()
                mock_sv_inst.device = "cuda"
                mock_sv.return_value = mock_sv_inst
                mock_sv_inst.to_device.return_value = mock_sv_inst

                with patch("faster_whisper.WhisperModel") as mock_wm:
                    mock_model_inst = MagicMock()
                    # Simulate silent CPU fallback in faster_whisper
                    mock_model_inst.model.device = "cpu"
                    mock_wm.return_value = mock_model_inst

                    res = verify_cuda_inference()
                    self.assertFalse(res["success"])
                    self.assertFalse(res["inference_ready"])
                    self.assertTrue(res["synthetic_compute_passed"])
                    self.assertFalse(res["whisper_gpu_transcription_passed"])
                    self.assertIn("unexpected device 'cpu'", res["error"])

    def test_verification_successful_mock(self):
        """Both synthetic tensor compute and real faster-whisper transcription must pass to set inference_ready."""
        with patch("app.cuda_manager.check_cuda_dependencies") as mock_check:
            mock_status = MagicMock()
            mock_status.is_complete = True
            mock_check.return_value = mock_status

            with patch("ctranslate2.StorageView.from_array") as mock_sv:
                mock_sv_inst = MagicMock()
                mock_sv_inst.device = "cuda"
                mock_sv.return_value = mock_sv_inst
                mock_sv_inst.to_device.return_value = mock_sv_inst

                with patch("ctranslate2.get_supported_compute_types", return_value=["float16", "int8_float16"]):
                    with patch("faster_whisper.WhisperModel") as mock_wm:
                        mock_model_inst = MagicMock()
                        mock_model_inst.model.device = "cuda"
                        mock_seg = MagicMock()
                        mock_seg.text = "Mocked real transcription on CUDA."
                        mock_model_inst.transcribe.return_value = ([mock_seg], MagicMock())
                        mock_wm.return_value = mock_model_inst

                        res = verify_cuda_inference()
                        self.assertTrue(res["success"])
                        self.assertTrue(res["inference_ready"])
                        self.assertEqual(res["compute_type"], "float16")
                        self.assertTrue(res["synthetic_compute_passed"])
                        self.assertTrue(res["whisper_gpu_transcription_passed"])
                        self.assertTrue(is_cuda_inference_ready())
                        self.assertIsNotNone(get_last_verification_result())

    def test_invalidation_and_cpu_preservation(self):
        """Invalidating readiness resets flag but leaves CPU mode 100% operational."""
        set_cuda_inference_ready(True)
        self.assertTrue(is_cuda_inference_ready())

        invalidate_inference_ready()
        self.assertFalse(is_cuda_inference_ready())

        # CPU resolution remains rock solid
        mode, dev, ctype, msg = resolve_hardware_mode("cpu")
        self.assertEqual(mode, "cpu")
        self.assertEqual(dev, "cpu")
        self.assertEqual(ctype, "int8")
        self.assertIsNone(msg)

    def test_cuda_verify_api_endpoint(self):
        """POST /api/system/cuda/verify invokes verification and returns CUDAVerifyResponse."""
        from fastapi.testclient import TestClient
        from app.main import app

        client = TestClient(app)
        with patch("app.main.verify_cuda_inference") as mock_verify:
            mock_verify.return_value = {
                "success": True,
                "inference_ready": True,
                "device": "cuda",
                "compute_type": "float16",
                "elapsed_seconds": 0.42,
                "transcribed_sample": "Test sample",
                "synthetic_compute_passed": True,
                "whisper_gpu_transcription_passed": True,
                "vram_free_mb": 5822,
                "error": None,
                "message": "Verified",
            }
            resp = client.post("/api/system/cuda/verify")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertTrue(data["success"])
            self.assertTrue(data["inference_ready"])
            self.assertEqual(data["compute_type"], "float16")
            self.assertEqual(data["vram_free_mb"], 5822)


if __name__ == "__main__":
    unittest.main()
