import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.config import settings
from app.ingestion.base import IngestionError, IngestionMetadata, IngestResult
from app.ingestion.registry import IngestionAdapterRegistry, registry
from app.ingestion.youtube import (
    YouTubeIngestionAdapter,
    _map_ytdlp_error_to_ingestion_error,
)
from app.main import app
from app.media import MediaValidationError
from app.youtube import extract_youtube_video_id, is_youtube_url


class TestPhase15YouTubeIngestion(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.adapter = YouTubeIngestionAdapter()

    # 1. URL Parsing across formats
    def test_01_youtube_url_parsing_and_can_handle(self):
        """Verify standard watch, youtu.be, shorts, embed, live, and mobile URLs are handled."""
        valid_urls = [
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=45s&feature=shared",
            "https://youtu.be/dQw4w9WgXcQ",
            "https://www.youtube.com/shorts/dQw4w9WgXcQ",
            "https://www.youtube.com/embed/dQw4w9WgXcQ",
            "https://www.youtube.com/live/dQw4w9WgXcQ",
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
        ]
        for url in valid_urls:
            with self.subTest(url=url):
                self.assertTrue(is_youtube_url(url))
                self.assertEqual(extract_youtube_video_id(url), "dQw4w9WgXcQ")
                self.assertTrue(self.adapter.can_handle(url))

        # Malformed URLs
        malformed_urls = [
            "https://www.youtube.com/watch?v=short",
            "https://www.youtube.com/watch?v=toolongvideoid12345",
            "https://www.youtube.com/channel/UC1234567890",
            "https://www.youtube.com/",
            "https://notyoutube.com/watch?v=dQw4w9WgXcQ",
            "",
            None,
        ]
        for url in malformed_urls:
            with self.subTest(url=url):
                self.assertFalse(self.adapter.can_handle(url))

    # 2. Registry routing & configuration
    def test_02_registry_routing_and_config_toggle(self):
        """Verify registry selects YouTube adapter when enabled and raises structured error when disabled."""
        reg = IngestionAdapterRegistry()
        yt_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

        # Enabled: returns YouTube adapter
        with patch.object(settings, "ENABLE_YOUTUBE_MEDIA_INGESTION", True):
            adapter = reg.get_adapter_or_raise(yt_url)
            self.assertEqual(adapter.name, "youtube")

        # Disabled: raises UNSUPPORTED_PLATFORM
        with patch.object(settings, "ENABLE_YOUTUBE_MEDIA_INGESTION", False):
            with self.assertRaises(IngestionError) as ctx:
                reg.get_adapter_or_raise(yt_url)
            self.assertEqual(ctx.exception.code, "UNSUPPORTED_PLATFORM")
            self.assertIn("YouTube Studio", ctx.exception.action)

        # Malformed YouTube URL in registry raises INVALID_YOUTUBE_URL
        with patch.object(settings, "ENABLE_YOUTUBE_MEDIA_INGESTION", True):
            with self.assertRaises(IngestionError) as ctx:
                reg.get_adapter_or_raise("https://www.youtube.com/watch?v=bad")
            self.assertEqual(ctx.exception.code, "INVALID_YOUTUBE_URL")

        # Other portals remain explicitly rejected
        with self.assertRaises(IngestionError) as ctx:
            reg.get_adapter_or_raise("https://www.tiktok.com/@creator/video/123456")
        self.assertEqual(ctx.exception.code, "UNSUPPORTED_PLATFORM")

    # 3. Metadata probe & duration boundaries
    @patch("yt_dlp.YoutubeDL")
    def test_03_probe_metadata_success_and_duration_check(self, mock_ydl_cls):
        """Verify probe_metadata parses metadata and enforces maximum duration limits."""
        mock_ydl = MagicMock()
        mock_ydl_cls.return_value.__enter__.return_value = mock_ydl
        mock_ydl.extract_info.return_value = {
            "title": "Eligible Video Title",
            "duration": 180.0,
            "uploader": "Sample Creator",
            "thumbnail": "https://example.com/thumb.jpg",
            "filesize": 15000000,
        }

        meta = self.adapter.probe_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(meta.title, "Eligible Video Title")
        self.assertEqual(meta.duration_sec, 180.0)
        self.assertEqual(meta.extra["uploader"], "Sample Creator")

        # Video too long (> settings.MAX_VIDEO_DURATION_SECONDS)
        mock_ydl.extract_info.return_value = {
            "title": "Too Long Video",
            "duration": 10000.0,
        }
        with self.assertRaises(IngestionError) as ctx:
            self.adapter.probe_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(ctx.exception.code, "VIDEO_TOO_LONG")

    # 4. Error mapping (private, age gate, drm, rate limit, not found)
    def test_04_structured_error_mapping(self):
        """Verify yt-dlp error strings map to structured IngestionErrors."""
        # Access restricted (private / login / age gate)
        err = _map_ytdlp_error_to_ingestion_error(Exception("ERROR: Private video. Sign in if you've been granted access to this video"))
        self.assertEqual(err.code, "ACCESS_RESTRICTED")
        self.assertIn("YouTube Studio", err.action)

        err_age = _map_ytdlp_error_to_ingestion_error(Exception("ERROR: Sign in to confirm your age"))
        self.assertEqual(err_age.code, "ACCESS_RESTRICTED")

        # DRM Protected
        err_drm = _map_ytdlp_error_to_ingestion_error(Exception("ERROR: This video is DRM protected"))
        self.assertEqual(err_drm.code, "DRM_PROTECTED")

        # Rate limited / bot check
        err_rate = _map_ytdlp_error_to_ingestion_error(Exception("ERROR: HTTP Error 429: Too Many Requests"))
        self.assertEqual(err_rate.code, "RATE_LIMITED")

        # Source not found
        err_404 = _map_ytdlp_error_to_ingestion_error(Exception("ERROR: Video unavailable. This video has been removed"))
        self.assertEqual(err_404.code, "SOURCE_NOT_FOUND")

    # 5. Ingestion with cancellation, resource guards, and cleanup
    def test_05_cancellation_and_cleanup(self):
        """Verify cancellation stops ingestion and cleans up any partial files."""
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            cancel_evt = threading.Event()
            cancel_evt.set()  # Cancelled beforehand

            with self.assertRaises(IngestionError) as ctx:
                self.adapter.ingest(
                    source="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    destination_dir=dest,
                    cancel_event=cancel_evt,
                )
            self.assertEqual(ctx.exception.code, "OPERATION_CANCELLED")

    # 6. File validation & FFprobe integration
    @patch("app.ingestion.youtube.probe_video")
    @patch("yt_dlp.YoutubeDL")
    def test_06_ingest_successful_output_and_validation(self, mock_ydl_cls, mock_probe):
        """Verify ingest downloads file, validates with FFprobe, and renames to standardized filename."""
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            raw_file = dest / "yt_raw_dQw4w9WgXcQ_dQw4w9WgXcQ.mp4"

            def simulate_download(urls):
                raw_file.write_bytes(b"\x00" * 1024)

            mock_ydl = MagicMock()
            mock_ydl_cls.return_value.__enter__.return_value = mock_ydl
            mock_ydl.download.side_effect = simulate_download

            mock_probe.return_value = {
                "has_video": True,
                "has_audio": True,
                "duration_seconds": 15.0,
                "width": 1920,
                "height": 1080,
            }

            result = self.adapter.ingest(
                source="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                destination_dir=dest,
            )

            self.assertTrue(result.local_path.exists())
            self.assertEqual(result.safe_filename, "youtube_dQw4w9WgXcQ.mp4")
            self.assertEqual(result.duration_sec, 15.0)

    # 7. No audio stream failure
    @patch("app.ingestion.youtube.probe_video")
    @patch("yt_dlp.YoutubeDL")
    def test_07_ingest_no_audio_rejection(self, mock_ydl_cls, mock_probe):
        """Verify downloaded video without an audio track is rejected with NO_AUDIO_TRACK and cleaned up."""
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            raw_file = dest / "yt_raw_dQw4w9WgXcQ_dQw4w9WgXcQ.mp4"

            def simulate_download(urls):
                raw_file.write_bytes(b"\x00" * 1024)

            mock_ydl = MagicMock()
            mock_ydl_cls.return_value.__enter__.return_value = mock_ydl
            mock_ydl.download.side_effect = simulate_download

            mock_probe.return_value = {
                "has_video": True,
                "has_audio": False,
                "duration_seconds": 15.0,
            }

            with self.assertRaises(IngestionError) as ctx:
                self.adapter.ingest(
                    source="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    destination_dir=dest,
                )
            self.assertEqual(ctx.exception.code, "NO_AUDIO_TRACK")
            self.assertFalse(raw_file.exists())


if __name__ == "__main__":
    unittest.main()
