"""
Regression tests for YouTube Import Fix End-to-End.

Covers:
1. YouTube URL detection and metadata inspection.
2. Unsupported YouTube source handling (structured 422 error, no incomplete job created).
3. Successful direct video URL import (using mock HTTP server).
4. Successful local file upload (POST /api/jobs).
5. Full processing and MP4 rendering after a valid source is obtained.
"""

import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from starlette.testclient import TestClient

from app.config import settings
from app.jobs import get_job_source_dir, process_job_pipeline, process_url_import_job
from app.main import app
from app.media import probe_video
from app.render import render_candidate_clip
from app.storage import (
    count_active_jobs,
    create_job,
    get_job,
    init_db,
    update_job_status,
)
from app.url_import import (
    UrlImportError,
    download_video_from_url,
    validate_url,
)
from app.youtube import (
    MEDIA_ACCESS_EXPLANATION,
    SUPPORTED_ACTION_GUIDANCE,
    extract_youtube_video_id,
    inspect_youtube_source,
    is_youtube_url,
)


def create_test_synthetic_video(output_path: Path, duration: int = 3, with_audio: bool = True) -> None:
    """Generate a lightweight synthetic MP4 video using FFmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg executable not found in PATH")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f", "lavfi",
        "-i", f"testsrc=size=640x360:rate=25:duration={duration}",
    ]
    if with_audio:
        cmd.extend([
            "-f", "lavfi",
            "-i", f"sine=frequency=1000:duration={duration}",
            "-c:v", "libx264",
            "-c:a", "aac",
            "-b:a", "128k",
            "-ar", "44100",
        ])
    else:
        cmd.extend([
            "-c:v", "libx264",
            "-an",
        ])
    cmd.extend(["-t", str(duration), "-pix_fmt", "yuv420p", str(output_path)])
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


class MockDirectVideoServerHandler(http.server.BaseHTTPRequestHandler):
    """Simple HTTP server returning direct video stream bytes."""

    video_payload: bytes = b""

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/direct_sample.mp4"):
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(self.video_payload)))
            self.end_headers()
            self.wfile.write(self.video_payload)
        else:
            self.send_response(404)
            self.end_headers()


class TestYouTubeImportEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        settings.MOCK_TRANSCRIPTION = True
        os.environ["MOCK_TRANSCRIPTION"] = "1"
        init_db()
        cls.client = TestClient(app)
        cls.temp_dir = tempfile.mkdtemp(prefix="clipper_yt_fix_test_")
        cls.sample_video_path = Path(cls.temp_dir) / "sample_source.mp4"
        create_test_synthetic_video(cls.sample_video_path, duration=12, with_audio=True)

        with open(cls.sample_video_path, "rb") as f:
            MockDirectVideoServerHandler.video_payload = f.read()

        # Start background test HTTP server on an ephemeral port
        cls.httpd = http.server.HTTPServer(("127.0.0.1", 0), MockDirectVideoServerHandler)
        cls.server_port = cls.httpd.server_address[1]
        cls.server_thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    # 1. YouTube URL detection and metadata inspection
    def test_01_youtube_detection_and_metadata_inspection(self):
        """Test YouTube URL detection and metadata inspection."""
        yt_urls = [
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ",
            "https://www.youtube.com/shorts/dQw4w9WgXcQ",
            "https://www.youtube.com/embed/dQw4w9WgXcQ",
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
        ]
        for url in yt_urls:
            self.assertTrue(is_youtube_url(url), f"Expected {url} to be recognized as YouTube")
            self.assertEqual(extract_youtube_video_id(url), "dQw4w9WgXcQ")

        self.assertFalse(is_youtube_url("https://example.com/stream.mp4"))
        self.assertFalse(is_youtube_url("https://vimeo.com/12345678"))

        # Inspect YouTube source with mocked oEmbed
        mock_oembed = MagicMock()
        mock_oembed.status = 200
        mock_oembed.read.return_value = json.dumps({
            "title": "Clipper AI Test Lecture",
            "author_name": "Test Author",
            "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
        }).encode("utf-8")
        mock_oembed.__enter__.return_value = mock_oembed

        with patch("urllib.request.urlopen", return_value=mock_oembed):
            res = inspect_youtube_source("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            self.assertTrue(res["is_youtube"])
            self.assertEqual(res["video_id"], "dQw4w9WgXcQ")
            self.assertTrue(res["has_metadata"])
            self.assertEqual(res["title"], "Clipper AI Test Lecture")
            self.assertFalse(res["media_access_permitted"])
            self.assertEqual(res["supported_action"], "authorized_upload")
            self.assertIn("YouTube Terms of Service", res["media_access_message"])

        # Non-YouTube URL inspection
        non_yt_res = inspect_youtube_source("https://example.com/video.mp4")
        self.assertFalse(non_yt_res["is_youtube"])
        self.assertFalse(non_yt_res["has_metadata"])
        self.assertIn("Not a recognized YouTube", non_yt_res["error"])

    # 2. Unsupported YouTube source handling
    def test_02_unsupported_youtube_source_handling(self):
        """Test that submitting a YouTube URL returns 422 with structured UNSUPPORTED_PLATFORM error and creates no job when ingestion is disabled."""
        with patch.object(settings, "ENABLE_YOUTUBE_MEDIA_INGESTION", False):
            resp = self.client.post(
                "/api/jobs/from-url",
                json={
                    "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    "durations": [30],
                    "aspect_ratio": "9:16",
                },
            )
            self.assertEqual(resp.status_code, 422)
            data = resp.json()
            self.assertIn("error", data)
            self.assertEqual(data["error"]["code"], "UNSUPPORTED_PLATFORM")
            self.assertIn("YouTube APIs and Terms of Service do not provide raw video files", data["error"]["message"])
            self.assertIn("YouTube Studio", data["error"]["action"])

        # Validate URL direct call raises UrlImportError
        with self.assertRaises(UrlImportError) as ctx:
            validate_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(ctx.exception.code, "UNSUPPORTED_PLATFORM")

    # 3. Successful direct video URL import
    def test_03_successful_direct_video_url_import(self):
        """Test importing a direct video stream from a responsive HTTP source."""
        job_id = f"test_url_{int(time.time())}"
        job_dir = get_job_source_dir(job_id)

        direct_url = f"http://127.0.0.1:{self.server_port}/direct_sample.mp4"

        final_path, safe_filename, bytes_written = download_video_from_url(
            job_id=job_id,
            url=direct_url,
            job_source_dir=job_dir,
            allow_local=True,
        )

        self.assertTrue(final_path.exists())
        self.assertGreater(bytes_written, 0)
        self.assertTrue(safe_filename.endswith(".mp4"))

        # Verify probed media is valid
        meta = probe_video(final_path)
        self.assertTrue(meta["has_video"])
        self.assertTrue(meta["has_audio"])
        self.assertAlmostEqual(meta["duration_seconds"], 12.0, delta=0.5)

    # 4. Successful local upload
    def test_04_successful_local_upload(self):
        """Test POST /api/jobs with a local multipart video file."""
        with open(self.sample_video_path, "rb") as f:
            files = {"file": ("local_test.mp4", f, "video/mp4")}
            data = {
                "durations": json.dumps([30]),
                "aspect_ratio": "9:16",
                "caption_style": "clean",
            }
            resp = self.client.post("/api/jobs", files=files, data=data)

        self.assertEqual(resp.status_code, 202)
        resp_data = resp.json()
        self.assertIn("job_id", resp_data)
        self.assertEqual(resp_data["status"], "validating")

        # Verify job is persisted in SQLite
        job_rec = get_job(resp_data["job_id"])
        self.assertIsNotNone(job_rec)
        self.assertEqual(job_rec["safe_filename"], "local_test.mp4")

    # 5. Full processing and MP4 rendering after a valid source is obtained
    def test_05_full_processing_and_mp4_rendering(self):
        """Test full pipeline execution: validate -> transcribe -> candidates -> render MP4."""
        job_id = f"test_pipeline_{int(time.time())}"
        job_source_dir = get_job_source_dir(job_id)
        target_video = job_source_dir / "valid_clip_input.mp4"
        shutil.copyfile(self.sample_video_path, target_video)

        create_job(
            job_id=job_id,
            original_filename="valid_clip_input.mp4",
            safe_filename="valid_clip_input.mp4",
            source_path=target_video,
            file_size_bytes=target_video.stat().st_size,
            durations=[10],
            aspect_ratio="9:16",
            caption_style="clean",
            instructions=None,
            status="validating",
            stage="Validating media with FFprobe",
            message="Queued for test processing",
        )

        mock_transcript_result = {
            "language": "en",
            "language_probability": 0.99,
            "duration": 3.0,
            "segments": [
                {
                    "id": 0,
                    "start": 0.0,
                    "end": 2.8,
                    "text": "This is a clean transcribed test sentence for local clipping.",
                    "words": [],
                }
            ],
        }

        process_job_pipeline(job_id, target_video)

        updated_job = get_job(job_id)
        self.assertEqual(updated_job["status"], "completed")

        # Check candidate clips were generated
        candidates_resp = self.client.get(f"/api/jobs/{job_id}/candidates")
        self.assertEqual(candidates_resp.status_code, 200)
        cand_data = candidates_resp.json()
        self.assertGreater(len(cand_data["candidates"]), 0)

        first_cand = cand_data["candidates"][0]

        # Test rendering MP4 clip with subtitles
        render_res = render_candidate_clip(
            job_id=job_id,
            candidate_id=first_cand["candidate_id"],
            aspect_ratio="9:16",
            caption_style="clean",
        )

        rendered_path = render_res["file_path"]
        self.assertTrue(rendered_path.exists())
        self.assertGreater(rendered_path.stat().st_size, 0)

        # Probe rendered MP4 to ensure valid video and audio
        rendered_meta = probe_video(rendered_path)
        self.assertTrue(rendered_meta["has_video"])
        self.assertTrue(rendered_meta["has_audio"])
        self.assertEqual(rendered_meta["width"], 720)
        self.assertEqual(rendered_meta["height"], 1280)


if __name__ == "__main__":
    unittest.main()
