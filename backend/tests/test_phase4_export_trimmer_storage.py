import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import json
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch, MagicMock

from app.captions import (
    format_vtt_timestamp,
    generate_vtt_content,
    generate_clip_captions,
    filter_and_rebase_segments,
)
from app.config import settings
from app.export_package import (
    ExportPackageError,
    create_export_package,
    sanitize_arcname,
    is_path_safe_for_packaging,
    srt_to_vtt,
)
from app.render import (
    RenderError,
    render_candidate_clip,
)
from app.storage import create_job, init_db, update_job_status
from app.storage_cleaner import (
    clean_storage_artifacts,
    get_storage_stats,
    is_path_safe_for_deletion,
)
from app.main import (
    download_export_package_endpoint,
    get_export_manifest_endpoint,
    get_storage_stats_endpoint,
    cleanup_storage_endpoint,
)
from app.schemas import RenderClipRequest, StorageCleanupRequest


class TestCaptionsWebVTT(unittest.TestCase):
    """Test WebVTT subtitle formatting and generator functions."""

    def test_vtt_timestamp_formatting(self):
        self.assertEqual(format_vtt_timestamp(0.0), "00:00:00.000")
        self.assertEqual(format_vtt_timestamp(65.432), "00:01:05.432")
        self.assertEqual(format_vtt_timestamp(3661.05), "01:01:01.050")
        self.assertEqual(format_vtt_timestamp(-5.0), "00:00:00.000")

    def test_generate_vtt_content(self):
        segments = [
            {"id": 1, "start": 0.5, "end": 4.2, "text": "Welcome to Clipper AI."},
            {"id": 2, "start": 4.5, "end": 8.0, "text": "High quality video clipping."},
        ]
        vtt = generate_vtt_content(segments)
        self.assertTrue(vtt.startswith("WEBVTT\n"))
        self.assertIn("00:00:00.500 --> 00:00:04.200", vtt)
        self.assertIn("Welcome to Clipper AI.", vtt)
        self.assertIn("00:00:04.500 --> 00:00:08.000", vtt)

    def test_srt_to_vtt_conversion(self):
        srt = "1\n00:00:01,200 --> 00:00:04,500\nHello World\n"
        vtt = srt_to_vtt(srt)
        self.assertTrue(vtt.startswith("WEBVTT\n"))
        self.assertIn("00:00:01.200 --> 00:00:04.500", vtt)
        self.assertIn("Hello World", vtt)


class TestBatchExportPackage(unittest.TestCase):
    """Test ZIP export package generation, integrity, security and manifest metadata."""

    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp(prefix="clipper_test_export_"))
        self.prev_data_dir = settings.DATA_DIR
        self.prev_jobs_dir = settings.JOBS_DIR
        self.prev_db_path = settings.DB_PATH

        settings.DATA_DIR = self.test_dir
        settings.JOBS_DIR = self.test_dir / "jobs"
        settings.DB_PATH = self.test_dir / "clipper.db"
        init_db()

    def tearDown(self):
        settings.DATA_DIR = self.prev_data_dir
        settings.JOBS_DIR = self.prev_jobs_dir
        settings.DB_PATH = self.prev_db_path
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_create_export_package_integrity(self):
        job_id = "job_export_full"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        create_job(
            job_id=job_id,
            original_filename="presentation.mp4",
            safe_filename="presentation.mp4",
            source_path=job_dir / "source.mp4",
            file_size_bytes=50000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )

        # Write transcript.json
        transcript_data = {
            "job_id": job_id,
            "language": "en",
            "segments": [{"id": 0, "start": 0.0, "end": 5.0, "text": "Full export test"}],
        }
        (job_dir / "transcript.json").write_text(json.dumps(transcript_data), encoding="utf-8")

        # Write candidates.json
        cand_data = {
            "job_id": job_id,
            "candidates": [
                {
                    "candidate_id": "cand_1",
                    "start_seconds": 0.0,
                    "end_seconds": 15.0,
                    "duration_seconds": 15.0,
                    "score": 0.92,
                    "transcript_excerpt": "Full export test",
                },
                {
                    "candidate_id": "cand_2",
                    "start_seconds": 15.0,
                    "end_seconds": 30.0,
                    "duration_seconds": 15.0,
                    "score": 0.85,
                    "transcript_excerpt": "Second candidate",
                },
            ],
        }
        (job_dir / "candidates.json").write_text(json.dumps(cand_data), encoding="utf-8")

        # Create clip assets for cand_1 and cand_2
        for cid in ("cand_1", "cand_2"):
            cdir = job_dir / "clips" / cid
            cdir.mkdir(parents=True, exist_ok=True)
            (cdir / "clip.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom" + b"video_data" * 10)
            (cdir / "thumbnail.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"thumb_data" * 5)
            (cdir / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:05,000\nSub\n", encoding="utf-8")
            (cdir / "captions.vtt").write_text("WEBVTT\n\n1\n00:00:00.000 --> 00:00:05.000\nSub\n", encoding="utf-8")

        # Package full job
        zip_path, manifest = create_export_package(job_id)
        self.assertTrue(zip_path.exists())
        self.assertEqual(manifest["total_clips_packaged"], 2)

        # Inspect ZIP contents
        with zipfile.ZipFile(zip_path, "r") as zf:
            namelist = zf.namelist()
            self.assertIn("manifest.json", namelist)
            self.assertIn("transcript.json", namelist)
            self.assertIn("clips/cand_1.mp4", namelist)
            self.assertIn("clips/cand_2.mp4", namelist)
            self.assertIn("subtitles/cand_1.srt", namelist)
            self.assertIn("subtitles/cand_1.vtt", namelist)
            self.assertIn("thumbnails/cand_1.jpg", namelist)

            manifest_entry = json.loads(zf.read("manifest.json").decode("utf-8"))
            self.assertEqual(manifest_entry["job_id"], job_id)
            self.assertEqual(manifest_entry["total_clips_packaged"], 2)

        # Cleanup temp zip
        zip_path.unlink()

    def test_export_with_missing_optional_assets(self):
        job_id = "job_export_partial"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        create_job(
            job_id=job_id,
            original_filename="partial.mp4",
            safe_filename="partial.mp4",
            source_path=job_dir / "source.mp4",
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )

        cand_data = {
            "job_id": job_id,
            "candidates": [
                {
                    "candidate_id": "cand_only",
                    "start_seconds": 0.0,
                    "end_seconds": 10.0,
                    "duration_seconds": 10.0,
                    "score": 0.8,
                    "transcript_excerpt": "No subtitles or thumbs",
                }
            ],
        }
        (job_dir / "candidates.json").write_text(json.dumps(cand_data), encoding="utf-8")

        cdir = job_dir / "clips" / "cand_only"
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "clip.mp4").write_bytes(b"dummy_mp4_bytes")

        # Missing transcript.json, missing thumbnail, missing subtitles
        zip_path, manifest = create_export_package(job_id)
        self.assertTrue(zip_path.exists())
        self.assertEqual(manifest["total_clips_packaged"], 1)

        with zipfile.ZipFile(zip_path, "r") as zf:
            namelist = zf.namelist()
            self.assertIn("manifest.json", namelist)
            self.assertIn("clips/cand_only.mp4", namelist)
            self.assertNotIn("transcript.json", namelist)
            self.assertNotIn("thumbnails/cand_only.jpg", namelist)

        zip_path.unlink()

    def test_path_sanitization_and_isolation(self):
        # Path sanitization strips parent traversal
        self.assertEqual(sanitize_arcname("../../secret.txt"), "secret.txt")
        self.assertEqual(sanitize_arcname("clips/../../../boot.ini"), "clips/boot.ini")
        self.assertEqual(sanitize_arcname("\\windows\\system32\\cmd.exe"), "windows/system32/cmd.exe")

        # Security check rejects arbitrary paths outside allowed roots
        outside_path = Path("C:/Windows/System32/calc.exe")
        self.assertFalse(is_path_safe_for_packaging(outside_path))

    def test_unknown_job_export_raises_error(self):
        with self.assertRaises(ExportPackageError):
            create_export_package("nonexistent_job_xyz")


class TestTimelineTrimmer(unittest.TestCase):
    """Test timeline trimmer validation, subtitle rebasing and render execution."""

    def test_filter_and_rebase_segments_for_trimmed_range(self):
        segments = [
            {
                "id": 1,
                "start": 0.0,
                "end": 10.0,
                "text": "First sentence.",
                "words": [
                    {"word": "First", "start": 0.0, "end": 4.0},
                    {"word": "sentence", "start": 4.5, "end": 9.5},
                ],
            },
            {
                "id": 2,
                "start": 12.0,
                "end": 25.0,
                "text": "Second sentence inside trim window.",
                "words": [
                    {"word": "Second", "start": 12.0, "end": 15.0},
                    {"word": "sentence", "start": 15.5, "end": 18.0},
                    {"word": "inside", "start": 18.5, "end": 21.0},
                    {"word": "window", "start": 21.5, "end": 24.5},
                ],
            },
            {
                "id": 3,
                "start": 30.0,
                "end": 40.0,
                "text": "Outside trim window.",
            },
        ]

        # Trim range: [10.0, 26.0] -> clip_duration = 16.0s
        rebased = filter_and_rebase_segments(segments, clip_start=10.0, clip_end=26.0)

        # Segment 1 ends before 10.0 -> excluded
        # Segment 3 starts after 26.0 -> excluded
        # Segment 2 overlaps -> included and rebased!
        self.assertEqual(len(rebased), 1)
        self.assertAlmostEqual(rebased[0]["start"], 2.0, delta=0.01)  # 12.0 - 10.0 = 2.0
        self.assertAlmostEqual(rebased[0]["end"], 15.0, delta=0.01)   # 25.0 - 10.0 = 15.0

        # Check word rebasing
        words = rebased[0]["words"]
        self.assertEqual(len(words), 4)
        self.assertAlmostEqual(words[0]["start"], 2.0, delta=0.01)    # 12.0 - 10.0 = 2.0
        self.assertAlmostEqual(words[3]["end"], 14.5, delta=0.01)    # 24.5 - 10.0 = 14.5

    def test_trimmer_boundary_validation_in_render(self):
        test_dir = Path(tempfile.mkdtemp(prefix="clipper_test_render_bounds_"))
        prev_data_dir = settings.DATA_DIR
        prev_jobs_dir = settings.JOBS_DIR
        prev_db_path = settings.DB_PATH
        try:
            settings.DATA_DIR = test_dir
            settings.JOBS_DIR = test_dir / "jobs"
            settings.DB_PATH = test_dir / "clipper.db"
            init_db()

            job_id = "job_trim_val"
            job_dir = settings.JOBS_DIR / job_id
            job_dir.mkdir(parents=True, exist_ok=True)

            create_job(
                job_id=job_id,
                original_filename="sample.mp4",
                safe_filename="sample.mp4",
                source_path=job_dir / "sample.mp4",
                file_size_bytes=1000,
                durations=[30],
                aspect_ratio="9:16",
                caption_style="clean",
                status="completed",
                stage="Complete",
            )

            cand_data = {
                "job_id": job_id,
                "candidates": [
                    {
                        "candidate_id": "cand_trim_1",
                        "start_seconds": 5.0,
                        "end_seconds": 35.0,
                        "duration_seconds": 30.0,
                    }
                ],
            }
            (job_dir / "candidates.json").write_text(json.dumps(cand_data), encoding="utf-8")

            # Inverted boundaries (end <= start)
            with self.assertRaises(RenderError) as ctx:
                render_candidate_clip(job_id, "cand_trim_1", start_seconds=20.0, end_seconds=15.0)
            self.assertEqual(ctx.exception.code, "INVALID_TRIM_BOUNDARIES")

            # Duration too short (< 0.5s)
            with self.assertRaises(RenderError) as ctx:
                render_candidate_clip(job_id, "cand_trim_1", start_seconds=10.0, end_seconds=10.2)
            self.assertEqual(ctx.exception.code, "INVALID_TRIM_BOUNDARIES")

            # Negative start time
            with self.assertRaises(RenderError) as ctx:
                render_candidate_clip(job_id, "cand_trim_1", start_seconds=-2.0, end_seconds=15.0)
            self.assertEqual(ctx.exception.code, "INVALID_TRIM_BOUNDARIES")

        finally:
            settings.DATA_DIR = prev_data_dir
            settings.JOBS_DIR = prev_jobs_dir
            settings.DB_PATH = prev_db_path
            shutil.rmtree(test_dir, ignore_errors=True)


class TestStorageOptimizationAndCleanup(unittest.TestCase):
    """Test storage stats inspection and safe automated cleanup."""

    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp(prefix="clipper_test_storage_"))
        self.prev_data_dir = settings.DATA_DIR
        self.prev_jobs_dir = settings.JOBS_DIR
        self.prev_projects_dir = settings.PROJECTS_DIR
        self.prev_db_path = settings.DB_PATH

        settings.DATA_DIR = self.test_dir
        settings.JOBS_DIR = self.test_dir / "jobs"
        settings.PROJECTS_DIR = self.test_dir / "projects"
        settings.DB_PATH = self.test_dir / "clipper.db"
        init_db()

    def tearDown(self):
        settings.DATA_DIR = self.prev_data_dir
        settings.JOBS_DIR = self.prev_jobs_dir
        settings.PROJECTS_DIR = self.prev_projects_dir
        settings.DB_PATH = self.prev_db_path
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_get_storage_stats_reporting(self):
        # Create dummy project and job
        pdir = settings.PROJECTS_DIR / "My_Project_123"
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "video.mp4").write_bytes(b"a" * 2048)

        jdir = settings.JOBS_DIR / "job_stat_1"
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "clip.mp4").write_bytes(b"b" * 4096)
        (jdir / "temp_render.part").write_bytes(b"c" * 1024)

        stats = get_storage_stats()
        self.assertIn("breakdown", stats)
        self.assertIn("volume", stats)
        self.assertGreaterEqual(stats["breakdown"]["projects_bytes"], 2048)
        self.assertGreaterEqual(stats["breakdown"]["jobs_bytes"], 5120)
        self.assertGreaterEqual(stats["breakdown"]["temp_artifacts_bytes"], 1024)
        self.assertGreaterEqual(stats["counts"]["temp_files"], 1)

    def test_storage_cleanup_preserves_active_jobs_and_saved_projects(self):
        # 1. Saved project (MUST NEVER BE DELETED)
        pdir = settings.PROJECTS_DIR / "Safe_Project"
        pdir.mkdir(parents=True, exist_ok=True)
        source_media = pdir / "sources" / "original.mp4"
        source_media.parent.mkdir(parents=True, exist_ok=True)
        source_media.write_bytes(b"precious_user_media")

        # 2. Active job (status: rendering) with temp file
        active_job_id = "job_active_running"
        active_dir = settings.JOBS_DIR / active_job_id
        active_dir.mkdir(parents=True, exist_ok=True)
        active_temp = active_dir / "clip_temp_123.mp4"
        active_temp.write_bytes(b"active_temp_bytes")

        create_job(
            job_id=active_job_id,
            original_filename="active.mp4",
            safe_filename="active.mp4",
            source_path=active_dir / "active.mp4",
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="rendering",
            stage="Rendering clip",
        )

        # 3. Completed job with abandoned temp file
        done_job_id = "job_completed_old"
        done_dir = settings.JOBS_DIR / done_job_id
        done_dir.mkdir(parents=True, exist_ok=True)
        done_temp = done_dir / "temp_ffmpeg.part"
        done_temp.write_bytes(b"abandoned_temp_bytes")

        create_job(
            job_id=done_job_id,
            original_filename="done.mp4",
            safe_filename="done.mp4",
            source_path=done_dir / "done.mp4",
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )

        # Dry run first
        dry_res = clean_storage_artifacts(clean_temp=True, dry_run=True)
        self.assertTrue(dry_res["dry_run"])
        self.assertGreater(dry_res["reclaimed_bytes"], 0)
        self.assertTrue(done_temp.exists())  # Unchanged in dry run

        # Real cleanup execution
        real_res = clean_storage_artifacts(clean_temp=True, dry_run=False)
        self.assertFalse(real_res["dry_run"])
        self.assertTrue(real_res["deleted_files_count"] >= 1)

        # Verified: abandoned temp file deleted
        self.assertFalse(done_temp.exists())

        # Verified: Active job temp file was SKIPPED and preserved
        self.assertTrue(active_temp.exists())
        self.assertGreater(real_res["active_jobs_skipped"], 0)

        # Verified: Project files intact
        self.assertTrue(source_media.exists())

    def test_deletion_safety_path_guard(self):
        self.assertFalse(is_path_safe_for_deletion(settings.DB_PATH))
        self.assertFalse(is_path_safe_for_deletion(settings.PROJECTS_DIR / "test.mp4"))
        self.assertFalse(is_path_safe_for_deletion(Path("C:/Windows/notepad.exe")))


class TestPhase4APIEndpoints(unittest.TestCase):
    """Test API endpoint responses for export manifest, storage stats, and cleanup."""

    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp(prefix="clipper_test_api_p4_"))
        self.prev_data_dir = settings.DATA_DIR
        self.prev_jobs_dir = settings.JOBS_DIR
        self.prev_projects_dir = settings.PROJECTS_DIR
        self.prev_db_path = settings.DB_PATH

        settings.DATA_DIR = self.test_dir
        settings.JOBS_DIR = self.test_dir / "jobs"
        settings.PROJECTS_DIR = self.test_dir / "projects"
        settings.DB_PATH = self.test_dir / "clipper.db"
        init_db()

    def tearDown(self):
        settings.DATA_DIR = self.prev_data_dir
        settings.JOBS_DIR = self.prev_jobs_dir
        settings.PROJECTS_DIR = self.prev_projects_dir
        settings.DB_PATH = self.prev_db_path
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_storage_stats_and_cleanup_endpoints(self):
        # 1. GET /api/storage/stats
        stats_resp = get_storage_stats_endpoint()
        self.assertIsNotNone(stats_resp.breakdown)
        self.assertIsNotNone(stats_resp.volume)
        self.assertEqual(stats_resp.counts.total_jobs, 0)

        # 2. POST /api/storage/cleanup (dry run)
        clean_req = StorageCleanupRequest(clean_temp=True, dry_run=True)
        clean_resp = cleanup_storage_endpoint(clean_req)
        self.assertTrue(clean_resp.success)
        self.assertTrue(clean_resp.dry_run)

    def test_export_manifest_endpoint(self):
        job_id = "job_manifest_test"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        create_job(
            job_id=job_id,
            original_filename="sample_export.mp4",
            safe_filename="sample_export.mp4",
            source_path=job_dir / "sample_export.mp4",
            file_size_bytes=2000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )

        cand_data = {
            "job_id": job_id,
            "candidates": [
                {
                    "candidate_id": "c1",
                    "start_seconds": 0.0,
                    "end_seconds": 15.0,
                    "duration_seconds": 15.0,
                    "score": 0.88,
                }
            ],
        }
        (job_dir / "candidates.json").write_text(json.dumps(cand_data), encoding="utf-8")

        manifest = get_export_manifest_endpoint(job_id=job_id)
        self.assertEqual(manifest["job_id"], job_id)
        self.assertEqual(manifest["manifest_version"], "1.0")
        self.assertEqual(len(manifest["clips"]), 1)


if __name__ == "__main__":
    unittest.main()
