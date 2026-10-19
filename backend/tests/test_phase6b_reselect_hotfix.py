import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import json
import math
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import status
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.storage import create_job, init_db, get_job, atomic_write_json, update_job_status


class TestPhase6BCandidateReselectHotfix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_dir = Path(tempfile.mkdtemp(prefix="clipper_p6b_tests_"))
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

    def _create_test_job(self, job_id: str, duration_seconds: float = 45.0, top_level_duration: float = None):
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        source_dir = job_dir / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        test_video = source_dir / "sample.mp4"
        test_video.write_bytes(b"dummy video data for identity")

        meta_json = {
            "duration_seconds": duration_seconds,
            "width": 1920,
            "height": 1080,
            "fps": 30.0,
            "video_codec": "h264",
            "has_video": True,
            "has_audio": True,
            "audio_codec": "aac",
        } if duration_seconds is not None else None

        create_job(
            job_id=job_id,
            original_filename="sample.mp4",
            safe_filename="sample.mp4",
            source_path=test_video,
            file_size_bytes=test_video.stat().st_size,
            durations=[15, 30],
            aspect_ratio="9:16",
            caption_style="clean",
            target_clip_count=2,
            status="validating",
            stage="Validating media",
            message="Initializing",
        )

        update_job_status(
            job_id=job_id,
            status="completed",
            stage="Candidate selection complete",
            message="Processing finished successfully.",
            metadata=meta_json,
        )

        transcript_data = {
            "job_id": job_id,
            "version": 1,
            "segments": [
                {
                    "id": 1,
                    "start": 0.0,
                    "end": 14.5,
                    "text": "Artificial intelligence is revolutionizing video content creation today.",
                    "words": [
                        {"word": "Artificial", "start": 0.0, "end": 0.8},
                        {"word": "intelligence", "start": 0.8, "end": 1.6},
                        {"word": "is", "start": 1.6, "end": 1.9},
                        {"word": "revolutionizing", "start": 1.9, "end": 3.0},
                        {"word": "video", "start": 3.0, "end": 3.5},
                        {"word": "content", "start": 3.5, "end": 4.0},
                        {"word": "creation", "start": 4.0, "end": 4.8},
                        {"word": "today.", "start": 4.8, "end": 5.5},
                    ],
                },
                {
                    "id": 2,
                    "start": 15.0,
                    "end": 32.0,
                    "text": "The key breakthrough lies in automatic scene boundary detection.",
                    "words": [
                        {"word": "The", "start": 15.0, "end": 15.3},
                        {"word": "key", "start": 15.3, "end": 15.8},
                        {"word": "breakthrough", "start": 15.8, "end": 16.6},
                        {"word": "lies", "start": 16.6, "end": 17.0},
                        {"word": "in", "start": 17.0, "end": 17.3},
                        {"word": "automatic", "start": 17.3, "end": 18.1},
                        {"word": "scene", "start": 18.1, "end": 18.6},
                        {"word": "boundary", "start": 18.6, "end": 19.3},
                        {"word": "detection.", "start": 19.3, "end": 20.2},
                    ],
                },
            ],
            "word_count": 17,
        }
        atomic_write_json(job_dir / "transcript.json", transcript_data)
        return job_id, job_dir

    def test_reselect_derives_duration_from_metadata_duration_seconds(self):
        """Re-selection succeeds when duration is located in job_record['metadata']['duration_seconds']."""
        job_id, job_dir = self._create_test_job("job_reselect_meta_dur", duration_seconds=40.0)

        res = self.client.post(
            f"/api/jobs/{job_id}/candidates/reselect",
            json={"durations": [15], "target_clip_count": 2},
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, f"Reselect failed: {res.text}")
        data = res.json()
        self.assertEqual(data["job_id"], job_id)
        self.assertEqual(data["source_duration"], 40.0)
        self.assertGreater(data["candidate_count"], 0)
        self.assertGreater(len(data["candidates"]), 0)

    def test_reselect_derives_duration_from_top_level_source_duration(self):
        """Re-selection prefers top-level job_record['source_duration'] when present."""
        job_id, job_dir = self._create_test_job("job_reselect_top_dur", duration_seconds=40.0)

        # Mock get_job to return a top-level source_duration of 60.0
        orig_job = get_job(job_id)
        mocked_job = dict(orig_job)
        mocked_job["source_duration"] = 60.0

        with patch("app.main.get_job", return_value=mocked_job):
            res = self.client.post(
                f"/api/jobs/{job_id}/candidates/reselect",
                json={"durations": [15], "target_clip_count": 2},
            )
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            data = res.json()
            self.assertEqual(data["source_duration"], 60.0)
            self.assertGreater(data["candidate_count"], 0)

    def test_reselect_derives_duration_from_metadata_json_file_fallback(self):
        """Re-selection falls back to job_dir/metadata.json if DB record has no duration."""
        job_id, job_dir = self._create_test_job("job_reselect_file_fallback", duration_seconds=None)

        # Write metadata.json on disk
        atomic_write_json(job_dir / "metadata.json", {"duration": 35.0, "width": 1280, "height": 720})

        # Mock get_job to return job without metadata
        mocked_job = dict(get_job(job_id))
        mocked_job["metadata"] = None
        mocked_job["source_duration"] = None

        with patch("app.main.get_job", return_value=mocked_job):
            res = self.client.post(
                f"/api/jobs/{job_id}/candidates/reselect",
                json={"durations": [15], "target_clip_count": 2},
            )
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            data = res.json()
            self.assertEqual(data["source_duration"], 35.0)
            self.assertGreater(data["candidate_count"], 0)

    def test_reselect_rejects_missing_zero_negative_or_nan_duration(self):
        """Re-selection rejects missing, zero, negative, malformed, NaN, or infinite duration with HTTP 400."""
        job_id, job_dir = self._create_test_job("job_reselect_invalid_dur", duration_seconds=None)

        invalid_values = [
            None,
            0.0,
            -15.5,
            "not_a_number",
            float("nan"),
            float("inf"),
            float("-inf"),
        ]

        for invalid_val in invalid_values:
            mocked_job = dict(get_job(job_id))
            mocked_job["source_duration"] = invalid_val
            mocked_job["metadata"] = {"duration_seconds": invalid_val}

            with patch("app.main.get_job", return_value=mocked_job):
                res = self.client.post(
                    f"/api/jobs/{job_id}/candidates/reselect",
                    json={"durations": [15], "target_clip_count": 2},
                )
                self.assertEqual(
                    res.status_code,
                    status.HTTP_400_BAD_REQUEST,
                    f"Expected HTTP 400 for duration {invalid_val!r}, got {res.status_code}",
                )
                err_detail = res.json().get("error", {})
                self.assertEqual(err_detail.get("code"), "INVALID_SOURCE_DURATION")

    def test_reselect_preserves_custom_candidate_metadata(self):
        """User custom titles, descriptions, hashtags, and target platform are preserved across re-selection."""
        job_id, job_dir = self._create_test_job("job_reselect_custom_meta", duration_seconds=45.0)

        # Initial reselection to create candidate
        res1 = self.client.post(
            f"/api/jobs/{job_id}/candidates/reselect",
            json={"durations": [15], "target_clip_count": 1},
        )
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        cands1 = res1.json().get("candidates", [])
        self.assertGreater(len(cands1), 0)
        target_cid = cands1[0]["candidate_id"]

        # Edit candidate metadata
        patch_res = self.client.patch(
            f"/api/jobs/{job_id}/clips/{target_cid}/metadata",
            json={
                "title": "Preserved Viral Hook Title",
                "description": "Preserved description for YouTube Shorts",
                "hashtags": ["#viral", "#ai", "#reselect"],
                "target_platform": "YouTube Shorts",
            },
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)

        # Second reselection with different target count
        res2 = self.client.post(
            f"/api/jobs/{job_id}/candidates/reselect",
            json={"durations": [15], "target_clip_count": 2},
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        cands2 = res2.json().get("candidates", [])
        matched = [c for c in cands2 if c["candidate_id"] == target_cid]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["custom_title"], "Preserved Viral Hook Title")
        self.assertEqual(matched[0]["custom_description"], "Preserved description for YouTube Shorts")
        self.assertEqual(matched[0]["custom_hashtags"], ["#viral", "#ai", "#reselect"])
        self.assertEqual(matched[0]["custom_target_platform"], "YouTube Shorts")

    def test_reselect_acquires_job_candidates_lock(self):
        """select_and_persist_candidates acquires get_job_candidates_lock to prevent concurrent write races."""
        job_id, job_dir = self._create_test_job("job_reselect_lock_check", duration_seconds=45.0)

        with patch("app.storage.get_job_candidates_lock") as mock_lock:
            # Create a mock lock context manager
            mock_ctx = MagicMock()
            mock_lock.return_value = mock_ctx

            res = self.client.post(
                f"/api/jobs/{job_id}/candidates/reselect",
                json={"durations": [15], "target_clip_count": 1},
            )
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            mock_lock.assert_called_with(job_id)
            mock_ctx.__enter__.assert_called_once()
            mock_ctx.__exit__.assert_called_once()


if __name__ == "__main__":
    unittest.main()
