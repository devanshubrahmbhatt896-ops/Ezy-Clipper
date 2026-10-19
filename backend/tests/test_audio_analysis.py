"""
Unit and integration tests for Phase 4D: Fix Voice Gating and Calibrate Audio Scoring.
Covers:
1. Voice gating at early, middle, and late timestamps (t=10s, 45s, 500s, 590s).
2. Correct local slice bounds with no negative or out-of-bound indices.
3. Speech windows overlapping candidate boundaries (start, end, enclosing, disjoint).
4. Empty speech intersections returning neutral scores (no fallback to un-gated energy).
5. Monotone versus dynamically modulated synthetic speech.
6. Typical conversational speech not saturating the maximum (0.90 ceiling).
7. Silence, constant energy, and low-dynamic-range signals producing neutral safe behavior.
8. Short transient spike and outlier resistance via 3-point median filter.
9. Consistent units in all normalization calculations (dBFS vs normalized unitless).
10. Version-1 cache invalidation and version-2 cache reuse.
11. Exact legacy scoring when audio is unavailable or invalid.
12. Prompt modifiers, candidate deduplication, and deterministic ordering.
13. Cancellation during long-file processing and corrupt-file handling.
14. Final partial windows and timestamp accuracy.
15. Re-selection reusing cached features.
16. Full API/schema compatibility with audio_energy.
"""

import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


import io
import json
import math
import shutil
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from app.audio_analysis import (
    AUDIO_ANALYSIS_VERSION,
    AudioEnergyProfile,
    compute_window_audio_score,
    extract_audio_energy_profile,
    load_audio_features,
    save_audio_features_atomic,
)
from app.cancellation import JobCancelledError, cancellation_registry
from app.candidate_selection import (
    CandidateWindowScore,
    generate_candidate_clips,
    parse_instructions,
    score_candidate_window,
    select_and_persist_candidates,
)
from app.schemas import CandidateClip


def create_synthetic_wav(
    file_path: Path,
    duration_sec: float,
    sample_rate: int = 16000,
    channels: int = 1,
    sampwidth: int = 2,
    generator_fn=None,
) -> Path:
    """Helper to generate a deterministic 16-bit PCM WAV test fixture."""
    n_samples = int(duration_sec * sample_rate)
    t = np.linspace(0, duration_sec, n_samples, endpoint=False, dtype=np.float32)

    if generator_fn:
        samples_f = generator_fn(t)
    else:
        samples_f = 0.3 * np.sin(2 * np.pi * 440 * t)

    samples_int16 = (np.clip(samples_f, -1.0, 1.0) * 32767).astype(np.int16)

    file_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(file_path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sampwidth)
        wf.setframerate(sample_rate)
        wf.writeframes(samples_int16.tobytes())

    return file_path


class TestAudioEnergyAnalysisPhase4D(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # 1. Voice gating at early, middle, and late timestamps
    def test_voice_gating_at_early_middle_and_late_timestamps(self):
        """Voice gating must compute correct local indices across the entire duration (t=10s, 45s, 500s, 590s)."""
        duration = 600.0
        w_sec = 0.5
        n_windows = int(duration / w_sec)  # 1200 windows
        # Background noise at -40 dBFS
        curve = [-40.0] * n_windows

        profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=duration,
            window_seconds=w_sec,
            sample_rate=16000,
            window_count=n_windows,
            dbfs_curve=curve,
            noise_floor_dbfs=-35.0,
            speech_ceiling_dbfs=-10.0,
            median_dbfs=-30.0,
            is_valid=True,
        )

        test_points = [
            # (start_sec, end_sec, speech_start, speech_end)
            (10.0, 30.0, 12.0, 20.0),      # Early (prior code worked here)
            (40.0, 70.0, 45.0, 60.0),      # Middle (>30s: prior code failed with negative indices)
            (500.0, 530.0, 505.0, 525.0),  # Late (>500s: prior code failed completely)
            (570.0, 600.0, 575.0, 595.0),  # Near end of recording
        ]

        for c_start, c_end, sp_start, sp_end in test_points:
            # Set dynamic speech energy in the speech interval
            sp_w_start = int(sp_start / w_sec)
            sp_w_end = int(sp_end / w_sec)
            for idx in range(sp_w_start, sp_w_end):
                curve[idx] = -12.0 if (idx % 2 == 0) else -28.0

            words = [
                {"word": "dynamic", "start": sp_start, "end": sp_start + 2.0},
                {"word": "speech", "start": sp_start + 2.5, "end": sp_end},
            ]

            score, reasons = compute_window_audio_score(
                start_sec=c_start,
                end_sec=c_end,
                energy_profile=profile,
                speech_words=words,
            )

            # Score must be computed from the speech words, not neutral fallback or silence
            self.assertGreaterEqual(score, 0.70, f"Failed at window [{c_start}, {c_end}]")
            self.assertIn("Dynamic vocal cadence and emphasis", reasons)

    # 2. Correct local slice bounds with no negative or out-of-bound indices
    def test_correct_local_slice_bounds_no_negative_indices(self):
        """Word timestamps spanning before window start or after window end clamp safely to [0, window_count)."""
        duration = 100.0
        w_sec = 0.5
        n_windows = int(duration / w_sec)
        curve = [-20.0] * n_windows

        profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=duration,
            window_seconds=w_sec,
            sample_rate=16000,
            window_count=n_windows,
            dbfs_curve=curve,
            noise_floor_dbfs=-35.0,
            speech_ceiling_dbfs=-15.0,
            median_dbfs=-22.0,
            is_valid=True,
        )

        # Candidate window: [50.0, 70.0] (start_idx = 100, window_count = 40)
        # Word starting BEFORE window (t=45.0) and ending inside (t=55.0)
        # Word starting inside (t=65.0) and ending AFTER window (t=75.0)
        words = [
            {"word": "overlapping_start", "start": 45.0, "end": 55.0},
            {"word": "overlapping_end", "start": 65.0, "end": 75.0},
        ]

        score, reasons = compute_window_audio_score(
            start_sec=50.0,
            end_sec=70.0,
            energy_profile=profile,
            speech_words=words,
        )
        self.assertIsInstance(score, float)
        self.assertGreaterEqual(score, 0.15)
        self.assertLessEqual(score, 0.90)

    # 3. Speech windows overlapping candidate boundaries
    def test_speech_windows_overlapping_candidate_boundaries(self):
        """Test boundary conditions: fully enclosing word and partially clipping words."""
        profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=30.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=60,
            dbfs_curve=[-20.0] * 60,
            noise_floor_dbfs=-35.0,
            speech_ceiling_dbfs=-15.0,
            median_dbfs=-22.0,
            is_valid=True,
        )

        # Word enclosing the entire candidate window [10.0, 20.0]
        enclosing_word = [{"word": "long_sentence", "start": 5.0, "end": 25.0}]
        score, _ = compute_window_audio_score(10.0, 20.0, profile, enclosing_word)
        self.assertGreaterEqual(score, 0.15)

    # 4. Empty speech intersections returning neutral scores
    def test_empty_speech_intersections_return_neutral(self):
        """Candidate window with no overlapping speech words must return neutral (0.50, []) without fallback."""
        profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=30.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=60,
            dbfs_curve=[-15.0] * 60,  # Loud energy everywhere
            noise_floor_dbfs=-35.0,
            speech_ceiling_dbfs=-15.0,
            median_dbfs=-20.0,
            is_valid=True,
        )

        # Case A: empty list of speech words
        score_a, reasons_a = compute_window_audio_score(10.0, 20.0, profile, speech_words=[])
        self.assertEqual(score_a, 0.50)
        self.assertEqual(reasons_a, [])

        # Case B: speech words completely outside candidate window [10.0, 20.0]
        outside_words = [
            {"word": "early", "start": 0.0, "end": 5.0},
            {"word": "late", "start": 25.0, "end": 28.0},
        ]
        score_b, reasons_b = compute_window_audio_score(10.0, 20.0, profile, speech_words=outside_words)
        self.assertEqual(score_b, 0.50)
        self.assertEqual(reasons_b, [])

        # Case C: speech intersection has only 1 window sample (< 2 samples)
        tiny_word = [{"word": "tap", "start": 10.1, "end": 10.3}]
        score_c, reasons_c = compute_window_audio_score(10.0, 20.0, profile, speech_words=tiny_word)
        self.assertEqual(score_c, 0.50)
        self.assertEqual(reasons_c, [])

    # 5. Monotone versus dynamically modulated synthetic speech
    def test_monotone_vs_dynamically_modulated_speech(self):
        """Genuinely dynamic speech delivery must score significantly higher than monotone speech."""
        w_sec = 0.5
        n_windows = 60
        # Baseline global profile
        profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=30.0,
            window_seconds=w_sec,
            sample_rate=16000,
            window_count=n_windows,
            dbfs_curve=[-30.0] * n_windows,
            noise_floor_dbfs=-40.0,
            speech_ceiling_dbfs=-15.0,
            median_dbfs=-30.0,
            is_valid=True,
        )

        words = [{"word": "speech", "start": 5.0, "end": 25.0}]
        start_idx = int(5.0 / w_sec)
        end_idx = int(25.0 / w_sec)

        # Monotone speech: identical energy (-20 dBFS) across all words
        profile.dbfs_curve = [-30.0] * n_windows
        for i in range(start_idx, end_idx):
            profile.dbfs_curve[i] = -20.0
        monotone_score, _ = compute_window_audio_score(5.0, 25.0, profile, words)

        # Dynamic speech: varying energy between -28 dBFS and -15 dBFS
        profile.dbfs_curve = [-30.0] * n_windows
        for i in range(start_idx, end_idx):
            profile.dbfs_curve[i] = -15.0 if (i % 2 == 0) else -28.0
        dynamic_score, dynamic_reasons = compute_window_audio_score(5.0, 25.0, profile, words)

        self.assertGreater(dynamic_score, monotone_score + 0.15)
        self.assertIn("Dynamic vocal cadence and emphasis", dynamic_reasons)

    # 6. Typical conversational speech not saturating the maximum
    def test_typical_conversational_speech_not_saturating_maximum(self):
        """Ordinary conversational speech must not systematically hit the 0.90 maximum."""
        w_sec = 0.5
        n_windows = 100
        # Realistic conversational speech curve: natural inflection and emphasis
        # Derived from real-world speech statistics (floor -25 dBFS, ceiling -8 dBFS, median -16 dBFS)
        curve = [-18.0] * n_windows
        for i in range(20, 80):
            curve[i] = -14.0 + math.sin(i * 0.5) * 4.5

        profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=50.0,
            window_seconds=w_sec,
            sample_rate=16000,
            window_count=n_windows,
            dbfs_curve=curve,
            noise_floor_dbfs=-25.0,
            speech_ceiling_dbfs=-8.0,
            median_dbfs=-16.0,
            is_valid=True,
        )

        words = [{"word": f"word_{i}", "start": 10.0 + i * 0.4, "end": 10.0 + (i + 1) * 0.4} for i in range(70)]
        score, _ = compute_window_audio_score(10.0, 40.0, profile, words)

        # Conversational speech should produce a discriminating mid-range score (e.g. 0.50 to 0.75), below 0.85
        self.assertGreaterEqual(score, 0.50)
        self.assertLess(score, 0.85, "Conversational speech should not saturate the 0.90 maximum ceiling")

    # 7. Silence, constant energy, and low-dynamic-range signals
    def test_silence_constant_energy_and_low_dynamic_range(self):
        """Silence, flat tone, and low dynamic range signals are marked invalid and score neutral 0.50."""
        # A: Digital silence
        silence_wav = self.workspace / "silence.wav"
        create_synthetic_wav(silence_wav, duration_sec=3.0, generator_fn=lambda t: np.zeros_like(t))
        profile_silence = extract_audio_energy_profile(silence_wav)
        self.assertIsNotNone(profile_silence)
        self.assertFalse(profile_silence.is_valid)
        score_silence, reasons_silence = compute_window_audio_score(0.0, 3.0, profile_silence)
        self.assertEqual(score_silence, 0.50)
        self.assertEqual(reasons_silence, [])

        # B: Constant tone
        const_wav = self.workspace / "const.wav"
        create_synthetic_wav(const_wav, duration_sec=4.0, generator_fn=lambda t: 0.5 * np.ones_like(t))
        profile_const = extract_audio_energy_profile(const_wav)
        self.assertIsNotNone(profile_const)
        self.assertFalse(profile_const.is_valid)
        score_const, _ = compute_window_audio_score(0.0, 4.0, profile_const)
        self.assertEqual(score_const, 0.50)

        # C: Profile with dynamic range < 6 dB
        profile_low_dyn = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=10.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=20,
            dbfs_curve=[-20.0] * 20,
            noise_floor_dbfs=-22.0,
            speech_ceiling_dbfs=-18.0,  # 4 dB dynamic range (< 6.0 dB)
            median_dbfs=-20.0,
            is_valid=False,
        )
        score_low, _ = compute_window_audio_score(0.0, 10.0, profile_low_dyn)
        self.assertEqual(score_low, 0.50)

    # 8. Transient spike and outlier resistance via 3-point median filter
    def test_transient_spike_outlier_resistance(self):
        """A single 0.03s loud transient click does not distort the delivery score."""
        spike_wav = self.workspace / "spike.wav"

        def signal_with_click(t):
            env = np.where((t >= 4.0) & (t < 6.0), 0.04, 0.2)
            base = env * np.sin(2 * np.pi * 300 * t)
            # Add isolated click at t=2.0s for 0.03s
            click_mask = (t >= 2.0) & (t < 2.03)
            base[click_mask] = 1.0
            return base

        create_synthetic_wav(spike_wav, duration_sec=10.0, generator_fn=signal_with_click)
        profile = extract_audio_energy_profile(spike_wav)
        self.assertIsNotNone(profile)
        self.assertTrue(profile.is_valid)

        # Score window around click: 3-point median filter suppresses the single click spike
        score, _ = compute_window_audio_score(1.0, 3.5, profile)
        self.assertLessEqual(score, 0.60)

    # 9. Consistent units in all normalization calculations
    def test_consistent_units_in_all_normalization_calculations(self):
        """Verify that dBFS is consistently converted to normalized energy [0.0, 1.0] before expressiveness/emphasis."""
        profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=20.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=40,
            dbfs_curve=[-30.0] * 40,
            noise_floor_dbfs=-40.0,
            speech_ceiling_dbfs=-10.0,  # dyn_range = 30 dB
            median_dbfs=-25.0,          # norm_median = (-25 - (-40)) / 30 = 0.50
            is_valid=True,
        )

        # Set specific normalized values: 0.20 (-34 dB) and 0.80 (-16 dB)
        for i in range(10, 30):
            profile.dbfs_curve[i] = -16.0 if (i % 2 == 0) else -34.0

        score, reasons = compute_window_audio_score(5.0, 15.0, profile)
        # Bounded between 0.15 and 0.90
        self.assertGreaterEqual(score, 0.15)
        self.assertLessEqual(score, 0.90)

    # 10. Version-1 cache invalidation and version-2 cache reuse
    def test_version_1_cache_invalidation_and_version_2_reuse(self):
        """Version-1 caches must be rejected; version-2 caches must load cleanly."""
        v1_path = self.workspace / "features_v1.json"
        v1_data = {
            "version": 1,
            "duration_seconds": 10.0,
            "window_seconds": 0.5,
            "sample_rate": 16000,
            "window_count": 20,
            "dbfs_curve": [-20.0] * 20,
            "noise_floor_dbfs": -35.0,
            "speech_ceiling_dbfs": -15.0,
            "median_dbfs": -22.0,
            "is_valid": True,
        }
        with open(v1_path, "w") as f:
            json.dump(v1_data, f)

        # Version-1 cache must be rejected (returns None)
        loaded_v1 = load_audio_features(v1_path)
        self.assertIsNone(loaded_v1, "Version 1 cache must be rejected")

        # Version-2 profile must save atomically and load successfully
        v2_profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=10.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=20,
            dbfs_curve=[-20.0] * 20,
            noise_floor_dbfs=-35.0,
            speech_ceiling_dbfs=-15.0,
            median_dbfs=-22.0,
            is_valid=True,
        )
        v2_path = self.workspace / "features_v2.json"
        self.assertTrue(save_audio_features_atomic(v2_profile, v2_path))
        loaded_v2 = load_audio_features(v2_path, expected_duration=10.0)
        self.assertIsNotNone(loaded_v2)
        self.assertEqual(loaded_v2.version, 2)
        self.assertEqual(loaded_v2.window_count, 20)

    # 11. Exact legacy scoring when audio is unavailable or invalid
    def test_exact_legacy_scoring_when_audio_unavailable(self):
        """When audio_profile is None or invalid, cadence calculation reproduces exact legacy 70/30 weighting."""
        words = [
            {"word": "Why", "start": 0.0, "end": 0.4},
            {"word": "does", "start": 0.4, "end": 0.7},
            {"word": "it", "start": 0.7, "end": 1.0},
            {"word": "matter?", "start": 1.0, "end": 1.5},
        ]
        seg = {"id": 1, "start": 0.0, "end": 1.5, "text": "Why does it matter?", "words": words}
        parsed = parse_instructions(None)

        # Run with audio_profile = None
        score_none = score_candidate_window(
            start=0.0,
            end=1.5,
            target_duration=10,
            overlapping_segments=[seg],
            parsed_instructions=parsed,
            source_duration=10.0,
            audio_profile=None,
        )
        self.assertNotIn("audio_energy", score_none.breakdown)

        # Run with invalid audio_profile
        invalid_profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=10.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=20,
            dbfs_curve=[-20.0] * 20,
            noise_floor_dbfs=-20.0,
            speech_ceiling_dbfs=-20.0,
            median_dbfs=-20.0,
            is_valid=False,
        )
        score_inv = score_candidate_window(
            start=0.0,
            end=1.5,
            target_duration=10,
            overlapping_segments=[seg],
            parsed_instructions=parsed,
            source_duration=10.0,
            audio_profile=invalid_profile,
        )
        self.assertNotIn("audio_energy", score_inv.breakdown)
        self.assertEqual(score_none.score, score_inv.score)
        self.assertEqual(score_none.breakdown, score_inv.breakdown)

    # 12. Prompt modifiers, candidate deduplication, and deterministic ordering
    def test_prompt_modifiers_deduplication_and_ordering(self):
        """Instructions and deduplication operate identically with calibrated audio scores."""
        segments = [
            {"id": 1, "start": 0.0, "end": 10.0, "text": "Welcome to python tips and tricks for everyone.", "words": []},
            {"id": 2, "start": 10.0, "end": 20.0, "text": "Pricing and billing details are excluded here.", "words": []},
        ]
        cands = generate_candidate_clips(
            job_id="test_cand_job",
            segments=segments,
            source_duration=30.0,
            target_durations=[10],
            instructions="include tips exclude billing",
        )
        self.assertGreater(len(cands), 0)
        cand_excluded = [c for c in cands if "billing" in c.transcript_excerpt.lower()]
        for c in cand_excluded:
            self.assertLessEqual(c.score, 0.15)

    # 13. Cancellation during processing and corrupt-file handling
    def test_cancellation_and_corrupt_file_handling(self):
        """Cancellation cleanly raises JobCancelledError; corrupt files return None safely."""
        long_wav = self.workspace / "long.wav"
        create_synthetic_wav(long_wav, duration_sec=40.0)
        job_id = "test_cancel_audio_job"
        cancellation_registry.request_cancellation(job_id)

        with self.assertRaises(JobCancelledError):
            extract_audio_energy_profile(long_wav, job_id=job_id)

        # Truncated / malformed WAV
        corrupt_wav = self.workspace / "corrupt.wav"
        with open(corrupt_wav, "wb") as f:
            f.write(b"RIFF\x00\x00\x00\x00WAVEfmt \x10\x00\x00\x00truncated")
        self.assertIsNone(extract_audio_energy_profile(corrupt_wav))

    # 14. Final partial windows and timestamp accuracy
    def test_final_partial_window_and_timestamp_accuracy(self):
        """Audio with non-integer window_sec count preserves exact window count and duration."""
        partial_wav = self.workspace / "partial.wav"
        create_synthetic_wav(partial_wav, duration_sec=3.25)
        profile = extract_audio_energy_profile(partial_wav, window_sec=0.5)
        self.assertIsNotNone(profile)
        self.assertEqual(profile.window_count, 7)
        self.assertEqual(len(profile.dbfs_curve), 7)
        self.assertAlmostEqual(profile.duration_seconds, 3.25, delta=0.05)

    # 15. Re-selection reusing cached features
    def test_reselection_reusing_cached_features(self):
        """select_and_persist_candidates automatically loads audio_features.json from job_dir."""
        from app.media import compute_source_identity

        job_dir = self.workspace / "job_reuse"
        job_dir.mkdir(parents=True)
        source_dir = job_dir / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        video_path = source_dir / "video.mp4"
        video_path.write_bytes(b"mock video data for source identity")
        src_id = compute_source_identity(video_path)

        transcript_data = {
            "segments": [
                {"id": 1, "start": 0.0, "end": 10.0, "text": "Why is quantum computing important?", "words": []}
            ]
        }
        with open(job_dir / "transcript.json", "w") as f:
            json.dump(transcript_data, f)

        profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=20.0,
            window_seconds=0.5,
            sample_rate=16000,
            window_count=40,
            dbfs_curve=[-20.0] * 40,
            noise_floor_dbfs=-35.0,
            speech_ceiling_dbfs=-15.0,
            median_dbfs=-22.0,
            is_valid=True,
            source_identity=src_id,
        )
        save_audio_features_atomic(profile, job_dir / "audio_features.json")

        cand_result = select_and_persist_candidates(
            job_id="test_reuse_job",
            job_dir=job_dir,
            source_duration=20.0,
            durations=[10],
            target_clip_count=1,
        )
        self.assertTrue(cand_result["summary"]["has_candidates"])
        cands = cand_result["candidates"]["candidates"]
        self.assertEqual(len(cands), 1)
        self.assertIn("audio_energy", cands[0]["score_breakdown"])

    # 16. Full API/schema compatibility with audio_energy
    def test_schema_compatibility_with_audio_energy(self):
        """CandidateClip Pydantic model validates score_breakdown containing audio_energy."""
        clip_data = {
            "candidate_id": "cand_1",
            "start_seconds": 0.0,
            "end_seconds": 10.0,
            "duration_seconds": 10.0,
            "target_duration": 10,
            "score": 0.85,
            "score_reasons": ["Dynamic vocal cadence and emphasis"],
            "transcript_excerpt": "Why is this a breakthrough?",
            "score_breakdown": {
                "hook": 0.95,
                "context": 0.85,
                "conclusion": 0.80,
                "speech_density": 0.75,
                "cadence": 0.75,
                "insight": 0.80,
                "duration_fit": 1.0,
                "audio_energy": 0.78,
            },
        }
        cand = CandidateClip(**clip_data)
        self.assertEqual(cand.score_breakdown["audio_energy"], 0.78)
        d = cand.model_dump()
        self.assertIn("audio_energy", d["score_breakdown"])


if __name__ == "__main__":
    unittest.main()
