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
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import status
from fastapi.testclient import TestClient

from app.config import settings
from app.editor import (
    EditorError,
    calculate_source_time,
    duplicate_clip,
    move_clip,
    split_clip,
    trim_clip,
    validate_editor_media_path,
)
from app.main import app
from app.schemas import (
    EditorClip,
    EditorCrop,
    EditorMediaAsset,
    EditorProjectCreateRequest,
    EditorProjectModel,
    EditorProjectUpdateRequest,
    EditorTrack,
    EditorTransform,
)
from app.storage import (
    create_editor_project,
    create_job,
    delete_editor_project,
    get_db,
    get_editor_project,
    init_db,
    list_editor_projects,
    update_editor_project,
)


class TestEditorFoundation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.client = TestClient(app)

    def setUp(self):
        self.test_projects = []
        self.test_jobs = []

    def tearDown(self):
        for pid in self.test_projects:
            try:
                delete_editor_project(pid)
            except Exception:
                pass
        for jid in self.test_jobs:
            try:
                with get_db() as conn:
                    conn.execute("DELETE FROM jobs WHERE job_id = ?", (jid,))
            except Exception:
                pass

    # -----------------------------------------------------------------------
    # 1. Project CRUD & Persistence
    # -----------------------------------------------------------------------
    def test_01_create_and_reopen_editor_project(self):
        proj = create_editor_project(
            name="Test Action Reel",
            aspect_ratio="9:16",
            width=1080,
            height=1920,
            fps=30.0,
        )
        self.test_projects.append(proj["project_id"])

        self.assertTrue(proj["project_id"].startswith("edproj_"))
        self.assertEqual(proj["name"], "Test Action Reel")
        self.assertEqual(proj["aspect_ratio"], "9:16")
        self.assertEqual(proj["width"], 1080)
        self.assertEqual(proj["height"], 1920)
        self.assertEqual(proj["version"], 1)
        self.assertTrue(isinstance(proj["tracks"], list))
        self.assertGreaterEqual(len(proj["tracks"]), 2)

        # Reopen from SQLite
        reopened = get_editor_project(proj["project_id"])
        self.assertIsNotNone(reopened)
        self.assertEqual(reopened["name"], "Test Action Reel")

        # Verify project.json sync file on disk
        proj_dir = settings.DATA_DIR / "editor_projects" / proj["project_id"]
        json_file = proj_dir / "project.json"
        self.assertTrue(json_file.exists())
        with open(json_file, "r", encoding="utf-8") as f:
            disk_data = json.load(f)
        self.assertEqual(disk_data["project_id"], proj["project_id"])

    def test_02_update_and_optimistic_concurrency_protection(self):
        proj = create_editor_project(name="Concurrency Test")
        self.test_projects.append(proj["project_id"])
        pid = proj["project_id"]
        initial_version = proj["version"]

        # Valid update with matching version
        updated = update_editor_project(pid, {"name": "Concurrency Test Updated"}, expected_version=initial_version)
        self.assertIsNotNone(updated)
        self.assertEqual(updated["name"], "Concurrency Test Updated")
        self.assertEqual(updated["version"], initial_version + 1)

        # Stale update with old version must raise ValueError
        with self.assertRaises(ValueError) as ctx:
            update_editor_project(pid, {"name": "Stale Overwrite"}, expected_version=initial_version)
        self.assertIn("CONCURRENCY_CONFLICT", str(ctx.exception))

    def test_03_delete_editor_project_preserves_shared_media(self):
        proj = create_editor_project(name="Project To Delete")
        pid = proj["project_id"]
        proj_dir = settings.DATA_DIR / "editor_projects" / pid
        self.assertTrue(proj_dir.exists())

        # Create dummy shared media file
        settings.EDITOR_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        shared_file = settings.EDITOR_MEDIA_DIR / f"shared_media_{uuid.uuid4().hex[:8]}.mp4"
        shared_file.write_bytes(b"dummy video content")

        # Delete project
        success = delete_editor_project(pid)
        self.assertTrue(success)
        self.assertIsNone(get_editor_project(pid))
        self.assertFalse(proj_dir.exists())

        # Shared media file must remain untouched
        self.assertTrue(shared_file.exists())
        shared_file.unlink()

    # -----------------------------------------------------------------------
    # 2. Schema Validation
    # -----------------------------------------------------------------------
    def test_04_schema_validation_invariants(self):
        # Valid clip
        clip = EditorClip(
            clip_id="clip_1",
            source_id="src_1",
            track_id="track_v1",
            name="Clip 1",
            timeline_start=0.0,
            duration=5.0,
            source_start=0.0,
            source_end=5.0,
            transform=EditorTransform(
                scale=1.5,
                position_x=10.0,
                position_y=-20.0,
                rotation=45.0,
                opacity=0.8,
                crop=EditorCrop(left=0.1, top=0.1, right=0.1, bottom=0.1),
            ),
        )
        self.assertEqual(clip.duration, 5.0)
        self.assertEqual(clip.transform.scale, 1.5)

        # Negative timeline start must fail
        with self.assertRaises(Exception):
            EditorClip(
                clip_id="clip_bad",
                source_id="src_1",
                track_id="track_v1",
                name="Bad Clip",
                timeline_start=-2.0,
                duration=5.0,
                source_start=0.0,
                source_end=5.0,
            )

        # Zero or negative duration must fail
        with self.assertRaises(Exception):
            EditorClip(
                clip_id="clip_bad",
                source_id="src_1",
                track_id="track_v1",
                name="Bad Clip",
                timeline_start=0.0,
                duration=0.0,
                source_start=0.0,
                source_end=0.0,
            )

        # Scale out of bounds (<0.05 or >10.0) must fail
        with self.assertRaises(Exception):
            EditorTransform(scale=0.01)
        with self.assertRaises(Exception):
            EditorTransform(scale=25.0)

    # -----------------------------------------------------------------------
    # 3. Core Editing Operations: Split, Trim, Move, Duplicate
    # -----------------------------------------------------------------------
    def test_05_split_clip_boundary_invariants(self):
        orig_clip = {
            "clip_id": "clip_orig",
            "source_id": "src_vid",
            "track_id": "track_v1",
            "name": "Action Shot",
            "timeline_start": 10.0,
            "duration": 20.0,
            "source_start": 5.0,
            "source_end": 25.0,
        }

        # Split at playhead = 18.0s
        clip_a, clip_b = split_clip(orig_clip, playhead_seconds=18.0)

        # Clip A assertions
        self.assertEqual(clip_a["timeline_start"], 10.0)
        self.assertEqual(clip_a["duration"], 8.0)
        self.assertEqual(clip_a["source_start"], 5.0)
        self.assertEqual(clip_a["source_end"], 13.0)

        # Clip B assertions
        self.assertEqual(clip_b["timeline_start"], 18.0)
        self.assertEqual(clip_b["duration"], 12.0)
        self.assertEqual(clip_b["source_start"], 13.0)
        self.assertEqual(clip_b["source_end"], 25.0)

        # Invariant checks: zero gap, zero overlap, total duration preserved
        self.assertEqual(clip_a["source_end"], clip_b["source_start"])
        self.assertAlmostEqual(clip_a["duration"] + clip_b["duration"], orig_clip["duration"], places=4)
        self.assertEqual(clip_b["clip_id"] != clip_a["clip_id"], True)

        # Boundary condition: split too close to start or end must raise EditorError
        with self.assertRaises(EditorError):
            split_clip(orig_clip, playhead_seconds=10.02)
        with self.assertRaises(EditorError):
            split_clip(orig_clip, playhead_seconds=29.98)

    def test_06_trim_clip_invariants(self):
        clip = {
            "clip_id": "clip_1",
            "source_id": "src_1",
            "timeline_start": 10.0,
            "duration": 15.0,
            "source_start": 0.0,
            "source_end": 15.0,
        }

        # Trim in-point: start 3 seconds later
        trimmed_in = trim_clip(clip, new_source_start=3.0, asset_duration=30.0)
        self.assertEqual(trimmed_in["source_start"], 3.0)
        self.assertEqual(trimmed_in["source_end"], 15.0)
        self.assertEqual(trimmed_in["duration"], 12.0)
        self.assertEqual(trimmed_in["timeline_start"], 13.0)

        # Trim out-point: end at 10.0 seconds
        trimmed_out = trim_clip(trimmed_in, new_source_end=10.0, asset_duration=30.0)
        self.assertEqual(trimmed_out["source_start"], 3.0)
        self.assertEqual(trimmed_out["source_end"], 10.0)
        self.assertEqual(trimmed_out["duration"], 7.0)
        self.assertEqual(trimmed_out["timeline_start"], 13.0)

        # Trim beyond asset duration must fail
        with self.assertRaises(EditorError):
            trim_clip(clip, new_source_end=35.0, asset_duration=30.0)

        # Trim resulting in negative duration must fail
        with self.assertRaises(EditorError):
            trim_clip(clip, new_source_start=15.0, new_source_end=10.0, asset_duration=30.0)

    def test_07_move_and_duplicate_clip(self):
        clip = {
            "clip_id": "clip_move",
            "source_id": "src_1",
            "track_id": "track_v1",
            "timeline_start": 5.0,
            "duration": 10.0,
            "source_start": 0.0,
            "source_end": 10.0,
        }

        moved = move_clip(clip, new_timeline_start=12.5, new_track_id="track_v2")
        self.assertEqual(moved["timeline_start"], 12.5)
        self.assertEqual(moved["track_id"], "track_v2")

        with self.assertRaises(EditorError):
            move_clip(clip, new_timeline_start=-5.0)

        # Duplicate
        dup = duplicate_clip(clip, offset_seconds=2.0)
        self.assertNotEqual(dup["clip_id"], clip["clip_id"])
        self.assertEqual(dup["timeline_start"], 17.0)  # 5.0 + 10.0 + 2.0

    def test_08_calculate_source_time_mapping(self):
        clip = {
            "timeline_start": 10.0,
            "duration": 15.0,
            "source_start": 20.0,
            "source_end": 35.0,
        }
        # source_time = source_start + (playhead - timeline_start)
        # At playhead = 10.0s -> source = 20.0s
        self.assertEqual(calculate_source_time(clip, 10.0), 20.0)
        # At playhead = 15.0s -> source = 25.0s
        self.assertEqual(calculate_source_time(clip, 15.0), 25.0)
        # At playhead = 24.9s -> source = 34.9s
        self.assertEqual(calculate_source_time(clip, 24.9), 34.9)
        # At playhead outside interval -> None
        self.assertIsNone(calculate_source_time(clip, 5.0))
        self.assertIsNone(calculate_source_time(clip, 25.0))

    # -----------------------------------------------------------------------
    # 4. Security & Path Traversal Prevention
    # -----------------------------------------------------------------------
    def test_09_path_validation_and_traversal_rejection(self):
        # Valid path inside DATA_DIR
        valid_file = settings.DATA_DIR / "sample.mp4"
        resolved = validate_editor_media_path(valid_file)
        self.assertEqual(resolved, valid_file.resolve())

        # Path traversal attempting to escape root
        with self.assertRaises(EditorError) as ctx:
            validate_editor_media_path("C:\\Windows\\System32\\cmd.exe")
        self.assertEqual(ctx.exception.code, "UNAUTHORIZED_PATH")

        # Relative traversal
        with self.assertRaises(EditorError) as ctx:
            validate_editor_media_path("../../secret.txt")
        self.assertEqual(ctx.exception.code, "UNAUTHORIZED_PATH")

    # -----------------------------------------------------------------------
    # 5. Missing Media Detection
    # -----------------------------------------------------------------------
    def test_10_missing_media_runtime_detection(self):
        non_existent_file = settings.DATA_DIR / "missing_file_xyz123.mp4"
        media_pool = [
            {
                "source_id": "src_missing",
                "name": "Missing Asset",
                "file_path": str(non_existent_file.resolve()),
                "file_size_bytes": 1000,
                "duration_seconds": 10.0,
                "width": 1080,
                "height": 1920,
                "fps": 30.0,
                "stream_url": "/api/editor/media/src_missing/stream",
                "exists": True,
            }
        ]
        proj = create_editor_project(name="Missing Media Test", media_pool=media_pool)
        self.test_projects.append(proj["project_id"])

        # Fetching project must check disk and flag exists=False without crashing
        fetched = get_editor_project(proj["project_id"])
        self.assertIsNotNone(fetched)
        self.assertEqual(len(fetched["media_pool"]), 1)
        self.assertFalse(fetched["media_pool"][0]["exists"])

    # -----------------------------------------------------------------------
    # 6. AI Clip Import Without Duplicate File Copy
    # -----------------------------------------------------------------------
    @patch("app.render.render_candidate_clip")
    def test_11_ai_clip_import_without_duplication(self, mock_render):

        # Setup dummy job and rendered clip file
        job_id = f"job_test_ai_{uuid.uuid4().hex[:8]}"
        self.test_jobs.append(job_id)
        clip_id = "cand_01"
        job_dir = settings.DATA_DIR / "jobs" / job_id / "clips"
        job_dir.mkdir(parents=True, exist_ok=True)
        rendered_clip = job_dir / f"{clip_id}.mp4"
        rendered_clip.write_bytes(b"dummy rendered mp4")

        mock_render.return_value = {
            "candidate_id": clip_id,
            "file_path": rendered_clip,
            "cached": True,
        }

        # Create dummy job in db
        create_job(
            job_id=job_id,
            original_filename="sample_podcast.mp4",
            safe_filename="sample_podcast.mp4",
            source_path=rendered_clip,
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
        )

        with patch("app.editor.probe_video", return_value={"duration_seconds": 28.5, "width": 1080, "height": 1920, "fps": 30.0, "has_audio": True, "video_codec": "h264"}):
            resp = self.client.post(
                "/api/editor/media/import-clip",
                json={"job_id": job_id, "clip_id": clip_id, "add_to_timeline": True},
            )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        data = resp.json()
        self.test_projects.append(data["project"]["project_id"])

        # Verify asset points directly to the existing rendered file (NO DUPLICATE)
        asset = data["media_asset"]
        self.assertEqual(asset["file_path"], str(rendered_clip.resolve()))
        self.assertTrue(asset["is_ai_generated"])
        self.assertEqual(asset["origin_job_id"], job_id)
        self.assertEqual(asset["origin_clip_id"], clip_id)

        # Verify clip was placed on timeline with valid bounds
        clip = data["clip"]
        self.assertIsNotNone(clip)
        self.assertEqual(clip["duration"], 28.5)
        self.assertEqual(clip["source_end"], 28.5)

        # Cleanup dummy job
        shutil.rmtree(settings.DATA_DIR / "jobs" / job_id, ignore_errors=True)

    # -----------------------------------------------------------------------
    # 7. Media Upload & Bounded Streaming Test
    # -----------------------------------------------------------------------
    @patch("app.editor.probe_video")
    def test_12_upload_media_streaming_and_cleanup_on_error(self, mock_probe):
        mock_probe.return_value = {
            "duration_seconds": 15.0,
            "width": 1920,
            "height": 1080,
            "fps": 30.0,
            "has_audio": True,
            "video_codec": "h264",
        }

        # Upload valid stream
        file_content = b"fake video bytes" * 1024
        resp = self.client.post(
            "/api/editor/media/upload",
            files={"file": ("my_vacation.mp4", file_content, "video/mp4")},
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        data = resp.json()
        uploaded_path = Path(data["media_asset"]["file_path"])
        self.assertTrue(uploaded_path.exists())
        uploaded_path.unlink()

        # Simulate probe failure -> verifies temp file cleanup
        mock_probe.side_effect = RuntimeError("Corrupted video header")
        resp_err = self.client.post(
            "/api/editor/media/upload",
            files={"file": ("corrupted.mp4", b"corrupted header data", "video/mp4")},
        )
        self.assertEqual(resp_err.status_code, status.HTTP_400_BAD_REQUEST)
        # Ensure no orphan .tmp files remain in editor_media
        tmp_files = list(settings.EDITOR_MEDIA_DIR.glob("*.tmp"))
        self.assertEqual(len(tmp_files), 0)

    # -----------------------------------------------------------------------
    # 8. Media Streaming & HTTP 206 Byte Ranges
    # -----------------------------------------------------------------------
    def test_13_media_stream_http_206_range_support(self):
        settings.EDITOR_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        test_file = settings.EDITOR_MEDIA_DIR / "stream_test_video.mp4"
        dummy_content = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ" * 100  # 3600 bytes
        test_file.write_bytes(dummy_content)

        # Register in a test project
        source_id = "src_range_test"
        media_pool = [
            {
                "source_id": source_id,
                "name": "Range Test",
                "file_path": str(test_file.resolve()),
                "file_size_bytes": len(dummy_content),
                "duration_seconds": 10.0,
                "width": 1080,
                "height": 1920,
                "fps": 30.0,
                "stream_url": f"/api/editor/media/{source_id}/stream",
                "exists": True,
            }
        ]
        proj = create_editor_project(name="Stream Range Project", media_pool=media_pool)
        self.test_projects.append(proj["project_id"])

        # Request partial byte range
        resp = self.client.get(
            f"/api/editor/media/{source_id}/stream",
            headers={"Range": "bytes=0-99"},
        )
        self.assertEqual(resp.status_code, status.HTTP_206_PARTIAL_CONTENT)
        self.assertEqual(len(resp.content), 100)
        self.assertEqual(resp.content, dummy_content[0:100])
        self.assertIn("bytes 0-99/3600", resp.headers.get("content-range", ""))

        test_file.unlink()


if __name__ == "__main__":
    unittest.main()
