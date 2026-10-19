import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import concurrent.futures
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import status
from fastapi.testclient import TestClient

from app.audio_analysis import AudioEnergyProfile, save_audio_features_atomic
from app.cancellation import JobCancelledError, cancellation_registry, run_cancellable_subprocess
from app.candidate_selection import save_candidates_atomic, select_and_persist_candidates
from app.captions import atomic_write_file
from app.config import settings
from app.export_package import (
    ExportPackageError,
    create_export_package,
    generate_export_manifest,
)
from app.framing import _persist_framing_cache
from app.main import app
from app.render import render_candidate_clip, RenderError
from app.storage import (
    atomic_write_json,
    create_job,
    get_job,
    get_job_candidates_lock,
    init_db,
    update_job_status,
)
from app.transcription import save_transcript_atomic


class TestPhase5FConcurrencyAndReliability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_dir = Path(tempfile.mkdtemp(prefix="clipper_p5f_tests_"))
        cls.orig_jobs_dir = settings.JOBS_DIR
        cls.orig_data_dir = settings.DATA_DIR
        cls.orig_db_path = settings.DB_PATH

        settings.DATA_DIR = cls.test_dir / "data"
        settings.JOBS_DIR = settings.DATA_DIR / "jobs"
        settings.DB_PATH = settings.DATA_DIR / "clipper.db"
        settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
        settings.JOBS_DIR.mkdir(parents=True, exist_ok=True)

        init_db()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        settings.JOBS_DIR = cls.orig_jobs_dir
        settings.DATA_DIR = cls.orig_data_dir
        settings.DB_PATH = cls.orig_db_path
        shutil.rmtree(cls.test_dir, ignore_errors=True)

    def setUp(self):
        self.job_id = f"job_p5f_{time.time_ns()}"
        self.job_dir = settings.JOBS_DIR / self.job_id
        self.job_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        cancellation_registry.clear_job(self.job_id, force=True)

    # =========================================================================
    # Task 1: Artifact writes & Concurrency
    # =========================================================================

    def test_unique_temp_file_atomic_write_json(self):
        """Verify atomic_write_json uses unique temp files and produces valid JSON."""
        target_file = self.job_dir / "test_unique.json"
        payload = {"version": 1, "data": [1, 2, 3]}

        atomic_write_json(target_file, payload)
        self.assertTrue(target_file.exists())

        with open(target_file, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        self.assertEqual(loaded, payload)

        # Confirm no temporary files left behind
        temp_files = list(self.job_dir.glob("test_unique.json.tmp_*"))
        self.assertEqual(len(temp_files), 0)

    def test_concurrent_writes_to_same_artifact(self):
        """Simulate high-concurrency writes to the same artifact without data corruption."""
        target_file = self.job_dir / "concurrent_test.json"
        thread_count = 20

        def write_worker(idx: int):
            data = {"writer_id": idx, "timestamp": time.time_ns(), "items": list(range(100))}
            atomic_write_json(target_file, data)
            return True

        with concurrent.futures.ThreadPoolExecutor(max_workers=thread_count) as executor:
            futures = [executor.submit(write_worker, i) for i in range(thread_count)]
            results = [f.result() for f in futures]

        self.assertTrue(all(results))
        self.assertTrue(target_file.exists())

        # Verify final JSON is completely valid and uncorrupted
        with open(target_file, "r", encoding="utf-8") as f:
            final_data = json.load(f)
        self.assertIn("writer_id", final_data)
        self.assertEqual(len(final_data["items"]), 100)

        # Ensure all temp files were cleanly unlinked
        temp_files = list(self.job_dir.glob("concurrent_test.json.tmp_*"))
        self.assertEqual(len(temp_files), 0)

    def test_failed_write_does_not_corrupt_existing_artifact(self):
        """Verify a serialization failure in atomic_write_json preserves the original file."""
        target_file = self.job_dir / "safe_artifact.json"
        initial_payload = {"valid": True, "count": 42}
        atomic_write_json(target_file, initial_payload)

        # Attempt to write an un-serializable object (e.g. object() instance)
        unserializable_payload = {"bad_object": object()}
        with self.assertRaises(Exception):
            atomic_write_json(target_file, unserializable_payload)

        # Original artifact must remain untouched and valid
        with open(target_file, "r", encoding="utf-8") as f:
            preserved = json.load(f)
        self.assertEqual(preserved, initial_payload)

    def test_all_atomic_savers_use_unique_temp_files(self):
        """Test save_candidates_atomic, save_transcript_atomic, save_audio_features_atomic, framing, captions."""
        # 1. Candidates
        cand_path = self.job_dir / "candidates.json"
        save_candidates_atomic({"candidates": []}, cand_path)
        self.assertTrue(cand_path.exists())

        # 2. Transcript
        trans_path = self.job_dir / "transcript.json"
        save_transcript_atomic({"segments": []}, trans_path)
        self.assertTrue(trans_path.exists())

        # 3. Audio Features
        audio_path = self.job_dir / "audio_features.json"
        dummy_profile = AudioEnergyProfile(
            version=2,
            duration_seconds=5.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=10,
            dbfs_curve=[-20.0] * 10,
            noise_floor_dbfs=-60.0,
            speech_ceiling_dbfs=-10.0,
            median_dbfs=-20.0,
            is_valid=True,
            source_identity="id_123",
        )
        saved = save_audio_features_atomic(dummy_profile, audio_path)
        self.assertTrue(saved)
        self.assertTrue(audio_path.exists())

        # 4. Framing
        from app.framing import FramingResult
        framing_path = self.job_dir / "framing.json"
        dummy_framing = FramingResult(
            mode="smart_static",
            has_subject=True,
            subject_type="face",
            norm_x=0.5,
            norm_y=0.5,
            crop_x=280,
            crop_y=0,
            filter_string="crop=720:1280",
            sample_count=5,
            movement_spread=0.01,
            cached=False,
        )
        _persist_framing_cache(framing_path, dummy_framing, target_w=720, target_h=1280, smart_framing=True)
        self.assertTrue(framing_path.exists())

        # 5. Captions
        captions_path = self.job_dir / "captions.ass"
        atomic_write_file(captions_path, "[Script Info]\nTitle: Test\n")
        self.assertTrue(captions_path.exists())

        # Verify no .tmp files remain
        remaining_temps = list(self.job_dir.glob("*.tmp*"))
        self.assertEqual(len(remaining_temps), 0)

    def test_concurrent_candidate_metadata_edits_no_lost_updates(self):
        """Verify that concurrent edits on different candidates within the same job do not overwrite each other."""
        create_job(
            job_id=self.job_id,
            original_filename="test.mp4",
            safe_filename="test.mp4",
            source_path=self.job_dir / "test.mp4",
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )

        initial_candidates = {
            "job_id": self.job_id,
            "candidates": [
                {
                    "candidate_id": "c1",
                    "start_seconds": 0.0,
                    "end_seconds": 10.0,
                    "duration_seconds": 10.0,
                    "score": 0.9,
                    "transcript_excerpt": "Speech excerpt for candidate 1",
                },
                {
                    "candidate_id": "c2",
                    "start_seconds": 10.0,
                    "end_seconds": 20.0,
                    "duration_seconds": 10.0,
                    "score": 0.85,
                    "transcript_excerpt": "Speech excerpt for candidate 2",
                },
            ],
        }
        cand_path = self.job_dir / "candidates.json"
        save_candidates_atomic(initial_candidates, cand_path)

        def patch_c1():
            return self.client.patch(
                f"/api/jobs/{self.job_id}/clips/c1/metadata",
                json={"title": "Custom Title C1", "hashtags": ["#c1"]},
            )

        def patch_c2():
            return self.client.patch(
                f"/api/jobs/{self.job_id}/clips/c2/metadata",
                json={"title": "Custom Title C2", "hashtags": ["#c2"]},
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(patch_c1)
            f2 = executor.submit(patch_c2)
            r1 = f1.result()
            r2 = f2.result()

        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)

        with open(cand_path, "r", encoding="utf-8") as f:
            final_cands = json.load(f)["candidates"]

        by_id = {c["candidate_id"]: c for c in final_cands}
        self.assertEqual(by_id["c1"]["custom_title"], "Custom Title C1")
        self.assertEqual(by_id["c1"]["custom_hashtags"], ["#c1"])
        self.assertEqual(by_id["c2"]["custom_title"], "Custom Title C2")
        self.assertEqual(by_id["c2"]["custom_hashtags"], ["#c2"])

    # =========================================================================
    # Task 2: Active on-demand render cancellation
    # =========================================================================

    def test_cancel_active_render_on_completed_job(self):
        """Completed job with an active on-demand render accepts cancellation and terminates render."""
        create_job(
            job_id=self.job_id,
            original_filename="source.mp4",
            safe_filename="source.mp4",
            source_path=self.job_dir / "source.mp4",
            file_size_bytes=5000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )

        cand_id = "c_active_1"
        cancellation_registry.register_render(self.job_id, cand_id)
        self.assertTrue(cancellation_registry.has_active_work(self.job_id))

        # Endpoint must accept cancellation because an active render is running
        resp = self.client.post(f"/api/jobs/{self.job_id}/cancel")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        body = resp.json()
        self.assertEqual(body["status"], "cancelled")
        self.assertIn("Active render cancelled", body["message"])

        # Verification: cancellation flag is set in registry
        self.assertTrue(cancellation_registry.is_cancelled(self.job_id))

        # Database pipeline status remains completed (does not corrupt pipeline record)
        j_rec = get_job(self.job_id)
        self.assertEqual(j_rec["status"], "completed")

        # Cleanup render
        cancellation_registry.unregister_render(self.job_id, cand_id)
        cancellation_registry.clear_job(self.job_id)
        self.assertFalse(cancellation_registry.is_cancelled(self.job_id))

    def test_completed_job_with_no_active_render_returns_409(self):
        """Completed job with NO active render rejects cancellation with HTTP 409 Conflict."""
        create_job(
            job_id=self.job_id,
            original_filename="source.mp4",
            safe_filename="source.mp4",
            source_path=self.job_dir / "source.mp4",
            file_size_bytes=5000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )
        self.assertFalse(cancellation_registry.has_active_work(self.job_id))

        resp = self.client.post(f"/api/jobs/{self.job_id}/cancel")
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT)
        err = resp.json()["error"]
        self.assertEqual(err["code"], "INVALID_JOB_TRANSITION")
        self.assertIn("has no active render to cancel", err["message"])

    def test_cancellation_during_render_cleans_temp_and_does_not_publish(self):
        """Simulate cancellation signal during FFmpeg render: temp file unlinked, no clip.mp4 published."""
        create_job(
            job_id=self.job_id,
            original_filename="source.mp4",
            safe_filename="source.mp4",
            source_path=self.job_dir / "source.mp4",
            file_size_bytes=5000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )

        cand_id = "c_render_cancel"
        cand_dir = self.job_dir / "clips" / cand_id
        cand_dir.mkdir(parents=True, exist_ok=True)
        final_mp4 = cand_dir / "clip.mp4"

        save_candidates_atomic(
            {
                "job_id": self.job_id,
                "candidates": [
                    {
                        "candidate_id": cand_id,
                        "start_seconds": 0.0,
                        "end_seconds": 5.0,
                        "duration_seconds": 5.0,
                        "score": 0.9,
                    }
                ],
            },
            self.job_dir / "candidates.json",
        )

        # Create dummy source video
        (self.job_dir / "source.mp4").write_bytes(b"dummy video data")

        # Mock run_cancellable_subprocess to simulate cancellation during transcode
        def mock_cancellable_subp(cmd, job_id=None, **kwargs):
            cancellation_registry.request_cancellation(job_id)
            raise JobCancelledError(job_id)

        with patch("app.render.run_cancellable_subprocess", side_effect=mock_cancellable_subp), \
             patch("app.render.find_source_video_path", return_value=self.job_dir / "source.mp4"), \
             patch("app.render.probe_video", return_value={"duration_seconds": 10.0, "has_audio": False}):
            with self.assertRaises(RenderError) as ctx:
                render_candidate_clip(job_id=self.job_id, candidate_id=cand_id, force=True)
            self.assertEqual(ctx.exception.code, "JOB_CANCELLED")

        # Verify no clip.mp4 was published
        self.assertFalse(final_mp4.exists())

        # Verify cancellation state was safely cleared after render finished
        self.assertFalse(cancellation_registry.has_active_work(self.job_id))
        self.assertFalse(cancellation_registry.is_cancelled(self.job_id))

    # =========================================================================
    # Task 3: Lightweight export manifest
    # =========================================================================

    def test_generate_export_manifest_does_not_create_zip(self):
        """generate_export_manifest inspects disk artifacts and returns manifest without creating a ZIP file."""
        create_job(
            job_id=self.job_id,
            original_filename="sample_manifest.mp4",
            safe_filename="sample_manifest.mp4",
            source_path=self.job_dir / "sample_manifest.mp4",
            file_size_bytes=5000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )

        # Set up a candidate and rendered clip
        cand_id = "c_manifest_1"
        cand_dir = self.job_dir / "clips" / cand_id
        cand_dir.mkdir(parents=True, exist_ok=True)
        (cand_dir / "clip.mp4").write_bytes(b"fake mp4 video bytes" * 100)
        (cand_dir / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:05,000\nHello world\n", encoding="utf-8")
        (cand_dir / "thumbnail.jpg").write_bytes(b"fake jpeg" * 20)
        (self.job_dir / "transcript.json").write_text(json.dumps({"segments": []}), encoding="utf-8")

        save_candidates_atomic(
            {
                "job_id": self.job_id,
                "candidates": [
                    {
                        "candidate_id": cand_id,
                        "suggested_title": "Manifest Test Clip",
                        "start_seconds": 0.0,
                        "end_seconds": 5.0,
                        "duration_seconds": 5.0,
                        "score": 0.95,
                    }
                ],
            },
            self.job_dir / "candidates.json",
        )

        # Mock zipfile.ZipFile to verify it is NEVER called
        with patch("zipfile.ZipFile") as mock_zip:
            manifest = generate_export_manifest(job_id=self.job_id)
            mock_zip.assert_not_called()

        self.assertEqual(manifest["job_id"], self.job_id)
        self.assertEqual(manifest["manifest_version"], "1.0")
        self.assertEqual(len(manifest["clips"]), 1)
        self.assertTrue(manifest["clips"][0]["is_rendered"])
        self.assertEqual(manifest["clips"][0]["title"], "Manifest Test Clip")

        # Verify packaged_files entries
        filenames = [f["arcname"] for f in manifest["files"]]
        self.assertIn("transcript.json", filenames)
        self.assertIn(f"clips/{cand_id}.mp4", filenames)
        self.assertIn(f"subtitles/{cand_id}.srt", filenames)
        self.assertIn(f"thumbnails/{cand_id}.jpg", filenames)
        self.assertIn("manifest.json", filenames)

    def test_export_manifest_endpoint_returns_lightweight_response(self):
        """GET /api/jobs/{job_id}/export-manifest endpoint returns valid manifest via HTTP without creating temp ZIP."""
        create_job(
            job_id=self.job_id,
            original_filename="sample_endpoint.mp4",
            safe_filename="sample_endpoint.mp4",
            source_path=self.job_dir / "sample_endpoint.mp4",
            file_size_bytes=5000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )
        save_candidates_atomic(
            {
                "job_id": self.job_id,
                "candidates": [
                    {
                        "candidate_id": "c1",
                        "start_seconds": 0.0,
                        "end_seconds": 5.0,
                        "duration_seconds": 5.0,
                        "score": 0.9,
                    }
                ],
            },
            self.job_dir / "candidates.json",
        )

        with patch("app.main.create_export_package") as mock_create_pkg:
            resp = self.client.get(f"/api/jobs/{self.job_id}/export-manifest")
            mock_create_pkg.assert_not_called()

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["job_id"], self.job_id)
        self.assertEqual(len(data["clips"]), 1)

    def test_full_create_export_package_still_creates_valid_zip(self):
        """Verify create_export_package still produces a valid ZIP archive for downloads."""
        create_job(
            job_id=self.job_id,
            original_filename="source.mp4",
            safe_filename="source.mp4",
            source_path=self.job_dir / "source.mp4",
            file_size_bytes=5000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
        )
        cand_id = "c_zip_1"
        cand_dir = self.job_dir / "clips" / cand_id
        cand_dir.mkdir(parents=True, exist_ok=True)
        (cand_dir / "clip.mp4").write_bytes(b"real video data bytes")
        save_candidates_atomic(
            {
                "job_id": self.job_id,
                "candidates": [
                    {"candidate_id": cand_id, "start_seconds": 0.0, "end_seconds": 5.0, "duration_seconds": 5.0}
                ],
            },
            self.job_dir / "candidates.json",
        )

        zip_path, manifest = create_export_package(job_id=self.job_id)
        try:
            self.assertTrue(zip_path.exists())
            self.assertEqual(manifest["job_id"], self.job_id)
            self.assertEqual(manifest["total_clips_packaged"], 1)
        finally:
            if zip_path.exists():
                zip_path.unlink()

    # =========================================================================
    # Task 4: Cancellation Registry Cleanup
    # =========================================================================

    def test_clear_job_removes_cancelled_flag(self):
        """clear_job removes job_id from _cancelled_jobs set preventing stale poison pills."""
        test_id = f"test_poison_{time.time_ns()}"
        cancellation_registry.request_cancellation(test_id)
        self.assertTrue(cancellation_registry.is_cancelled(test_id))

        cleared = cancellation_registry.clear_job(test_id)
        self.assertTrue(cleared)
        self.assertFalse(cancellation_registry.is_cancelled(test_id))

        # Check that check_cancelled does not raise
        cancellation_registry.check_cancelled(test_id)

    def test_clear_job_deferred_when_active_subprocess_or_render_exists(self):
        """clear_job with force=False defers clearing when subprocess or render is still registered."""
        test_id = f"test_defer_{time.time_ns()}"
        cancellation_registry.register_render(test_id, "cand_1")

        # Attempting clear_job should be deferred
        cleared = cancellation_registry.clear_job(test_id, force=False)
        self.assertFalse(cleared)

        # After unregistering render, clear_job succeeds
        cancellation_registry.unregister_render(test_id, "cand_1")
        cleared_after = cancellation_registry.clear_job(test_id, force=False)
        self.assertTrue(cleared_after)


if __name__ == "__main__":
    unittest.main()
