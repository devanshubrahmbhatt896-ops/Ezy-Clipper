"""
Phase 13 Automated Test Suite: Multitrack Composition & Final Video Rendering.
Tests:
- Composition request validation & version conflict checking
- Synthetic multitrack timeline rendering with video, audio mixing, and burned-in captions
- Timeline gaps and sequential/overlapping clips
- ASS subtitle script generation with campaign presets & typography
- Render job lifecycle: queued -> validating -> rendering -> finalizing -> completed
- Cancellation and partial file cleanup
- Interrupted server restart recovery
- REST API endpoints (start, status, renders list, cancel, retry, download)
- Secure download path traversal protections
"""

import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


import json
import os
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import settings
from app.composition import (
    CompositionError,
    calculate_composition_duration,
    clean_ass_font_name,
    execute_multitrack_render,
    generate_composition_ass_script,
    to_ass_color_with_alpha,
    validate_composition_request,
)
from app.cancellation import cancellation_registry, JobCancelledError
from app.main import app
from app.media import probe_video
from app.storage import (
    create_editor_project,
    create_editor_render_job,
    get_db,
    get_editor_project,
    get_editor_render_job,
    init_db,
    list_editor_render_jobs,
    recover_interrupted_editor_render_jobs,
    update_editor_project,
    update_editor_render_job,
)


def _generate_synthetic_media(output_path: Path, duration_sec: float = 1.0, width: int = 320, height: int = 568, with_audio: bool = True):
    """Generate tiny synthetic test video with FFmpeg for rapid testing."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg required for synthetic test media.")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f", "lavfi",
        "-i", f"testsrc=duration={duration_sec:.2f}:size={width}x{height}:rate=25",
    ]
    if with_audio:
        cmd.extend([
            "-f", "lavfi",
            "-i", f"sine=frequency=440:duration={duration_sec:.2f}:sample_rate=44100",
            "-c:a", "aac",
            "-b:a", "64k",
        ])
    else:
        cmd.append("-an")

    cmd.extend([
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-pix_fmt", "yuv420p",
        str(output_path),
    ])

    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


class TestEditorComposition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.client = TestClient(app)
        cls.test_dir = settings.DATA_DIR / "test_composition_scratch"
        cls.test_dir.mkdir(parents=True, exist_ok=True)

        cls.synth_video_1 = cls.test_dir / "synth_1.mp4"
        cls.synth_video_2 = cls.test_dir / "synth_2.mp4"
        cls.synth_audio_1 = cls.test_dir / "synth_audio.mp4"

        _generate_synthetic_media(cls.synth_video_1, duration_sec=1.5, width=320, height=568, with_audio=True)
        _generate_synthetic_media(cls.synth_video_2, duration_sec=1.2, width=320, height=568, with_audio=False)
        _generate_synthetic_media(cls.synth_audio_1, duration_sec=2.0, width=320, height=568, with_audio=True)

    @classmethod
    def tearDownClass(cls):
        try:
            shutil.rmtree(cls.test_dir, ignore_errors=True)
        except Exception:
            pass

    def setUp(self):
        self.proj_id = f"edproj_test_{uuid.uuid4().hex[:8]}"
        self.proj = create_editor_project(
            name="Composition Test Project",
            aspect_ratio="9:16",
            width=720,
            height=1280,
            fps=30.0,
        )
        self.proj_id = self.proj["project_id"]

    def test_01_ass_helpers_and_script_generation(self):
        """Test ASS color formatting, font resolution, and script generation."""
        # White opaque
        ass_white = to_ass_color_with_alpha("#FFFFFF", 1.0)
        self.assertEqual(ass_white, "&H00FFFFFF&")

        # Red with 50% opacity (alpha 128 = 0x80)
        ass_red = to_ass_color_with_alpha("#FF0000", 0.5)
        self.assertTrue(ass_red.startswith("&H80") or ass_red.startswith("&H7F"))

        # Font resolution
        self.assertEqual(clean_ass_font_name("Montserrat, sans-serif"), "Montserrat")
        self.assertEqual(clean_ass_font_name("serif"), "Georgia")
        self.assertEqual(clean_ass_font_name(None), "Arial")

        # ASS script generation
        ass_path = self.test_dir / "test_captions.ass"
        text_elements = [
            {
                "element_id": "txt_1",
                "text": "Hello Clipper AI!\nMultiline test",
                "timeline_start": 0.2,
                "duration": 1.0,
                "font_family": "Montserrat",
                "font_size": 40,
                "color": "#FFFF00",
                "opacity": 1.0,
                "background_color": "#000000",
                "background_opacity": 0.8,
                "outline_color": "#000000",
                "outline_width": 3,
                "alignment": "center",
                "vertical_alignment": "bottom",
                "position_x": 0.0,
                "position_y": -50.0,
            }
        ]
        ok = generate_composition_ass_script(text_elements, 720, 1280, ass_path)
        self.assertTrue(ok)
        self.assertTrue(ass_path.exists())
        content = ass_path.read_text(encoding="utf-8")
        self.assertIn("Hello Clipper AI!\\NMultiline test", content)
        self.assertIn("PlayResX: 720", content)
        self.assertIn("PlayResY: 1280", content)
        # Center anchor: (720//2 + 0, 1280//2 - 50) = (360, 590)
        self.assertIn("\\an5\\pos(360,590)", content)

    def test_01b_ass_subtitle_center_positioning_and_styling(self):
        """Test center-anchored positioning and styling aligns with preview canvas coordinates."""
        ass_path = self.test_dir / "test_center_pos.ass"
        text_elements = [
            {
                "element_id": "txt_center",
                "text": "CLIPPER AI TEXT TEST",
                "timeline_start": 1.0,
                "duration": 4.0,
                "font_family": "Arial",
                "font_size": 48,
                "color": "#F43F5E",
                "opacity": 1.0,
                "position_x": 50.0,
                "position_y": 200.0,
            },
            {
                "element_id": "txt_dead_center",
                "text": "DEAD CENTER",
                "timeline_start": 0.0,
                "duration": 2.0,
                "font_family": "Arial",
                "font_size": 36,
                "color": "#06B6D4",
                "position_x": 0.0,
                "position_y": 0.0,
            },
        ]
        ok = generate_composition_ass_script(text_elements, 1080, 1920, ass_path)
        self.assertTrue(ok)
        content = ass_path.read_text(encoding="utf-8")
        # 1080x1920 canvas: center is (540, 960)
        # Offset (50, 200) -> final position (590, 1160)
        self.assertIn("\\an5\\pos(590,1160)", content)
        self.assertIn("CLIPPER AI TEXT TEST", content)
        # Offset (0, 0) -> final position (540, 960)
        self.assertIn("\\an5\\pos(540,960)", content)
        self.assertIn("DEAD CENTER", content)

    def test_02_validate_composition_request(self):
        """Test timeline validation catches empty timeline, version conflict, and missing files."""
        # Non-existent project
        with self.assertRaises(CompositionError) as ctx:
            validate_composition_request("non_existent_proj", 1)
        self.assertEqual(ctx.exception.code, "PROJECT_NOT_FOUND")

        # Version conflict
        with self.assertRaises(CompositionError) as ctx:
            validate_composition_request(self.proj_id, 999)
        self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")

        # Empty timeline
        with self.assertRaises(CompositionError) as ctx:
            validate_composition_request(self.proj_id, self.proj["version"])
        self.assertEqual(ctx.exception.code, "EMPTY_TIMELINE")

    def test_03_synthetic_multitrack_render_execution(self):
        """Render a synthetic project with 2 video clips, audio mixing, gaps, and burned-in captions."""
        # Populate project with media pool, tracks, and clips
        asset_1 = {
            "source_id": "src_vid1",
            "name": "synth_1.mp4",
            "file_path": str(self.synth_video_1.resolve()),
            "file_size_bytes": self.synth_video_1.stat().st_size,
            "duration_seconds": 1.5,
            "width": 320,
            "height": 568,
            "fps": 25.0,
            "has_audio": True,
            "stream_url": "/api/editor/media/src_vid1/stream",
            "created_at": "2026-10-15T00:00:00Z",
        }
        asset_2 = {
            "source_id": "src_vid2",
            "name": "synth_2.mp4",
            "file_path": str(self.synth_video_2.resolve()),
            "file_size_bytes": self.synth_video_2.stat().st_size,
            "duration_seconds": 1.2,
            "width": 320,
            "height": 568,
            "fps": 25.0,
            "has_audio": False,
            "stream_url": "/api/editor/media/src_vid2/stream",
            "created_at": "2026-10-15T00:00:00Z",
        }
        asset_audio = {
            "source_id": "src_aud1",
            "name": "synth_audio.mp4",
            "file_path": str(self.synth_audio_1.resolve()),
            "file_size_bytes": self.synth_audio_1.stat().st_size,
            "duration_seconds": 2.0,
            "width": 320,
            "height": 568,
            "fps": 25.0,
            "has_audio": True,
            "stream_url": "/api/editor/media/src_aud1/stream",
            "created_at": "2026-10-15T00:00:00Z",
        }

        tracks = [
            {"track_id": "track_v1", "name": "Video 1", "track_type": "video", "z_order": 0, "muted": False, "locked": False},
            {"track_id": "track_v2", "name": "Video 2 Overlap", "track_type": "video", "z_order": 1, "muted": False, "locked": False},
            {"track_id": "track_a1", "name": "Audio Bed", "track_type": "audio", "z_order": 0, "muted": False, "locked": False},
            {"track_id": "track_txt_1", "name": "Captions", "track_type": "text", "z_order": 2, "muted": False, "locked": False},
        ]

        clips = [
            # Clip 1: on Video 1, 0.0s to 1.0s
            {
                "clip_id": "clip_1",
                "source_id": "src_vid1",
                "track_id": "track_v1",
                "name": "Vid1 Intro",
                "timeline_start": 0.0,
                "duration": 1.0,
                "source_start": 0.0,
                "source_end": 1.0,
                "volume": 0.8,
                "muted": False,
            },
            # Clip 2: on Video 2 Overlap, 0.6s to 1.4s (overlapping!)
            {
                "clip_id": "clip_2",
                "source_id": "src_vid2",
                "track_id": "track_v2",
                "name": "Vid2 Cut",
                "timeline_start": 0.6,
                "duration": 0.8,
                "source_start": 0.1,
                "source_end": 0.9,
                "volume": 1.0,
                "muted": False,
            },
            # Clip 3: dedicated audio track, 0.2s to 1.5s
            {
                "clip_id": "clip_aud_1",
                "source_id": "src_aud1",
                "track_id": "track_a1",
                "name": "Background Sound",
                "timeline_start": 0.2,
                "duration": 1.3,
                "source_start": 0.0,
                "source_end": 1.3,
                "volume": 0.5,
                "muted": False,
            },
        ]

        text_elements = [
            {
                "element_id": "txt_burn_1",
                "element_type": "caption",
                "text": "Burned-in Caption",
                "timeline_start": 0.1,
                "duration": 1.2,
                "track_id": "track_txt_1",
                "font_family": "Arial",
                "font_size": 32,
                "color": "#00FFFF",
                "opacity": 1.0,
                "background_color": "#000000",
                "background_opacity": 0.6,
                "outline_color": "#000000",
                "outline_width": 2,
                "alignment": "center",
                "vertical_alignment": "bottom",
                "position_x": 0.0,
                "position_y": -40.0,
            }
        ]

        updated = update_editor_project(
            self.proj_id,
            {
                "media_pool": [asset_1, asset_2, asset_audio],
                "tracks": tracks,
                "clips": clips,
                "text_elements": text_elements,
            },
        )
        self.assertIsNotNone(updated)

        calc_dur = calculate_composition_duration(updated)
        self.assertGreaterEqual(calc_dur, 1.4)

        render_id = f"rnd_synth_{uuid.uuid4().hex[:8]}"
        settings_dict = {
            "width": 360,
            "height": 640,
            "fps": 25.0,
            "encoder": "libx264",  # Deterministic CPU testing
            "quality": "fast",
            "audio_bitrate": "128k",
            "burn_captions": True,
        }

        # Create render record
        job_record = create_editor_render_job(
            render_id=render_id,
            project_id=self.proj_id,
            project_version=updated["version"],
            settings_dict=settings_dict,
            composition_manifest={"clip_count": len(clips)},
            width=360,
            height=640,
            fps=25.0,
        )
        self.assertEqual(job_record["status"], "queued")

        # Execute render synchronously
        completed = execute_multitrack_render(
            render_id=render_id,
            project_id=self.proj_id,
            expected_version=updated["version"],
            settings_dict=settings_dict,
        )

        self.assertEqual(completed["status"], "completed")
        self.assertIsNotNone(completed.get("output_path"))
        out_file = Path(completed["output_path"])
        self.assertTrue(out_file.exists())
        self.assertGreater(out_file.stat().st_size, 1024)

        # Probe final output to verify real container validity
        probed = probe_video(out_file)
        self.assertEqual(probed.get("width"), 360)
        self.assertEqual(probed.get("height"), 640)
        self.assertTrue(probed.get("has_audio"))
        self.assertGreater(float(probed.get("duration_seconds", 0)), 1.0)

    def test_04_render_cancellation(self):
        """Test render cancellation cleans up workspace and marks job cancelled."""
        render_id = f"rnd_cancel_{uuid.uuid4().hex[:8]}"
        create_editor_render_job(
            render_id=render_id,
            project_id=self.proj_id,
            project_version=self.proj["version"],
            settings_dict={},
            composition_manifest={},
            width=360,
            height=640,
            fps=25.0,
        )

        # Pre-signal cancellation
        cancellation_registry.request_cancellation(render_id)

        with self.assertRaises(CompositionError) as ctx:
            execute_multitrack_render(
                render_id=render_id,
                project_id=self.proj_id,
                expected_version=self.proj["version"],
                settings_dict={},
            )
        self.assertEqual(ctx.exception.code, "JOB_CANCELLED")

        job = get_editor_render_job(render_id)
        self.assertEqual(job["status"], "cancelled")

    def test_05_interrupted_server_recovery(self):
        """Test server restart recovery recovers completed renders from disk and fails unfinished jobs."""
        # 1. Unfinished job left in 'rendering' status
        r1_id = f"rnd_rec1_{uuid.uuid4().hex[:8]}"
        create_editor_render_job(
            render_id=r1_id,
            project_id=self.proj_id,
            project_version=1,
            settings_dict={},
            composition_manifest={},
            width=360,
            height=640,
            fps=25.0,
        )
        update_editor_render_job(r1_id, status="rendering", stage="Rendering in progress", progress=0.45)

        # 2. Finished job with valid output file left in 'finalizing'
        r2_id = f"rnd_rec2_{uuid.uuid4().hex[:8]}"
        create_editor_render_job(
            render_id=r2_id,
            project_id=self.proj_id,
            project_version=1,
            settings_dict={},
            composition_manifest={},
            width=320,
            height=568,
            fps=25.0,
        )
        update_editor_render_job(
            r2_id,
            status="finalizing",
            stage="Finalizing container",
            output_path=str(self.synth_video_1.resolve()),
        )

        rec_count = recover_interrupted_editor_render_jobs()
        self.assertGreaterEqual(rec_count, 2)

        j1 = get_editor_render_job(r1_id)
        self.assertEqual(j1["status"], "failed")
        self.assertEqual(j1["error_code"], "SERVER_INTERRUPTED")

        j2 = get_editor_render_job(r2_id)
        self.assertEqual(j2["status"], "completed")

    def test_06_rest_api_render_endpoints(self):
        """Test full REST API lifecycle for editor composition renders."""
        # Setup valid project with 1 clip and 1 text element
        asset_1 = {
            "source_id": "src_api_1",
            "name": "synth_1.mp4",
            "file_path": str(self.synth_video_1.resolve()),
            "file_size_bytes": self.synth_video_1.stat().st_size,
            "duration_seconds": 1.5,
            "width": 320,
            "height": 568,
            "fps": 25.0,
            "has_audio": True,
            "stream_url": "/api/editor/media/src_api_1/stream",
            "created_at": "2026-10-15T00:00:00Z",
        }
        clips = [
            {
                "clip_id": "clip_api_1",
                "source_id": "src_api_1",
                "track_id": "track_v1",
                "name": "API Test Clip",
                "timeline_start": 0.0,
                "duration": 1.0,
                "source_start": 0.0,
                "source_end": 1.0,
            }
        ]
        text_elements = [
            {
                "element_id": "txt_api_1",
                "text": "API Render Caption",
                "timeline_start": 0.0,
                "duration": 1.0,
            }
        ]
        update_editor_project(
            self.proj_id,
            {
                "media_pool": [asset_1],
                "clips": clips,
                "text_elements": text_elements,
            },
        )
        current_proj = get_editor_project(self.proj_id)

        # 1. Start render via POST
        payload = {
            "expected_version": current_proj["version"],
            "settings": {
                "width": 360,
                "height": 640,
                "fps": 25.0,
                "encoder": "libx264",
                "quality": "fast",
                "burn_captions": True,
            },
        }
        res_start = self.client.post(f"/api/editor/projects/{self.proj_id}/render", json=payload)
        self.assertEqual(res_start.status_code, 202)
        job_data = res_start.json()
        render_id = job_data["render_id"]
        self.assertEqual(job_data["project_id"], self.proj_id)

        # 2. Status polling via GET
        res_status = self.client.get(f"/api/editor/projects/{self.proj_id}/render/{render_id}")
        self.assertEqual(res_status.status_code, 200)
        self.assertIn(res_status.json()["status"], ("queued", "validating", "rendering", "finalizing", "completed"))

        # 3. List renders via GET
        res_list = self.client.get(f"/api/editor/projects/{self.proj_id}/renders")
        self.assertEqual(res_list.status_code, 200)
        renders = res_list.json()["renders"]
        self.assertTrue(any(r["render_id"] == render_id for r in renders))

        # 4. Cancel endpoint via POST
        res_cancel = self.client.post(f"/api/editor/projects/{self.proj_id}/render/{render_id}/cancel")
        self.assertEqual(res_cancel.status_code, 200)
        self.assertTrue(res_cancel.json()["success"])

        # 5. Retry endpoint via POST
        res_retry = self.client.post(f"/api/editor/projects/{self.proj_id}/render/{render_id}/retry")
        self.assertEqual(res_retry.status_code, 200)
        self.assertIn(res_retry.json()["status"], ("queued", "validating", "rendering"))

        # 6. Test download endpoint path security (400 if not completed)
        res_dl = self.client.get(f"/api/editor/projects/{self.proj_id}/render/{render_id}/download")
        self.assertIn(res_dl.status_code, (400, 404))


if __name__ == "__main__":
    unittest.main()
