import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from starlette import status
from starlette.testclient import TestClient

from app.config import settings
from app.main import app
from app.storage import create_editor_project, get_editor_project, delete_editor_project, update_editor_project


class TestEditorMediaImportRegression(unittest.TestCase):
    """
    Comprehensive regression test suite for video editor import workflow:
    1. Successful MP4 import.
    2. Successful import of another supported video format (WebM).
    3. Invalid file rejection.
    4. Missing or invalid project ID.
    5. Backend upload failure (storage / size limit).
    6. Large-file streaming without reading entire file into memory (HTTP 206 byte ranges).
    7. Failed-upload temporary-file cleanup.
    8. Correct media metadata and returned media ID.
    9. Project version synchronization and save conflict prevention.
    """

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.ffmpeg = shutil.which("ffmpeg")
        assert cls.ffmpeg, "FFmpeg must be installed for video tests"
        cls.temp_dir = Path(tempfile.mkdtemp(prefix="clipper_import_test_"))

        # Generate valid 1.5s MP4 fixture
        cls.test_mp4_path = cls.temp_dir / "valid_sample.mp4"
        cmd_mp4 = [
            cls.ffmpeg, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=1.5:size=320x240:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=1000:duration=1.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            str(cls.test_mp4_path.resolve()),
        ]
        subprocess.run(cmd_mp4, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        cls.mp4_bytes = cls.test_mp4_path.read_bytes()

        # Generate valid 1.5s WebM fixture
        cls.test_webm_path = cls.temp_dir / "valid_sample.webm"
        cmd_webm = [
            cls.ffmpeg, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=1.5:size=320x240:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=1000:duration=1.5",
            "-c:v", "libvpx-vp9",
            "-c:a", "libopus",
            str(cls.test_webm_path.resolve()),
        ]
        subprocess.run(cmd_webm, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        cls.webm_bytes = cls.test_webm_path.read_bytes()

    @classmethod
    def tearDownClass(cls):
        if cls.temp_dir.exists():
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def setUp(self):
        self.created_projects = []
        self.uploaded_files = []

    def tearDown(self):
        for pid in self.created_projects:
            delete_editor_project(pid)
        for fpath in self.uploaded_files:
            p = Path(fpath)
            if p.exists():
                p.unlink()

    # 1. Successful MP4 import
    def test_01_successful_mp4_import(self):
        proj = create_editor_project(name="MP4 Import Proj", aspect_ratio="9:16")
        pid = proj["project_id"]
        self.created_projects.append(pid)

        resp = self.client.post(
            "/api/editor/media/upload",
            data={"project_id": pid},
            files={"file": ("my_vacation.mp4", io.BytesIO(self.mp4_bytes), "video/mp4")},
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        data = resp.json()
        asset = data["media_asset"]
        self.uploaded_files.append(asset["file_path"])

        self.assertTrue(asset["source_id"].startswith("src_"))
        self.assertEqual(asset["name"], "my_vacation.mp4")
        self.assertEqual(asset["width"], 320)
        self.assertEqual(asset["height"], 240)
        self.assertAlmostEqual(asset["duration_seconds"], 1.5, delta=0.2)
        self.assertTrue(asset["has_audio"])
        self.assertTrue(Path(asset["file_path"]).exists())
        self.assertIn(asset["source_id"], Path(asset["file_path"]).name)

        # Verify updated project version in response and in DB
        self.assertIn("project", data)
        self.assertIsNotNone(data["project"])
        self.assertEqual(data["project"]["version"], 2)
        proj_db = get_editor_project(pid)
        self.assertEqual(proj_db["version"], 2)

    # 2. Successful import of another supported video format (WebM)
    def test_02_successful_webm_import_and_mime_streaming(self):
        proj = create_editor_project(name="WebM Import Proj", aspect_ratio="16:9")
        pid = proj["project_id"]
        self.created_projects.append(pid)

        resp = self.client.post(
            "/api/editor/media/upload",
            data={"project_id": pid},
            files={"file": ("clip.webm", io.BytesIO(self.webm_bytes), "video/webm")},
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        data = resp.json()
        asset = data["media_asset"]
        self.uploaded_files.append(asset["file_path"])

        self.assertEqual(asset["name"], "clip.webm")
        self.assertTrue(Path(asset["file_path"]).name.endswith(".webm"))

        # Verify streaming returns correct video/webm Content-Type
        stream_resp = self.client.get(asset["stream_url"])
        self.assertEqual(stream_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(stream_resp.headers["content-type"], "video/webm")

    # 3. Invalid file rejection
    def test_03_invalid_file_rejection(self):
        resp = self.client.post(
            "/api/editor/media/upload",
            files={"file": ("corrupted.mp4", b"not a real video file", "video/mp4")},
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        err = resp.json()["error"]
        self.assertEqual(err["code"], "INVALID_MEDIA")

        # Empty file rejection
        resp_empty = self.client.post(
            "/api/editor/media/upload",
            files={"file": ("empty.mp4", b"", "video/mp4")},
        )
        self.assertEqual(resp_empty.status_code, status.HTTP_400_BAD_REQUEST)
        err_empty = resp_empty.json()["error"]
        self.assertEqual(err_empty["code"], "EMPTY_FILE")

    # 4. Missing or invalid project ID
    def test_04_missing_or_invalid_project_id(self):
        # Invalid project ID returns 404
        resp_inv = self.client.post(
            "/api/editor/media/upload",
            data={"project_id": "nonexistent_proj_9999"},
            files={"file": ("valid.mp4", io.BytesIO(self.mp4_bytes), "video/mp4")},
        )
        self.assertEqual(resp_inv.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(resp_inv.json()["error"]["code"], "PROJECT_NOT_FOUND")

        # Missing project ID succeeds as standalone asset and can be streamed
        resp_none = self.client.post(
            "/api/editor/media/upload",
            files={"file": ("standalone.mp4", io.BytesIO(self.mp4_bytes), "video/mp4")},
        )
        self.assertEqual(resp_none.status_code, status.HTTP_200_OK)
        asset = resp_none.json()["media_asset"]
        self.uploaded_files.append(asset["file_path"])
        self.assertIsNone(resp_none.json()["project"])

        # Stream without project link must succeed (via disk glob fallback)
        stream_resp = self.client.get(asset["stream_url"])
        self.assertEqual(stream_resp.status_code, status.HTTP_200_OK)

    # 5. Backend upload failure and size limits
    def test_05_upload_size_limit_rejection(self):
        with patch.object(settings, "MAX_UPLOAD_BYTES", 1000):
            with patch.object(settings, "MAX_UPLOAD_MB", 1):
                resp = self.client.post(
                    "/api/editor/media/upload",
                    files={"file": ("oversized.mp4", io.BytesIO(self.mp4_bytes), "video/mp4")},
                )
                self.assertEqual(resp.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
                err = resp.json()["error"]
                self.assertEqual(err["code"], "FILE_TOO_LARGE")

    # 6. Large-file streaming without reading entire file into memory (HTTP 206)
    def test_06_http_206_partial_content_seeking(self):
        resp = self.client.post(
            "/api/editor/media/upload",
            files={"file": ("streamable.mp4", io.BytesIO(self.mp4_bytes), "video/mp4")},
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        asset = resp.json()["media_asset"]
        self.uploaded_files.append(asset["file_path"])
        total_len = len(self.mp4_bytes)

        # Test start-end range: bytes=0-100
        r1 = self.client.get(asset["stream_url"], headers={"Range": "bytes=0-100"})
        self.assertEqual(r1.status_code, status.HTTP_206_PARTIAL_CONTENT)
        self.assertEqual(len(r1.content), 101)
        self.assertEqual(r1.headers["content-range"], f"bytes 0-100/{total_len}")
        self.assertEqual(r1.headers["content-length"], "101")

        # Test open-ended range: bytes=500-
        r2 = self.client.get(asset["stream_url"], headers={"Range": "bytes=500-"})
        self.assertEqual(r2.status_code, status.HTTP_206_PARTIAL_CONTENT)
        self.assertEqual(len(r2.content), total_len - 500)
        self.assertEqual(r2.headers["content-range"], f"bytes 500-{total_len - 1}/{total_len}")

        # Test suffix range: bytes=-200 (last 200 bytes)
        r3 = self.client.get(asset["stream_url"], headers={"Range": "bytes=-200"})
        self.assertEqual(r3.status_code, status.HTTP_206_PARTIAL_CONTENT)
        self.assertEqual(len(r3.content), 200)
        self.assertEqual(r3.headers["content-range"], f"bytes {total_len - 200}-{total_len - 1}/{total_len}")

    # 7. Failed-upload temporary-file cleanup
    def test_07_temp_file_cleanup_on_failure(self):
        # 1. Failure during probe
        self.client.post(
            "/api/editor/media/upload",
            files={"file": ("probe_fail.mp4", b"corrupt bytes", "video/mp4")},
        )
        tmp_files = list(settings.EDITOR_MEDIA_DIR.glob("*.tmp"))
        self.assertEqual(len(tmp_files), 0)

        # 2. Failure during oversized upload
        with patch.object(settings, "MAX_UPLOAD_BYTES", 500):
            self.client.post(
                "/api/editor/media/upload",
                files={"file": ("too_large.mp4", io.BytesIO(self.mp4_bytes), "video/mp4")},
            )
            tmp_files = list(settings.EDITOR_MEDIA_DIR.glob("*.tmp"))
            self.assertEqual(len(tmp_files), 0)

    # 8. Project version synchronization and save conflict prevention
    def test_08_project_version_sync_and_save_success(self):
        proj = create_editor_project(name="Version Sync Proj", aspect_ratio="9:16")
        pid = proj["project_id"]
        self.created_projects.append(pid)
        self.assertEqual(proj["version"], 1)

        # Upload asset
        resp = self.client.post(
            "/api/editor/media/upload",
            data={"project_id": pid},
            files={"file": ("synced.mp4", io.BytesIO(self.mp4_bytes), "video/mp4")},
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        upload_data = resp.json()
        asset = upload_data["media_asset"]
        self.uploaded_files.append(asset["file_path"])

        updated_project = upload_data["project"]
        self.assertIsNotNone(updated_project)
        self.assertEqual(updated_project["version"], 2)

        # Frontend saves with updated version 2 (simulating user saving or adding clip)
        save_resp = self.client.put(
            f"/api/editor/projects/{pid}",
            json={
                "name": "Version Sync Proj Updated",
                "version": updated_project["version"],
                "media_pool": updated_project["media_pool"],
                "clips": [
                    {
                        "clip_id": "clip_test_1",
                        "source_id": asset["source_id"],
                        "track_id": "track_v1",
                        "name": asset["name"],
                        "timeline_start": 0.0,
                        "duration": asset["duration_seconds"],
                        "source_start": 0.0,
                        "source_end": asset["duration_seconds"],
                    }
                ],
            },
        )
        self.assertEqual(save_resp.status_code, status.HTTP_200_OK)
        saved_data = save_resp.json()
        self.assertEqual(saved_data["version"], 3)
        self.assertEqual(len(saved_data["clips"]), 1)


if __name__ == "__main__":
    unittest.main()
