"""
Unit and integration regression tests for Clipper AI — Phase 5B: Minimal Reliability Fixes.

Covers:
Fix 1 — P1: Preserve source audio when metadata is missing
Fix 2 — P1: Validate framing cache candidate boundaries
Fix 3 — P2: Bind cached artifacts to source identity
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
import time
import unittest
import uuid
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from app.audio_analysis import (
    AUDIO_ANALYSIS_VERSION,
    AudioEnergyProfile,
    extract_audio_energy_profile,
    load_audio_features,
    save_audio_features_atomic,
)
from app.candidate_selection import (
    generate_candidate_clips,
    select_and_persist_candidates,
)
from app.config import settings
from app.framing import FramingResult, resolve_smart_framing
from app.media import (
    MediaValidationError,
    compute_source_identity,
    probe_video,
)
from app.render import (
    RenderError,
    find_source_video_path,
    render_candidate_clip,
)
from app.storage import (
    create_job,
    get_job,
    init_db,
    update_job_status,
)
from app.transcription import save_transcript_atomic, transcribe_video_job


def create_synthetic_test_video(
    file_path: Path,
    duration_sec: float = 3.0,
    has_audio: bool = True,
    width: int = 1280,
    height: int = 720,
    tone_freq: int = 440,
) -> Path:
    """Helper to generate a deterministic synthetic MP4 file with or without audio."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg not found")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f", "lavfi",
        "-i", f"testsrc=duration={duration_sec}:size={width}x{height}:rate=30",
    ]
    if has_audio:
        cmd.extend([
            "-f", "lavfi",
            "-i", f"sine=frequency={tone_freq}:duration={duration_sec}:sample_rate=44100",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "128k",
        ])
    else:
        cmd.extend([
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-an",
        ])

    cmd.append(str(file_path))
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    return file_path


class TestPhase5BFix1AudioPreservation(unittest.TestCase):
    """Fix 1 — P1: Preserve source audio when metadata is missing."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clipper_p5b_fix1_")
        self.workspace = Path(self.temp_dir)
        self.db_path = self.workspace / "test.db"
        self.jobs_dir = self.workspace / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.patch_db = patch("app.config.settings.DB_PATH", self.db_path)
        self.patch_jobs = patch("app.config.settings.JOBS_DIR", self.jobs_dir)
        self.patch_render_jobs = patch("app.render.settings.JOBS_DIR", self.jobs_dir)
        self.patch_db.start()
        self.patch_jobs.start()
        self.patch_render_jobs.start()
        init_db()

    def tearDown(self):
        self.patch_db.stop()
        self.patch_jobs.stop()
        self.patch_render_jobs.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _setup_job_with_source(self, has_audio: bool, metadata_in_db=None):
        job_id = f"job_fix1_{uuid.uuid4().hex[:8]}"
        job_dir = settings.JOBS_DIR / job_id
        source_dir = job_dir / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        source_file = source_dir / "video.mp4"
        create_synthetic_test_video(source_file, duration_sec=3.0, has_audio=has_audio)

        create_job(
            job_id=job_id,
            original_filename="video.mp4",
            safe_filename="video.mp4",
            source_path=source_file,
            file_size_bytes=source_file.stat().st_size,
            durations=[2],
            aspect_ratio="9:16",
            caption_style="clean",
            instructions=None,
            target_clip_count=1,
            hardware_mode="cpu",
            smart_framing=False,
        )

        if metadata_in_db is not None:
            update_job_status(job_id=job_id, status="transcribing", stage="Validated", metadata=metadata_in_db)

        # Setup transcript and candidate
        transcript_data = {
            "segments": [
                {
                    "id": 1,
                    "start": 0.5,
                    "end": 2.5,
                    "text": "Hello world audio test",
                    "words": [
                        {"word": "Hello", "start": 0.5, "end": 1.0},
                        {"word": "world", "start": 1.0, "end": 1.5},
                        {"word": "audio", "start": 1.5, "end": 2.0},
                        {"word": "test", "start": 2.0, "end": 2.5},
                    ],
                }
            ]
        }
        save_transcript_atomic(transcript_data, job_dir / "transcript.json")
        select_and_persist_candidates(
            job_id=job_id,
            job_dir=job_dir,
            source_duration=3.0,
            durations=[2],
            target_clip_count=1,
        )
        return job_id, job_dir

    def test_missing_metadata_preserves_audio_from_source(self):
        """When job_record has no metadata, render probes the source and retains audio stream."""
        job_id, job_dir = self._setup_job_with_source(has_audio=True, metadata_in_db=None)
        try:
            render_res = render_candidate_clip(job_id=job_id, candidate_id="cand_1", smart_framing=False)
            out_mp4: Path = render_res["file_path"]
            self.assertTrue(out_mp4.exists())
            probed = probe_video(out_mp4)
            self.assertTrue(probed["has_audio"], "Audio stream was stripped when metadata was missing!")
            self.assertTrue(render_res["metadata"]["has_audio"])
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)

    def test_metadata_missing_has_audio_triggers_probe(self):
        """When metadata dict exists but has_audio key is missing, probing discovers audio."""
        partial_meta = {"width": 1280, "height": 720, "duration_seconds": 3.0}
        job_id, job_dir = self._setup_job_with_source(has_audio=True, metadata_in_db=partial_meta)
        try:
            render_res = render_candidate_clip(job_id=job_id, candidate_id="cand_1", smart_framing=False)
            out_mp4: Path = render_res["file_path"]
            probed = probe_video(out_mp4)
            self.assertTrue(probed["has_audio"], "Audio stream was not detected from probe fallback!")
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)

    def test_genuinely_silent_source_remains_silent(self):
        """When source video has no audio track, render explicitly excludes audio with -an."""
        job_id, job_dir = self._setup_job_with_source(has_audio=False, metadata_in_db=None)
        try:
            render_res = render_candidate_clip(job_id=job_id, candidate_id="cand_1", smart_framing=False)
            out_mp4: Path = render_res["file_path"]
            probed = probe_video(out_mp4)
            self.assertFalse(probed["has_audio"], "Silent source should not gain audio stream!")
            self.assertFalse(render_res["metadata"]["has_audio"])
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)

    def test_explicit_valid_metadata_honored(self):
        """When trustworthy metadata with has_audio is provided, it is honored directly."""
        meta_with_audio = {"width": 1280, "height": 720, "duration_seconds": 3.0, "has_audio": True}
        job_id, job_dir = self._setup_job_with_source(has_audio=True, metadata_in_db=meta_with_audio)
        try:
            with patch("app.render.probe_video", wraps=probe_video) as mock_probe:
                render_res = render_candidate_clip(job_id=job_id, candidate_id="cand_1", smart_framing=False)
                # probe_video should NOT be called for source video since metadata has valid has_audio and dimensions
                for call_args in mock_probe.call_args_list:
                    arg_path = call_args[0][0]
                    self.assertNotIn("source", str(arg_path).lower(), "Source video should not be probed when metadata is provided")
                self.assertTrue(render_res["metadata"]["has_audio"])
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)

    def test_probe_failure_raises_render_error_rather_than_stripping_audio(self):
        """If source probing fails when metadata is missing, raises RenderError instead of stripping audio."""
        job_id, job_dir = self._setup_job_with_source(has_audio=True, metadata_in_db=None)
        try:
            with patch("app.render.probe_video", side_effect=MediaValidationError("PROBE_FAIL", "Corrupt video")):
                with self.assertRaises(RenderError) as ctx:
                    render_candidate_clip(job_id=job_id, candidate_id="cand_1", smart_framing=False)
                self.assertEqual(ctx.exception.code, "PROBE_FAIL")
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)


class TestPhase5BFix2FramingBoundaries(unittest.TestCase):
    """Fix 2 — P1: Validate framing cache candidate boundaries."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clipper_p5b_fix2_")
        self.workspace = Path(self.temp_dir)
        self.video_path = self.workspace / "test_framing.mp4"
        create_synthetic_test_video(self.video_path, duration_sec=10.0, has_audio=False)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_exact_matching_boundaries_reuse_cache(self):
        """Matching boundaries (start_sec, end_sec) cleanly reuse cached framing result."""
        cache_file = self.workspace / "framing.json"
        res1 = resolve_smart_framing(
            video_path=self.video_path,
            start_sec=2.0,
            end_sec=5.0,
            source_w=1280,
            source_h=720,
            target_w=720,
            target_h=1280,
            smart_framing=True,
            cache_path=cache_file,
        )
        self.assertFalse(res1.cached)
        self.assertTrue(cache_file.exists())

        # Read cache file and ensure start_sec and end_sec were written
        with open(cache_file, "r") as f:
            data = json.load(f)
        self.assertEqual(data.get("start_sec"), 2.0)
        self.assertEqual(data.get("end_sec"), 5.0)

        # Second call with exact boundaries
        res2 = resolve_smart_framing(
            video_path=self.video_path,
            start_sec=2.0,
            end_sec=5.0,
            source_w=1280,
            source_h=720,
            target_w=720,
            target_h=1280,
            smart_framing=True,
            cache_path=cache_file,
        )
        self.assertTrue(res2.cached)
        self.assertEqual(res2.crop_x, res1.crop_x)

    def test_changed_boundary_invalidates_cache(self):
        """Changed boundary (e.g. candidate re-selection) triggers cache miss and recomputes."""
        cache_file = self.workspace / "framing.json"
        res1 = resolve_smart_framing(
            video_path=self.video_path,
            start_sec=1.0,
            end_sec=4.0,
            source_w=1280,
            source_h=720,
            target_w=720,
            target_h=1280,
            smart_framing=True,
            cache_path=cache_file,
        )
        self.assertFalse(res1.cached)

        # Call with different window: [5.0, 8.0]
        res2 = resolve_smart_framing(
            video_path=self.video_path,
            start_sec=5.0,
            end_sec=8.0,
            source_w=1280,
            source_h=720,
            target_w=720,
            target_h=1280,
            smart_framing=True,
            cache_path=cache_file,
        )
        self.assertFalse(res2.cached, "Different candidate window must not reuse stale framing cache!")

        with open(cache_file, "r") as f:
            updated_data = json.load(f)
        self.assertEqual(updated_data.get("start_sec"), 5.0)
        self.assertEqual(updated_data.get("end_sec"), 8.0)

    def test_boundary_tolerance_within_0_05s(self):
        """Timestamps within 0.05s tolerance are treated as matching."""
        cache_file = self.workspace / "framing.json"
        resolve_smart_framing(
            video_path=self.video_path,
            start_sec=2.00,
            end_sec=5.00,
            source_w=1280,
            source_h=720,
            target_w=720,
            target_h=1280,
            smart_framing=True,
            cache_path=cache_file,
        )

        # Difference of 0.03s is within 0.05s tolerance
        res = resolve_smart_framing(
            video_path=self.video_path,
            start_sec=2.03,
            end_sec=4.98,
            source_w=1280,
            source_h=720,
            target_w=720,
            target_h=1280,
            smart_framing=True,
            cache_path=cache_file,
        )
        self.assertTrue(res.cached)

    def test_legacy_and_malformed_cache_files_trigger_safe_recomputation(self):
        """Cache missing start_sec/end_sec (legacy) or malformed json triggers safe recomputation."""
        cache_file = self.workspace / "framing.json"

        # Legacy format without start_sec / end_sec
        legacy_data = {
            "mode": "smart_static",
            "has_subject": False,
            "target_w": 720,
            "target_h": 1280,
            "smart_framing": True,
            "crop_x": 280,
            "crop_y": 0,
        }
        with open(cache_file, "w") as f:
            json.dump(legacy_data, f)

        res = resolve_smart_framing(
            video_path=self.video_path,
            start_sec=2.0,
            end_sec=5.0,
            source_w=1280,
            source_h=720,
            target_w=720,
            target_h=1280,
            smart_framing=True,
            cache_path=cache_file,
        )
        self.assertFalse(res.cached, "Legacy cache without timestamps must trigger recomputation!")

        # Corrupt JSON
        with open(cache_file, "w") as f:
            f.write("{malformed")
        res_corrupt = resolve_smart_framing(
            video_path=self.video_path,
            start_sec=2.0,
            end_sec=5.0,
            source_w=1280,
            source_h=720,
            target_w=720,
            target_h=1280,
            smart_framing=True,
            cache_path=cache_file,
        )
        self.assertFalse(res_corrupt.cached)


class TestPhase5BFix3SourceIdentityBinding(unittest.TestCase):
    """Fix 3 — P2: Bind cached artifacts to source identity."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clipper_p5b_fix3_")
        self.workspace = Path(self.temp_dir)
        self.db_path = self.workspace / "test.db"
        self.jobs_dir = self.workspace / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.patch_db = patch("app.config.settings.DB_PATH", self.db_path)
        self.patch_jobs = patch("app.config.settings.JOBS_DIR", self.jobs_dir)
        self.patch_render_jobs = patch("app.render.settings.JOBS_DIR", self.jobs_dir)
        self.patch_db.start()
        self.patch_jobs.start()
        self.patch_render_jobs.start()
        init_db()

    def tearDown(self):
        self.patch_db.stop()
        self.patch_jobs.stop()
        self.patch_render_jobs.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_compute_source_identity_consistency_and_sensitivity(self):
        """compute_source_identity produces identical tokens for same file, different tokens if modified."""
        test_file = self.workspace / "ident.mp4"
        create_synthetic_test_video(test_file, duration_sec=2.0)
        id1 = compute_source_identity(test_file)
        id2 = compute_source_identity(test_file)
        self.assertEqual(id1, id2)
        self.assertTrue(len(id1) > 0)

        # Modifying file changes identity
        time.sleep(0.01)
        with open(test_file, "ab") as f:
            f.write(b"extra_bytes")
        id3 = compute_source_identity(test_file)
        self.assertNotEqual(id1, id3)

    def test_audio_cache_binds_source_identity(self):
        """load_audio_features rejects cache if source_identity differs."""
        cache_path = self.workspace / "audio_features.json"
        profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=10.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=20,
            dbfs_curve=[-20.0] * 20,
            noise_floor_dbfs=-30.0,
            speech_ceiling_dbfs=-10.0,
            median_dbfs=-18.0,
            is_valid=True,
            source_identity="1000_123456789",
        )
        save_audio_features_atomic(profile, cache_path)

        # Matching source identity loads
        loaded_match = load_audio_features(cache_path, expected_source_identity="1000_123456789")
        self.assertIsNotNone(loaded_match)

        # Mismatched source identity rejects
        loaded_mismatch = load_audio_features(cache_path, expected_source_identity="9999_987654321")
        self.assertIsNone(loaded_mismatch)

    def test_same_size_different_mtime_invalidates_source_identity(self):
        """Preserving file size but changing modification timestamp invalidates source identity."""
        test_file = self.workspace / "same_size.mp4"
        test_file.write_bytes(b"fixed_size_dummy_payload_bytes_12345")
        id_orig = compute_source_identity(test_file)

        # Update mtime by 100 seconds without touching size
        st = test_file.stat()
        os.utime(test_file, (st.st_atime, st.st_mtime + 100))
        id_updated = compute_source_identity(test_file)

        self.assertNotEqual(id_orig, id_updated, "Source identity should change when mtime changes even if size is identical!")

    def test_missing_or_malformed_identity_never_permits_unsafe_cache_reuse(self):
        """Missing or malformed identity in cache files rejects cache reuse."""
        cache_path = self.workspace / "audio_features_no_id.json"
        # Audio feature profile with empty/missing source_identity
        profile_no_id = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=10.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=20,
            dbfs_curve=[-20.0] * 20,
            noise_floor_dbfs=-30.0,
            speech_ceiling_dbfs=-10.0,
            median_dbfs=-18.0,
            is_valid=True,
            source_identity=None,
        )
        save_audio_features_atomic(profile_no_id, cache_path)

        # When an expected source identity is provided, missing source_identity must be rejected
        loaded = load_audio_features(cache_path, expected_source_identity="some_source_identity")
        self.assertIsNone(loaded, "Cache without source_identity should not be reused when source identity is expected!")

    def test_render_rejects_cached_clip_if_source_video_replaced(self):
        """render_candidate_clip re-renders if source video in job was replaced."""
        job_id = f"job_repl_{uuid.uuid4().hex[:8]}"
        job_dir = settings.JOBS_DIR / job_id
        source_dir = job_dir / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        source_file = source_dir / "video.mp4"

        # 1. Create first source video (440Hz tone)
        create_synthetic_test_video(source_file, duration_sec=3.0, tone_freq=440)
        probed_1 = probe_video(source_file)

        create_job(
            job_id=job_id,
            original_filename="video.mp4",
            safe_filename="video.mp4",
            source_path=source_file,
            file_size_bytes=source_file.stat().st_size,
            durations=[2],
            aspect_ratio="9:16",
            caption_style="clean",
            instructions=None,
            target_clip_count=1,
            hardware_mode="cpu",
            smart_framing=False,
        )
        update_job_status(job_id=job_id, status="transcribing", stage="Validated", metadata=probed_1)

        transcript_data = {
            "segments": [{"id": 1, "start": 0.5, "end": 2.5, "text": "Clip replacement test", "words": []}]
        }
        save_transcript_atomic(transcript_data, job_dir / "transcript.json")
        select_and_persist_candidates(job_id=job_id, job_dir=job_dir, source_duration=3.0, durations=[2], target_clip_count=1)

        try:
            # First render
            res1 = render_candidate_clip(job_id=job_id, candidate_id="cand_1", smart_framing=False)
            self.assertFalse(res1["cached"])
            orig_src_id = res1["metadata"].get("source_identity")
            self.assertTrue(orig_src_id)

            # Second call on same video returns cached
            res_cached = render_candidate_clip(job_id=job_id, candidate_id="cand_1", smart_framing=False)
            self.assertTrue(res_cached["cached"])

            # 2. Replace source file with different video content
            time.sleep(0.01)
            create_synthetic_test_video(source_file, duration_sec=3.0, tone_freq=880)
            new_src_id = compute_source_identity(source_file)
            self.assertNotEqual(orig_src_id, new_src_id)

            # Render should detect source replacement and NOT return cached clip
            res_replaced = render_candidate_clip(job_id=job_id, candidate_id="cand_1", smart_framing=False)
            self.assertFalse(res_replaced["cached"], "Stale rendered MP4 was returned after source file was replaced!")
            self.assertEqual(res_replaced["metadata"].get("source_identity"), new_src_id)

        finally:
            shutil.rmtree(job_dir, ignore_errors=True)

    def test_transcription_revalidates_audio_features_on_source_replacement(self):
        """transcribe_video_job re-extracts audio features when source video identity changed."""
        job_id = f"job_trans_reval_{uuid.uuid4().hex[:8]}"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        source_dir = job_dir / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        source_file = source_dir / "video.mp4"

        create_synthetic_test_video(source_file, duration_sec=3.0)
        old_id = "stale_id_9999"

        # Pre-seed audio_features.json with stale source identity
        stale_profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=3.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=6,
            dbfs_curve=[-30.0] * 6,
            noise_floor_dbfs=-40.0,
            speech_ceiling_dbfs=-10.0,
            median_dbfs=-30.0,
            is_valid=True,
            source_identity=old_id,
        )
        audio_feat_path = job_dir / "audio_features.json"
        save_audio_features_atomic(stale_profile, audio_feat_path)

        try:
            # Run transcribe_video_job (uses mock or real faster-whisper)
            with patch.object(settings, "MOCK_TRANSCRIPTION", True):
                transcribe_video_job(
                    job_id=job_id,
                    video_path=source_file,
                    job_dir=job_dir,
                    has_audio=True,
                    video_duration=3.0,
                    device="cpu",
                    compute_type="int8",
                )

            # Verify that audio_features.json was re-extracted with the active source identity
            current_src_id = compute_source_identity(source_file)
            reloaded = load_audio_features(audio_feat_path)
            self.assertIsNotNone(reloaded)
            self.assertEqual(reloaded.source_identity, current_src_id, "Stale audio features were not updated!")

        finally:
            shutil.rmtree(job_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
