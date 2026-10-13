import math
import time
from typing import Dict, Optional, Tuple

# Pipeline stage definitions (1 to 7)
PIPELINE_STAGES = [
    {"index": 1, "id": "downloading", "name": "Downloading or importing media", "weight": 0.15},
    {"index": 2, "id": "validating", "name": "Validating media stream", "weight": 0.05},
    {"index": 3, "id": "transcribing", "name": "Extracting audio & transcribing speech", "weight": 0.55},
    {"index": 4, "id": "selecting", "name": "Finding and ranking highlights", "weight": 0.05},
    {"index": 5, "id": "rendering", "name": "Rendering candidate clips", "weight": 0.12},
    {"index": 6, "id": "thumbnails", "name": "Generating clip thumbnails", "weight": 0.04},
    {"index": 7, "id": "finalizing", "name": "Finalizing project files", "weight": 0.04},
]

STAGE_LOOKUP = {s["id"]: s for s in PIPELINE_STAGES}

# Historical / throughput estimators:
# Faster-whisper transcription time as fraction of source duration:
# CPU (i5-13th gen, small int8): ~0.25 to 0.35 of audio length
# GPU (RTX 3050 CUDA, float16): ~0.04 to 0.08 of audio length
WHISPER_THROUGHPUT_FACTORS = {
    ("cpu", "small"): 0.30,
    ("cpu", "base"): 0.15,
    ("cpu", "tiny"): 0.08,
    ("cuda", "small"): 0.05,
    ("cuda", "base"): 0.03,
    ("cuda", "tiny"): 0.02,
}


class ETATracker:
    """Calculates realistic, smoothed remaining time and overall progress across 7 pipeline stages."""

    def __init__(self):
        # Per-job smoothing state: {job_id: last_eta}
        self._last_etas: Dict[str, float] = {}

    def calculate_eta_and_progress(
        self,
        job_id: str,
        stage_id: str,
        stage_progress: Optional[float],  # 0.0 to 100.0 or None
        elapsed_seconds: float,
        source_duration_sec: Optional[float] = None,
        file_size_bytes: Optional[int] = None,
        model_name: str = "small",
        device: str = "cpu",
        target_clip_count: int = 3,
        completed_clips_count: int = 0,
    ) -> Tuple[float, Optional[float], Dict[str, Any]]:
        """
        Returns:
        (overall_progress_pct, smoothed_eta_seconds, stage_info_dict)
        """
        stage_info = STAGE_LOOKUP.get(stage_id)
        if not stage_info:
            # Check if completed or failed
            if stage_id in ("completed", "Candidate selection complete"):
                return (100.0, 0.0, {"index": 7, "total": 7, "name": "Processing complete"})
            if stage_id in ("failed", "cancelled"):
                return (0.0, None, {"index": 0, "total": 7, "name": stage_id.capitalize()})
            return (0.0, None, {"index": 1, "total": 7, "name": stage_id})

        stage_idx = stage_info["index"]
        stage_weight = stage_info["weight"]

        # 1. Compute overall progress percentage
        # Sum completed stages weight
        prior_weight = sum(s["weight"] for s in PIPELINE_STAGES if s["index"] < stage_idx)
        current_stage_fraction = (stage_progress / 100.0) if stage_progress is not None else 0.3
        current_stage_fraction = max(0.0, min(1.0, current_stage_fraction))
        overall_progress = min(99.0, (prior_weight + (stage_weight * current_stage_fraction)) * 100.0)

        # 2. Compute remaining work in seconds
        # If we have measured throughput or source duration, compute realistic estimate
        raw_remaining: Optional[float] = None

        if source_duration_sec and source_duration_sec > 0:
            dev_key = "cuda" if "cuda" in device.lower() or "gpu" in device.lower() else "cpu"
            mod_key = model_name.lower() if model_name.lower() in ("tiny", "base", "small") else "small"
            factor = WHISPER_THROUGHPUT_FACTORS.get((dev_key, mod_key), 0.28)
            est_transcribe_total = max(2.0, source_duration_sec * factor)
            est_render_total = max(3.0, target_clip_count * 12.0)

            if stage_id in ("downloading", "importing"):
                # Download speed might be unknown or in progress
                raw_remaining = est_transcribe_total + est_render_total + 10.0
            elif stage_id == "validating":
                raw_remaining = est_transcribe_total + est_render_total + 5.0
            elif stage_id == "transcribing":
                progress_f = (stage_progress / 100.0) if stage_progress is not None else 0.1
                transcribe_rem = est_transcribe_total * max(0.05, 1.0 - progress_f)
                raw_remaining = transcribe_rem + est_render_total + 4.0
            elif stage_id == "selecting":
                raw_remaining = est_render_total + 3.0
            elif stage_id == "rendering":
                rendered_fraction = (completed_clips_count / max(1, target_clip_count))
                raw_remaining = max(1.0, est_render_total * (1.0 - rendered_fraction))
            elif stage_id == "thumbnails":
                raw_remaining = max(1.0, target_clip_count * 0.8)
            elif stage_id == "finalizing":
                raw_remaining = 1.0

        elif elapsed_seconds > 4.0 and overall_progress > 5.0:
            # Fallback estimation by measured elapsed time / progress
            est_total = (elapsed_seconds / (overall_progress / 100.0))
            raw_remaining = max(1.0, est_total - elapsed_seconds)

        smoothed_eta: Optional[float] = None
        if raw_remaining is not None and raw_remaining > 0:
            last_eta = self._last_etas.get(job_id)
            if last_eta is not None and abs(raw_remaining - last_eta) < 60:
                # Exponential smoothing (alpha = 0.3) to prevent large jumps
                smoothed_eta = round((0.3 * raw_remaining) + (0.7 * last_eta), 1)
            else:
                smoothed_eta = round(raw_remaining, 1)
            self._last_etas[job_id] = smoothed_eta

        stage_payload = {
            "index": stage_idx,
            "total": 7,
            "id": stage_info["id"],
            "name": stage_info["name"],
        }
        return (round(overall_progress, 1), smoothed_eta, stage_payload)

    def clear(self, job_id: str):
        self._last_etas.pop(job_id, None)


eta_tracker = ETATracker()
