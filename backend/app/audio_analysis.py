"""
Lightweight, deterministic audio energy analysis module for Clipper AI.
Computes chunked RMS energy and dBFS from 16 kHz mono 16-bit PCM WAV files
produced for speech transcription.

Constraints:
- 100% offline, local-first.
- Zero extra dependencies (standard library wave + numpy).
- Incremental streaming (never loads full audio into RAM).
- Graceful degradation on missing, corrupt, or unsupported audio.
- Cooperative cancellation via cancellation_registry.
"""

import json
import logging
import math
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from app.cancellation import JobCancelledError, cancellation_registry
from app.config import settings

logger = logging.getLogger("clipper.audio_analysis")

AUDIO_ANALYSIS_VERSION = 2
DEFAULT_WINDOW_SEC = 0.5
MIN_DYNAMIC_RANGE_DB = 6.0
SILENCE_FLOOR_DBFS = -90.0


@dataclass
class AudioEnergyProfile:
    version: int
    duration_seconds: float
    window_seconds: float
    sample_rate: int
    window_count: int
    dbfs_curve: List[float]
    noise_floor_dbfs: float
    speech_ceiling_dbfs: float
    median_dbfs: float
    is_valid: bool = True
    source_identity: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Optional["AudioEnergyProfile"]:
        try:
            if not isinstance(data, dict):
                return None
            if data.get("version") != AUDIO_ANALYSIS_VERSION:
                logger.warning(
                    "Cached audio features version mismatch (got %s, expected %s)",
                    data.get("version"),
                    AUDIO_ANALYSIS_VERSION,
                )
                return None
            return cls(
                version=int(data["version"]),
                duration_seconds=float(data["duration_seconds"]),
                window_seconds=float(data["window_seconds"]),
                sample_rate=int(data["sample_rate"]),
                window_count=int(data["window_count"]),
                dbfs_curve=[float(x) for x in data["dbfs_curve"]],
                noise_floor_dbfs=float(data["noise_floor_dbfs"]),
                speech_ceiling_dbfs=float(data["speech_ceiling_dbfs"]),
                median_dbfs=float(data["median_dbfs"]),
                is_valid=bool(data.get("is_valid", True)),
                source_identity=data.get("source_identity"),
            )
        except Exception as exc:
            logger.warning("Failed to deserialize AudioEnergyProfile: %s", exc)
            return None


def extract_audio_energy_profile(
    wav_path: Path,
    job_id: Optional[str] = None,
    window_sec: float = DEFAULT_WINDOW_SEC,
    source_identity: Optional[str] = None,
) -> Optional[AudioEnergyProfile]:
    """
    Extract chunked RMS energy and dBFS curve from a 16 kHz mono 16-bit PCM WAV file.
    Streams chunks sequentially to ensure negligible memory consumption (< 1 MB).
    Honors cooperative cancellation.
    Returns None if file is missing, empty, or corrupt.
    """
    if not wav_path.exists() or wav_path.stat().st_size == 0:
        logger.warning("Audio file missing or empty for energy extraction: %s", wav_path)
        return None

    try:
        with wave.open(str(wav_path.resolve()), "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            total_frames = wf.getnframes()

            if total_frames <= 0:
                logger.warning("WAV file contains 0 frames: %s", wav_path)
                return None

            # Validate standard 16-bit PCM format
            if sampwidth != 2:
                logger.warning("Unsupported sample width: %d bytes (expected 2)", sampwidth)
                return None

            samples_per_window = max(1, int(framerate * window_sec))
            dbfs_values: List[float] = []
            frames_read = 0
            chunk_idx = 0

            while frames_read < total_frames:
                # Cooperative cancellation check every 50 chunks (~25s of audio)
                if chunk_idx % 50 == 0 and job_id:
                    cancellation_registry.check_cancelled(job_id)

                raw_bytes = wf.readframes(samples_per_window)
                if not raw_bytes:
                    break

                chunk_idx += 1
                samples = np.frombuffer(raw_bytes, dtype=np.int16)
                if n_channels > 1:
                    # Average channels if multi-channel
                    samples = samples.reshape(-1, n_channels).mean(axis=1).astype(np.int16)

                n_samples = len(samples)
                if n_samples == 0:
                    break

                frames_read += n_samples
                samples_float = samples.astype(np.float32)

                # Compute RMS with guards against empty/zero values
                mean_sq = float(np.mean(samples_float ** 2))
                rms = math.sqrt(max(0.0, mean_sq))

                # Compute dBFS: ratio vs maximum int16 amplitude (32768.0)
                # Clamp to prevent log10 of zero or non-finite values
                ratio = max(rms / 32768.0, 1e-9)
                dbfs = 20.0 * math.log10(ratio)
                dbfs = float(np.clip(dbfs, SILENCE_FLOOR_DBFS, 0.0))
                dbfs_values.append(round(dbfs, 1))

        if not dbfs_values:
            return None

        actual_duration = frames_read / float(framerate)
        dbfs_arr = np.array(dbfs_values, dtype=np.float32)

        # Robust percentiles across video
        floor_dbfs = float(np.percentile(dbfs_arr, 10))
        ceiling_dbfs = float(np.percentile(dbfs_arr, 95))
        median_dbfs = float(np.median(dbfs_arr))

        # Check for constant signal (silence or flat tone with zero dynamic contrast)
        dyn_range = ceiling_dbfs - floor_dbfs
        is_meaningful = (dyn_range >= 1.5) and (ceiling_dbfs > SILENCE_FLOOR_DBFS + 5.0)

        profile = AudioEnergyProfile(
            version=AUDIO_ANALYSIS_VERSION,
            duration_seconds=round(actual_duration, 2),
            window_seconds=round(window_sec, 2),
            sample_rate=framerate,
            window_count=len(dbfs_values),
            dbfs_curve=dbfs_values,
            noise_floor_dbfs=round(floor_dbfs, 1),
            speech_ceiling_dbfs=round(ceiling_dbfs, 1),
            median_dbfs=round(median_dbfs, 1),
            is_valid=is_meaningful,
            source_identity=source_identity,
        )

        logger.info(
            "Extracted audio energy profile: %d windows (%.1fs), median %.1f dBFS, dynamic range %.1f dB, valid=%s",
            len(dbfs_values),
            actual_duration,
            median_dbfs,
            dyn_range,
            is_meaningful,
        )
        return profile

    except JobCancelledError:
        raise
    except wave.Error as exc:
        logger.warning("Wave format error processing %s: %s", wav_path, exc)
        return None
    except Exception as exc:
        logger.warning("Unexpected error extracting audio energy profile: %s", exc)
        return None


def save_audio_features_atomic(profile: AudioEnergyProfile, output_path: Path) -> bool:
    """Save AudioEnergyProfile to JSON file atomically."""
    try:
        from app.storage import atomic_write_json
        atomic_write_json(output_path, profile.to_dict(), indent=2)
        return True
    except Exception as exc:
        logger.warning("Failed saving audio features to %s: %s", output_path, exc)
        return False


def load_audio_features(
    features_path: Path,
    expected_duration: Optional[float] = None,
    expected_source_identity: Optional[str] = None,
) -> Optional[AudioEnergyProfile]:
    """
    Load and validate cached AudioEnergyProfile from JSON file.
    Validates version, structure, source identity, and optional duration tolerance.
    """
    if not features_path.exists() or features_path.stat().st_size == 0:
        return None

    try:
        with open(features_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        profile = AudioEnergyProfile.from_dict(data)
        if profile is None:
            return None

        # Validate source identity if expected_source_identity is specified
        if expected_source_identity:
            cached_src_id = data.get("source_identity")
            if not cached_src_id or cached_src_id != expected_source_identity:
                logger.info(
                    "Cached audio features source identity mismatch (cached: %s, expected: %s)",
                    cached_src_id,
                    expected_source_identity,
                )
                return None

        # Check expected duration tolerance (within 2.5s) if specified
        if expected_duration and expected_duration > 0:
            if abs(profile.duration_seconds - expected_duration) > 2.5:
                logger.warning(
                    "Cached audio features duration mismatch (cached: %.1fs, expected: %.1fs)",
                    profile.duration_seconds,
                    expected_duration,
                )
                return None

        return profile
    except Exception as exc:
        logger.warning("Failed to load audio features from %s: %s", features_path, exc)
        return None


def compute_window_audio_score(
    start_sec: float,
    end_sec: float,
    energy_profile: Optional[AudioEnergyProfile],
    speech_words: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[float, List[str]]:
    """
    Compute a normalized, bounded audio delivery score (0.20 to 0.90) for candidate window.
    Combines energy profile with confirmed speech-word timestamps (voice-gating).

    Principles:
    - Never classify a clip as engaging simply because it is loud.
    - Measure vocal expressiveness (dynamic contrast) and relative emphasis.
    - Reject isolated transient spikes (mic pops, claps) via 90th percentile capping.
    - Return neutral score (0.50) if audio profile is missing, invalid, or speech samples insufficient.
    """
    # Neutral fallback
    neutral_score = 0.50
    if energy_profile is None or not energy_profile.is_valid:
        return neutral_score, []

    w_sec = energy_profile.window_seconds
    if w_sec <= 0.0 or not energy_profile.dbfs_curve:
        return neutral_score, []

    total_windows = len(energy_profile.dbfs_curve)
    start_idx = max(0, int(start_sec / w_sec))
    end_idx = min(total_windows, int(math.ceil(end_sec / w_sec)))
    window_count = end_idx - start_idx

    if window_count < 2:
        return neutral_score, []

    window_dbfs = energy_profile.dbfs_curve[start_idx:end_idx]

    # Voice-Gating: Filter energy windows that strictly overlap spoken speech words
    if speech_words is not None:
        speech_window_indices = set()
        for w in speech_words:
            w_start = float(w.get("start", 0.0))
            w_end = float(w.get("end", 0.0))
            if w_end > start_sec and w_start < end_sec:
                g_start = int(w_start / w_sec)
                g_end = int(math.ceil(w_end / w_sec))
                l_start = max(0, g_start - start_idx)
                l_end = min(window_count, g_end - start_idx)
                for k in range(l_start, l_end):
                    speech_window_indices.add(k)

        # Empty or insufficient speech intersection: follow documented neutral path
        if len(speech_window_indices) < 2:
            return neutral_score, []

        selected_dbfs = [window_dbfs[i] for i in sorted(speech_window_indices) if i < len(window_dbfs)]
    else:
        # If speech_words is explicitly None, evaluate window_dbfs directly
        selected_dbfs = window_dbfs

    if len(selected_dbfs) < 2:
        return neutral_score, []

    # Map windows to normalized energy [0.0, 1.0] relative to video bounds
    floor = energy_profile.noise_floor_dbfs
    ceiling = energy_profile.speech_ceiling_dbfs
    dyn_range = max(ceiling - floor, MIN_DYNAMIC_RANGE_DB)

    # Convert selected dBFS to normalized energy in [0.0, 1.0]
    norm_energy = [
        float(np.clip((val - floor) / dyn_range, 0.0, 1.0))
        for val in selected_dbfs
    ]

    # Apply 3-point median filtering to suppress isolated instantaneous impulse spikes (e.g. clicks, mic pops)
    if len(norm_energy) >= 3:
        padded = np.pad(norm_energy, (1, 1), mode="edge")
        filtered_energy = [float(np.median(padded[i : i + 3])) for i in range(len(norm_energy))]
    else:
        filtered_energy = norm_energy

    # 1. Expressiveness: standard deviation of normalized speech energy (calibrated so typical speech ~0.15 gives ~0.60)
    std_energy = float(np.std(filtered_energy))
    expressiveness = float(np.clip(std_energy / 0.25, 0.0, 1.0))

    # 2. Relative Emphasis: peak speech energy (P90) relative to global video median speech baseline
    p90 = float(np.percentile(filtered_energy, 90))
    median_norm = float(np.clip((energy_profile.median_dbfs - floor) / dyn_range, 0.0, 1.0))
    emphasis_delta = p90 - median_norm
    emphasis = float(np.clip(emphasis_delta / 0.50, 0.0, 1.0))

    # Composite audio score: calibrated in [0.15, 0.90]
    raw_score = 0.60 * expressiveness + 0.40 * emphasis
    final_audio_score = float(np.clip(0.15 + 0.75 * raw_score, 0.15, 0.90))

    reasons: List[str] = []
    if final_audio_score >= 0.70:
        reasons.append("Dynamic vocal cadence and emphasis")
    elif final_audio_score <= 0.35:
        reasons.append("Subdued or monotone speech delivery")

    return round(final_audio_score, 2), reasons
