"""
Phase 9: Centralized Self-Recovering Processing Engine for Ezy-Clipper.

Provides:
- Explicit error classification across 10 distinct categories.
- Bounded recovery policies with exponential backoff and jitter.
- Safe GPU-to-CPU fallback for transcription (CUDA -> CPU int8) and video rendering (NVENC -> libx264).
- Reusable artifact checkpoint verification (source media, transcription, candidate selection, rendered clips).
- Atomic state transitions and persistent SQLite recovery telemetry.
- Safe server restart recovery from checkpoints.
- Cancellation precedence over retrying.
"""

import json
import logging
import os
import random
import re
import shutil
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.cancellation import cancellation_registry, JobCancelledError
from app.config import settings

logger = logging.getLogger("ezy_clipper.recovery")

# Concurrency mutex to prevent duplicate workers from running the same job pipeline concurrently
_active_job_locks: Dict[str, threading.Lock] = {}
_active_job_guard = threading.Lock()


def get_job_pipeline_lock(job_id: str) -> threading.Lock:
    """Retrieve or create an exclusive execution lock for a job."""
    clean_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    with _active_job_guard:
        if clean_id not in _active_job_locks:
            _active_job_locks[clean_id] = threading.Lock()
        return _active_job_locks[clean_id]


class ErrorCategory(str, Enum):
    NETWORK_TRANSIENT = "network_transient"
    GPU_CUDA_RUNTIME = "gpu_cuda_runtime"
    NVENC_RUNTIME = "nvenc_runtime"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    MEDIA_CORRUPT_OR_UNSUPPORTED = "media_corrupt_or_unsupported"
    DEPENDENCY_MISSING = "dependency_missing"
    PERMISSION_ERROR = "permission_error"
    CANCELLATION = "cancellation"
    TRANSIENT_SUBPROCESS = "transient_subprocess"
    UNKNOWN = "unknown"


@dataclass
class RecoveryDecision:
    should_retry: bool
    action: str  # "retry_same_device", "switch_to_cpu", "fail_permanent", "cancelled"
    error_category: ErrorCategory
    user_message: str
    error_code: str
    error_action: str
    new_device: Optional[str] = None
    new_compute_type: Optional[str] = None
    backoff_seconds: float = 0.0


class RecoveryPolicyConfig:
    MAX_ATTEMPTS_PER_STAGE: int = 3
    MAX_ELAPSED_RECOVERY_SECONDS: float = 180.0
    INITIAL_BACKOFF_SECONDS: float = 1.0
    MAX_BACKOFF_SECONDS: float = 10.0
    JITTER_FACTOR: float = 0.25


def calculate_backoff(attempt: int, base: float = RecoveryPolicyConfig.INITIAL_BACKOFF_SECONDS) -> float:
    """Calculate exponential backoff with randomized jitter."""
    exp_backoff = base * (2 ** max(0, attempt - 1))
    capped = min(exp_backoff, RecoveryPolicyConfig.MAX_BACKOFF_SECONDS)
    jitter = random.uniform(-RecoveryPolicyConfig.JITTER_FACTOR * capped, RecoveryPolicyConfig.JITTER_FACTOR * capped)
    return max(0.2, round(capped + jitter, 2))


def classify_error(exc: Exception, stderr_text: str = "") -> Tuple[ErrorCategory, str, bool]:
    """
    Classify any runtime error into a standard category, normalized description,
    and initial retryability flag.
    """
    if isinstance(exc, JobCancelledError):
        return (ErrorCategory.CANCELLATION, "Operation was cancelled by user request.", False)

    err_str = str(exc).strip()
    code_str = getattr(exc, "code", "") or ""
    full_text = f"{code_str} {err_str} {stderr_text}".lower()

    # 1. User Cancellation
    if "cancelled" in full_text or "canceled" in full_text or "job_cancelled" in full_text:
        return (ErrorCategory.CANCELLATION, "Operation was cancelled by user request.", False)

    # 2. Resource Exhaustion (Disk space / System RAM)
    if (
        "no space left on device" in full_text
        or "insufficient disk space" in full_text
        or "disk full" in full_text
        or "enospc" in full_text
        or code_str == "INSUFFICIENT_DISK_SPACE"
    ):
        return (
            ErrorCategory.RESOURCE_EXHAUSTION,
            "Target storage volume has insufficient free space for processing.",
            False,
        )

    # 3. Media Format, Codec, Corrupt Stream, or Length Limits
    media_error_codes = {
        "NO_AUDIO_TRACK",
        "CORRUPT_MEDIA",
        "INVALID_EXTENSION",
        "UNSUPPORTED_CODEC",
        "DURATION_TOO_LONG",
        "DURATION_TOO_SHORT",
        "FILE_TOO_LARGE",
        "VALIDATION_FAILED",
        "INVALID_MEDIA_PATH",
    }
    if code_str in media_error_codes:
        return (ErrorCategory.MEDIA_CORRUPT_OR_UNSUPPORTED, err_str or "Media file is invalid or unsupported.", False)

    if (
        "no audio stream" in full_text
        or "does not contain an audio track" in full_text
        or "invalid data found when processing input" in full_text
        or "corrupt input" in full_text
        or "moov atom not found" in full_text
    ):
        return (
            ErrorCategory.MEDIA_CORRUPT_OR_UNSUPPORTED,
            "Media stream is corrupted or does not contain a supported audio/video track.",
            False,
        )

    # 4. NVENC Video Encoding Runtime Failures
    nvenc_signatures = (
        "h264_nvenc",
        "openencodesessionex",
        "initializeencoder",
        "no nvenc capable devices",
        "nvcuda.dll",
        "nvencodeapi",
        "driver does not support the required nvenc api",
    )
    if any(sig in full_text for sig in nvenc_signatures) or "nvenc" in full_text:
        return (
            ErrorCategory.NVENC_RUNTIME,
            "NVENC hardware encoder initialization or execution failed. CPU encoding (libx264) is available.",
            True,
        )

    # 5. CUDA / CTranslate2 / GPU Transcription Failures
    cuda_signatures = (
        "cublas64_12.dll",
        "cuda_unavailable",
        "cuda_dll_missing",
        "cuda out of memory",
        "cuda driver version is insufficient",
        "cublas failed",
        "nvcuda",
        "cuda runtime error",
        "cuda error",
        "device context",
    )
    if (
        any(sig in full_text for sig in cuda_signatures)
        or "cuda" in full_text
        or "cublas" in full_text
        or "cuda" in code_str.lower()
    ):
        return (
            ErrorCategory.GPU_CUDA_RUNTIME,
            "CUDA runtime or GPU memory initialization failed. CPU transcription (int8) is available.",
            True,
        )

    # 6. Missing Core Dependencies
    if "executable not found" in full_text or "ffmpeg not found" in full_text or "ffprobe not found" in full_text:
        return (ErrorCategory.DEPENDENCY_MISSING, "Required media executable (FFmpeg/FFprobe) is not found in PATH.", False)

    # 7. Permission Errors
    if isinstance(exc, PermissionError):
        # On Windows, error 32 means sharing violation (transient lock)
        if getattr(exc, "winerror", None) == 32 or "being used by another process" in full_text:
            return (
                ErrorCategory.TRANSIENT_SUBPROCESS,
                "Temporary file-sharing lock on Windows. Retrying with backoff.",
                True,
            )
        return (ErrorCategory.PERMISSION_ERROR, "Filesystem permission denied accessing workspace files.", False)

    # 8. Network or Download Interruption
    network_signatures = (
        "remotedisconnected",
        "connection reset",
        "connection refused",
        "temporary failure in name resolution",
        "timed out",
        "http error 502",
        "http error 503",
        "http error 504",
        "connection",
    )
    if isinstance(exc, (ConnectionError, TimeoutError)) or any(sig in full_text for sig in network_signatures):
        return (ErrorCategory.NETWORK_TRANSIENT, "Transient network or download stream interruption.", True)

    # 9. Transient Subprocess Timeouts
    if isinstance(exc, subprocess.TimeoutExpired):
        return (
            ErrorCategory.TRANSIENT_SUBPROCESS,
            f"Subprocess timed out after {getattr(exc, 'timeout', 'N/A')} seconds.",
            True,
        )

    # 10. Default / Unknown
    return (ErrorCategory.UNKNOWN, err_str or "Unexpected pipeline processing exception.", False)


def evaluate_recovery_action(
    job_id: str,
    stage: str,
    exc: Exception,
    attempt_count: int,
    elapsed_recovery_seconds: float,
    current_device: str = "cpu",
    stderr_text: str = "",
) -> RecoveryDecision:
    """
    Evaluate failure and produce an actionable RecoveryDecision.
    Respects attempt bounds, timeout limits, cancellation, and GPU-to-CPU fallback.
    """
    # 1. Cancellation Check
    if cancellation_registry.is_cancelled(job_id) or isinstance(exc, JobCancelledError):
        return RecoveryDecision(
            should_retry=False,
            action="cancelled",
            error_category=ErrorCategory.CANCELLATION,
            user_message="Job processing was cancelled by user request.",
            error_code="JOB_CANCELLED",
            error_action="Processing stopped.",
        )

    category, reason, is_retryable = classify_error(exc, stderr_text)

    # 2. Check maximum attempt limits
    if attempt_count >= RecoveryPolicyConfig.MAX_ATTEMPTS_PER_STAGE:
        return RecoveryDecision(
            should_retry=False,
            action="fail_permanent",
            error_category=category,
            user_message=f"Maximum recovery attempts ({RecoveryPolicyConfig.MAX_ATTEMPTS_PER_STAGE}) exhausted in stage '{stage}': {reason}",
            error_code="RECOVERY_EXHAUSTED",
            error_action="Please check system resources, free disk space, or retry with a different video file.",
        )

    # 3. Check elapsed recovery time limit
    if elapsed_recovery_seconds >= RecoveryPolicyConfig.MAX_ELAPSED_RECOVERY_SECONDS:
        return RecoveryDecision(
            should_retry=False,
            action="fail_permanent",
            error_category=category,
            user_message=f"Recovery time limit ({RecoveryPolicyConfig.MAX_ELAPSED_RECOVERY_SECONDS}s) exceeded in stage '{stage}'.",
            error_code="RECOVERY_TIMEOUT",
            error_action="Check system load and try again.",
        )

    # 4. Immediate Permanent Failures
    if not is_retryable or category in (
        ErrorCategory.MEDIA_CORRUPT_OR_UNSUPPORTED,
        ErrorCategory.RESOURCE_EXHAUSTION,
        ErrorCategory.DEPENDENCY_MISSING,
        ErrorCategory.PERMISSION_ERROR,
    ):
        code_map = {
            ErrorCategory.MEDIA_CORRUPT_OR_UNSUPPORTED: getattr(exc, "code", "MEDIA_UNSUPPORTED"),
            ErrorCategory.RESOURCE_EXHAUSTION: "INSUFFICIENT_DISK_SPACE",
            ErrorCategory.DEPENDENCY_MISSING: "DEPENDENCY_MISSING",
            ErrorCategory.PERMISSION_ERROR: "PERMISSION_DENIED",
        }
        action_map = {
            ErrorCategory.MEDIA_CORRUPT_OR_UNSUPPORTED: getattr(exc, "action", "Please upload a valid, supported MP4/MOV/WebM video with spoken audio."),
            ErrorCategory.RESOURCE_EXHAUSTION: "Free up disk space on the target drive before retrying this job.",
            ErrorCategory.DEPENDENCY_MISSING: "Verify FFmpeg is installed and added to your system PATH.",
            ErrorCategory.PERMISSION_ERROR: "Check workspace directory write permissions.",
        }
        return RecoveryDecision(
            should_retry=False,
            action="fail_permanent",
            error_category=category,
            user_message=reason,
            error_code=code_map.get(category, "EXECUTION_ERROR"),
            error_action=action_map.get(category, "Check logs for details."),
        )

    # 5. GPU-to-CPU Fallback: NVENC Rendering
    if category == ErrorCategory.NVENC_RUNTIME:
        return RecoveryDecision(
            should_retry=True,
            action="switch_to_cpu",
            error_category=category,
            new_device="cpu",
            new_compute_type="libx264",
            backoff_seconds=0.2,  # Quick fallback to software encoder
            user_message="GPU video encoding failed. Retrying this render with CPU encoding (libx264)...",
            error_code="NVENC_FALLBACK_CPU",
            error_action="Switching video encoder to CPU.",
        )

    # 6. GPU-to-CPU Fallback: Transcription
    if category == ErrorCategory.GPU_CUDA_RUNTIME:
        return RecoveryDecision(
            should_retry=True,
            action="switch_to_cpu",
            error_category=category,
            new_device="cpu",
            new_compute_type="int8",
            backoff_seconds=0.5,
            user_message="CUDA execution failed. Switching to multi-core CPU (int8) and retrying...",
            error_code="CUDA_FALLBACK_CPU",
            error_action="Switching transcription engine to CPU.",
        )

    # 7. Transient Subprocess or Network with Backoff
    backoff = calculate_backoff(attempt_count + 1)
    return RecoveryDecision(
        should_retry=True,
        action="retry_same_device",
        error_category=category,
        backoff_seconds=backoff,
        user_message=f"Transient failure in '{stage}' ({reason}). Retrying attempt {attempt_count + 1} of {RecoveryPolicyConfig.MAX_ATTEMPTS_PER_STAGE} in {backoff}s...",
        error_code="TRANSIENT_RETRY",
        error_action=f"Retrying stage in {backoff}s.",
    )


def sleep_with_cancellation_check(
    arg1: Any,
    arg2: Any,
    poll_interval: float = 0.05,
    raise_on_cancel: bool = False,
) -> bool:
    """
    Sleep for a given duration while periodically checking if the job has been cancelled.
    Supports both (seconds, job_id) and (job_id, seconds) argument orders.
    Returns True if completed sleep, False if cancelled early (or raises JobCancelledError if raise_on_cancel=True).
    """
    if isinstance(arg1, (int, float)):
        seconds = float(arg1)
        job_id = str(arg2)
    else:
        job_id = str(arg1)
        seconds = float(arg2)

    start = time.monotonic()
    while time.monotonic() - start < seconds:
        if cancellation_registry.is_cancelled(job_id):
            if raise_on_cancel:
                raise JobCancelledError(job_id, "Operation was cancelled during recovery backoff.")
            return False
        time.sleep(min(poll_interval, max(0.01, seconds - (time.monotonic() - start))))
    if cancellation_registry.is_cancelled(job_id):
        if raise_on_cancel:
            raise JobCancelledError(job_id, "Operation was cancelled during recovery backoff.")
        return False
    return True


# ---------------------------------------------------------------------------
# Checkpoints & Artifact Verification
# ---------------------------------------------------------------------------

class CheckpointManager:
    """Inspects and validates intermediate processing checkpoints."""

    @staticmethod
    def get_transcript_checkpoint(job_id: str) -> Optional[Dict[str, Any]]:
        """Verify if a valid, complete transcript.json checkpoint exists."""
        transcript_path = settings.JOBS_DIR / job_id / "transcript.json"
        if not transcript_path.exists() or transcript_path.stat().st_size == 0:
            return None
        try:
            with open(transcript_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                segments = data.get("segments", [])
                if isinstance(segments, list) and len(segments) > 0:
                    return data
        except Exception as exc:
            logger.debug("Transcript checkpoint verification note for %s: %s", job_id, exc)
        return None

    @staticmethod
    def get_candidates_checkpoint(job_id: str) -> Optional[Dict[str, Any]]:
        """Verify if a valid candidates.json checkpoint exists."""
        candidates_path = settings.JOBS_DIR / job_id / "candidates.json"
        if not candidates_path.exists() or candidates_path.stat().st_size == 0:
            return None
        try:
            with open(candidates_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                candidates = data.get("candidates", [])
                if isinstance(candidates, list) and len(candidates) > 0:
                    return data
        except Exception as exc:
            logger.debug("Candidates checkpoint verification note for %s: %s", job_id, exc)
        return None

    @staticmethod
    def get_source_media_checkpoint(job_id: str, recorded_path: Optional[str] = None) -> Optional[Path]:
        """Locate verified source video file for the job."""
        if recorded_path:
            p = Path(recorded_path)
            if p.exists() and p.is_file() and p.stat().st_size > 0:
                return p
        job_source_dir = settings.JOBS_DIR / job_id / "source"
        if job_source_dir.exists():
            for f in job_source_dir.glob("*"):
                if f.is_file() and f.suffix.lower() in settings.ALLOWED_EXTENSIONS and f.stat().st_size > 0:
                    return f
        return None

    @staticmethod
    def clean_incomplete_temporary_outputs(job_dir: Path) -> List[Path]:
        """Clean up incomplete temporary files (.tmp*, _temp_*, .part) without removing valid checkpoints."""
        cleaned = []
        if not job_dir.exists():
            return cleaned
        try:
            for root, dirs, files in os.walk(job_dir):
                for fname in files:
                    if ".tmp" in fname or "_temp_" in fname or fname.endswith(".part"):
                        fpath = Path(root) / fname
                        try:
                            fpath.unlink(missing_ok=True)
                            cleaned.append(fpath)
                        except OSError:
                            pass
        except Exception as exc:
            logger.debug("Temporary file cleanup note: %s", exc)
        return cleaned


# ---------------------------------------------------------------------------
# Safe Restart Recovery
# ---------------------------------------------------------------------------

def recover_interrupted_jobs_safely() -> int:
    """
    Intelligent restart recovery:
    - If job already has candidates.json: promote to completed!
    - If job has transcript.json: mark recovering from transcription checkpoint.
    - If job has no reusable checkpoint: mark cleanly failed with SERVER_INTERRUPTED.
    - Cancelled jobs remain cancelled.
    Returns the count of recovered jobs.
    """
    from app.storage import get_db, get_job, update_job_status

    active_statuses = ("queued", "running", "validating", "downloading", "transcribing", "selecting", "rendering", "recovering", "retrying")
    interrupted_jobs = []

    with get_db() as conn:
        cursor = conn.execute(
            f"SELECT job_id, status FROM jobs WHERE status IN ({','.join('?' for _ in active_statuses)})",
            active_statuses,
        )
        interrupted_jobs = [dict(r) for r in cursor.fetchall()]

    for j in interrupted_jobs:
        job_id = j["job_id"]
        job_record = get_job(job_id)
        if not job_record:
            continue

        job_dir = settings.JOBS_DIR / job_id

        # 1. Check if candidates.json was already generated
        cand_checkpoint = CheckpointManager.get_candidates_checkpoint(job_id)
        if cand_checkpoint:
            cand_list = cand_checkpoint.get("candidates", [])
            summary = {
                "has_candidates": True,
                "candidate_count": len(cand_list),
                "explanation": f"Recovered from verified checkpoint: {len(cand_list)} clips ready.",
            }
            logger.info("Restart recovery: job %s has valid candidates.json. Promoting to completed.", job_id)
            update_job_status(
                job_id=job_id,
                status="completed",
                stage="Candidate selection complete",
                message=f"Processing complete: {summary['explanation']}",
                candidate_summary=summary,
                progress=1.0,
                stage_progress=100.0,
                last_checkpoint="candidates",
                force_reopen=True,
            )
            continue

        # 2. Check if transcript.json was generated
        transcript_checkpoint = CheckpointManager.get_transcript_checkpoint(job_id)
        if transcript_checkpoint:
            seg_count = len(transcript_checkpoint.get("segments", []))
            summary = {
                "has_transcript": True,
                "language": transcript_checkpoint.get("language", "unknown"),
                "language_probability": transcript_checkpoint.get("language_probability", 1.0),
                "segment_count": seg_count,
            }
            logger.info("Restart recovery: job %s has valid transcript.json. Marking recoverable from checkpoint.", job_id)
            update_job_status(
                job_id=job_id,
                status="recovering",
                stage="Recovered from transcript checkpoint",
                message=f"Recovered {seg_count} transcribed speech segments after server restart. Ready to complete candidate selection.",
                transcript_summary=summary,
                progress=0.5,
                stage_progress=50.0,
                last_checkpoint="transcription",
                force_reopen=True,
            )
            continue

        # 3. No valid checkpoint exists -> Mark failed with stable SERVER_INTERRUPTED code
        logger.info("Restart recovery: job %s has no valid checkpoint. Marking failed (SERVER_INTERRUPTED).", job_id)
        update_job_status(
            job_id=job_id,
            status="failed",
            stage="Interrupted",
            message="Job was interrupted by unexpected server restart",
            error_code="SERVER_INTERRUPTED",
            error_message="Job did not finish processing before server restart.",
            error_action="Please re-run this job to process the video.",
            force_reopen=True,
        )

    try:
        from app.storage import recover_interrupted_editor_render_jobs
        ed_count = recover_interrupted_editor_render_jobs()
        if ed_count > 0:
            logger.info("Restart recovery: processed %d interrupted editor render jobs.", ed_count)
    except Exception as ed_exc:
        logger.warning("Error recovering editor render jobs: %s", ed_exc)

    return len(interrupted_jobs)
