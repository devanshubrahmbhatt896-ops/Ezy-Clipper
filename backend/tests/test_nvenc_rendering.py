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
from unittest.mock import MagicMock, patch

from app.cancellation import JobCancelledError, cancellation_registry
from app.config import settings
from app.hardware import check_nvenc_usable, get_hardware_info_dict, invalidate_hardware_cache
from app.media import probe_video
from app.render import (
    RenderError,
    build_encoder_video_args,
    is_nvenc_specific_error,
    render_candidate_clip,
)
from app.storage import create_job, get_db, init_db, update_job_status


class TestNVENCRendering(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clipper_nvenc_test_")
        self.workspace = Path(self.temp_dir)
        self.created_job_dirs = []
        init_db()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        for jd in self.created_job_dirs:
            if jd.exists():
                try:
                    shutil.rmtree(jd, ignore_errors=True)
                except Exception:
                    pass

    def test_real_nvenc_probe_on_system(self):
        """Verify check_nvenc_usable() returns True on the active RTX 3050 system."""
        invalidate_hardware_cache()
        usable = check_nvenc_usable(force_refresh=True)
        self.assertTrue(usable, "Expected NVENC to be usable on NVIDIA RTX 3050")
        hw_info = get_hardware_info_dict()
        self.assertIn("nvenc_available", hw_info)
        self.assertTrue(hw_info["nvenc_available"])

    def test_nvenc_toggle_disabled(self):
        """Verify setting ENABLE_NVENC to False disables NVENC even if hardware is capable."""
        invalidate_hardware_cache()
        orig = getattr(settings, "ENABLE_NVENC", True)
        try:
            settings.ENABLE_NVENC = False
            usable = check_nvenc_usable(force_refresh=True)
            self.assertFalse(usable)
        finally:
            settings.ENABLE_NVENC = orig
            invalidate_hardware_cache()

    def test_build_encoder_video_args(self):
        """Verify argument construction for NVENC and libx264."""
        nvenc_args = build_encoder_video_args("h264_nvenc")
        self.assertEqual(nvenc_args, ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "22", "-pix_fmt", "yuv420p"])

        cpu_args = build_encoder_video_args("libx264")
        self.assertEqual(cpu_args, ["-c:v", "libx264", "-preset", "fast", "-crf", "23", "-pix_fmt", "yuv420p"])

    def test_is_nvenc_specific_error(self):
        """Verify classification of NVENC-specific vs unrelated errors."""
        self.assertTrue(is_nvenc_specific_error("[h264_nvenc @ 000] InitializeEncoder failed: out of memory"))
        self.assertTrue(is_nvenc_specific_error("Cannot load nvcuda.dll"))
        self.assertTrue(is_nvenc_specific_error("OpenEncodeSessionEx failed: out of memory (10)"))
        self.assertTrue(is_nvenc_specific_error("Error while opening encoder for output stream #0:0"))

        # Unrelated errors must NOT be classified as NVENC errors
        self.assertFalse(is_nvenc_specific_error("Error parsing filtergraph: Invalid file name"))
        self.assertFalse(is_nvenc_specific_error("No such file or directory"))
        self.assertFalse(is_nvenc_specific_error("Permission denied"))
        self.assertFalse(is_nvenc_specific_error(""))

    @patch("app.render.run_cancellable_subprocess")
    def test_cancellation_during_nvenc_does_not_retry_cpu(self, mock_subprocess):
        """When cancelled during NVENC render, raise JOB_CANCELLED and never attempt CPU retry."""
        mock_subprocess.side_effect = JobCancelledError("test_job_cancel")

        job_id = f"test_cancel_nvenc_{uuid.uuid4().hex[:8]}"
        j_dir = settings.JOBS_DIR / job_id
        self.created_job_dirs.append(j_dir)
        j_src = j_dir / "source"
        j_src.mkdir(parents=True, exist_ok=True)
        dummy_src = j_src / "video.mp4"
        dummy_src.write_bytes(b"\x00" * 1024)

        create_job(
            job_id=job_id,
            original_filename="video.mp4",
            safe_filename="video.mp4",
            source_path=dummy_src,
            file_size_bytes=1024,
            durations=[10],
            aspect_ratio="9:16",
            caption_style="clean",
            hardware_mode="auto",
            status="completed",
        )
        update_job_status(
            job_id=job_id,
            status="completed",
            stage="Completed",
            metadata={"duration_seconds": 10.0, "width": 1280, "height": 720, "has_audio": True},
        )

        cand_data = {
            "candidates": [
                {
                    "candidate_id": "cand_1",
                    "start_seconds": 0.0,
                    "end_seconds": 5.0,
                    "duration_seconds": 5.0,
                    "aspect_ratio": "9:16",
                    "smart_framing": False,
                }
            ]
        }
        cand_file = j_dir / "candidates.json"
        cand_file.write_text(json.dumps(cand_data), encoding="utf-8")

        with self.assertRaises(RenderError) as cm:
            render_candidate_clip(job_id=job_id, candidate_id="cand_1", force=True)

        self.assertEqual(cm.exception.code, "JOB_CANCELLED")
        # Subprocess should have been called only once; never retried on CPU
        self.assertEqual(mock_subprocess.call_count, 1)

    def test_nvenc_safe_cpu_fallback_on_nvenc_error(self):
        """When NVENC returns an initialization error, safely fall back to libx264."""
        job_id = f"test_fallback_job_{uuid.uuid4().hex[:8]}"
        j_dir = settings.JOBS_DIR / job_id
        self.created_job_dirs.append(j_dir)
        j_src = j_dir / "source"
        j_src.mkdir(parents=True, exist_ok=True)
        dummy_src = j_src / "video.mp4"
        dummy_src.write_bytes(b"\x00" * 1024)

        create_job(
            job_id=job_id,
            original_filename="video.mp4",
            safe_filename="video.mp4",
            source_path=dummy_src,
            file_size_bytes=1024,
            durations=[5],
            aspect_ratio="9:16",
            caption_style="none",
            hardware_mode="auto",
            status="completed",
        )
        update_job_status(
            job_id=job_id,
            status="completed",
            stage="Completed",
            metadata={"duration_seconds": 10.0, "width": 1280, "height": 720, "has_audio": True},
        )

        cand_data = {
            "candidates": [
                {
                    "candidate_id": "cand_fb_1",
                    "start_seconds": 0.0,
                    "end_seconds": 2.0,
                    "duration_seconds": 2.0,
                    "aspect_ratio": "9:16",
                    "smart_framing": False,
                }
            ]
        }
        cand_file = j_dir / "candidates.json"
        cand_file.write_text(json.dumps(cand_data), encoding="utf-8")

        clip_dir = j_dir / "clips" / "cand_fb_1"
        clip_dir.mkdir(parents=True, exist_ok=True)

        # Mock run_cancellable_subprocess: first call (NVENC) fails with NVENC error;
        # second call (libx264 fallback) succeeds and writes valid dummy output
        call_count = 0

        def fake_subprocess(cmd, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                # NVENC run fails with simulated OpenEncodeSessionEx failure
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=1,
                    stdout="",
                    stderr="[h264_nvenc] OpenEncodeSessionEx failed: out of memory",
                )
            else:
                # libx264 fallback succeeds
                # Create the target output file so atomic publish succeeds
                out_path = Path(cmd[-1])
                out_path.write_bytes(b"dummy_mp4_content")
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=0,
                    stdout="",
                    stderr="",
                )

        with patch("app.render.run_cancellable_subprocess", side_effect=fake_subprocess):
            with patch("app.render.probe_video", return_value={"duration_seconds": 2.0, "width": 1080, "height": 1920, "has_audio": True}):
                res = render_candidate_clip(job_id=job_id, candidate_id="cand_fb_1", force=True)

        self.assertEqual(call_count, 2, "Expected 2 subprocess calls: 1 NVENC attempt + 1 libx264 fallback")
        self.assertEqual(res["metadata"]["video_encoder"], "libx264")

    def test_real_nvenc_render_and_playability_validation(self):
        """
        Create a synthetic video with audio, render via NVENC to 9:16 vertical,
        validate metadata, and confirm the resulting MP4 plays cleanly with FFmpeg null decode.
        """
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            self.skipTest("FFmpeg not installed")

        job_id = f"test_nvenc_render_{uuid.uuid4().hex[:8]}"
        j_dir = settings.JOBS_DIR / job_id
        self.created_job_dirs.append(j_dir)
        j_src = j_dir / "source"
        j_src.mkdir(parents=True, exist_ok=True)
        source_path = j_src / "source.mp4"

        # Generate a 3-second synthetic 1280x720 video with a 440Hz test sine audio tone
        gen_cmd = [
            ffmpeg_bin,
            "-y",
            "-f", "lavfi",
            "-i", "testsrc=size=1280x720:rate=25",
            "-f", "lavfi",
            "-i", "sine=frequency=440:sample_rate=44100",
            "-t", "3.0",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-c:a", "aac",
            str(source_path),
        ]
        res = subprocess.run(gen_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
        self.assertEqual(res.returncode, 0, f"Failed to generate test video: {res.stderr.decode('utf-8', errors='ignore')}")

        create_job(
            job_id=job_id,
            original_filename="source.mp4",
            safe_filename="source.mp4",
            source_path=source_path,
            file_size_bytes=source_path.stat().st_size,
            durations=[2],
            aspect_ratio="9:16",
            caption_style="none",
            hardware_mode="auto",
            status="completed",
        )
        update_job_status(
            job_id=job_id,
            status="completed",
            stage="Completed",
            metadata={"duration_seconds": 3.0, "width": 1280, "height": 720, "has_audio": True},
        )

        cand_data = {
            "candidates": [
                {
                    "candidate_id": "cand_nvenc_1",
                    "start_seconds": 0.5,
                    "end_seconds": 2.5,
                    "duration_seconds": 2.0,
                    "aspect_ratio": "9:16",
                    "smart_framing": False,
                }
            ]
        }
        cand_file = j_dir / "candidates.json"
        cand_file.write_text(json.dumps(cand_data), encoding="utf-8")

        # Execute render (uses NVENC on RTX 3050)
        render_result = render_candidate_clip(
            job_id=job_id,
            candidate_id="cand_nvenc_1",
            aspect_ratio="9:16",
            caption_style="none",
            force=True,
        )

        rendered_mp4 = render_result["file_path"]
        self.assertTrue(rendered_mp4.exists())
        self.assertGreater(rendered_mp4.stat().st_size, 0)

        # Check metadata
        meta = render_result["metadata"]
        self.assertEqual(meta["video_encoder"], "h264_nvenc")
        self.assertEqual(meta["aspect_ratio"], "9:16")
        self.assertEqual(meta["dimensions"]["width"], 720)
        self.assertEqual(meta["dimensions"]["height"], 1280)

        # Probe the resulting MP4
        probed = probe_video(rendered_mp4)
        self.assertEqual(probed["width"], 720)
        self.assertEqual(probed["height"], 1280)
        self.assertEqual(probed["video_codec"], "h264")
        self.assertTrue(probed["has_audio"])

        # Confirm the resulting MP4 decodes completely without any corruption (playability check)
        decode_check = subprocess.run(
            [ffmpeg_bin, "-v", "error", "-i", str(rendered_mp4), "-f", "null", "-"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
        )
        self.assertEqual(
            decode_check.returncode,
            0,
            f"Rendered MP4 failed decode validation: {decode_check.stderr}",
        )
        self.assertEqual(decode_check.stderr.strip(), "")


if __name__ == "__main__":
    unittest.main()
