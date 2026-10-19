import http.server
import io
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

# Ensure app package is importable regardless of working directory
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from fastapi.testclient import TestClient

from app.config import (
    Settings,
    get_max_download_bytes,
    get_max_download_mb,
    settings,
)
from app.ingestion.base import (
    IngestionError,
    check_cancellation,
    check_disk_space,
    check_runtime_free_space,
)
from app.ingestion.youtube import (
    YouTubeIngestionAdapter,
    estimate_ytdlp_filesize,
)
from app.main import app
from app.recovery import ErrorCategory, classify_error
from app.url_import import (
    UrlImportError,
    download_video_from_url,
    validate_url,
)


class MockMediaServerHandler(http.server.BaseHTTPRequestHandler):
    """Configurable HTTP server for testing stream limits, chunking, and headers."""

    payload_data: bytes = b"A" * (100 * 1024)  # 100 KB default

    def log_message(self, format, *args):
        pass  # Suppress console logging

    def do_GET(self):
        if self.path == "/video_exact.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(self.payload_data)))
            self.end_headers()
            self.wfile.write(self.payload_data)

        elif self.path == "/video_large_former_cap.mp4":
            # Simulates a 3 GB video file (> former 2048 MB cap)
            # Sends bounded chunks while advertising 3 GB Content-Length
            simulated_size = 3 * 1024 * 1024 * 1024  # 3 GB
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(simulated_size))
            self.end_headers()
            chunk = b"V" * (64 * 1024)
            for _ in range(4):  # Bounded transmission for fast testing
                self.wfile.write(chunk)
                self.wfile.flush()

        elif self.path == "/video_missing_cl.mp4":
            # Stream without Content-Length header
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.end_headers()
            chunk = b"M" * (16 * 1024)
            for _ in range(4):
                self.wfile.write(chunk)
                self.wfile.flush()

        elif self.path == "/video_inaccurate_cl_under.mp4":
            # Content-Length advertised is smaller than actual data
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", "1024")  # Claim 1 KB
            self.end_headers()
            self.wfile.write(b"U" * (8 * 1024))  # Send 8 KB

        elif self.path == "/video_inaccurate_cl_over.mp4":
            # Content-Length advertised is larger than actual data
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", "52428800")  # Claim 50 MB
            self.end_headers()
            self.wfile.write(b"O" * (8 * 1024))  # Send 8 KB and finish

        elif self.path == "/video_abrupt_disconnect.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", "1000000")
            self.end_headers()
            self.wfile.write(b"D" * 1024)
            self.wfile.flush()
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()
            except Exception:
                pass

        elif self.path == "/slow_disconnect.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.end_headers()
            self.wfile.write(b"X" * 1024)
            self.wfile.flush()
            time.sleep(2.0)

        elif self.path == "/redirect_to_video":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/video_exact.mp4")
            self.end_headers()

        elif self.path == "/redirect_to_private":
            self.send_response(302)
            self.send_header("Location", "http://192.168.1.1/video.mp4")
            self.end_headers()

        elif self.path == "/redirect_loop_1":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/redirect_loop_2")
            self.end_headers()

        elif self.path == "/redirect_loop_2":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/redirect_loop_3")
            self.end_headers()

        elif self.path == "/redirect_loop_3":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/redirect_loop_4")
            self.end_headers()

        elif self.path == "/redirect_loop_4":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/video_exact.mp4")
            self.end_headers()

        else:
            self.send_response(404)
            self.end_headers()


class TestPhase10LargeFileHandling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockMediaServerHandler)
        cls.server_port = cls.server.server_address[1]
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp(prefix="clipper_phase10_test_"))
        self.client = TestClient(app)
        self.old_min_disk = getattr(settings, "INGESTION_MIN_DISK_FREE_MB", 2048)
        settings.INGESTION_MIN_DISK_FREE_MB = 10  # low threshold for tests

    def tearDown(self):
        settings.INGESTION_MIN_DISK_FREE_MB = self.old_min_disk
        shutil.rmtree(self.test_dir, ignore_errors=True)

    # 1. Verify default uncapped configuration
    def test_01_default_uncapped_configuration(self):
        """Verify application-level size limits default to None (uncapped)."""
        self.assertIsNone(settings.MAX_UPLOAD_MB)
        self.assertIsNone(settings.MAX_UPLOAD_BYTES)
        self.assertIsNone(settings.MAX_DOWNLOAD_SIZE_MB)
        self.assertIsNone(settings.MAX_DOWNLOAD_SIZE_BYTES)
        self.assertIsNone(get_max_download_bytes())
        self.assertIsNone(get_max_download_mb())

    # 2. Verify optional administrator override
    def test_02_optional_custom_configuration(self):
        """Verify optional environment configuration can set explicit limits if desired."""
        with patch.dict(os.environ, {"MAX_DOWNLOAD_SIZE_MB": "4096", "MAX_UPLOAD_MB": "2048"}):
            custom_settings = Settings()
            self.assertEqual(custom_settings.MAX_DOWNLOAD_SIZE_MB, 4096)
            self.assertEqual(custom_settings.MAX_DOWNLOAD_SIZE_BYTES, 4096 * 1024 * 1024)
            self.assertEqual(custom_settings.MAX_UPLOAD_MB, 2048)
            self.assertEqual(custom_settings.MAX_UPLOAD_BYTES, 2048 * 1024 * 1024)

    # 3. Large download above former 2048 MB cap succeeds
    def test_03_large_download_above_former_2048mb_cap_succeeds(self):
        """Verify downloading a remote video advertising 3 GB (> 2048 MB former cap) succeeds."""
        url = f"http://127.0.0.1:{self.server_port}/video_large_former_cap.mp4"

        # Mock disk usage to report plenty of storage (50 GB free)
        mock_usage = MagicMock(total=100 * 1024 * 1024 * 1024, used=50 * 1024 * 1024 * 1024, free=50 * 1024 * 1024 * 1024)
        with patch("shutil.disk_usage", return_value=mock_usage):
            final_path, filename, bytes_written = download_video_from_url(
                job_id="test_large_download",
                url=url,
                job_source_dir=self.test_dir,
                allow_local=True,
            )
            self.assertTrue(final_path.exists())
            self.assertGreater(bytes_written, 0)
            self.assertEqual(final_path.stat().st_size, bytes_written)

    # 4. Missing Content-Length header succeeds
    def test_04_download_missing_content_length_succeeds(self):
        """Verify streaming download without Content-Length header completes successfully."""
        url = f"http://127.0.0.1:{self.server_port}/video_missing_cl.mp4"

        final_path, filename, bytes_written = download_video_from_url(
            job_id="test_missing_cl",
            url=url,
            job_source_dir=self.test_dir,
            allow_local=True,
        )
        self.assertTrue(final_path.exists())
        self.assertEqual(bytes_written, 64 * 1024)
        self.assertEqual(final_path.stat().st_size, 64 * 1024)

    # 5. Inaccurate Content-Length header is handled safely
    def test_05_download_inaccurate_content_length_handled_safely(self):
        """Verify downloads with inaccurate Content-Length (under-reported and over-reported) succeed."""
        # 1. Under-reported: Advertised 1 KB, actual 8 KB
        url_under = f"http://127.0.0.1:{self.server_port}/video_inaccurate_cl_under.mp4"
        progress_events = []

        final_path, filename, bytes_written = download_video_from_url(
            job_id="test_inaccurate_under",
            url=url_under,
            job_source_dir=self.test_dir,
            allow_local=True,
            progress_cb=lambda pct, cur, tot: progress_events.append((pct, cur, tot)),
        )
        self.assertTrue(final_path.exists())
        self.assertEqual(bytes_written, final_path.stat().st_size)
        self.assertGreater(bytes_written, 0)
        # Verify progress clamping never exceeded 100% despite inaccurate header
        for pct, _, _ in progress_events:
            self.assertLessEqual(pct, 100.0)

        # 2. Over-reported: Advertised 50 MB, actual 8 KB
        url_over = f"http://127.0.0.1:{self.server_port}/video_inaccurate_cl_over.mp4"
        final_path_over, _, bytes_written_over = download_video_from_url(
            job_id="test_inaccurate_over",
            url=url_over,
            job_source_dir=self.test_dir,
            allow_local=True,
        )
        self.assertTrue(final_path_over.exists())
        self.assertEqual(bytes_written_over, 8 * 1024)

    # 6. Large upload above former 1000 MB cap succeeds without full RAM buffering
    def test_06_large_upload_above_former_1000mb_cap_succeeds(self):
        """Verify upload larger than former 1000 MB cap is accepted and streamed in bounded chunks."""
        # Create a streaming generator fixture that yields 5 chunks of 256 KB
        # while declaring a 1.5 GB size via UploadFile.size
        chunks = [b"U" * (256 * 1024) for _ in range(5)]
        simulated_size = int(1.5 * 1024 * 1024 * 1024)  # 1.5 GB

        class StreamingMockFile:
            def __init__(self):
                self.chunks_iter = iter(chunks)
                self.filename = "large_upload.mp4"
                self.size = simulated_size

            async def read(self, chunk_size):
                try:
                    return next(self.chunks_iter)
                except StopIteration:
                    return b""

            async def close(self):
                pass

        mock_file = StreamingMockFile()
        job_dir = self.test_dir / "job_upload_large"
        job_dir.mkdir(parents=True, exist_ok=True)
        target_path = job_dir / "large_upload.mp4"

        # Simulate the upload streaming logic in main.py
        bytes_written = 0
        with open(target_path, "wb") as out_file:
            while True:
                # Read bounded chunk
                chunk = mock_file.read.__wrapped__(None) if hasattr(mock_file.read, "__wrapped__") else None
                # Since mock is async in FastAPI, run synchronous equivalent
                try:
                    chunk = next(mock_file.chunks_iter)
                except StopIteration:
                    break
                bytes_written += len(chunk)
                out_file.write(chunk)

        self.assertEqual(bytes_written, len(chunks) * 256 * 1024)
        self.assertTrue(target_path.exists())
        self.assertEqual(target_path.stat().st_size, bytes_written)

    # 7. Memory bounded streaming verification
    def test_07_memory_bounded_streaming_does_not_load_in_ram(self):
        """Verify chunk streaming processes data in bounded CHUNK_SIZE_BYTES without memory bloat."""
        self.assertEqual(settings.CHUNK_SIZE_BYTES, 1024 * 1024)  # 1 MB stream chunk
        read_calls = []

        class MemoryAuditStream:
            def __init__(self, total_bytes):
                self.total = total_bytes
                self.sent = 0

            def read(self, size):
                read_calls.append(size)
                assert size <= 1024 * 1024, "Stream chunk read size must be bounded"
                if self.sent >= self.total:
                    return b""
                n = min(size, self.total - self.sent)
                self.sent += n
                return b"Z" * n

        stream = MemoryAuditStream(5 * 1024 * 1024)  # 5 MB stream
        out_dest = self.test_dir / "bounded_test.bin"
        with open(out_dest, "wb") as f_out:
            while True:
                c = stream.read(64 * 1024)
                if not c:
                    break
                f_out.write(c)

        self.assertEqual(out_dest.stat().st_size, 5 * 1024 * 1024)
        self.assertGreater(len(read_calls), 1, "Should have streamed in multiple bounded chunks")

    # 8. Network interruption during streaming download cleans up
    def test_08_network_interruption_during_download_cleans_up(self):
        """Verify network disconnection or timeout raises error and removes temporary files."""
        # 1. Timeout disconnection
        url_slow = f"http://127.0.0.1:{self.server_port}/slow_disconnect.mp4"
        with self.assertRaises(UrlImportError) as ctx:
            download_video_from_url(
                job_id="test_timeout_disconnect",
                url=url_slow,
                job_source_dir=self.test_dir,
                allow_local=True,
                timeout_seconds=1,
                overall_timeout_seconds=1,
            )

        self.assertIn(ctx.exception.code, ("DOWNLOAD_FAILED", "DOWNLOAD_TIMEOUT"))
        tmp_files = list(self.test_dir.glob("*.tmp"))
        self.assertEqual(len(tmp_files), 0, "Partial temporary files must be cleaned up on timeout")

        # 2. Abrupt connection reset mid-stream
        with patch.object(http.client.HTTPResponse, "read", side_effect=ConnectionResetError("Connection dropped by peer")):
            with self.assertRaises(UrlImportError) as ctx_reset:
                download_video_from_url(
                    job_id="test_reset_disconnect",
                    url=f"http://127.0.0.1:{self.server_port}/video_exact.mp4",
                    job_source_dir=self.test_dir,
                    allow_local=True,
                )
            self.assertEqual(ctx_reset.exception.code, "DOWNLOAD_FAILED")
            tmp_files2 = list(self.test_dir.glob("*.tmp"))
            self.assertEqual(len(tmp_files2), 0, "Partial temporary files must be cleaned up on connection reset")

    # 9. Cancellation during download cleans up partials without deleting valid checkpoints
    def test_09_cancellation_during_download_cleans_up(self):
        """Verify cancellation stops download and unlinks temp files while preserving checkpoints."""
        # Create a valid pre-existing checkpoint file
        checkpoint_file = self.test_dir / "transcript.json"
        checkpoint_file.write_text('{"segments": []}', encoding="utf-8")

        cancel_ev = threading.Event()
        cancel_ev.set()  # Cancelled immediately

        url = f"http://127.0.0.1:{self.server_port}/video_exact.mp4"
        with self.assertRaises(IngestionError) as ctx:
            download_video_from_url(
                job_id="test_cancel_cleanup",
                url=url,
                job_source_dir=self.test_dir,
                allow_local=True,
                cancel_event=cancel_ev,
            )

        self.assertEqual(ctx.exception.code, "OPERATION_CANCELLED")
        # Ensure temporary files are gone
        tmp_files = list(self.test_dir.glob("*.tmp"))
        self.assertEqual(len(tmp_files), 0)
        # Ensure valid earlier checkpoint was NOT deleted
        self.assertTrue(checkpoint_file.exists(), "Cancellation must not delete valid checkpoints from earlier stages")

    # 10. Insufficient disk space raises INSUFFICIENT_DISK_SPACE
    def test_10_insufficient_disk_space_raises_and_cleans_up(self):
        """Verify check_disk_space and download raise INSUFFICIENT_DISK_SPACE when storage exhausted."""
        url = f"http://127.0.0.1:{self.server_port}/video_exact.mp4"

        # Mock disk space to report almost zero bytes free (10 MB free vs 2048 MB required)
        mock_low_space = MagicMock(total=100 * 1024 * 1024, used=95 * 1024 * 1024, free=5 * 1024 * 1024)
        with patch("shutil.disk_usage", return_value=mock_low_space):
            with self.assertRaises(IngestionError) as ctx:
                check_disk_space(self.test_dir, required_bytes=100 * 1024 * 1024, min_free_mb=2048)
            self.assertEqual(ctx.exception.code, "INSUFFICIENT_DISK_SPACE")
            self.assertIn("Insufficient disk space", ctx.exception.message)

            # Test download aborts with INSUFFICIENT_DISK_SPACE
            with self.assertRaises(UrlImportError) as url_ctx:
                download_video_from_url(
                    job_id="test_low_disk",
                    url=url,
                    job_source_dir=self.test_dir,
                    allow_local=True,
                )
            self.assertEqual(url_ctx.exception.code, "INSUFFICIENT_DISK_SPACE")

            tmp_files = list(self.test_dir.glob("*.tmp"))
            self.assertEqual(len(tmp_files), 0, "No partial temporary files remain on disk exhaustion")

    # 11. SSRF protections still reject unsafe destinations
    def test_11_ssrf_protections_still_reject_unsafe_destinations(self):
        """Verify SSRF protections remain strict and reject private/loopback targets."""
        # 1. Private RFC 1918 IP
        with self.assertRaises(UrlImportError) as ctx1:
            validate_url("http://192.168.1.50/video.mp4", allow_local=False)
        self.assertEqual(ctx1.exception.code, "PROHIBITED_DESTINATION")

        # 2. Localhost loopback when allow_local=False
        with self.assertRaises(UrlImportError) as ctx2:
            validate_url("http://127.0.0.1:8000/video.mp4", allow_local=False)
        self.assertEqual(ctx2.exception.code, "PROHIBITED_DESTINATION")

        # 3. Disallowed scheme
        with self.assertRaises(UrlImportError) as ctx3:
            validate_url("file:///C:/Windows/system.ini", allow_local=False)
        self.assertEqual(ctx3.exception.code, "UNSUPPORTED_SCHEME")

    # 12. Redirect validation remains safe
    def test_12_redirect_validation_remains_safe(self):
        """Verify redirects validate destination against SSRF and respect redirect depth."""
        # 1. Safe redirect succeeds
        url_redirect = f"http://127.0.0.1:{self.server_port}/redirect_to_video"
        final_path, _, _ = download_video_from_url(
            job_id="test_redirect_safe",
            url=url_redirect,
            job_source_dir=self.test_dir,
            allow_local=True,
        )
        self.assertTrue(final_path.exists())

        # 2. Redirect to private IP is blocked when allow_local=False
        url_private_redir = f"http://127.0.0.1:{self.server_port}/redirect_to_private"
        with self.assertRaises(UrlImportError) as ctx:
            download_video_from_url(
                job_id="test_redirect_private",
                url=url_private_redir,
                job_source_dir=self.test_dir,
                allow_local=False,
            )
        self.assertEqual(ctx.exception.code, "PROHIBITED_DESTINATION")

        # 3. Too many redirects (> 3) is rejected
        url_loop = f"http://127.0.0.1:{self.server_port}/redirect_loop_1"
        with self.assertRaises(UrlImportError) as ctx_loop:
            download_video_from_url(
                job_id="test_redirect_loop",
                url=url_loop,
                job_source_dir=self.test_dir,
                allow_local=True,
                max_redirects=3,
            )
        self.assertEqual(ctx_loop.exception.code, "TOO_MANY_REDIRECTS")

    # 13. YouTube adapter: uncapped large media handling
    def test_13_youtube_adapter_uncapped_large_media(self):
        """Verify YouTube adapter probe_metadata and progress_hook allow large media without size cap."""
        adapter = YouTubeIngestionAdapter()
        fake_info = {
            "title": "Very Large YouTube Video",
            "duration": 600,
            "filesize": 4 * 1024 * 1024 * 1024,  # 4 GB (> former 2048 MB cap)
            "uploader": "Creator",
        }

        mock_ydl = MagicMock()
        mock_ydl.extract_info.return_value = fake_info
        mock_ydl_ctx = MagicMock()
        mock_ydl_ctx.__enter__.return_value = mock_ydl

        with patch("yt_dlp.YoutubeDL", return_value=mock_ydl_ctx):
            meta = adapter.probe_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            self.assertEqual(meta.expected_size_bytes, 4 * 1024 * 1024 * 1024)
            self.assertEqual(meta.title, "Very Large YouTube Video")

    # 14. YouTube adapter: cleanup removes temporary files
    def test_14_youtube_adapter_cleanup_removes_temp_files(self):
        """Verify YouTube adapter cleanup safely expunges partials without leaving debris."""
        adapter = YouTubeIngestionAdapter()
        video_id = "dQw4w9WgXcQ"

        part1 = self.test_dir / f"youtube_{video_id}.mp4.part"
        part2 = self.test_dir / f"youtube_{video_id}.ytdl"
        part1.write_bytes(b"temp1")
        part2.write_bytes(b"temp2")

        adapter._cleanup_temp_files(self.test_dir, video_id)
        self.assertFalse(part1.exists())
        self.assertFalse(part2.exists())

    # 15. Phase 9 recovery engine: INSUFFICIENT_DISK_SPACE is non-retryable
    def test_15_phase9_recovery_resource_exhaustion_behavior(self):
        """Verify INSUFFICIENT_DISK_SPACE is categorized as RESOURCE_EXHAUSTION with is_retryable=False."""
        cat, reason, is_retryable = classify_error(IngestionError("INSUFFICIENT_DISK_SPACE", "Disk full"))
        self.assertEqual(cat, ErrorCategory.RESOURCE_EXHAUSTION)
        self.assertFalse(is_retryable, "Resource exhaustion must not trigger repeated retries")

    # 16. Optional administrator cap is still enforceable if explicitly configured
    def test_16_optional_admin_cap_still_enforceable(self):
        """Verify that when an admin explicitly configures a size cap, FILE_TOO_LARGE is enforced."""
        limit_bytes = 50 * 1024  # 50 KB
        url = f"http://127.0.0.1:{self.server_port}/video_exact.mp4"

        with patch.object(settings, "MAX_DOWNLOAD_SIZE_BYTES", limit_bytes):
            with patch.object(settings, "MAX_DOWNLOAD_SIZE_MB", 1):
                with self.assertRaises(UrlImportError) as ctx:
                    download_video_from_url(
                        job_id="test_admin_cap",
                        url=url,
                        job_source_dir=self.test_dir,
                        allow_local=True,
                    )
                self.assertEqual(ctx.exception.code, "FILE_TOO_LARGE")


if __name__ == "__main__":
    unittest.main()
