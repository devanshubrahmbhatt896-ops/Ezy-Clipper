"""
Phase 14 Test Suite: Video Effects, Keyframing & Color Grading.

Tests:
1. Pydantic schema validation for Keyframes, Color Adjustments, and Effects.
2. Math interpolation: linear, hold, smooth (cosine ease-in-out), boundary clamping.
3. Keyframe insertion (duplicate timestamp prevention) and removal.
4. Neutral color filter bypass (zero unnecessary FFmpeg filter graph overhead).
5. Color adjustments filter string construction (eq, colorbalance).
6. Visual effects filter string construction (boxblur, unsharp, vignette, hue, colorchannelmixer, fade).
7. FFmpeg dynamic expression builder for animated keyframe properties.
8. Split and trim non-destructive keyframe preservation and coordinate shifting.
9. End-to-end synthetic render with effects and keyframed overlay.
"""

import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


import math
import shutil
import tempfile
import unittest
from pathlib import Path
from pydantic import ValidationError

from app.schemas import (
    EditorKeyframe,
    EditorColorAdjustments,
    EditorEffects,
    EditorClip,
)
from app.editor import (
    interpolate_keyframes,
    add_or_update_keyframe,
    remove_keyframe,
    build_color_filter_string,
    build_effects_filter_string,
    build_keyframe_ffmpeg_expr,
    split_clip,
    trim_clip,
)
from app.media import probe_video
from app.cancellation import run_cancellable_subprocess


class TestEditorEffectsAndKeyframes(unittest.TestCase):
    def test_01_schema_validation(self):
        """Verify boundaries and defaults for Keyframes, Color Adjustments, and Effects."""
        # Keyframe
        kf = EditorKeyframe(
            keyframe_id="kf_test1",
            property="position_x",
            time_offset=1.5,
            value=120.0,
            interpolation="smooth",
        )
        self.assertEqual(kf.interpolation, "smooth")
        self.assertEqual(kf.time_offset, 1.5)

        # Color Adjustments neutral defaults
        ca = EditorColorAdjustments()
        self.assertEqual(ca.brightness, 0.0)
        self.assertEqual(ca.contrast, 1.0)
        self.assertEqual(ca.saturation, 1.0)
        self.assertEqual(ca.temperature, 0.0)
        self.assertEqual(ca.tint, 0.0)
        self.assertTrue(ca.enabled)

        # Validation errors on out-of-range inputs
        with self.assertRaises(ValidationError):
            EditorColorAdjustments(brightness=2.5)  # max 1.0

        with self.assertRaises(ValidationError):
            EditorEffects(blur=100.0)  # max 50.0

        # Effects defaults
        fx = EditorEffects()
        self.assertEqual(fx.blur, 0.0)
        self.assertEqual(fx.fitting_mode, "fit")
        self.assertFalse(fx.grayscale)

    def test_02_linear_interpolation(self):
        """Verify linear interpolation math and boundary behavior."""
        kfs = [
            {"keyframe_id": "k1", "property": "position_x", "time_offset": 0.0, "value": 0.0, "interpolation": "linear"},
            {"keyframe_id": "k2", "property": "position_x", "time_offset": 2.0, "value": 100.0, "interpolation": "linear"},
        ]

        # Exact points
        self.assertAlmostEqual(interpolate_keyframes(kfs, "position_x", 0.0), 0.0)
        self.assertAlmostEqual(interpolate_keyframes(kfs, "position_x", 1.0), 50.0)
        self.assertAlmostEqual(interpolate_keyframes(kfs, "position_x", 1.5), 75.0)
        self.assertAlmostEqual(interpolate_keyframes(kfs, "position_x", 2.0), 100.0)

        # Out-of-bounds clamping
        self.assertAlmostEqual(interpolate_keyframes(kfs, "position_x", -1.0), 0.0)
        self.assertAlmostEqual(interpolate_keyframes(kfs, "position_x", 5.0), 100.0)

        # Missing property returns default_value
        self.assertEqual(interpolate_keyframes(kfs, "scale", 1.0, default_value=1.0), 1.0)

    def test_03_hold_interpolation(self):
        """Verify hold (step) interpolation holds previous value until next keyframe."""
        kfs = [
            {"keyframe_id": "k1", "property": "scale", "time_offset": 1.0, "value": 1.0, "interpolation": "hold"},
            {"keyframe_id": "k2", "property": "scale", "time_offset": 3.0, "value": 2.0, "interpolation": "hold"},
        ]

        self.assertAlmostEqual(interpolate_keyframes(kfs, "scale", 1.0), 1.0)
        self.assertAlmostEqual(interpolate_keyframes(kfs, "scale", 2.0), 1.0)
        self.assertAlmostEqual(interpolate_keyframes(kfs, "scale", 2.99), 1.0)
        self.assertAlmostEqual(interpolate_keyframes(kfs, "scale", 3.0), 2.0)

    def test_04_smooth_cosine_interpolation(self):
        """Verify smooth (cosine) interpolation provides gentle ease-in and ease-out."""
        kfs = [
            {"keyframe_id": "k1", "property": "opacity", "time_offset": 0.0, "value": 0.0, "interpolation": "smooth"},
            {"keyframe_id": "k2", "property": "opacity", "time_offset": 2.0, "value": 1.0, "interpolation": "smooth"},
        ]

        # At midpoint (t_norm=0.5), (1 - cos(0.5*pi))/2 = (1 - 0)/2 = 0.5
        mid = interpolate_keyframes(kfs, "opacity", 1.0)
        self.assertAlmostEqual(mid, 0.5, places=3)

        # At 25% time, smooth easing is lower than linear (eases in slowly)
        q1 = interpolate_keyframes(kfs, "opacity", 0.5)
        self.assertLess(q1, 0.25)

        # At 75% time, smooth easing is higher than linear (eases out slowly)
        q3 = interpolate_keyframes(kfs, "opacity", 1.5)
        self.assertGreater(q3, 0.75)

    def test_05_add_and_remove_keyframe(self):
        """Verify keyframe insertion, timestamp de-duplication, and removal."""
        kfs = []
        # Add first keyframe
        kfs = add_or_update_keyframe(kfs, "position_y", 1.0, 50.0, "linear")
        self.assertEqual(len(kfs), 1)
        self.assertEqual(kfs[0]["value"], 50.0)

        # Update at virtually same timestamp (within 10ms)
        kfs = add_or_update_keyframe(kfs, "position_y", 1.004, 75.0, "smooth")
        self.assertEqual(len(kfs), 1, "Duplicate timestamp must update existing keyframe")
        self.assertEqual(kfs[0]["value"], 75.0)
        self.assertEqual(kfs[0]["interpolation"], "smooth")

        # Add second keyframe earlier
        kfs = add_or_update_keyframe(kfs, "position_y", 0.0, 10.0, "linear")
        self.assertEqual(len(kfs), 2)
        # Must be sorted chronologically
        self.assertEqual(kfs[0]["time_offset"], 0.0)
        self.assertEqual(kfs[1]["time_offset"], 1.0)

        # Remove keyframe
        kf_id_to_remove = kfs[0]["keyframe_id"]
        kfs = remove_keyframe(kfs, kf_id_to_remove)
        self.assertEqual(len(kfs), 1)
        self.assertEqual(kfs[0]["value"], 75.0)

    def test_06_neutral_color_filter_bypass(self):
        """Verify neutral color adjustments return None to avoid filter overhead."""
        # None or empty dict
        self.assertIsNone(build_color_filter_string(None))
        self.assertIsNone(build_color_filter_string({}))

        # Default neutral dictionary
        neutral = {
            "brightness": 0.0,
            "contrast": 1.0,
            "saturation": 1.0,
            "temperature": 0.0,
            "tint": 0.0,
            "enabled": True,
        }
        self.assertIsNone(build_color_filter_string(neutral))

        # Disabled adjustments return None even if values are non-neutral
        disabled = dict(neutral)
        disabled["brightness"] = 0.5
        disabled["enabled"] = False
        self.assertIsNone(build_color_filter_string(disabled))

    def test_07_color_filter_string_construction(self):
        """Verify eq and colorbalance filter generation for non-neutral settings."""
        # Brightness and contrast
        adj1 = {"brightness": 0.15, "contrast": 1.25, "saturation": 1.0, "temperature": 0.0, "tint": 0.0, "enabled": True}
        f_str1 = build_color_filter_string(adj1)
        self.assertIsNotNone(f_str1)
        self.assertIn("eq=brightness=0.150:contrast=1.250:saturation=1.000", f_str1)

        # Temperature and tint
        adj2 = {"brightness": 0.0, "contrast": 1.0, "saturation": 1.0, "temperature": 40.0, "tint": -20.0, "enabled": True}
        f_str2 = build_color_filter_string(adj2)
        self.assertIsNotNone(f_str2)
        self.assertIn("colorbalance=", f_str2)

    def test_08_effects_filter_string_construction(self):
        """Verify visual effects filter string generation."""
        # Neutral returns None
        self.assertIsNone(build_effects_filter_string(None))
        self.assertIsNone(build_effects_filter_string({"blur": 0, "sharpen": 0, "vignette": 0, "grayscale": False, "sepia": False}))

        # Blur and vignette
        fx1 = {"blur": 8.0, "vignette": 50.0}
        s1 = build_effects_filter_string(fx1, duration=5.0)
        self.assertIn("boxblur=luma_radius=8:luma_power=1", s1)
        self.assertIn("vignette=angle=", s1)

        # Grayscale and Fade In
        fx2 = {"grayscale": True, "fade_in": 1.0}
        s2 = build_effects_filter_string(fx2, duration=4.0)
        self.assertIn("hue=s=0", s2)
        self.assertIn("fade=t=in:st=0:d=1.000", s2)

        # Sepia tone
        fx3 = {"sepia": True}
        s3 = build_effects_filter_string(fx3, duration=2.0)
        self.assertIn("colorchannelmixer=", s3)

    def test_09_ffmpeg_eval_expression_builder(self):
        """Verify FFmpeg math eval expression generation for animated keyframes."""
        kfs = [
            {"property": "position_x", "time_offset": 0.0, "value": 0.0, "interpolation": "linear"},
            {"property": "position_x", "time_offset": 1.0, "value": 100.0, "interpolation": "smooth"},
            {"property": "position_x", "time_offset": 2.0, "value": 50.0, "interpolation": "hold"},
        ]

        expr = build_keyframe_ffmpeg_expr(kfs, "position_x", timeline_start=5.0, default_value=0.0)
        self.assertIn("if(lte(t,5.000)", expr)
        self.assertIn("if(lte(t,6.000)", expr)
        self.assertIn("cos(", expr)

        # No keyframes returns default string
        self.assertEqual(build_keyframe_ffmpeg_expr([], "position_x", 0.0, default_value=42.0), "42.000")

    def test_10_split_clip_keyframe_continuity(self):
        """Verify splitting a clip redistributes keyframes and creates cut continuity keyframes."""
        clip = {
            "clip_id": "clip_orig",
            "source_id": "src_1",
            "timeline_start": 0.0,
            "duration": 4.0,
            "source_start": 0.0,
            "source_end": 4.0,
            "keyframes": [
                {"keyframe_id": "k1", "property": "scale", "time_offset": 0.0, "value": 1.0, "interpolation": "linear"},
                {"keyframe_id": "k2", "property": "scale", "time_offset": 4.0, "value": 2.0, "interpolation": "linear"},
            ],
            "color_adjustments": {"brightness": 0.1, "contrast": 1.1, "enabled": True},
            "effects": {"blur": 4.0, "fitting_mode": "fit"},
        }

        # Split at playhead 2.0s
        clip_a, clip_b = split_clip(clip, playhead_seconds=2.0)

        # Clip A: duration=2.0s, has continuity keyframe at 2.0s with value 1.5
        self.assertEqual(clip_a["duration"], 2.0)
        val_at_cut_a = interpolate_keyframes(clip_a["keyframes"], "scale", 2.0)
        self.assertAlmostEqual(val_at_cut_a, 1.5, places=2)

        # Clip B: duration=2.0s, starts at 2.0s, has continuity keyframe at 0.0s with value 1.5
        self.assertEqual(clip_b["duration"], 2.0)
        self.assertEqual(clip_b["timeline_start"], 2.0)
        val_at_cut_b = interpolate_keyframes(clip_b["keyframes"], "scale", 0.0)
        self.assertAlmostEqual(val_at_cut_b, 1.5, places=2)

        # Color adjustments and effects are preserved in both portions
        self.assertEqual(clip_a["color_adjustments"]["brightness"], 0.1)
        self.assertEqual(clip_b["effects"]["blur"], 4.0)

    def test_11_trim_clip_keyframe_shifting(self):
        """Verify trimming source_start shifts keyframes proportionally and discards out-of-bounds."""
        clip = {
            "clip_id": "clip_trim",
            "timeline_start": 5.0,
            "duration": 5.0,
            "source_start": 0.0,
            "source_end": 5.0,
            "keyframes": [
                {"keyframe_id": "k1", "property": "opacity", "time_offset": 0.5, "value": 0.5},
                {"keyframe_id": "k2", "property": "opacity", "time_offset": 2.5, "value": 0.8},
                {"keyframe_id": "k3", "property": "opacity", "time_offset": 4.5, "value": 1.0},
            ],
        }

        # Trim in-point: new source_start = 1.0 (shift = +1.0s), new duration = 4.0s
        trimmed = trim_clip(clip, new_source_start=1.0, new_source_end=5.0)
        self.assertEqual(trimmed["duration"], 4.0)
        self.assertEqual(trimmed["timeline_start"], 6.0)

        # k1 (0.5 - 1.0 = -0.5) must be discarded
        # k2 (2.5 - 1.0 = 1.5) must be shifted to 1.5
        # k3 (4.5 - 1.0 = 3.5) must be shifted to 3.5
        self.assertEqual(len(trimmed["keyframes"]), 2)
        self.assertAlmostEqual(trimmed["keyframes"][0]["time_offset"], 1.5)
        self.assertAlmostEqual(trimmed["keyframes"][1]["time_offset"], 3.5)

    def test_12_synthetic_render_with_effects_and_keyframes(self):
        """Execute a short synthetic FFmpeg render applying color adjustments, blur, and animated overlay."""
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            self.skipTest("FFmpeg not installed in test environment.")

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            out_mp4 = tmp_path / "test_effects_render.mp4"

            # Create synthetic 1-second video with color balance, boxblur, vignette, and keyframed overlay
            kfs = [
                {"property": "position_x", "time_offset": 0.0, "value": 0.0, "interpolation": "linear"},
                {"property": "position_x", "time_offset": 1.0, "value": 40.0, "interpolation": "smooth"},
            ]
            x_expr = build_keyframe_ffmpeg_expr(kfs, "position_x", timeline_start=0.0)

            # Test filter chain
            filter_complex = (
                f"color=c=blue:s=320x240:d=1:r=25[base];"
                f"color=c=red:s=80x80:d=1:r=25,eq=brightness=0.1:contrast=1.2,boxblur=2:1,vignette=angle=0.5[red_fx];"
                f"[base][red_fx]overlay=x='{x_expr}':y=20:enable='between(t,0,1)'[v_out];"
                f"anullsrc=channel_layout=stereo:sample_rate=44100:d=1[a_out]"
            )

            cmd = [
                ffmpeg_bin, "-y",
                "-filter_complex", filter_complex,
                "-map", "[v_out]",
                "-map", "[a_out]",
                "-c:v", "libx264",
                "-preset", "ultrafast",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-t", "1.0",
                str(out_mp4),
            ]

            res = run_cancellable_subprocess(cmd, job_id="test_render_effects", timeout=30, check=False)
            self.assertEqual(res.returncode, 0, f"FFmpeg failed: {res.stderr}")
            self.assertTrue(out_mp4.exists())
            self.assertGreater(out_mp4.stat().st_size, 1024)

            # Probe generated file
            probe = probe_video(out_mp4)
            self.assertEqual(probe["width"], 320)
            self.assertEqual(probe["height"], 240)
            self.assertTrue(probe["has_audio"])
            self.assertAlmostEqual(probe["duration_seconds"], 1.0, places=1)


if __name__ == "__main__":
    unittest.main()
