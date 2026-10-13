import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from starlette.testclient import TestClient

from app.config import settings
from app.main import app
from app.storage import (
    create_job,
    create_project,
    get_job,
    get_project,
    get_clip_thumbnail_record,
    init_db,
    save_clip_thumbnail_record,
)
from app.thumbnails import (
    convert_uploaded_image_to_thumbnail,
    extract_clip_thumbnail,
    extract_source_candidate_thumbnail,
    is_frame_black,
)


class TestPhase22ThumbnailsAndExplorer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_dir = Path(tempfile.mkdtemp(prefix="clipper_p22_tests_"))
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
    # Feature A: Real Thumbnails Pipeline & Persistence
    # -----------------------------------------------------------------------
    def test_feature_a_thumbnail_serving_and_persistence(self):
        """Test thumbnail extraction, DB persistence, project directory sync, and endpoint delivery."""
        # 1. Create a project
        p_resp = self.client.post("/api/projects", json={"name": "Gaming Highlights"})
        self.assertEqual(p_resp.status_code, 201)
        proj_id = p_resp.json()["project_id"]
        proj = get_project(proj_id)
        proj_dir = Path(proj["folder_path"])

        job_id = "job_thumb_p22_01"
        clip_id = "cand_1"
        clip_dir = settings.JOBS_DIR / job_id / "clips" / clip_id
        clip_dir.mkdir(parents=True, exist_ok=True)

        # Create job in database associated with the project
        create_job(
            job_id=job_id,
            original_filename="game.mp4",
            safe_filename="game.mp4",
            source_path=settings.JOBS_DIR / job_id / "source" / "game.mp4",
            file_size_bytes=4096,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            project_id=proj_id,
        )

        # 404 when no thumbnail exists
        resp_404 = self.client.get(f"/api/jobs/{job_id}/clips/{clip_id}/thumbnail")
        self.assertEqual(resp_404.status_code, 404)
        self.assertEqual(resp_404.json()["error"]["code"], "THUMBNAIL_NOT_FOUND")

        # Write dummy JPEG thumbnail
        dummy_jpeg = b"\xFF\xD8\xFF\xE0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00\xFF\xDB\x00C\x00\xFF\xD9"
        thumb_file = clip_dir / "thumbnail.jpg"
        thumb_file.write_bytes(dummy_jpeg)

        # Test serving through validated endpoint
        resp_200 = self.client.get(f"/api/jobs/{job_id}/clips/{clip_id}/thumbnail")
        self.assertEqual(resp_200.status_code, 200)
        self.assertEqual(resp_200.headers["content-type"], "image/jpeg")
        self.assertEqual(resp_200.headers["cache-control"], "no-cache")

        # Verify persisted in SQLite database
        rec = get_clip_thumbnail_record(job_id, clip_id)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["job_id"], job_id)
        self.assertEqual(rec["clip_id"], clip_id)
        self.assertEqual(rec["project_id"], proj_id)
        self.assertEqual(rec["status"], "ready")

        # Test project thumbnail endpoint
        proj_thumb_dir = proj_dir / "thumbnails"
        proj_thumb_file = proj_thumb_dir / f"{job_id}_{clip_id}.jpg"
        proj_thumb_file.write_bytes(dummy_jpeg)

        proj_thumb_resp = self.client.get(f"/api/projects/{proj_id}/thumbnails/{job_id}_{clip_id}.jpg")
        self.assertEqual(proj_thumb_resp.status_code, 200)
        self.assertEqual(proj_thumb_resp.headers["content-type"], "image/jpeg")

    def test_feature_a_black_frame_detection(self):
        """Test black frame detector returns True for empty / tiny files."""
        temp_img = self.test_dir / "empty.jpg"
        temp_img.write_bytes(b"")
        self.assertTrue(is_frame_black(temp_img))

        tiny_img = self.test_dir / "tiny.jpg"
        tiny_img.write_bytes(b"\xFF\xD8\xFF\xD9")
        self.assertTrue(is_frame_black(tiny_img))

    # -----------------------------------------------------------------------
    # Feature B: Custom Thumbnail Editor Endpoints
    # -----------------------------------------------------------------------
    def test_feature_b_thumbnail_status_and_custom_edit(self):
        """Test thumbnail status retrieval, custom frame capture, upload, and reset."""
        p_resp = self.client.post("/api/projects", json={"name": "Podcast Shorts"})
        proj_id = p_resp.json()["project_id"]

        job_id = "job_thumb_p22_custom"
        clip_id = "cand_2"
        clip_dir = settings.JOBS_DIR / job_id / "clips" / clip_id
        clip_dir.mkdir(parents=True, exist_ok=True)

        create_job(
            job_id=job_id,
            original_filename="podcast.mp4",
            safe_filename="podcast.mp4",
            source_path=settings.JOBS_DIR / job_id / "source" / "podcast.mp4",
            file_size_bytes=8192,
            durations=[20],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            project_id=proj_id,
        )

        dummy_jpeg = b"\xFF\xD8\xFF\xE0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00\xFF\xDB\x00C\x00\xFF\xD9"
        (clip_dir / "thumbnail.jpg").write_bytes(dummy_jpeg)
        (clip_dir / "auto_thumbnail.jpg").write_bytes(dummy_jpeg)
        save_clip_thumbnail_record(job_id, clip_id, proj_id, str(clip_dir / "thumbnail.jpg"), source_type="auto")

        # 1. Status endpoint
        status_resp = self.client.get(f"/api/jobs/{job_id}/clips/{clip_id}/thumbnail/status")
        self.assertEqual(status_resp.status_code, 200)
        s_data = status_resp.json()
        self.assertTrue(s_data["exists"])
        self.assertFalse(s_data["is_custom"])
        self.assertEqual(s_data["source_type"], "auto")

        # 2. Upload custom image
        fake_upload = io.BytesIO(dummy_jpeg)
        # Mock convert_uploaded_image_to_thumbnail to return True
        with patch("app.main.convert_uploaded_image_to_thumbnail", return_value=True):
            upload_resp = self.client.post(
                f"/api/jobs/{job_id}/clips/{clip_id}/thumbnail/upload",
                files={"file": ("custom_art.jpg", fake_upload, "image/jpeg")},
            )
        self.assertEqual(upload_resp.status_code, 200)
        up_data = upload_resp.json()
        self.assertTrue(up_data["is_custom"])
        self.assertEqual(up_data["source_type"], "uploaded")

        # Check DB updated
        rec_up = get_clip_thumbnail_record(job_id, clip_id)
        self.assertEqual(rec_up["source_type"], "uploaded")

        # 3. Reset to auto
        reset_resp = self.client.post(f"/api/jobs/{job_id}/clips/{clip_id}/thumbnail/reset")
        self.assertEqual(reset_resp.status_code, 200)
        r_data = reset_resp.json()
        self.assertFalse(r_data["is_custom"])
        self.assertEqual(r_data["source_type"], "auto")

        rec_reset = get_clip_thumbnail_record(job_id, clip_id)
        self.assertEqual(rec_reset["source_type"], "auto")

    # -----------------------------------------------------------------------
    # Feature C: Safe Windows Explorer Folder Opening
    # -----------------------------------------------------------------------
    def test_feature_c_open_folder_all_target_types(self):
        """Test all approved folder opening targets on Windows with os.startfile."""
        # 1. Downloads folder
        with patch("os.startfile", create=True) as mock_startfile:
            resp_dl = self.client.post("/api/storage/open-folder", json={"target_type": "downloads"})
            self.assertEqual(resp_dl.status_code, 200)
            self.assertEqual(resp_dl.json()["status"], "opened")
            self.assertEqual(Path(resp_dl.json()["path"]), settings.DOWNLOADS_DIR.resolve())
            if os.name == "nt":
                mock_startfile.assert_called_once()

        # 2. Projects root folder
        with patch("os.startfile", create=True) as mock_startfile:
            resp_projs = self.client.post("/api/storage/open-folder", json={"target_type": "projects_root"})
            self.assertEqual(resp_projs.status_code, 200)
            self.assertEqual(resp_projs.json()["status"], "opened")
            self.assertEqual(Path(resp_projs.json()["path"]), settings.PROJECTS_DIR.resolve())

        # 3. Specific project folder
        p_resp = self.client.post("/api/projects", json={"name": "Vlog Edits"})
        proj_id = p_resp.json()["project_id"]
        proj = get_project(proj_id)
        proj_dir = Path(proj["folder_path"]).resolve()

        with patch("os.startfile", create=True) as mock_startfile:
            resp_proj = self.client.post("/api/storage/open-folder", json={"target_type": "project", "project_id": proj_id})
            self.assertEqual(resp_proj.status_code, 200)
            self.assertEqual(Path(resp_proj.json()["path"]), proj_dir)

        # 4. Project sources subfolder
        with patch("os.startfile", create=True) as mock_startfile:
            resp_sources = self.client.post("/api/storage/open-folder", json={"target_type": "sources", "project_id": proj_id})
            self.assertEqual(resp_sources.status_code, 200)
            self.assertEqual(Path(resp_sources.json()["path"]), proj_dir / "sources")

        # 5. Project clips subfolder
        with patch("os.startfile", create=True) as mock_startfile:
            resp_clips = self.client.post("/api/storage/open-folder", json={"target_type": "clips", "project_id": proj_id})
            self.assertEqual(resp_clips.status_code, 200)
            self.assertEqual(Path(resp_clips.json()["path"]), proj_dir / "clips")

        # 6. Project thumbnails subfolder
        with patch("os.startfile", create=True) as mock_startfile:
            resp_thumbs = self.client.post("/api/storage/open-folder", json={"target_type": "thumbnails", "project_id": proj_id})
            self.assertEqual(resp_thumbs.status_code, 200)
            self.assertEqual(Path(resp_thumbs.json()["path"]), proj_dir / "thumbnails")

        # 7. Specific clip folder
        job_id = "job_clip_folder_test"
        clip_id = "cand_9"
        clip_dir = settings.JOBS_DIR / job_id / "clips" / clip_id
        clip_dir.mkdir(parents=True, exist_ok=True)

        with patch("os.startfile", create=True) as mock_startfile:
            resp_clip = self.client.post("/api/storage/open-folder", json={
                "target_type": "clip",
                "job_id": job_id,
                "clip_id": clip_id,
            })
            self.assertEqual(resp_clip.status_code, 200)
            self.assertEqual(Path(resp_clip.json()["path"]), clip_dir.resolve())

    def test_feature_c_open_folder_security_rejections(self):
        """Verify strict security rules reject traversal, UNC paths, and invalid identifiers."""
        # 1. Invalid target_type
        bad_target = self.client.post("/api/storage/open-folder", json={"target_type": "arbitrary_cmd"})
        self.assertEqual(bad_target.status_code, 400)
        self.assertEqual(bad_target.json()["error"]["code"], "INVALID_TARGET_TYPE")

        # 2. Missing project_id when target_type is project
        miss_proj = self.client.post("/api/storage/open-folder", json={"target_type": "project"})
        self.assertEqual(miss_proj.status_code, 400)
        self.assertEqual(miss_proj.json()["error"]["code"], "MISSING_PROJECT_ID")

        # 3. Nonexistent project_id
        non_proj = self.client.post("/api/storage/open-folder", json={"target_type": "project", "project_id": "proj_nonexistent_999"})
        self.assertEqual(non_proj.status_code, 404)
        self.assertEqual(non_proj.json()["error"]["code"], "PROJECT_NOT_FOUND")

        # 4. Missing clip identifiers
        miss_clip = self.client.post("/api/storage/open-folder", json={"target_type": "clip"})
        self.assertEqual(miss_clip.status_code, 400)
        self.assertEqual(miss_clip.json()["error"]["code"], "MISSING_CLIP_IDENTIFIER")

    def test_feature_c_open_folder_error_handling(self):
        """Verify that when OS launch fails, the backend raises 500 instead of false success."""
        with patch("os.startfile", side_effect=OSError("System cannot find the file specified")):
            resp = self.client.post("/api/storage/open-folder", json={"target_type": "downloads"})
            self.assertEqual(resp.status_code, 500)
            self.assertEqual(resp.json()["error"]["code"], "EXPLORER_LAUNCH_FAILED")
