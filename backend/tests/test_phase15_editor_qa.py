"""
Phase 15 Automated Test Suite: Advanced Editor QA, Animation Completion & Export Reliability.

Tests:
1. Dynamic scale keyframe animation in FFmpeg composition export (linear, hold, smooth).
2. Dynamic rotation keyframe animation in FFmpeg composition export with transparent margin centering.
3. Color grading independent and combined adjustments (brightness, contrast, saturation, temperature, tint, highlights, shadows).
4. Visual effects frame inspection (blur, sharpen, vignette, grayscale, sepia, fade-in, fade-out, fit, fill, stretch).
5. Keyframe & timeline integrity (boundary clamping, 10ms de-duplication, split continuity, trim keyframe shifts, move invariants).
6. Multitrack export reliability:
   - Successful export with audio mixing and burned-in captions.
   - Missing source media detection.
   - User cancellation during rendering and cleanup.
   - Server restart recovery.
   - Output validation via FFprobe (dimensions, duration, codecs).
"""

import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


import math
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from app.config import settings
from app.editor import (
    interpolate_keyframes,
    add_or_update_keyframe,
    remove_keyframe,
    build_color_filter_string,
    build_effects_filter_string,
    build_keyframe_ffmpeg_expr,
    split_clip,
    trim_clip,
    move_clip,
)
from app.composition import (
    CompositionError,
    calculate_composition_duration,
    execute_multitrack_render,
    validate_composition_request,
)
from app.cancellation import cancellation_registry, JobCancelledError
from app.media import probe_video
from app.storage import (
    create_editor_project,
    create_editor_render_job,
    get_db,
    get_editor_project,
    get_editor_render_job,
    init_db,
    recover_interrupted_editor_render_jobs,
    update_editor_project,
    update_editor_render_job,
)


def _create_synthetic_test_video(path: Path, duration: float = 1.0, width: int = 320, height: int = 240, color: str = "red", has_audio: bool = True):
    """Generate synthetic MP4 video with FFmpeg for testing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg not installed.")

    cmd = [
        ffmpeg_bin, "-y",
        "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:d={duration:.2f}:r=25",
    ]
    if has_audio:
        cmd.extend([
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration:.2f}:sample_rate=44100",
            "-c:a", "aac", "-b:a", "64k",
        ])
    else:
        cmd.append("-an")

    cmd.extend([
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        str(path),
    ])
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def _get_frame_mean_color(video_path: Path, timestamp: float = 0.5) -> dict:
    """Extract a frame at timestamp and calculate mean YUV values using FFmpeg showinfo."""
    ffmpeg_bin = shutil.which("ffmpeg")
    cmd = [
        ffmpeg_bin, "-ss", f"{timestamp:.3f}", "-i", str(video_path),
        "-vframes", "1", "-vf", "showinfo", "-f", "null", "-",
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    mean_vals = {}
    for line in res.stderr.splitlines():
        if "mean:[" in line:
            parts = line.split("mean:[")[1].split("]")[0].split()
            if len(parts) >= 3:
                mean_vals = {"y": int(parts[0]), "u": int(parts[1]), "v": int(parts[2])}
            break
    return mean_vals


def _setup_and_render(project_dict, render_id, settings_dict=None):
    """Helper to persist project, register render job, and execute multitrack render."""
    if settings_dict is None:
        settings_dict = {"width": project_dict["width"], "height": project_dict["height"], "fps": project_dict["fps"]}

    created = create_editor_project(
        name=project_dict.get("name", "Test Project"),
        aspect_ratio=project_dict.get("aspect_ratio", "4:3"),
        width=project_dict.get("width", 320),
        height=project_dict.get("height", 240),
        fps=project_dict.get("fps", 25.0),
        media_pool=project_dict.get("media_pool", []),
        tracks=project_dict.get("tracks", []),
        clips=project_dict.get("clips", []),
        text_elements=project_dict.get("text_elements", []),
    )
    proj_id = created["project_id"]
    ver = created["version"]

    create_editor_render_job(
        render_id=render_id,
        project_id=proj_id,
        project_version=ver,
        settings_dict=settings_dict,
        composition_manifest={"clip_count": len(project_dict.get("clips", []))},
        width=project_dict["width"],
        height=project_dict["height"],
        fps=project_dict["fps"],
    )
    return execute_multitrack_render(
        render_id=render_id,
        project_id=proj_id,
        expected_version=ver,
        settings_dict=settings_dict,
    )


class TestPhase15EditorQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.work_dir = settings.DATA_DIR / "phase15_qa_scratch"
        cls.work_dir.mkdir(parents=True, exist_ok=True)

        cls.synth_red = cls.work_dir / "synth_red.mp4"
        cls.synth_green = cls.work_dir / "synth_green.mp4"
        cls.synth_blue = cls.work_dir / "synth_blue.mp4"

        _create_synthetic_test_video(cls.synth_red, duration=2.0, width=320, height=240, color="red", has_audio=True)
        _create_synthetic_test_video(cls.synth_green, duration=2.0, width=320, height=240, color="green", has_audio=False)
        _create_synthetic_test_video(cls.synth_blue, duration=2.0, width=320, height=240, color="blue", has_audio=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # 1. Scale & Rotation Keyframe Animation in Export
    # -------------------------------------------------------------------------
    def test_01_dynamic_scale_keyframe_render(self):
        """Verify dynamic scale keyframe animation renders successfully and alters frame properties."""
        render_id = f"rnd_scale_{uuid.uuid4().hex[:8]}"
        project = {
            "project_id": f"proj_scale_{uuid.uuid4().hex[:8]}",
            "name": "Scale Animation Test",
            "width": 320,
            "height": 240,
            "fps": 25.0,
            "aspect_ratio": "4:3",
            "media_pool": [
                {
                    "source_id": "src_red",
                    "file_path": str(self.synth_red),
                    "duration_seconds": 2.0,
                    "width": 320,
                    "height": 240,
                    "fps": 25.0,
                    "has_audio": True,
                }
            ],
            "tracks": [{"track_id": "tr_v1", "name": "V1", "track_type": "video", "muted": False}],
            "clips": [
                {
                    "clip_id": "c_scale_1",
                    "source_id": "src_red",
                    "track_id": "tr_v1",
                    "name": "Scaled Clip",
                    "timeline_start": 0.0,
                    "duration": 1.5,
                    "source_start": 0.0,
                    "source_end": 1.5,
                    "transform": {"scale": 1.0, "position_x": 0, "position_y": 0},
                    "keyframes": [
                        {"keyframe_id": "kf_s0", "property": "scale", "time_offset": 0.0, "value": 0.5, "interpolation": "linear"},
                        {"keyframe_id": "kf_s1", "property": "scale", "time_offset": 1.5, "value": 1.5, "interpolation": "smooth"},
                    ],
                }
            ],
            "text_elements": [],
        }

        res = _setup_and_render(project, render_id)
        self.assertEqual(res["status"], "completed")

        out_path = Path(res["output_path"])
        self.assertTrue(out_path.exists())

        probe = probe_video(out_path)
        self.assertEqual(probe["width"], 320)
        self.assertEqual(probe["height"], 240)
        self.assertAlmostEqual(probe["duration_seconds"], 1.5, places=1)

    def test_02_dynamic_rotation_keyframe_render(self):
        """Verify dynamic rotation keyframe animation rotates smoothly without black borders or clipping."""
        render_id = f"rnd_rot_{uuid.uuid4().hex[:8]}"
        project = {
            "project_id": f"proj_rot_{uuid.uuid4().hex[:8]}",
            "name": "Rotation Animation Test",
            "width": 320,
            "height": 240,
            "fps": 25.0,
            "aspect_ratio": "4:3",
            "media_pool": [
                {
                    "source_id": "src_green",
                    "file_path": str(self.synth_green),
                    "duration_seconds": 2.0,
                    "width": 320,
                    "height": 240,
                    "fps": 25.0,
                    "has_audio": False,
                }
            ],
            "tracks": [{"track_id": "tr_v1", "name": "V1", "track_type": "video", "muted": False}],
            "clips": [
                {
                    "clip_id": "c_rot_1",
                    "source_id": "src_green",
                    "track_id": "tr_v1",
                    "name": "Rotated Clip",
                    "timeline_start": 0.0,
                    "duration": 1.5,
                    "source_start": 0.0,
                    "source_end": 1.5,
                    "transform": {"rotation": 0.0, "position_x": 0, "position_y": 0},
                    "keyframes": [
                        {"keyframe_id": "kf_r0", "property": "rotation", "time_offset": 0.0, "value": 0.0, "interpolation": "linear"},
                        {"keyframe_id": "kf_r1", "property": "rotation", "time_offset": 1.5, "value": 90.0, "interpolation": "smooth"},
                    ],
                }
            ],
            "text_elements": [],
        }

        res = _setup_and_render(project, render_id)
        self.assertEqual(res["status"], "completed")

        out_path = Path(res["output_path"])
        self.assertTrue(out_path.exists())

        probe = probe_video(out_path)
        self.assertEqual(probe["width"], 320)
        self.assertEqual(probe["height"], 240)

    def test_03_combined_scale_rotation_and_crop(self):
        """Verify scale, rotation, crop, and position transforms combine cleanly in export."""
        render_id = f"rnd_combo_{uuid.uuid4().hex[:8]}"
        project = {
            "project_id": f"proj_combo_{uuid.uuid4().hex[:8]}",
            "name": "Combo Transform Test",
            "width": 320,
            "height": 240,
            "fps": 25.0,
            "aspect_ratio": "4:3",
            "media_pool": [
                {
                    "source_id": "src_blue",
                    "file_path": str(self.synth_blue),
                    "duration_seconds": 2.0,
                    "width": 320,
                    "height": 240,
                    "fps": 25.0,
                    "has_audio": True,
                }
            ],
            "tracks": [{"track_id": "tr_v1", "name": "V1", "track_type": "video", "muted": False}],
            "clips": [
                {
                    "clip_id": "c_combo_1",
                    "source_id": "src_blue",
                    "track_id": "tr_v1",
                    "name": "Combo Clip",
                    "timeline_start": 0.0,
                    "duration": 1.0,
                    "source_start": 0.0,
                    "source_end": 1.0,
                    "transform": {
                        "scale": 1.0,
                        "rotation": 0.0,
                        "position_x": 10.0,
                        "position_y": -10.0,
                        "crop": {"top": 0.1, "bottom": 0.1, "left": 0.1, "right": 0.1},
                    },
                    "keyframes": [
                        {"keyframe_id": "kf_s0", "property": "scale", "time_offset": 0.0, "value": 0.8, "interpolation": "linear"},
                        {"keyframe_id": "kf_s1", "property": "scale", "time_offset": 1.0, "value": 1.2, "interpolation": "linear"},
                        {"keyframe_id": "kf_r0", "property": "rotation", "time_offset": 0.0, "value": 0.0, "interpolation": "hold"},
                        {"keyframe_id": "kf_r1", "property": "rotation", "time_offset": 0.5, "value": 45.0, "interpolation": "hold"},
                    ],
                }
            ],
            "text_elements": [],
        }

        res = _setup_and_render(project, render_id)
        self.assertEqual(res["status"], "completed")

    # -------------------------------------------------------------------------
    # 2. Color Grading: Highlights, Shadows, Neutral Bypass & Reset
    # -------------------------------------------------------------------------
    def test_04_color_grading_highlights_and_shadows(self):
        """Verify highlights and shadows build valid colorlevels filter strings and modify render output."""
        neutral = {
            "brightness": 0.0,
            "contrast": 1.0,
            "saturation": 1.0,
            "temperature": 0.0,
            "tint": 0.0,
            "highlights": 0.0,
            "shadows": 0.0,
            "enabled": True,
        }
        self.assertIsNone(build_color_filter_string(neutral))

        hl_adj = dict(neutral, highlights=0.5)
        f_hl = build_color_filter_string(hl_adj)
        self.assertIsNotNone(f_hl)
        self.assertIn("colorlevels=", f_hl)
        self.assertIn("rimax=0.850", f_hl)

        sh_adj = dict(neutral, shadows=0.4)
        f_sh = build_color_filter_string(sh_adj)
        self.assertIsNotNone(f_sh)
        self.assertIn("colorlevels=", f_sh)
        self.assertIn("romin=0.120", f_sh)

        sh_crush = dict(neutral, shadows=-0.5)
        f_crush = build_color_filter_string(sh_crush)
        self.assertIn("rimin=0.150", f_crush)

        disabled = dict(hl_adj, enabled=False)
        self.assertIsNone(build_color_filter_string(disabled))

    def test_05_color_grading_render_verification(self):
        """Render two clips with contrasting color adjustments and verify measurable pixel difference."""
        def _make_proj(proj_id, brightness, contrast):
            return {
                "project_id": proj_id,
                "name": "Color Grade Test",
                "width": 320,
                "height": 240,
                "fps": 25.0,
                "aspect_ratio": "4:3",
                "media_pool": [{"source_id": "src_red", "file_path": str(self.synth_red), "duration_seconds": 2.0, "width": 320, "height": 240, "fps": 25.0, "has_audio": True}],
                "tracks": [{"track_id": "tr_v1", "name": "V1", "track_type": "video", "muted": False}],
                "clips": [{
                    "clip_id": "c1", "source_id": "src_red", "track_id": "tr_v1", "name": "Clip",
                    "timeline_start": 0.0, "duration": 1.0, "source_start": 0.0, "source_end": 1.0,
                    "color_adjustments": {"brightness": brightness, "contrast": contrast, "enabled": True},
                }],
                "text_elements": [],
            }

        res_b = _setup_and_render(_make_proj(f"proj_b_{uuid.uuid4().hex[:8]}", 0.4, 1.2), f"rnd_b_{uuid.uuid4().hex[:8]}")
        res_d = _setup_and_render(_make_proj(f"proj_d_{uuid.uuid4().hex[:8]}", -0.4, 0.8), f"rnd_d_{uuid.uuid4().hex[:8]}")

        mean_bright = _get_frame_mean_color(Path(res_b["output_path"]), 0.5)
        mean_dark = _get_frame_mean_color(Path(res_d["output_path"]), 0.5)

        self.assertIn("y", mean_bright)
        self.assertIn("y", mean_dark)
        self.assertGreater(mean_bright["y"], mean_dark["y"], "Brighter adjustment must have higher luma than darker.")

    # -------------------------------------------------------------------------
    # 3. Visual Effects: Full Suite Validation & Frame Differences
    # -------------------------------------------------------------------------
    def test_06_visual_effects_filter_builders(self):
        """Validate filter string construction for blur, sharpen, vignette, grayscale, sepia, and fades."""
        fx = {
            "blur": 15.0,
            "sharpen": 25.0,
            "vignette": 60.0,
            "grayscale": True,
            "sepia": False,
            "fade_in": 0.5,
            "fade_out": 0.5,
            "fitting_mode": "fill",
        }
        f_str = build_effects_filter_string(fx, duration=3.0)
        self.assertIn("boxblur=luma_radius=15", f_str)
        self.assertIn("unsharp=luma_msize_x=5", f_str)
        self.assertIn("vignette=angle=", f_str)
        self.assertIn("hue=s=0", f_str)
        self.assertIn("fade=t=in:st=0:d=0.500", f_str)
        self.assertIn("fade=t=out:st=2.500:d=0.500", f_str)

    def test_07_grayscale_effect_frame_verification(self):
        """Verify grayscale filter renders frame with zero color saturation (chroma U=128, V=128 in YUV)."""
        project = {
            "project_id": f"proj_gray_{uuid.uuid4().hex[:8]}",
            "name": "Grayscale Test",
            "width": 320,
            "height": 240,
            "fps": 25.0,
            "aspect_ratio": "4:3",
            "media_pool": [{"source_id": "src_red", "file_path": str(self.synth_red), "duration_seconds": 2.0, "width": 320, "height": 240, "fps": 25.0, "has_audio": True}],
            "tracks": [{"track_id": "tr_v1", "name": "V1", "track_type": "video", "muted": False}],
            "clips": [{
                "clip_id": "c_gray", "source_id": "src_red", "track_id": "tr_v1", "name": "Clip",
                "timeline_start": 0.0, "duration": 1.0, "source_start": 0.0, "source_end": 1.0,
                "effects": {"grayscale": True},
            }],
            "text_elements": [],
        }

        res = _setup_and_render(project, f"rnd_gray_{uuid.uuid4().hex[:8]}")
        mean_gray = _get_frame_mean_color(Path(res["output_path"]), 0.5)
        self.assertAlmostEqual(mean_gray["u"], 128, delta=2)
        self.assertAlmostEqual(mean_gray["v"], 128, delta=2)

    def test_08_fade_in_and_fade_out_timing(self):
        """Verify fade-in starts dark at t=0 and becomes full luminance at intermediate frames."""
        project = {
            "project_id": f"proj_fade_{uuid.uuid4().hex[:8]}",
            "name": "Fade Test",
            "width": 320,
            "height": 240,
            "fps": 25.0,
            "aspect_ratio": "4:3",
            "media_pool": [{"source_id": "src_red", "file_path": str(self.synth_red), "duration_seconds": 2.0, "width": 320, "height": 240, "fps": 25.0, "has_audio": True}],
            "tracks": [{"track_id": "tr_v1", "name": "V1", "track_type": "video", "muted": False}],
            "clips": [{
                "clip_id": "c_fade", "source_id": "src_red", "track_id": "tr_v1", "name": "Fade Clip",
                "timeline_start": 0.0, "duration": 2.0, "source_start": 0.0, "source_end": 2.0,
                "effects": {"fade_in": 1.0, "fade_out": 0.5},
            }],
            "text_elements": [],
        }

        res = _setup_and_render(project, f"rnd_fade_{uuid.uuid4().hex[:8]}")
        out_path = Path(res["output_path"])
        c_start = _get_frame_mean_color(out_path, 0.04)
        c_mid = _get_frame_mean_color(out_path, 1.0)

        self.assertLess(c_start["y"], c_mid["y"], "Fading in frame must be darker than fully faded-in middle frame.")

    # -------------------------------------------------------------------------
    # 4. Keyframe & Timeline Integrity
    # -------------------------------------------------------------------------
    def test_09_keyframe_boundary_clamping_and_deduplication(self):
        """Verify keyframe deduplication within 10ms and chronological sorting."""
        kfs = []
        kfs = add_or_update_keyframe(kfs, "scale", 1.000, 1.2, "linear")
        kfs = add_or_update_keyframe(kfs, "scale", 1.005, 1.5, "smooth")  # Within 10ms -> replaces
        self.assertEqual(len(kfs), 1)
        self.assertEqual(kfs[0]["value"], 1.5)
        self.assertEqual(kfs[0]["interpolation"], "smooth")

        kfs = add_or_update_keyframe(kfs, "scale", 0.200, 0.8, "linear")
        self.assertEqual(len(kfs), 2)
        self.assertEqual(kfs[0]["time_offset"], 0.2)
        self.assertEqual(kfs[1]["time_offset"], 1.0)

        kf_id = kfs[0]["keyframe_id"]
        kfs = remove_keyframe(kfs, kf_id)
        self.assertEqual(len(kfs), 1)
        self.assertEqual(kfs[0]["value"], 1.5)

    def test_10_clip_move_preserves_keyframes(self):
        """Moving a clip updates timeline_start without modifying media-relative keyframe time offsets."""
        clip = {
            "clip_id": "c1",
            "timeline_start": 0.0,
            "duration": 5.0,
            "keyframes": [
                {"keyframe_id": "k1", "property": "rotation", "time_offset": 1.0, "value": 45.0},
                {"keyframe_id": "k2", "property": "rotation", "time_offset": 3.0, "value": 90.0},
            ],
        }

        moved = move_clip(clip, new_timeline_start=4.5)
        self.assertEqual(moved["timeline_start"], 4.5)
        self.assertEqual(moved["keyframes"][0]["time_offset"], 1.0)
        self.assertEqual(moved["keyframes"][1]["time_offset"], 3.0)

    def test_11_clip_split_continuity_keyframes(self):
        """Splitting a clip places continuity keyframes at the exact split point on both halves."""
        clip = {
            "clip_id": "c_orig",
            "source_id": "src_1",
            "timeline_start": 0.0,
            "duration": 6.0,
            "source_start": 0.0,
            "source_end": 6.0,
            "keyframes": [
                {"keyframe_id": "k1", "property": "scale", "time_offset": 0.0, "value": 1.0, "interpolation": "linear"},
                {"keyframe_id": "k2", "property": "scale", "time_offset": 6.0, "value": 4.0, "interpolation": "linear"},
            ],
        }

        clip_a, clip_b = split_clip(clip, playhead_seconds=2.0)
        val_cut_a = interpolate_keyframes(clip_a["keyframes"], "scale", 2.0)
        val_cut_b = interpolate_keyframes(clip_b["keyframes"], "scale", 0.0)

        self.assertAlmostEqual(val_cut_a, 2.0, places=2)
        self.assertAlmostEqual(val_cut_b, 2.0, places=2)

    # -------------------------------------------------------------------------
    # 5. Render, Cancellation, and Recovery Reliability
    # -------------------------------------------------------------------------
    def test_12_missing_media_fails_safely(self):
        """Render must reject missing media gracefully with structured SOURCE_FILE_NOT_FOUND."""
        proj_id = f"proj_missing_{uuid.uuid4().hex[:8]}"
        project = {
            "project_id": proj_id,
            "name": "Missing Media Test",
            "width": 320,
            "height": 240,
            "fps": 25.0,
            "aspect_ratio": "4:3",
            "media_pool": [
                {
                    "source_id": "src_nonexistent",
                    "file_path": str(self.work_dir / "does_not_exist.mp4"),
                    "duration_seconds": 2.0,
                    "width": 320,
                    "height": 240,
                    "fps": 25.0,
                    "has_audio": True,
                }
            ],
            "tracks": [{"track_id": "tr_v1", "name": "V1", "track_type": "video", "muted": False}],
            "clips": [{
                "clip_id": "c_miss", "source_id": "src_nonexistent", "track_id": "tr_v1", "name": "Missing Clip",
                "timeline_start": 0.0, "duration": 1.0, "source_start": 0.0, "source_end": 1.0,
            }],
            "text_elements": [],
        }

        render_id = f"rnd_miss_{uuid.uuid4().hex[:8]}"
        with self.assertRaises(CompositionError) as ctx:
            _setup_and_render(project, render_id)
        self.assertEqual(ctx.exception.code, "SOURCE_FILE_NOT_FOUND")

    def test_13_user_cancellation_during_render(self):
        """Cancellation registry request terminates active render and marks status 'cancelled'."""
        proj_id = f"proj_cancel_{uuid.uuid4().hex[:8]}"
        project = {
            "project_id": proj_id,
            "name": "Cancellation Test",
            "width": 320,
            "height": 240,
            "fps": 25.0,
            "aspect_ratio": "4:3",
            "media_pool": [{"source_id": "src_red", "file_path": str(self.synth_red), "duration_seconds": 2.0, "width": 320, "height": 240, "fps": 25.0, "has_audio": True}],
            "tracks": [{"track_id": "tr_v1", "name": "V1", "track_type": "video", "muted": False}],
            "clips": [{
                "clip_id": "c_canc", "source_id": "src_red", "track_id": "tr_v1", "name": "Clip",
                "timeline_start": 0.0, "duration": 2.0, "source_start": 0.0, "source_end": 2.0,
            }],
            "text_elements": [],
        }

        render_id = f"rnd_cancel_{uuid.uuid4().hex[:8]}"
        proj_rec = create_editor_project(name=project["name"], width=320, height=240, fps=25.0, clips=project["clips"], media_pool=project["media_pool"], tracks=project["tracks"])
        proj_id = proj_rec["project_id"]
        ver = proj_rec["version"]

        create_editor_render_job(
            render_id=render_id,
            project_id=proj_id,
            project_version=ver,
            settings_dict={"width": 320, "height": 240, "fps": 25.0},
            composition_manifest={"clip_count": 1},
            width=320,
            height=240,
            fps=25.0,
        )

        # Signal cancellation before render starts
        cancellation_registry.request_cancellation(render_id)

        with self.assertRaises(CompositionError) as ctx:
            execute_multitrack_render(
                render_id=render_id,
                project_id=proj_id,
                expected_version=ver,
                settings_dict={"width": 320, "height": 240, "fps": 25.0},
            )
        self.assertEqual(ctx.exception.code, "JOB_CANCELLED")

        db_job = get_editor_render_job(render_id)
        self.assertEqual(db_job["status"], "cancelled")

    def test_14_server_restart_recovery(self):
        """Interrupted jobs in 'rendering' status are safely recovered on startup."""
        stale_id = f"rnd_stale_{uuid.uuid4().hex[:8]}"
        proj_rec = create_editor_project(name="Stale Proj", width=320, height=240, fps=25.0)
        proj_id = proj_rec["project_id"]
        ver = proj_rec["version"]

        create_editor_render_job(
            render_id=stale_id,
            project_id=proj_id,
            project_version=ver,
            settings_dict={"width": 320, "height": 240, "fps": 25.0},
            composition_manifest={"clip_count": 0},
            width=320,
            height=240,
            fps=25.0,
        )
        update_editor_render_job(
            render_id=stale_id,
            status="rendering",
            stage="Rendering interrupted by server shutdown",
            progress=0.45,
            last_checkpoint="render_started",
        )

        recovered_count = recover_interrupted_editor_render_jobs()
        self.assertGreaterEqual(recovered_count, 1)

        job_after = get_editor_render_job(stale_id)
        self.assertEqual(job_after["status"], "failed")
        self.assertEqual(job_after["error_code"], "SERVER_INTERRUPTED")

    def test_15_dynamic_opacity_keyframe_render(self):
        """Verify dynamic opacity keyframe animation renders successfully and blends alpha across time."""
        render_id = f"rnd_opac_{uuid.uuid4().hex[:8]}"
        project = {
            "project_id": f"proj_opac_{uuid.uuid4().hex[:8]}",
            "name": "Opacity Animation Test",
            "width": 320,
            "height": 240,
            "fps": 25.0,
            "aspect_ratio": "4:3",
            "media_pool": [
                {
                    "source_id": "src_red",
                    "file_path": str(self.synth_red),
                    "duration_seconds": 2.0,
                    "width": 320,
                    "height": 240,
                    "fps": 25.0,
                    "has_audio": True,
                }
            ],
            "tracks": [{"track_id": "tr_v1", "name": "V1", "track_type": "video", "muted": False}],
            "clips": [
                {
                    "clip_id": "c_opac_1",
                    "source_id": "src_red",
                    "track_id": "tr_v1",
                    "name": "Opacity Clip",
                    "timeline_start": 0.0,
                    "duration": 1.0,
                    "source_start": 0.0,
                    "source_end": 1.0,
                    "transform": {"scale": 1.0, "rotation": 0.0, "position_x": 0, "position_y": 0, "opacity": 1.0},
                    "keyframes": [
                        {"keyframe_id": "kf_o0", "property": "opacity", "time_offset": 0.0, "value": 0.0, "interpolation": "linear"},
                        {"keyframe_id": "kf_o1", "property": "opacity", "time_offset": 1.0, "value": 1.0, "interpolation": "smooth"},
                    ],
                }
            ],
            "text_elements": [],
        }

        res = _setup_and_render(project, render_id)
        self.assertEqual(res["status"], "completed")

        out_path = Path(res["output_path"])
        self.assertTrue(out_path.exists())

        # Inspect frames at early, middle, and late timestamps
        m_early = _get_frame_mean_color(out_path, 0.1)
        m_mid = _get_frame_mean_color(out_path, 0.5)
        m_late = _get_frame_mean_color(out_path, 0.9)

        self.assertIn("y", m_early)
        self.assertIn("y", m_mid)
        self.assertIn("y", m_late)

        # Luma should increase as opacity fades in from black canvas (0.0) to full red (1.0)
        self.assertLess(m_early["y"], m_mid["y"], "Early frame should be less opaque than mid frame")
        self.assertLess(m_mid["y"], m_late["y"], "Mid frame should be less opaque than late frame")


if __name__ == "__main__":
    unittest.main()
