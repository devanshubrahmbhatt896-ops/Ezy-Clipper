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
from pathlib import Path
from unittest.mock import patch

from starlette.testclient import TestClient

from app.cancellation import cancellation_registry, JobCancelledError
from app.candidate_selection import generate_candidate_clips, select_and_persist_candidates
from app.config import settings
from app.eta import eta_tracker
from app.hardware import probe_hardware_capabilities, resolve_hardware_mode, get_hardware_info_dict
from app.main import app
from app.storage import (
    create_job,
    create_project,
    delete_project,
    get_job,
    get_project,
    init_db,
    is_safe_project_dir,
    list_projects,
    update_project,
)
from app.thumbnails import extract_clip_thumbnail


class TestPhase21Features(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_dir = Path(tempfile.mkdtemp(prefix="clipper_p21_tests_"))
        cls.orig_data_dir = settings.DATA_DIR
        cls.orig_jobs_dir = settings.JOBS_DIR
        cls.orig_db_path = settings.DB_PATH
        cls.orig_projects_dir = settings.PROJECTS_DIR
        cls.orig_downloads_dir = settings.DOWNLOADS_DIR

        settings.DATA_DIR = cls.test_dir
        settings.JOBS_DIR = cls.test_dir / "jobs"
        settings.DB_PATH = cls.test_dir / "clipper.db"
        settings.PROJECTS_DIR = cls.test_dir / "Projects"
        settings.DOWNLOADS_DIR = cls.test_dir / "Downloaded videos"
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

    # -----------------------------------------------------------------------
    # Feature 1: User-Selectable Clip Count Tests
    # -----------------------------------------------------------------------
    def test_feature1_clip_count_selection_and_explanation(self):
        """Verify candidate selection supports target_clip_count up to 30 and explains when fewer exist."""
        dummy_segments = [
            {"start": 0.0, "end": 8.0, "text": "First highlight segment introduction."},
            {"start": 10.0, "end": 22.0, "text": "Second key highlight discussing programming."},
            {"start": 25.0, "end": 35.0, "text": "Third distinct moment with speech flow."},
            {"start": 40.0, "end": 50.0, "text": "Fourth highlight section on design tips."},
            {"start": 55.0, "end": 65.0, "text": "Fifth closing summary of the video presentation."},
        ]

        # Request 3 clips
        cands_3 = generate_candidate_clips(
            job_id="test_job_cc3",
            segments=dummy_segments,
            source_duration=70.0,
            target_durations=[10],
            target_clip_count=3,
        )
        self.assertLessEqual(len(cands_3), 3)
        self.assertGreaterEqual(len(cands_3), 1)

        # Request 15 clips on a short 70s video with only 5 segments:
        # Candidate selection must not duplicate or invent clips, and report honest count
        job_dir = settings.JOBS_DIR / "job_test_expl"
        job_dir.mkdir(parents=True, exist_ok=True)
        with open(job_dir / "transcript.json", "w", encoding="utf-8") as f:
            json.dump({"segments": dummy_segments}, f)

        res = select_and_persist_candidates(
            job_id="job_test_expl",
            job_dir=job_dir,
            source_duration=70.0,
            durations=[10],
            target_clip_count=15,
        )
        summary = res["summary"]
        self.assertEqual(summary["requested_clip_count"], 15)
        self.assertLess(summary["candidate_count"], 15)
        self.assertIn("of 15 requested clips generated", summary["explanation"])

    def test_feature1_clip_count_api_validation(self):
        """Verify job submission rejects invalid clip counts (<1 or >30)."""
        # Test count > 30 rejected with 422
        resp_too_high = self.client.post(
            "/api/jobs/from-url",
            json={"url": "https://example.com/video.mp4", "target_clip_count": 35},
        )
        self.assertEqual(resp_too_high.status_code, 422)

        # Test count < 1 rejected with 422
        resp_too_low = self.client.post(
            "/api/jobs/from-url",
            json={"url": "https://example.com/video.mp4", "target_clip_count": 0},
        )
        self.assertEqual(resp_too_low.status_code, 422)

    # -----------------------------------------------------------------------
    # Feature 2: Realistic ETA & Multi-Stage Progress Tests
    # -----------------------------------------------------------------------
    def test_feature2_realistic_eta_calculation_and_smoothing(self):
        """Verify ETA calculation handles stages, unknown estimates, and smoothing."""
        job_id = "test_job_eta_1"

        # Early stage without source duration: returns None / unknown estimate
        overall_p, eta_val, stage_info = eta_tracker.calculate_eta_and_progress(
            job_id=job_id,
            stage_id="downloading",
            stage_progress=10.0,
            elapsed_seconds=1.0,
            source_duration_sec=None,
        )
        self.assertIsNone(eta_val)
        self.assertEqual(stage_info["index"], 1)

        # Stage 3 (transcribing) with known source duration: calculates positive ETA
        overall_p, eta_val, stage_info = eta_tracker.calculate_eta_and_progress(
            job_id=job_id,
            stage_id="transcribing",
            stage_progress=50.0,
            elapsed_seconds=10.0,
            source_duration_sec=120.0,
            device="cpu",
            target_clip_count=5,
        )
        self.assertIsNotNone(eta_val)
        self.assertGreater(eta_val, 0.0)
        self.assertEqual(stage_info["index"], 3)

        # Completed stage: ETA is 0
        overall_p, eta_val, stage_info = eta_tracker.calculate_eta_and_progress(
            job_id=job_id,
            stage_id="completed",
            stage_progress=100.0,
            elapsed_seconds=30.0,
        )
        self.assertEqual(eta_val, 0.0)
        self.assertEqual(overall_p, 100.0)

    # -----------------------------------------------------------------------
    # Feature 3: Functional Job Cancellation Tests
    # -----------------------------------------------------------------------
    def test_feature3_cancellation_lifecycle(self):
        """Verify cancellation endpoint, terminal transition protection, and idempotency."""
        job_id = "job_canc_test_1"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        create_job(
            job_id=job_id,
            original_filename="test.mp4",
            safe_filename="test.mp4",
            source_path=job_dir / "test.mp4",
            file_size_bytes=1024,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="transcribing",
            stage="Transcribing speech",
            message="Transcribing in progress",
        )

        # Cancel active job
        cancel_resp = self.client.post(f"/api/jobs/{job_id}/cancel")
        self.assertEqual(cancel_resp.status_code, 200)
        data = cancel_resp.json()
        self.assertEqual(data["status"], "cancelled")

        # Database record must reflect cancelled status
        job_rec = get_job(job_id)
        self.assertEqual(job_rec["status"], "cancelled")

        # Idempotent cancel: cancelling an already cancelled job returns 200
        cancel_again = self.client.post(f"/api/jobs/{job_id}/cancel")
        self.assertEqual(cancel_again.status_code, 200)

        # Terminal state protection: completed job cannot be cancelled (returns 409)
        completed_job_id = "job_completed_test"
        create_job(
            job_id=completed_job_id,
            original_filename="done.mp4",
            safe_filename="done.mp4",
            source_path=settings.JOBS_DIR / completed_job_id / "done.mp4",
            file_size_bytes=1024,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
            message="Completed",
        )
        conflict_resp = self.client.post(f"/api/jobs/{completed_job_id}/cancel")
        self.assertEqual(conflict_resp.status_code, 409)

    # -----------------------------------------------------------------------
    # Feature 4: Actual Clip Frame Thumbnails
    # -----------------------------------------------------------------------
    def test_feature4_clip_thumbnail_endpoint(self):
        """Verify thumbnail endpoint serves JPEG and returns 404 for missing thumbnails."""
        job_id = "job_thumb_test"
        clip_id = "cand_1"
        clip_dir = settings.JOBS_DIR / job_id / "clips" / clip_id
        clip_dir.mkdir(parents=True, exist_ok=True)

        # 404 when no thumbnail exists
        resp_404 = self.client.get(f"/api/jobs/{job_id}/clips/{clip_id}/thumbnail")
        self.assertEqual(resp_404.status_code, 404)

        # Write dummy valid JPEG image
        thumb_file = clip_dir / "thumbnail.jpg"
        thumb_file.write_bytes(b"\xFF\xD8\xFF\xE0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00\xFF\xDB\x00C\x00\xFF\xD9")

        resp_200 = self.client.get(f"/api/jobs/{job_id}/clips/{clip_id}/thumbnail")
        self.assertEqual(resp_200.status_code, 200)
        self.assertEqual(resp_200.headers["content-type"], "image/jpeg")

    # -----------------------------------------------------------------------
    # Feature 5 & 8: Complete Project Management & Safe Storage
    # -----------------------------------------------------------------------
    def test_feature5_project_crud_and_path_safety(self):
        """Verify project creation, retrieval, renaming, settings update, and safe deletion."""
        # 1. Create project
        create_resp = self.client.post(
            "/api/projects",
            json={
                "name": "Tech Highlights 2026",
                "description": "Weekly programming news shorts",
                "hardware_preference": "auto",
                "default_clip_count": 5,
            },
        )
        self.assertEqual(create_resp.status_code, 201)
        p_data = create_resp.json()
        proj_id = p_data["project_id"]
        self.assertEqual(p_data["name"], "Tech Highlights 2026")
        self.assertEqual(p_data["default_clip_count"], 5)

        # Folder must exist under settings.PROJECTS_DIR
        proj_folder = Path(p_data["folder_path"])
        self.assertTrue(proj_folder.exists())
        self.assertTrue(is_safe_project_dir(proj_folder))
        self.assertTrue((proj_folder / "project.json").exists())

        # 2. Get project
        get_resp = self.client.get(f"/api/projects/{proj_id}")
        self.assertEqual(get_resp.status_code, 200)

        # 3. Rename & update settings
        patch_resp = self.client.patch(
            f"/api/projects/{proj_id}",
            json={"name": "Tech Shorts Renamed", "default_clip_count": 10},
        )
        self.assertEqual(patch_resp.status_code, 200)
        updated_data = patch_resp.json()
        self.assertEqual(updated_data["name"], "Tech Shorts Renamed")
        self.assertEqual(updated_data["default_clip_count"], 10)

        # 4. List projects
        list_resp = self.client.get("/api/projects")
        self.assertEqual(list_resp.status_code, 200)
        self.assertGreaterEqual(len(list_resp.json()["projects"]), 1)

        # 5. Delete project
        del_resp = self.client.delete(f"/api/projects/{proj_id}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertIsNone(get_project(proj_id))

    # -----------------------------------------------------------------------
    # Feature 6: CPU/GPU Hardware Capability Detection
    # -----------------------------------------------------------------------
    def test_feature6_hardware_detection_and_resolution(self):
        """Verify runtime capability probing and honest device resolution."""
        info = get_hardware_info_dict()
        self.assertIn("gpu_detected", info)
        self.assertIn("supported_modes", info)
        self.assertIn("active_device", info)

        # CPU mode resolution
        mode, dev, comp, warn = resolve_hardware_mode("cpu")
        self.assertEqual(dev, "cpu")
        self.assertEqual(comp, "int8")

        # Endpoint test
        hw_resp = self.client.get("/api/system/hardware")
        self.assertEqual(hw_resp.status_code, 200)
        hw_data = hw_resp.json()
        self.assertIn(hw_data["active_device"], ("cpu", "cuda"))

    # -----------------------------------------------------------------------
    # Feature 7: Storage & Centralized Downloads Folder
    # -----------------------------------------------------------------------
    def test_feature7_open_folder_endpoint(self):
        """Verify open folder endpoint resolves and validates storage paths."""
        resp = self.client.post("/api/storage/open-folder", json={"target_type": "downloads"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "opened")
        self.assertTrue(Path(resp.json()["path"]).exists())

    # -----------------------------------------------------------------------
    # Feature 9: Require Project Before Clipping & Legacy Migration
    # -----------------------------------------------------------------------
    def test_feature9_project_required_job_submission(self):
        """Verify jobs associate with the project ID provided or default project."""
        p_resp = self.client.post(
            "/api/projects",
            json={"name": "Clip Target Project", "hardware_preference": "auto"},
        )
        self.assertEqual(p_resp.status_code, 201)
        p_id = p_resp.json()["project_id"]

        job_resp = self.client.post(
            "/api/jobs/from-url",
            json={
                "url": "https://example.com/video.mp4",
                "project_id": p_id,
                "target_clip_count": 5,
            },
        )
        self.assertEqual(job_resp.status_code, 202)
        j_id = job_resp.json()["job_id"]
        job_rec = get_job(j_id)
        self.assertEqual(job_rec["project_id"], p_id)
        self.assertEqual(job_rec["target_clip_count"], 5)

    def test_feature9_legacy_job_migration(self):
        """Verify historical jobs without project_id migrate safely to default project."""
        legacy_job_id = "job_legacy_no_proj"
        create_job(
            job_id=legacy_job_id,
            original_filename="legacy.mp4",
            safe_filename="legacy.mp4",
            source_path=settings.JOBS_DIR / legacy_job_id / "legacy.mp4",
            file_size_bytes=2048,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Complete",
            message="Completed legacy job",
        )
        # Calling init_db migrates unlinked jobs to default workspace
        init_db()
        updated_job = get_job(legacy_job_id)
        self.assertIsNotNone(updated_job["project_id"])
        self.assertEqual(updated_job["project_id"], "proj_default")

    # -----------------------------------------------------------------------
    # Hotfix Regression: Canonical Project API Contract Shapes
    # -----------------------------------------------------------------------
    def test_phase21_hotfix_project_api_canonical_response_shapes(self):
        """Regression: Verify GET /api/projects returns {'projects': [...]} and POST returns single project object."""
        # 1. Create a project
        c_resp = self.client.post(
            "/api/projects",
            json={"name": "Hotfix Contract Test Proj", "hardware_preference": "auto"},
        )
        self.assertEqual(c_resp.status_code, 201)
        created = c_resp.json()
        self.assertIsInstance(created, dict)
        self.assertIn("project_id", created)
        self.assertIn("name", created)
        self.assertIn("folder_path", created)
        proj_id = created["project_id"]

        # 2. List projects: MUST be an object with 'projects' key containing a list
        list_resp = self.client.get("/api/projects")
        self.assertEqual(list_resp.status_code, 200)
        list_data = list_resp.json()
        self.assertIsInstance(list_data, dict)
        self.assertIn("projects", list_data)
        self.assertIsInstance(list_data["projects"], list)
        self.assertTrue(any(p["project_id"] == proj_id for p in list_data["projects"]))

        # 3. Get single project: MUST be a dict with project fields
        get_resp = self.client.get(f"/api/projects/{proj_id}")
        self.assertEqual(get_resp.status_code, 200)
        single = get_resp.json()
        self.assertIsInstance(single, dict)
        self.assertEqual(single["project_id"], proj_id)

        # 4. Patch project: MUST be a dict with project fields
        patch_resp = self.client.patch(
            f"/api/projects/{proj_id}",
            json={"name": "Hotfix Contract Renamed"},
        )
        self.assertEqual(patch_resp.status_code, 200)
        patched = patch_resp.json()
        self.assertIsInstance(patched, dict)
        self.assertEqual(patched["name"], "Hotfix Contract Renamed")

        # 5. Clean up test project safely
        del_resp = self.client.delete(f"/api/projects/{proj_id}")
        self.assertEqual(del_resp.status_code, 200)
        del_data = del_resp.json()
        self.assertIsInstance(del_data, dict)
        self.assertEqual(del_data["status"], "deleted")

    def test_phase21_hotfix_invalid_project_creation(self):
        """Regression: Blank or whitespace project names must return 422 with structured error."""
        resp = self.client.post("/api/projects", json={"name": "   "})
        self.assertEqual(resp.status_code, 422)
        err = resp.json()
        self.assertIn("error", err)
        self.assertEqual(err["error"]["code"], "INVALID_PROJECT_NAME")

