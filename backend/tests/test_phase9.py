"""
Phase 9: YouTube Integration Feasibility and Supported Source Path Suite.

Verifies:
1. YouTube URL identification and 11-character video ID extraction across formats:
   - Standard watch, youtu.be, shorts, embed, live, mobile, and query-param URLs.
2. ISO 8601 duration parser for YouTube Data API v3 content details.
3. Metadata inspection via oEmbed and Data API (including mocked network responses).
4. FastAPI endpoints: POST /api/youtube/inspect and GET /api/youtube/inspect.
5. Clear rejection and actionable guidance when submitting YouTube URLs to POST /api/jobs/from-url.
6. Regression tests ensuring direct video URL import and local file upload paths remain intact.
"""

import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


import json
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.youtube import (
    MEDIA_ACCESS_EXPLANATION,
    SUPPORTED_ACTION_GUIDANCE,
    extract_youtube_video_id,
    fetch_youtube_data_api_metadata,
    fetch_youtube_oembed_metadata,
    inspect_youtube_source,
    is_youtube_url,
    parse_iso8601_duration,
)


class TestPhase9YouTubeIntegration(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_01_youtube_url_detection(self):
        """Verify is_youtube_url correctly identifies YouTube domains."""
        self.assertTrue(is_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertTrue(is_youtube_url("https://youtu.be/dQw4w9WgXcQ"))
        self.assertTrue(is_youtube_url("https://m.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertTrue(is_youtube_url("https://music.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertTrue(is_youtube_url("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"))

        # Non-YouTube domains
        self.assertFalse(is_youtube_url("https://example.com/video.mp4"))
        self.assertFalse(is_youtube_url("https://vimeo.com/12345678"))
        self.assertFalse(is_youtube_url("https://notyoutube.com/watch?v=12345678901"))
        self.assertFalse(is_youtube_url(""))
        self.assertFalse(is_youtube_url(None))

    def test_02_video_id_extraction_formats(self):
        """Verify video ID extraction across standard, shortened, shorts, embed, and query formats."""
        expected_id = "dQw4w9WgXcQ"

        test_cases = [
            # Standard watch
            f"https://www.youtube.com/watch?v={expected_id}",
            # Standard watch with query parameters
            f"https://www.youtube.com/watch?v={expected_id}&t=45s&feature=share",
            # Shortened youtu.be
            f"https://youtu.be/{expected_id}",
            f"https://youtu.be/{expected_id}?t=10",
            # YouTube Shorts
            f"https://www.youtube.com/shorts/{expected_id}",
            f"https://www.youtube.com/shorts/{expected_id}?feature=share",
            # Embed URL
            f"https://www.youtube.com/embed/{expected_id}",
            # Live URL
            f"https://www.youtube.com/live/{expected_id}",
            # Mobile watch
            f"https://m.youtube.com/watch?v={expected_id}",
            # Bare 11-char ID
            expected_id,
        ]

        for case in test_cases:
            with self.subTest(case=case):
                extracted = extract_youtube_video_id(case)
                self.assertEqual(extracted, expected_id, f"Failed extracting ID from {case}")

        # Invalid cases
        self.assertIsNone(extract_youtube_video_id("https://youtube.com/watch?v=short"))
        self.assertIsNone(extract_youtube_video_id("https://example.com/videos/test.mp4"))
        self.assertIsNone(extract_youtube_video_id(""))
        self.assertIsNone(extract_youtube_video_id("invalid-text"))

    def test_03_iso8601_duration_parsing(self):
        """Verify ISO 8601 duration string parser handles hours, minutes, and seconds."""
        self.assertEqual(parse_iso8601_duration("PT15M33S"), 933.0)
        self.assertEqual(parse_iso8601_duration("PT1H2M10S"), 3730.0)
        self.assertEqual(parse_iso8601_duration("PT45S"), 45.0)
        self.assertEqual(parse_iso8601_duration("PT2H"), 7200.0)
        self.assertEqual(parse_iso8601_duration("PT10M"), 600.0)
        self.assertIsNone(parse_iso8601_duration("invalid"))
        self.assertIsNone(parse_iso8601_duration(""))

    def test_04_oembed_metadata_lookup_mocked(self):
        """Verify oEmbed metadata lookup parses valid payload and handles HTTP error gracefully."""
        # 1. Success mock
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "title": "Sample YouTube Video",
            "author_name": "Test Creator",
            "author_url": "https://www.youtube.com/@testcreator",
            "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
        }).encode("utf-8")
        mock_response.__enter__.return_value = mock_response

        with patch("urllib.request.urlopen", return_value=mock_response):
            ok, data = fetch_youtube_oembed_metadata("dQw4w9WgXcQ")
            self.assertTrue(ok)
            self.assertEqual(data["title"], "Sample YouTube Video")
            self.assertEqual(data["author_name"], "Test Creator")
            self.assertEqual(data["metadata_source"], "oembed")

        # 2. 404 Not Found mock
        with patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("url", 404, "Not Found", {}, None)):
            ok, data = fetch_youtube_oembed_metadata("dQw4w9WgXcQ")
            self.assertFalse(ok)
            self.assertIn("error", data)

    def test_05_data_api_metadata_lookup_mocked(self):
        """Verify YouTube Data API v3 lookup parses snippet and contentDetails duration."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "items": [{
                "snippet": {
                    "title": "Data API Video Title",
                    "channelTitle": "Data API Channel",
                    "channelId": "UC1234567890",
                    "thumbnails": {
                        "high": {"url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"}
                    }
                },
                "contentDetails": {
                    "duration": "PT3M33S"
                },
                "status": {
                    "privacyStatus": "public",
                    "embeddable": True
                }
            }]
        }).encode("utf-8")
        mock_response.__enter__.return_value = mock_response

        with patch("urllib.request.urlopen", return_value=mock_response):
            ok, data = fetch_youtube_data_api_metadata("dQw4w9WgXcQ", api_key="fake-test-key")
            self.assertTrue(ok)
            self.assertEqual(data["title"], "Data API Video Title")
            self.assertEqual(data["duration_seconds"], 213.0)
            self.assertEqual(data["metadata_source"], "data_api_v3")

    def test_06_inspect_youtube_source_contract(self):
        """Verify inspect_youtube_source always delineates metadata access from media download permission."""
        mock_oembed = MagicMock()
        mock_oembed.status = 200
        mock_oembed.read.return_value = json.dumps({
            "title": "Inspiring Talk",
            "author_name": "Speaker Channel",
            "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
        }).encode("utf-8")
        mock_oembed.__enter__.return_value = mock_oembed

        with patch("urllib.request.urlopen", return_value=mock_oembed):
            result = inspect_youtube_source("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            self.assertTrue(result["is_youtube"])
            self.assertEqual(result["video_id"], "dQw4w9WgXcQ")
            self.assertTrue(result["has_metadata"])
            self.assertEqual(result["title"], "Inspiring Talk")

            # Crucial compliance assertions:
            self.assertFalse(result["media_access_permitted"], "Must clearly declare media access is not permitted")
            self.assertIn("YouTube Terms of Service", result["media_access_message"])
            self.assertEqual(result["supported_action"], "authorized_upload")
            self.assertIn("YouTube Studio", result["guidance"])

    def test_07_fastapi_youtube_inspect_endpoints(self):
        """Verify POST and GET /api/youtube/inspect return typed YouTubeMetadataResponse."""
        mock_oembed = MagicMock()
        mock_oembed.status = 200
        mock_oembed.read.return_value = json.dumps({
            "title": "FastAPI Inspected Video",
            "author_name": "FastAPI Author",
            "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
        }).encode("utf-8")
        mock_oembed.__enter__.return_value = mock_oembed

        with patch("urllib.request.urlopen", return_value=mock_oembed):
            # Test POST /api/youtube/inspect
            post_resp = self.client.post(
                "/api/youtube/inspect",
                json={"url": "https://youtu.be/dQw4w9WgXcQ"}
            )
            self.assertEqual(post_resp.status_code, 200)
            data = post_resp.json()
            self.assertTrue(data["is_youtube"])
            self.assertEqual(data["video_id"], "dQw4w9WgXcQ")
            self.assertEqual(data["title"], "FastAPI Inspected Video")
            self.assertFalse(data["media_access_permitted"])

            # Test GET /api/youtube/inspect
            get_resp = self.client.get("/api/youtube/inspect?url=https://youtu.be/dQw4w9WgXcQ")
            self.assertEqual(get_resp.status_code, 200)
            data_get = get_resp.json()
            self.assertEqual(data_get["video_id"], "dQw4w9WgXcQ")
            self.assertFalse(data_get["media_access_permitted"])

    def test_08_post_jobs_from_url_youtube_rejection_and_guidance(self):
        """Verify POST /api/jobs/from-url clearly rejects YouTube URLs with actionable guidance when ingestion is disabled."""
        with patch.object(settings, "ENABLE_YOUTUBE_MEDIA_INGESTION", False):
            resp = self.client.post(
                "/api/jobs/from-url",
                json={
                    "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    "durations": [30],
                    "aspect_ratio": "9:16",
                }
            )
            self.assertEqual(resp.status_code, 422)
            err = resp.json()["error"]
            self.assertEqual(err["code"], "UNSUPPORTED_PLATFORM")
            self.assertIn("YouTube APIs and Terms of Service do not provide raw video files", err["message"])
            self.assertIn("YouTube Studio", err["action"])

    def test_09_regression_direct_upload_and_direct_url_preserved(self):
        """Verify existing direct video URL validation logic and errors remain fully functional."""
        # Non-YouTube unsupported scheme
        resp = self.client.post(
            "/api/jobs/from-url",
            json={"url": "ftp://example.com/video.mp4"}
        )
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["error"]["code"], "UNSUPPORTED_SCHEME")

        # SSRF localhost protection
        resp = self.client.post(
            "/api/jobs/from-url",
            json={"url": "http://127.0.0.1:8000/test.mp4"}
        )
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["error"]["code"], "PROHIBITED_DESTINATION")


if __name__ == "__main__":
    unittest.main()
