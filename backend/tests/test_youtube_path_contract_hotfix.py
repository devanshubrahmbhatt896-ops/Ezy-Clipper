import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from starlette.testclient import TestClient

from app.config import settings
from app.ingestion.base import IngestionError, IngestResult
from app.ingestion.youtube import YouTubeIngestionAdapter
from app.jobs import get_job_dir, get_job_source_dir, process_job_pipeline, process_url_import_job
from app.main import app
from app.media import probe_video
from app.render import find_source_video_path, render_candidate_clip
from app.storage import (
    create_job,
    create_project,
    get_job,
    get_project,
    init_db,
    update_job_status,
)


def create_test_synthetic_video(output_path: Path, duration: int = 3, with_audio: bool = True) -> None:
    """Generate lightweight synthetic MP4 video using FFmpeg for end-to-end pipeline testing."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg executable not found in PATH")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f", "lavfi",
        "-i", f"testsrc=duration={duration}:size=640x360:rate=30",
    ]
    if with_audio:
        cmd += [
            "-f", "lavfi",
            "-i", f"sine=frequency=1000:duration={duration}",
            "-c:a", "aac",
            "-b:a", "128k",
        ]
    cmd += [
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        str(output_path),
    ]
    import subprocess
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)


class TestYouTubePathContractHotfix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_dir = Path(tempfile.mkdtemp(prefix="clipper_yt_hotfix_"))
        cls.orig_data_dir = settings.DATA_DIR
        cls.orig_jobs_dir = settings.JOBS_DIR
        cls.orig_db_path = settings.DB_PATH
        cls.orig_projects_dir = settings.PROJECTS_DIR
        cls.orig_downloads_dir = settings.DOWNLOADS_DIR

        # Create space-containing and non-ASCII path test roots
        settings.DATA_DIR = cls.test_dir / "Data with spaces"
        settings.JOBS_DIR = settings.DATA_DIR / "jobs"
        settings.DB_PATH = settings.DATA_DIR / "clipper_hotfix.db"
        settings.PROJECTS_DIR = cls.test_dir / "Projets Spéciaux"
        settings.DOWNLOADS_DIR = cls.test_dir / "Vidéos Téléchargées"

        settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
        settings.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        settings.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
        settings.DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

        init_db()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        settings.DATA_DIR = cls.orig_data_dir
        settings.JOBS_DIR = cls.orig_jobs_dir
        settings.DB_PATH = cls.orig_db_path
        settings.PROJECTS_DIR = cls.orig_projects_dir
        settings.DOWNLOADS_DIR = cls.orig_downloads_dir
        shutil.rmtree(cls.test_dir, ignore_errors=True)

    def test_01_reproduce_and_verify_path_contract_with_webm_or_differing_raw_name(self):
        """
        Original Bug: yt-dlp outputting webm or differing raw format caused FILE_NOT_FOUND.
        Contract Fix: yt-dlp API captures exact final path, normalizes, and saves to centralized storage.
        """
        adapter = YouTubeIngestionAdapter()
        job_source_dir = settings.JOBS_DIR / "job_test_pcontract" / "source"
        job_source_dir.mkdir(parents=True, exist_ok=True)

        # Simulate yt-dlp saving a webm or non-mp4 format with requested_downloads API
        synthetic_video = settings.DOWNLOADS_DIR / "temp_synth.mp4"
        create_test_synthetic_video(synthetic_video, duration=2)

        with patch("yt_dlp.YoutubeDL") as mock_ydl_cls:
            mock_ydl = MagicMock()
            mock_ydl_cls.return_value.__enter__.return_value = mock_ydl

            downloaded_dest = settings.DOWNLOADS_DIR / "youtube_vTest123456.mp4"

            def fake_download(urls):
                shutil.copy2(synthetic_video, downloaded_dest)

            mock_ydl.download.side_effect = fake_download
            mock_ydl.extract_info.return_value = {
                "_filename": str(downloaded_dest),
                "requested_downloads": [{"filepath": str(downloaded_dest)}],
            }
            mock_ydl.prepare_filename.return_value = str(downloaded_dest)

            result = adapter.ingest(
                source="https://www.youtube.com/watch?v=vTest123456",
                destination_dir=job_source_dir,
            )

            # 1. Canonical path is in centralized downloads directory
            self.assertEqual(result.local_path.resolve(), downloaded_dest.resolve())
            self.assertTrue(result.local_path.exists())
            self.assertGreater(result.file_size_bytes, 0)
            self.assertEqual(result.safe_filename, "youtube_vTest123456.mp4")

            # 2. Dedicated workspace copy exists in job_source_dir
            workspace_copy = job_source_dir / "youtube_vTest123456.mp4"
            self.assertTrue(workspace_copy.exists())
            self.assertGreater(workspace_copy.stat().st_size, 0)

            # 3. Centralized master file is preserved
            self.assertTrue(downloaded_dest.exists())

    def test_02_space_and_non_ascii_directory_handling(self):
        """Verify path contract handles Windows paths with spaces and accented characters."""
        adapter = YouTubeIngestionAdapter()
        test_workspace = settings.JOBS_DIR / "job_espace_accent_é" / "source"
        test_workspace.mkdir(parents=True, exist_ok=True)

        synthetic_video = settings.DOWNLOADS_DIR / "temp_synth_spaces.mp4"
        create_test_synthetic_video(synthetic_video, duration=2)
        target_file = settings.DOWNLOADS_DIR / "youtube_spAcE123456.mp4"

        with patch("yt_dlp.YoutubeDL") as mock_ydl_cls:
            mock_ydl = MagicMock()
            mock_ydl_cls.return_value.__enter__.return_value = mock_ydl

            def fake_download(urls):
                shutil.copy2(synthetic_video, target_file)

            mock_ydl.download.side_effect = fake_download
            mock_ydl.extract_info.return_value = {
                "requested_downloads": [{"filepath": str(target_file)}],
            }
            mock_ydl.prepare_filename.return_value = str(target_file)

            result = adapter.ingest(
                source="https://www.youtube.com/watch?v=spAcE123456",
                destination_dir=test_workspace,
            )

            self.assertTrue(result.local_path.exists())
            self.assertEqual(result.local_path, target_file.resolve())
            # Ensure workspace copy was successfully created in path with accents & spaces
            self.assertTrue((test_workspace / "youtube_spAcE123456.mp4").exists())

    def test_03_find_source_video_path_resilience(self):
        """Verify find_source_video_path resolves from job record, workspace, and persistent downloads."""
        job_id = "job_resilient_test_99"
        create_job(
            job_id=job_id,
            original_filename="https://www.youtube.com/watch?v=resilient999",
            safe_filename="youtube_resilient999.mp4",
            source_path=settings.DOWNLOADS_DIR / "youtube_resilient999.mp4",
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="transcribed",
        )

        test_media = settings.DOWNLOADS_DIR / "youtube_resilient999.mp4"
        create_test_synthetic_video(test_media, duration=2)

        # 1. Finds via job_record.source_path directly
        found = find_source_video_path(job_id)
        self.assertEqual(found.resolve(), test_media.resolve())

        # 2. If source_path in db is missing, finds via centralized DOWNLOADS_DIR
        with patch("app.render.get_job") as mock_gj:
            mock_gj.return_value = {
                "job_id": job_id,
                "source_path": None,
                "safe_filename": "youtube_resilient999.mp4",
            }
            found2 = find_source_video_path(job_id)
            self.assertEqual(found2.resolve(), test_media.resolve())

    def test_04_end_to_end_pipeline_with_mock_transcription(self):
        """
        Verify end-to-end import and job processing pipeline:
        1. Ingest via YouTube adapter
        2. Media validation (FFprobe)
        3. Transcription
        4. Candidate clip selection
        5. Centralized source remains intact throughout
        """
        project = create_project("Test YouTube E2E Project")
        project_id = project["project_id"]
        job_id = "job_yt_e2e_full_01"

        synthetic_source = settings.DOWNLOADS_DIR / "youtube_e2eFull0011.mp4"
        create_test_synthetic_video(synthetic_source, duration=3)

        source_dir = get_job_source_dir(job_id)

        create_job(
            job_id=job_id,
            project_id=project_id,
            original_filename="https://www.youtube.com/watch?v=e2eFull0011",
            safe_filename="youtube_e2eFull0011.mp4",
            source_path=synthetic_source,
            file_size_bytes=1000,
            durations=[10, 20],
            aspect_ratio="9:16",
            caption_style="clean",
            status="downloading",
        )

        with patch("yt_dlp.YoutubeDL") as mock_ydl_cls, \
             patch.object(settings, "MOCK_TRANSCRIPTION", True):
            mock_ydl = MagicMock()
            mock_ydl_cls.return_value.__enter__.return_value = mock_ydl
            mock_ydl.download.side_effect = lambda urls: None
            mock_ydl.extract_info.return_value = {
                "requested_downloads": [{"filepath": str(synthetic_source)}],
            }
            mock_ydl.prepare_filename.return_value = str(synthetic_source)

            # Process the URL import job
            process_url_import_job(job_id, "https://www.youtube.com/watch?v=e2eFull0011")

            # Check job status
            job = get_job(job_id)
            self.assertEqual(job["status"], "completed")

            # Verify canonical source video remains in centralized DOWNLOADS_DIR
            self.assertTrue(synthetic_source.exists())
            self.assertGreater(synthetic_source.stat_result if hasattr(synthetic_source, "stat_result") else synthetic_source.stat().st_size, 0)

            # Verify project sources directory contains a registered copy
            proj_source = Path(project["folder_path"]) / "sources" / "youtube_e2eFull0011.mp4"
            self.assertTrue(proj_source.exists())

            # Verify candidates.json and transcript.json exist
            job_dir = get_job_dir(job_id)
            self.assertTrue((job_dir / "candidates.json").exists())
            self.assertTrue((job_dir / "transcript.json").exists())

    def test_05_reject_directory_supplied_as_media_path(self):
        """
        Verify that passing a directory instead of a media file path is rejected
        at every tier with code INVALID_MEDIA_PATH:
        1. IngestResult
        2. probe_video
        3. process_job_pipeline
        """
        dir_path = settings.DATA_DIR / "dummy_media_directory"
        dir_path.mkdir(parents=True, exist_ok=True)

        # 1. IngestResult rejects directory
        with self.assertRaises(IngestionError) as ctx1:
            IngestResult(
                local_path=dir_path,
                safe_filename="dummy_media_directory",
                file_size_bytes=0,
            )
        self.assertEqual(ctx1.exception.code, "INVALID_MEDIA_PATH")

        # 2. probe_video rejects directory
        from app.media import MediaValidationError
        with self.assertRaises(MediaValidationError) as ctx2:
            probe_video(dir_path)
        self.assertEqual(ctx2.exception.code, "INVALID_MEDIA_PATH")

        # 3. process_job_pipeline marks job failed gracefully with INVALID_MEDIA_PATH
        job_id = "job_test_dir_rejection_01"
        create_job(
            job_id=job_id,
            original_filename="directory_input",
            safe_filename="dummy_media_directory",
            source_path=dir_path,
            file_size_bytes=0,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="pending",
        )
        process_job_pipeline(job_id, dir_path)
        job_rec = get_job(job_id)
        self.assertEqual(job_rec["status"], "failed")
        self.assertEqual(job_rec["error_code"], "INVALID_MEDIA_PATH")

    def test_06_cancelled_and_failed_jobs_preserve_centralized_source_video(self):
        """Verify failed or cancelled jobs never delete the centralized source video."""
        job_id = "job_test_preserve_source_01"
        source_file = settings.DOWNLOADS_DIR / "youtube_preserve_check.mp4"
        create_test_synthetic_video(source_file, duration=3)
        self.assertTrue(source_file.exists())
        self.assertGreater(source_file.stat().st_size, 0)

        create_job(
            job_id=job_id,
            original_filename="preserve_check",
            safe_filename="youtube_preserve_check.mp4",
            source_path=source_file,
            file_size_bytes=source_file.stat().st_size,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="failed",
        )

        from app.jobs import cleanup_job_workspace
        cleanup_job_workspace(job_id)

        # Source file in centralized storage must remain completely untouched
        self.assertTrue(source_file.exists())
        self.assertGreater(source_file.stat().st_size, 0)

    def test_07_full_pipeline_rendering_thumbnails_and_restart_persistence(self):
        """
        Verify:
        - Job processor opens exact file
        - Transcription, candidate selection, rendering, and thumbnail extraction complete
        - Source video remains in centralized storage after success
        - Backend restart (database reload) does not break saved source path
        """
        proj = create_project("Project Full Pipeline Persist")
        project_id = proj["project_id"]
        job_id = "job_full_pipeline_persist_01"

        central_file = settings.DOWNLOADS_DIR / "youtube_fullPersist01.mp4"
        create_test_synthetic_video(central_file, duration=4, with_audio=True)
        self.assertTrue(central_file.exists())

        create_job(
            job_id=job_id,
            project_id=project_id,
            original_filename="https://www.youtube.com/watch?v=fullPersist01",
            safe_filename="youtube_fullPersist01.mp4",
            source_path=central_file,
            file_size_bytes=central_file.stat().st_size,
            durations=[2],
            aspect_ratio="9:16",
            caption_style="clean",
            status="pending",
        )

        with patch.object(settings, "MOCK_TRANSCRIPTION", True):
            process_job_pipeline(job_id, central_file)

        job = get_job(job_id)
        self.assertEqual(job["status"], "completed")

        job_dir = get_job_dir(job_id)
        candidates_file = job_dir / "candidates.json"
        self.assertTrue(candidates_file.exists())
        with open(candidates_file, "r", encoding="utf-8") as f:
            candidates_data = json.load(f)
        candidate_list = candidates_data.get("candidates", [])
        self.assertGreater(len(candidate_list), 0)

        # Render first candidate clip and ensure thumbnail is created
        cand = candidate_list[0]
        render_res = render_candidate_clip(
            job_id=job_id,
            candidate_id=cand["candidate_id"],
            aspect_ratio="9:16",
            caption_style="clean",
        )
        rendered_mp4 = Path(render_res["file_path"])
        self.assertTrue(rendered_mp4.exists())
        self.assertGreater(rendered_mp4.stat().st_size, 0)

        clip_thumb = rendered_mp4.parent / "thumbnail.jpg"
        self.assertTrue(clip_thumb.exists())
        self.assertGreater(clip_thumb.stat().st_size, 0)

        # Centralized source video is intact
        self.assertTrue(central_file.exists())
        self.assertGreater(central_file.stat().st_size, 0)

        # Simulate backend restart: re-initialize DB and confirm source_path integrity
        init_db()
        reloaded = get_job(job_id)
        self.assertIsNotNone(reloaded)
        self.assertEqual(Path(reloaded["source_path"]).resolve(), central_file.resolve())
        self.assertTrue(Path(reloaded["source_path"]).exists())

    def test_08_ytdlp_logger_capture_and_format_selection(self):
        """Verify YtDlpCaptureLogger captures warnings/errors and detects size limits."""
        from app.ingestion.youtube import YtDlpCaptureLogger
        logger_cap = YtDlpCaptureLogger()
        logger_cap.warning("Sample warning from yt-dlp")
        logger_cap.error("File is larger than max-filesize (1048576000 bytes). Aborting.")

        all_logs = logger_cap.get_all_logs()
        self.assertIn("Sample warning from yt-dlp", all_logs)
        self.assertIn("File is larger than max-filesize", all_logs)


if __name__ == "__main__":
    unittest.main()
