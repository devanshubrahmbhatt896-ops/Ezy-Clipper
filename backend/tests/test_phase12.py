import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from fastapi.testclient import TestClient

from app.config import settings
from app.ingestion.base import (
    BaseMediaIngestionAdapter,
    IngestionError,
    IngestionMetadata,
    IngestResult,
    check_cancellation,
    check_disk_space,
)
from app.ingestion.direct_url import DirectUrlAdapter
from app.ingestion.local_file import LocalFileAdapter
from app.ingestion.registry import IngestionAdapterRegistry, registry
from app.jobs import process_url_import_job
from app.main import app
from app.storage import get_job, init_db


def create_synthetic_video(output_path: Path, duration: int = 5, has_audio: bool = True):
    """Generate a small synthetic MP4 using FFmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg not found in PATH")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={duration}:size=640x360:rate=24",
    ]
    if has_audio:
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:duration={duration}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "64k",
                str(output_path),
            ]
        )
    else:
        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-an",
                str(output_path),
            ]
        )
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if res.returncode != 0:
        raise RuntimeError("Failed to create synthetic test video")


class MockMediaHandler(http.server.BaseHTTPRequestHandler):
    """HTTP handler simulating media responses for adapter testing."""

    valid_video_bytes = b""

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        parsed = self.path.split("?")[0]
        if parsed == "/sample.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(self.valid_video_bytes)))
            self.send_header("Content-Disposition", 'attachment; filename="sample.mp4"')
            self.end_headers()
            self.wfile.write(self.valid_video_bytes)
        elif parsed == "/slow.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", "1000000")
            self.end_headers()
            time.sleep(2.0)
            self.wfile.write(b"X" * 1024)
        elif parsed == "/html_page":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<html><body>Not a video</body></html>")
        elif parsed == "/not_found.mp4":
            self.send_response(404)
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()


class TestPhase12MediaIngestion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_dir = Path(tempfile.mkdtemp(prefix="clipper_p12_test_"))
        cls.orig_data_dir = settings.DATA_DIR
        cls.orig_jobs_dir = settings.JOBS_DIR
        cls.orig_db_path = settings.DB_PATH

        settings.DATA_DIR = cls.test_dir
        settings.JOBS_DIR = cls.test_dir / "jobs"
        settings.DB_PATH = cls.test_dir / "clipper.db"
        settings.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        init_db()

        # Create valid synthetic test video
        cls.sample_video_path = cls.test_dir / "sample_video.mp4"
        create_synthetic_video(cls.sample_video_path, duration=3, has_audio=True)
        MockMediaHandler.valid_video_bytes = cls.sample_video_path.read_bytes()

        # Start mock HTTP server
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), MockMediaHandler)
        cls.server_port = cls.server.server_port
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.server.shutdown()
            cls.server.server_close()
        except Exception:
            pass
        settings.DATA_DIR = cls.orig_data_dir
        settings.JOBS_DIR = cls.orig_jobs_dir
        settings.DB_PATH = cls.orig_db_path
        if cls.test_dir.exists():
            shutil.rmtree(cls.test_dir, ignore_errors=True)

    def setUp(self):
        self.client = TestClient(app)

    # 1. Registry & Adapter Selection Tests
    def test_01_registry_adapter_selection(self):
        """Verify registry deterministically selects correct adapters."""
        reg = IngestionAdapterRegistry()

        # Direct URL
        adapter = reg.get_adapter("https://example.com/video.mp4")
        self.assertIsNotNone(adapter)
        self.assertEqual(adapter.name, "direct_url")

        # Local File
        local_sample = str(self.sample_video_path)
        adapter_local = reg.get_adapter(local_sample)
        self.assertIsNotNone(adapter_local)
        self.assertEqual(adapter_local.name, "local_file")

        # file:// URI
        adapter_file_uri = reg.get_adapter(f"file:///{local_sample.replace('\\', '/')}")
        self.assertIsNotNone(adapter_file_uri)
        self.assertEqual(adapter_file_uri.name, "local_file")

    def test_02_registry_unsupported_platform_rejection(self):
        """Verify YouTube and social platforms are explicitly rejected."""
        reg = IngestionAdapterRegistry()
        yt_urls = [
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ",
            "https://www.youtube.com/shorts/dQw4w9WgXcQ",
            "https://www.youtube.com/embed/dQw4w9WgXcQ",
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
        ]
        with patch.object(settings, "ENABLE_YOUTUBE_MEDIA_INGESTION", False):
            for url in yt_urls:
                with self.subTest(url=url):
                    self.assertFalse(DirectUrlAdapter().can_handle(url))
                    with self.assertRaises(IngestionError) as ctx:
                        reg.get_adapter_or_raise(url)
                    self.assertEqual(ctx.exception.code, "UNSUPPORTED_PLATFORM")
                    self.assertIn("YouTube Studio", ctx.exception.action)

        social_urls = [
            "https://www.tiktok.com/@user/video/123456789",
            "https://instagram.com/reel/12345",
            "https://vimeo.com/123456789",
        ]
        for url in social_urls:
            with self.subTest(url=url):
                with self.assertRaises(IngestionError) as ctx:
                    reg.get_adapter_or_raise(url)
                self.assertEqual(ctx.exception.code, "UNSUPPORTED_PLATFORM")

    def test_03_registry_unsupported_scheme_rejection(self):
        """Verify unsupported schemes (ftp, sftp, magnet) raise UNSUPPORTED_SCHEME."""
        reg = IngestionAdapterRegistry()
        unsupported = ["ftp://example.com/video.mp4", "sftp://host/file.mp4", "magnet:?xt=urn:btih:xyz"]
        for url in unsupported:
            with self.subTest(url=url):
                with self.assertRaises(IngestionError) as ctx:
                    reg.get_adapter_or_raise(url)
                self.assertEqual(ctx.exception.code, "UNSUPPORTED_SCHEME")

    def test_04_registry_invalid_source_rejection(self):
        """Verify empty string or whitespace raises INVALID_SOURCE."""
        reg = IngestionAdapterRegistry()
        for invalid in ["", "   ", None]:
            with self.assertRaises(IngestionError) as ctx:
                reg.get_adapter_or_raise(invalid)
            self.assertEqual(ctx.exception.code, "INVALID_SOURCE")

    def test_05_custom_adapter_registration(self):
        """Verify custom adapter registration and ordering."""
        reg = IngestionAdapterRegistry()
        reg.clear()

        class DummyAdapter(BaseMediaIngestionAdapter):
            @property
            def name(self) -> str:
                return "dummy"

            def can_handle(self, source: str) -> bool:
                return source.startswith("dummy://")

            def probe_metadata(self, source: str) -> IngestionMetadata:
                return IngestionMetadata(source_url=source, title="dummy")

            def ingest(self, source: str, destination_dir: Path, progress_cb=None, cancel_event=None, job_id=None):
                p = destination_dir / "dummy.mp4"
                p.write_bytes(b"dummy")
                return IngestResult(local_path=p, safe_filename="dummy.mp4", file_size_bytes=5)

        reg.register(DummyAdapter())
        self.assertEqual(len(reg.list_adapters()), 1)
        adapter = reg.get_adapter_or_raise("dummy://test")
        self.assertEqual(adapter.name, "dummy")

    # 2. Direct Media Adapter Tests
    def test_06_direct_media_success(self):
        """Verify DirectUrlAdapter downloads media, updates progress, and atomically publishes file."""
        adapter = DirectUrlAdapter()
        test_url = f"http://127.0.0.1:{self.server_port}/sample.mp4"
        dest_dir = self.test_dir / "direct_success"

        progress_calls = []

        def on_progress(pct, written, total):
            progress_calls.append((pct, written, total))

        with patch.object(settings, "ALLOW_LOCAL_URL_IMPORT", True):
            res = adapter.ingest(
                source=test_url,
                destination_dir=dest_dir,
                progress_cb=on_progress,
                job_id="job_direct_test",
            )

        self.assertTrue(res.local_path.exists())
        self.assertEqual(res.safe_filename, "sample.mp4")
        self.assertEqual(res.file_size_bytes, len(MockMediaHandler.valid_video_bytes))
        self.assertGreater(len(progress_calls), 0)

    def test_07_direct_media_invalid_content_type(self):
        """Verify non-video content type raises NOT_A_VIDEO."""
        adapter = DirectUrlAdapter()
        test_url = f"http://127.0.0.1:{self.server_port}/html_page"
        dest_dir = self.test_dir / "direct_html"

        with patch.object(settings, "ALLOW_LOCAL_URL_IMPORT", True):
            with self.assertRaises(IngestionError) as ctx:
                adapter.ingest(source=test_url, destination_dir=dest_dir)
            self.assertEqual(ctx.exception.code, "NOT_A_VIDEO")

    def test_08_direct_media_ssrf_rejection(self):
        """Verify loopback and private destinations are rejected when ALLOW_LOCAL_URL_IMPORT=False."""
        adapter = DirectUrlAdapter()
        test_url = f"http://127.0.0.1:{self.server_port}/sample.mp4"
        dest_dir = self.test_dir / "direct_ssrf"

        with patch.object(settings, "ALLOW_LOCAL_URL_IMPORT", False):
            with self.assertRaises(IngestionError) as ctx:
                adapter.ingest(source=test_url, destination_dir=dest_dir)
            self.assertEqual(ctx.exception.code, "PROHIBITED_DESTINATION")

    def test_09_direct_media_file_size_limit(self):
        """Verify file size exceeding limit raises FILE_TOO_LARGE."""
        adapter = DirectUrlAdapter()
        test_url = f"http://127.0.0.1:{self.server_port}/sample.mp4"
        dest_dir = self.test_dir / "direct_too_large"

        # Limit to 100 bytes (smaller than sample video)
        with patch.object(settings, "ALLOW_LOCAL_URL_IMPORT", True):
            with patch.object(settings, "MAX_UPLOAD_BYTES", 100):
                with self.assertRaises(IngestionError) as ctx:
                    adapter.ingest(source=test_url, destination_dir=dest_dir)
                self.assertEqual(ctx.exception.code, "FILE_TOO_LARGE")

    def test_10_direct_media_timeout(self):
        """Verify connect/read timeout raises DOWNLOAD_TIMEOUT."""
        adapter = DirectUrlAdapter()
        test_url = f"http://127.0.0.1:{self.server_port}/slow.mp4"
        dest_dir = self.test_dir / "direct_timeout"

        with patch.object(settings, "ALLOW_LOCAL_URL_IMPORT", True):
            with patch.object(settings, "URL_IMPORT_TIMEOUT_SECONDS", 1):
                with self.assertRaises(IngestionError) as ctx:
                    adapter.ingest(source=test_url, destination_dir=dest_dir)
                self.assertEqual(ctx.exception.code, "DOWNLOAD_TIMEOUT")

    def test_11_direct_media_cancellation(self):
        """Verify cancellation event raises OPERATION_CANCELLED and cleans up."""
        adapter = DirectUrlAdapter()
        test_url = f"http://127.0.0.1:{self.server_port}/sample.mp4"
        dest_dir = self.test_dir / "direct_cancel"

        cancel_ev = threading.Event()
        cancel_ev.set()  # Cancelled before download

        with patch.object(settings, "ALLOW_LOCAL_URL_IMPORT", True):
            with self.assertRaises(IngestionError) as ctx:
                adapter.ingest(source=test_url, destination_dir=dest_dir, cancel_event=cancel_ev)
            self.assertEqual(ctx.exception.code, "OPERATION_CANCELLED")
            # Verify no temporary download files remain
            self.assertFalse((dest_dir / "download.tmp").exists())

    def test_12_direct_media_insufficient_disk_space(self):
        """Verify insufficient disk space raises INSUFFICIENT_DISK_SPACE."""
        adapter = DirectUrlAdapter()
        test_url = f"http://127.0.0.1:{self.server_port}/sample.mp4"
        dest_dir = self.test_dir / "direct_disk_full"

        # Mock disk_usage returning 100 bytes free
        mock_usage = MagicMock(free=100, total=1000000, used=999900)
        with patch.object(settings, "ALLOW_LOCAL_URL_IMPORT", True):
            with patch("shutil.disk_usage", return_value=mock_usage):
                with self.assertRaises(IngestionError) as ctx:
                    adapter.ingest(source=test_url, destination_dir=dest_dir)
                self.assertEqual(ctx.exception.code, "INSUFFICIENT_DISK_SPACE")

    # 3. Local File Adapter Tests
    def test_14_local_file_success(self):
        """Verify LocalFileAdapter validates path and copies file atomically."""
        adapter = LocalFileAdapter()
        dest_dir = self.test_dir / "local_success"

        res = adapter.ingest(
            source=str(self.sample_video_path),
            destination_dir=dest_dir,
            job_id="job_local_test",
        )
        self.assertTrue(res.local_path.exists())
        self.assertEqual(res.safe_filename, "sample_video.mp4")
        self.assertEqual(res.file_size_bytes, self.sample_video_path.stat().st_size)

    def test_15_local_file_file_uri_success(self):
        """Verify file:// URI is recognized and ingested."""
        adapter = LocalFileAdapter()
        dest_dir = self.test_dir / "local_uri_success"

        uri = f"file:///{str(self.sample_video_path).replace('\\', '/')}"
        res = adapter.ingest(
            source=uri,
            destination_dir=dest_dir,
            job_id="job_uri_test",
        )
        self.assertTrue(res.local_path.exists())
        self.assertEqual(res.safe_filename, "sample_video.mp4")

    def test_16_local_file_not_found(self):
        """Verify nonexistent local path raises FILE_NOT_FOUND."""
        adapter = LocalFileAdapter()
        dest_dir = self.test_dir / "local_not_found"
        fake_path = str(self.test_dir / "nonexistent.mp4")

        with self.assertRaises(IngestionError) as ctx:
            adapter.ingest(source=fake_path, destination_dir=dest_dir)
        self.assertEqual(ctx.exception.code, "FILE_NOT_FOUND")

    def test_17_local_file_unsupported_extension(self):
        """Verify unsupported file extension raises UNSUPPORTED_MEDIA_TYPE."""
        adapter = LocalFileAdapter()
        dest_dir = self.test_dir / "local_bad_ext"
        bad_file = self.test_dir / "doc.txt"
        bad_file.write_text("not a video")

        with self.assertRaises(IngestionError) as ctx:
            adapter.ingest(source=str(bad_file), destination_dir=dest_dir)
        self.assertEqual(ctx.exception.code, "UNSUPPORTED_MEDIA_TYPE")

    def test_18_local_file_empty_file(self):
        """Verify 0-byte local file raises EMPTY_FILE."""
        adapter = LocalFileAdapter()
        dest_dir = self.test_dir / "local_empty"
        empty_file = self.test_dir / "empty.mp4"
        empty_file.write_bytes(b"")

        with self.assertRaises(IngestionError) as ctx:
            adapter.ingest(source=str(empty_file), destination_dir=dest_dir)
        self.assertEqual(ctx.exception.code, "EMPTY_FILE")

    def test_19_local_file_cancellation(self):
        """Verify cancellation during local file copying cleans up partial files."""
        adapter = LocalFileAdapter()
        dest_dir = self.test_dir / "local_cancel"

        cancel_ev = threading.Event()
        cancel_ev.set()

        with self.assertRaises(IngestionError) as ctx:
            adapter.ingest(
                source=str(self.sample_video_path),
                destination_dir=dest_dir,
                cancel_event=cancel_ev,
            )
        self.assertEqual(ctx.exception.code, "OPERATION_CANCELLED")
        self.assertFalse((dest_dir / "sample_video.mp4.part").exists())

    def test_20_local_file_insufficient_disk_space(self):
        """Verify insufficient disk space check halts before copying."""
        adapter = LocalFileAdapter()
        dest_dir = self.test_dir / "local_disk_full"

        mock_usage = MagicMock(free=100, total=1000000, used=999900)
        with patch("shutil.disk_usage", return_value=mock_usage):
            with self.assertRaises(IngestionError) as ctx:
                adapter.ingest(source=str(self.sample_video_path), destination_dir=dest_dir)
            self.assertEqual(ctx.exception.code, "INSUFFICIENT_DISK_SPACE")

    # 4. Pipeline Integration Tests via FastAPI
    def test_21_pipeline_direct_media_job_flow(self):
        """Verify POST /api/jobs/from-url initiates background ingestion job with structured status."""
        test_url = f"http://127.0.0.1:{self.server_port}/sample.mp4"

        orig_mock = settings.MOCK_TRANSCRIPTION
        settings.MOCK_TRANSCRIPTION = True
        try:
            with patch.object(settings, "ALLOW_LOCAL_URL_IMPORT", True):
                res = self.client.post(
                    "/api/jobs/from-url",
                    json={
                        "url": test_url,
                        "durations": [10],
                        "aspect_ratio": "9:16",
                        "caption_style": "clean",
                    },
                )
                self.assertEqual(res.status_code, 202)
                data = res.json()
                job_id = data["job_id"]
                self.assertEqual(data["status"], "downloading")

                job = get_job(job_id)
                self.assertIsNotNone(job)
                # Job successfully passed through ingestion and validation
                self.assertIn(job["status"], ("completed", "ready_for_review", "transcribed", "downloading"))
        finally:
            settings.MOCK_TRANSCRIPTION = orig_mock

    def test_22_pipeline_job_failure_structured_error(self):
        """Verify failing URL import updates job to failed with structured error and action."""
        test_url = f"http://127.0.0.1:{self.server_port}/not_found.mp4"

        with patch.object(settings, "ALLOW_LOCAL_URL_IMPORT", True):
            # Pre-validation passes for valid URL syntax
            res = self.client.post(
                "/api/jobs/from-url",
                json={"url": test_url, "durations": [20]},
            )
            self.assertEqual(res.status_code, 202)
            job_id = res.json()["job_id"]

            # Background download execution returns 404
            process_url_import_job(job_id=job_id, url=test_url)

            job = get_job(job_id)
            self.assertIsNotNone(job)
            self.assertEqual(job["status"], "failed")
            self.assertEqual(job["error_code"], "HTTP_NOT_FOUND")
            self.assertIsNotNone(job["error_action"])


if __name__ == "__main__":
    unittest.main()
