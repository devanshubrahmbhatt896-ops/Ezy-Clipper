import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from app.cancellation import JobCancelledError, cancellation_registry, run_cancellable_subprocess
from app.captions import generate_clip_captions
from app.config import settings
from app.framing import resolve_smart_framing
from app.hardware import check_nvenc_usable
from app.media import compute_source_identity, MediaValidationError, probe_video
from app.storage import get_job, get_project, save_clip_thumbnail_record, get_clip_thumbnail_record
from app.thumbnails import extract_clip_thumbnail

logger = logging.getLogger("ezy_clipper.render")

# Per-(job_id, candidate_id) lock table to prevent concurrent duplicate renders
_clip_locks: Dict[Tuple[str, str], threading.Lock] = {}
_clip_locks_guard = threading.Lock()


def get_clip_lock(job_id: str, candidate_id: str) -> threading.Lock:
    """Retrieve or create a re-entrant lock specific to a candidate render task."""
    with _clip_locks_guard:
        key = (job_id, candidate_id)
        if key not in _clip_locks:
            _clip_locks[key] = threading.Lock()
        return _clip_locks[key]


class RenderError(Exception):
    def __init__(self, code: str, message: str, action: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.action = action


def get_target_dimensions(aspect_ratio: str) -> Tuple[int, int]:
    """Return standard (width, height) pixel dimensions for supported aspect ratios."""
    if aspect_ratio == "1:1":
        return 720, 720
    elif aspect_ratio == "16:9":
        return 1280, 720
    elif aspect_ratio == "9:16":
        return 720, 1280
    else:
        raise RenderError(
            "INVALID_ASPECT_RATIO",
            f"Unsupported aspect ratio '{aspect_ratio}'. Must be one of: {sorted(settings.ALLOWED_ASPECT_RATIOS)}",
            "Choose 9:16 (vertical), 1:1 (square), or 16:9 (landscape).",
        )


def build_scale_crop_filter(target_w: int, target_h: int) -> str:
    """
    Build deterministic scale-to-fill and center-crop video filter.
    Preserves aspect ratio without distortion/stretching across landscape and portrait sources.
    """
    # If source aspect ratio 'a' > target ratio (W/H), scale height to H, width automatically >= W.
    # If source aspect ratio 'a' <= target ratio, scale width to W, height automatically >= H.
    return (
        f"scale=w='if(gt(a,{target_w}/{target_h}),-2,{target_w})':"
        f"h='if(gt(a,{target_w}/{target_h}),{target_h},-2)',"
        f"crop={target_w}:{target_h}"
    )


def is_nvenc_specific_error(stderr_text: str) -> bool:
    """Determine whether FFmpeg error output indicates an NVENC-specific failure."""
    if not stderr_text:
        return False
    lowered = stderr_text.lower()
    nvenc_error_signatures = (
        "nvenc",
        "nvcuda",
        "nvencodeapi",
        "openencodesessionex",
        "initializeencoder",
        "out of memory",
        "device context",
        "cuda",
        "hardware acceleration",
        "error while opening encoder",
        "cannot open encoder",
        "no nvenc capable devices",
        "driver does not support the required nvenc api",
    )
    return any(sig in lowered for sig in nvenc_error_signatures)


def build_encoder_video_args(encoder: str) -> list[str]:
    """Return video encoder arguments for h264_nvenc or libx264."""
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "22", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "fast", "-crf", "23", "-pix_fmt", "yuv420p"]


def load_candidate_data(job_id: str, candidate_id: str) -> Dict[str, Any]:
    """Load candidate clip entry from the job's candidates.json."""
    job_dir = settings.JOBS_DIR / job_id
    candidates_path = job_dir / "candidates.json"

    if not candidates_path.exists():
        raise RenderError(
            "CANDIDATES_NOT_FOUND",
            f"Candidate list for job '{job_id}' could not be found.",
            "Ensure the job has completed speech transcription and candidate selection.",
        )

    try:
        with open(candidates_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        raise RenderError(
            "CANDIDATES_READ_ERROR",
            f"Failed to read candidates file: {exc}",
            "Re-run candidate selection or check filesystem permissions.",
        )

    candidates = data.get("candidates", [])
    for cand in candidates:
        if cand.get("candidate_id") == candidate_id:
            return cand

    raise RenderError(
        "CANDIDATE_NOT_FOUND",
        f"Candidate '{candidate_id}' not found in job '{job_id}'.",
        "Verify the candidate ID from the candidates list.",
    )


def load_transcript_segments(job_id: str) -> list:
    """Load transcript segments from transcript.json if available."""
    transcript_path = settings.JOBS_DIR / job_id / "transcript.json"
    if not transcript_path.exists():
        return []

    try:
        with open(transcript_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data.get("segments", [])
    except Exception:
        return []


def find_source_video_path(job_id: str) -> Path:
    """Locate the validated source video file in the job record, workspace, or persistent storage."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    job_record = get_job(clean_job_id)

    # 1. Check job record's persisted source_path
    if job_record and job_record.get("source_path"):
        try:
            sp = Path(job_record["source_path"]).resolve()
            if sp.exists() and sp.is_file() and sp.stat().st_size > 0:
                return sp
        except Exception:
            pass

    # 2. Check job source workspace directory
    source_dir = settings.JOBS_DIR / clean_job_id / "source"
    if source_dir.exists():
        media_files = [
            f for f in source_dir.iterdir()
            if f.is_file() and f.suffix.lower() in settings.ALLOWED_EXTENSIONS
        ]
        if media_files:
            return media_files[0].resolve()

    # 3. Check project sources directory
    if job_record and job_record.get("project_id"):
        proj = get_project(job_record["project_id"])
        if proj and proj.get("folder_path"):
            proj_src = Path(proj["folder_path"]) / "sources"
            if proj_src.exists() and job_record.get("safe_filename"):
                psf = (proj_src / job_record["safe_filename"]).resolve()
                if psf.exists() and psf.is_file() and psf.stat().st_size > 0:
                    return psf

    # 4. Check centralized downloads directory
    if job_record and job_record.get("safe_filename"):
        cd = (settings.DOWNLOADS_DIR / job_record["safe_filename"]).resolve()
        if cd.exists() and cd.is_file() and cd.stat().st_size > 0:
            return cd

    raise RenderError(
        "SOURCE_FILE_NOT_FOUND",
        f"No source video file found in workspace or storage for job '{job_id}'.",
        "Please upload or import the video file again.",
    )


def promote_temp_mp4_to_final(
    temp_mp4: Path,
    final_mp4: Path,
    max_attempts: int = 6,
    initial_backoff: float = 0.05,
) -> Path:
    """
    Safely and atomically promote a temporary rendered MP4 to its final destination on Windows/POSIX.
    1. Validates that the temporary file exists, is non-empty, and passes FFprobe media inspection.
    2. Retries replacement with bounded exponential backoff to handle transient Windows sharing violations.
    3. If os.replace fails due to sharing violations / read locks on Windows (e.g. streaming playback),
       falls back to copying content directly into the destination handle and validates the result.
    4. Never deletes an existing valid destination if replacement fails.
    5. Cleans up only the temporary file owned by this render operation.
    """
    if not temp_mp4.exists() or temp_mp4.stat().st_size == 0:
        raise RenderError(
            "RENDER_EMPTY_OUTPUT",
            "FFmpeg completed without generating a valid video file.",
            "Please retry rendering.",
        )

    # 1. Pre-validation with FFprobe before promotion
    try:
        probe_res = probe_video(temp_mp4)
        if not probe_res or not probe_res.get("width") or not probe_res.get("height"):
            raise MediaValidationError("INVALID_PROBE", "Probed temporary file has zero dimensions.")
    except Exception as exc:
        try:
            temp_mp4.unlink(missing_ok=True)
        except OSError:
            pass
        raise RenderError(
            "RENDER_INVALID_OUTPUT",
            f"Rendered temporary file failed media validation: {exc}",
            "Check video format compatibility and retry rendering.",
        )

    if temp_mp4.resolve() == final_mp4.resolve():
        return final_mp4

    # 2. Attempt atomic replacement with bounded retry & backoff
    last_error: Optional[Exception] = None
    delays = [initial_backoff * (2 ** i) for i in range(max_attempts)]

    for attempt in range(max_attempts):
        try:
            os.replace(temp_mp4, final_mp4)
            logger.info("Successfully promoted %s to %s on attempt %d", temp_mp4.name, final_mp4.name, attempt + 1)
            return final_mp4
        except (PermissionError, OSError) as err:
            last_error = err
            winerror = getattr(err, "winerror", None)
            logger.warning(
                "Transient replace error on attempt %d/%d (%s -> %s, winerror=%s): %s",
                attempt + 1,
                max_attempts,
                temp_mp4.name,
                final_mp4.name,
                winerror,
                err,
            )
            if attempt < max_attempts - 1:
                time.sleep(delays[attempt])

    # 3. Fallback strategy for Windows if os.replace failed due to read locks
    # On Windows, MoveFileEx fails with WinError 5 if destination is open by a streaming reader.
    # To avoid truncating or exposing partial bytes to active readers, we do NOT overwrite
    # final_mp4 in place. Instead, we promote temp_mp4 to an immutable unique file (clip_<uuid>.mp4)
    # in the same directory, validate it with FFprobe, and return it.
    immutable_name = f"clip_{uuid.uuid4().hex[:8]}.mp4"
    immutable_path = final_mp4.parent / immutable_name
    logger.info("Promoting to immutable output %s to avoid reader handle collisions on %s", immutable_name, final_mp4.name)
    try:
        os.replace(temp_mp4, immutable_path)
        probe_video(immutable_path)
        logger.info("Immutable promotion succeeded and verified for %s", immutable_name)
        return immutable_path
    except Exception as imm_err:
        logger.error("Immutable promotion failed for %s -> %s: %s", temp_mp4.name, immutable_path.name, imm_err)

    # 4. Final safety check: preserve existing valid destination if replacement failed
    if final_mp4.exists() and final_mp4.stat().st_size > 0:
        try:
            probe_video(final_mp4)
            # Existing file is valid; preserve it and clean up the temp file
            try:
                temp_mp4.unlink(missing_ok=True)
            except OSError:
                pass
            raise RenderError(
                "FILE_LOCKED_BY_SYSTEM",
                f"Cannot replace clip because it is currently locked by another application or playback stream: {last_error or 'Access denied'}. Preserved existing valid clip.",
                "Close any active video players or browser tabs playing this clip and retry.",
            )
        except RenderError:
            raise
        except Exception:
            # Existing destination is invalid or corrupted
            pass

    # If destination does not exist or is corrupt, remove temp file and raise
    try:
        temp_mp4.unlink(missing_ok=True)
    except OSError:
        pass

    raise RenderError(
        "FILE_ACCESS_DENIED",
        f"Failed to finalize output clip due to Windows file permissions or file locking: {last_error}",
        "Ensure no other process is holding a lock on the clip file and that write permissions are granted.",
    )


def resolve_candidate_clip_path(clip_dir: Path) -> Path:
    """
    Resolve the active valid video file for a candidate directory.
    Prefers the video_file recorded in clip.json if present and valid; falls back to clip.mp4.
    """
    meta_json = clip_dir / "clip.json"
    if meta_json.exists():
        try:
            with open(meta_json, "r", encoding="utf-8") as f:
                data = json.load(f)
            v_name = data.get("video_file")
            if v_name:
                v_path = clip_dir / v_name
                if v_path.exists() and v_path.stat().st_size > 0:
                    return v_path
        except Exception:
            pass
    return clip_dir / "clip.mp4"


def render_candidate_clip(
    job_id: str,
    candidate_id: str,
    aspect_ratio: Optional[str] = None,
    caption_style: Optional[str] = None,
    force: bool = False,
    caption_options: Optional[Dict[str, Any]] = None,
    smart_framing: Optional[bool] = None,
    start_seconds: Optional[float] = None,
    end_seconds: Optional[float] = None,
) -> Dict[str, Any]:
    """
    On-demand render of a candidate clip into an optimized, web-playable MP4.
    Reuses existing completed render when settings match unless force is True.
    Enforces thread locking to prevent concurrent redundant renders.
    Supports timeline trimming by specifying custom start_seconds and end_seconds.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_cand_id = "".join(c for c in candidate_id if c.isalnum() or c in ("_", "-"))

    job_record = get_job(clean_job_id)
    if not job_record:
        raise RenderError(
            "JOB_NOT_FOUND",
            f"Job '{job_id}' does not exist.",
            "Verify the job ID or submit a new upload.",
        )

    # Register active render so cancellation endpoint can track in-progress work
    cancellation_registry.register_render(clean_job_id, clean_cand_id)
    try:
        if cancellation_registry.is_cancelled(clean_job_id):
            raise RenderError(
                "JOB_CANCELLED",
                "Video rendering was cancelled by user request.",
                "Job processing has stopped.",
            )
        # Acquire lock for this specific job candidate
        lock = get_clip_lock(clean_job_id, clean_cand_id)
        with lock:
            if cancellation_registry.is_cancelled(clean_job_id):
                raise RenderError(
                    "JOB_CANCELLED",
                    "Video rendering was cancelled by user request.",
                    "Job processing has stopped.",
                )
            # Load candidate details
            cand_data = load_candidate_data(clean_job_id, clean_cand_id)

            # Check if custom trim boundaries were provided
            is_trimmed = False
            if start_seconds is not None or end_seconds is not None:
                is_trimmed = True
                new_start = float(start_seconds if start_seconds is not None else cand_data.get("start_seconds", 0.0))
                new_end = float(end_seconds if end_seconds is not None else cand_data.get("end_seconds", 0.0))
                if new_start < 0.0 or new_end <= new_start or (new_end - new_start) < 0.5:
                    raise RenderError(
                        "INVALID_TRIM_BOUNDARIES",
                        f"Invalid trim boundaries: start={new_start:.3f}s, end={new_end:.3f}s.",
                        "Start must be >= 0.0, end must be > start, and duration >= 0.5s.",
                    )

                # Check against source duration if available
                meta_info = job_record.get("metadata") or {}
                src_dur = float(meta_info.get("duration_seconds", 0.0))
                if src_dur > 0:
                    if new_start >= src_dur:
                        raise RenderError(
                            "TIMESTAMP_OUT_OF_BOUNDS",
                            f"Trimmed start time ({new_start}s) exceeds source video duration ({src_dur}s).",
                            "Cannot trim beyond source video bounds.",
                        )
                    if new_end > src_dur:
                        new_end = src_dur

                cand_data["start_seconds"] = round(new_start, 3)
                cand_data["end_seconds"] = round(new_end, 3)
                cand_data["duration_seconds"] = round(new_end - new_start, 3)

                # Persist updated candidate into candidates.json atomically
                candidates_path = settings.JOBS_DIR / clean_job_id / "candidates.json"
                if candidates_path.exists():
                    try:
                        from app.storage import atomic_write_json, get_job_candidates_lock
                        with get_job_candidates_lock(clean_job_id):
                            with open(candidates_path, "r", encoding="utf-8") as cf:
                                all_cands = json.load(cf)
                            for c_item in all_cands.get("candidates", []):
                                if c_item.get("candidate_id") == clean_cand_id:
                                    c_item["start_seconds"] = cand_data["start_seconds"]
                                    c_item["end_seconds"] = cand_data["end_seconds"]
                                    c_item["duration_seconds"] = cand_data["duration_seconds"]
                                    # Re-extract transcript excerpt for new range if segments exist
                                    all_segs = load_transcript_segments(clean_job_id)
                                    matched_words = []
                                    for seg in all_segs:
                                        s_words = seg.get("words")
                                        if isinstance(s_words, list) and s_words:
                                            for w in s_words:
                                                w_start = float(w.get("start", 0.0))
                                                w_end = float(w.get("end", 0.0))
                                                if w_end > new_start and w_start < new_end:
                                                    matched_words.append(str(w.get("word", "")).strip())
                                        elif float(seg.get("end", 0.0)) > new_start and float(seg.get("start", 0.0)) < new_end:
                                            matched_words.append(str(seg.get("text", "")).strip())
                                    if matched_words:
                                        excerpt_text = " ".join(w for w in matched_words if w)
                                        c_item["transcript_excerpt"] = excerpt_text
                                        cand_data["transcript_excerpt"] = excerpt_text
                            atomic_write_json(candidates_path, all_cands, indent=2)
                    except Exception as exc:
                        logger.warning(f"Could not update candidates.json with trimmed bounds: {exc}")

            target_ratio = (
                aspect_ratio
                or cand_data.get("aspect_ratio")
                or job_record.get("aspect_ratio")
                or "9:16"
            )
            if target_ratio not in settings.ALLOWED_ASPECT_RATIOS:
                raise RenderError(
                    "INVALID_ASPECT_RATIO",
                    f"Unsupported aspect ratio '{target_ratio}'.",
                    f"Must be one of: {sorted(settings.ALLOWED_ASPECT_RATIOS)}",
                )

            target_style = (
                caption_style
                or cand_data.get("caption_style")
                or job_record.get("caption_style")
                or "clean"
            )
            if target_style not in settings.ALLOWED_CAPTION_STYLES:
                target_style = "clean"

            use_smart_framing = (
                smart_framing
                if smart_framing is not None
                else cand_data.get("smart_framing", job_record.get("smart_framing", True))
            )

            clip_dir = settings.JOBS_DIR / clean_job_id / "clips" / clean_cand_id
            clip_dir.mkdir(parents=True, exist_ok=True)
            final_mp4 = clip_dir / "clip.mp4"
            meta_json = clip_dir / "clip.json"

            # Find and validate source video
            source_path = find_source_video_path(clean_job_id)
            src_id = compute_source_identity(source_path)

            # Check existing cached render unless force re-rendering is requested
            active_video = resolve_candidate_clip_path(clip_dir)
            if not force and active_video.exists() and meta_json.exists() and active_video.stat().st_size > 0:
                try:
                    with open(meta_json, "r", encoding="utf-8") as f:
                        cached_meta = json.load(f)

                    # Validate source identity: reject stale renders if source video was replaced (Phase 5B Fix 3)
                    cached_src_id = cached_meta.get("source_identity")
                    valid_source_id = bool(src_id and cached_src_id and cached_src_id == src_id)

                    if (
                        valid_source_id
                        and cached_meta.get("aspect_ratio") == target_ratio
                        and cached_meta.get("caption_style") == target_style
                        and cached_meta.get("smart_framing", True) == use_smart_framing
                        and abs(float(cached_meta.get("start_seconds", 0.0)) - float(cand_data.get("start_seconds", 0.0))) < 0.01
                        and abs(float(cached_meta.get("end_seconds", 0.0)) - float(cand_data.get("end_seconds", 0.0))) < 0.01
                        and cached_meta.get("file_size_bytes") == active_video.stat().st_size
                    ):
                        # Ensure thumbnail exists for cached renders
                        thumb_file = clip_dir / "thumbnail.jpg"
                        if not thumb_file.exists() or thumb_file.stat().st_size == 0:
                            try:
                                extract_clip_thumbnail(
                                    clip_path=active_video,
                                    thumbnail_path=thumb_file,
                                    clip_duration=float(cached_meta.get("duration_seconds", 0.0)),
                                    job_id=clean_job_id,
                                )
                            except Exception:
                                pass
                        return {
                            "job_id": clean_job_id,
                            "candidate_id": clean_cand_id,
                            "file_path": active_video,
                            "clip_path": str(active_video),
                            "metadata": cached_meta,
                            "cached": True,
                        }
                except Exception:
                    pass  # Fall through to re-render if metadata is corrupt

            # Validate candidate timestamps
            start_sec = float(cand_data.get("start_seconds", 0.0))
            end_sec = float(cand_data.get("end_seconds", 0.0))
            duration_sec = end_sec - start_sec

            if start_sec < 0.0 or end_sec <= start_sec or duration_sec < 0.5:
                raise RenderError(
                    "INVALID_CANDIDATE_TIMESTAMPS",
                    f"Invalid candidate timestamps: start={start_sec}s, end={end_sec}s.",
                    "Candidate window must be positive with duration >= 0.5 seconds.",
                )

            # Check duration and audio against probed source metadata
            meta = job_record.get("metadata") or {}
            source_duration = float(meta.get("duration_seconds", 0.0))
            source_w = int(meta.get("width") or 0)
            source_h = int(meta.get("height") or 0)

            # Determine audio presence (Phase 5B Fix 1)
            has_audio: bool
            if isinstance(meta, dict) and "has_audio" in meta and meta["has_audio"] is not None:
                has_audio = bool(meta["has_audio"])
            else:
                try:
                    probed = probe_video(source_path)
                    has_audio = bool(probed.get("has_audio", False)) if isinstance(probed, dict) else bool(getattr(probed, "has_audio", False))
                    if source_duration <= 0.0:
                        dur_val = probed.get("duration_seconds") if isinstance(probed, dict) else getattr(probed, "duration_seconds", 0.0)
                        if dur_val:
                            source_duration = float(dur_val)
                    if source_w <= 0:
                        w_val = probed.get("width") if isinstance(probed, dict) else getattr(probed, "width", 0)
                        if w_val:
                            source_w = int(w_val)
                    if source_h <= 0:
                        h_val = probed.get("height") if isinstance(probed, dict) else getattr(probed, "height", 0)
                        if h_val:
                            source_h = int(h_val)
                except MediaValidationError as m_err:
                    raise RenderError(
                        m_err.code,
                        f"Failed to inspect media streams for audio: {m_err.message}",
                        m_err.action or "Verify the source video is valid and not corrupted.",
                    )
                except Exception as p_err:
                    raise RenderError(
                        "MEDIA_PROBE_FAILED",
                        f"Unable to determine audio streams from source media: {p_err}",
                        "Check source video file integrity and retry.",
                    )

            if source_duration > 0 and start_sec >= source_duration:
                raise RenderError(
                    "TIMESTAMP_OUT_OF_BOUNDS",
                    f"Candidate start time ({start_sec}s) exceeds source video duration ({source_duration}s).",
                    "Cannot render beyond source video bounds.",
                )
            if source_duration > 0 and end_sec > source_duration:
                end_sec = source_duration
                duration_sec = end_sec - start_sec

            # Generate subtitles if requested
            segments = load_transcript_segments(clean_job_id)
            caption_info = generate_clip_captions(
                segments=segments,
                clip_start=start_sec,
                clip_end=end_sec,
                output_dir=clip_dir,
                aspect_ratio=target_ratio,
                style=target_style,
                options=caption_options,
            )

            target_w, target_h = get_target_dimensions(target_ratio)

            # Smart reframing for vertical/square exports
            if source_w <= 0 or source_h <= 0:
                try:
                    probed = probe_video(source_path)
                    source_w = int(probed.get("width", target_w)) if isinstance(probed, dict) else int(getattr(probed, "width", target_w))
                    source_h = int(probed.get("height", target_h)) if isinstance(probed, dict) else int(getattr(probed, "height", target_h))
                except Exception:
                    source_w, source_h = target_w, target_h

            framing_cache_path = clip_dir / "framing.json"
            framing_res = resolve_smart_framing(
                video_path=source_path,
                start_sec=start_sec,
                end_sec=end_sec,
                source_w=source_w,
                source_h=source_h,
                target_w=target_w,
                target_h=target_h,
                smart_framing=use_smart_framing,
                job_id=clean_job_id,
                cache_path=framing_cache_path,
            )
            scale_crop = framing_res.filter_string or build_scale_crop_filter(target_w, target_h)

            # Build video filter chain
            if caption_info.get("has_captions") and caption_info.get("ass_path"):
                # Using relative filename inside clip_dir avoids drive letter colons and backslash escaping
                ass_filename = Path(caption_info["ass_path"]).name
                vf_filter = f"{scale_crop},subtitles={ass_filename}"
            else:
                vf_filter = scale_crop

            # Locate ffmpeg
            ffmpeg_bin = shutil.which("ffmpeg")
            if not ffmpeg_bin:
                raise RenderError(
                    "DEPENDENCY_MISSING",
                    "FFmpeg executable not found in PATH.",
                    "Ensure FFmpeg is installed and accessible.",
                )

            temp_mp4 = clip_dir / f"clip_temp_{uuid.uuid4().hex[:12]}.mp4"

            # Determine video encoder: explicit CPU mode uses libx264.
            # Auto or GPU mode uses h264_nvenc only when ENABLE_NVENC is true and real probe succeeds.
            hw_pref = (job_record.get("hardware_mode") or "auto").strip().lower()
            use_nvenc = False
            if hw_pref != "cpu" and getattr(settings, "ENABLE_NVENC", True):
                use_nvenc = check_nvenc_usable()

            selected_encoder = "h264_nvenc" if use_nvenc else "libx264"
            actual_encoder_used = selected_encoder

            def _make_ffmpeg_cmd(encoder_name: str) -> list[str]:
                c = [
                    ffmpeg_bin,
                    "-y",
                    "-ss", f"{start_sec:.3f}",
                    "-i", str(source_path),
                    "-t", f"{duration_sec:.3f}",
                    "-vf", vf_filter,
                ]
                c.extend(build_encoder_video_args(encoder_name))
                if has_audio:
                    c.extend(["-c:a", "aac", "-b:a", "128k", "-ar", "44100"])
                else:
                    c.extend(["-an"])
                c.extend(["-movflags", "+faststart", str(temp_mp4.resolve())])
                return c

            cmd = _make_ffmpeg_cmd(selected_encoder)

            # Timeout calculation: allow 5x real-time or minimum 60s
            render_timeout = max(60, int(duration_sec * 5) + 30)

            try:
                logger.info("Starting FFmpeg render for job %s candidate %s (encoder: %s)", clean_job_id, clean_cand_id, selected_encoder)
                result = run_cancellable_subprocess(
                    cmd,
                    job_id=clean_job_id,
                    cwd=str(clip_dir),
                    timeout=render_timeout,
                    check=False,
                )
            except JobCancelledError:
                if temp_mp4.exists():
                    try:
                        temp_mp4.unlink()
                    except OSError:
                        pass
                raise RenderError(
                    "JOB_CANCELLED",
                    "Video rendering was cancelled by user request.",
                    "Job processing has stopped.",
                )
            except subprocess.TimeoutExpired:
                if temp_mp4.exists():
                    try:
                        temp_mp4.unlink()
                    except OSError:
                        pass
                raise RenderError(
                    "RENDER_TIMEOUT",
                    f"Video rendering exceeded timeout limit ({render_timeout}s).",
                    "Try selecting a shorter clip duration.",
                )
            except Exception as exc:
                if temp_mp4.exists():
                    try:
                        temp_mp4.unlink()
                    except OSError:
                        pass
                raise RenderError(
                    "EXECUTION_ERROR",
                    f"Failed to execute FFmpeg render: {exc}",
                    "Check system resources and permissions.",
                )

            # Safe fallback to CPU if NVENC-specific failure occurred
            if result.returncode != 0:
                if temp_mp4.exists():
                    try:
                        temp_mp4.unlink()
                    except OSError:
                        pass
                stderr_preview = result.stderr.strip()
                # Confirm job has not been cancelled before attempting any fallback
                cancellation_registry.check_cancelled(clean_job_id)

                if selected_encoder == "h264_nvenc" and is_nvenc_specific_error(stderr_preview):
                    logger.warning(
                        "GPU encoding failed. Retrying this render with CPU encoding. Details for job %s candidate %s (exit code %d): %s",
                        clean_job_id,
                        clean_cand_id,
                        result.returncode,
                        stderr_preview[:200],
                    )
                    fallback_cmd = _make_ffmpeg_cmd("libx264")
                    cancellation_registry.check_cancelled(clean_job_id)
                    try:
                        result = run_cancellable_subprocess(
                            fallback_cmd,
                            job_id=clean_job_id,
                            cwd=str(clip_dir),
                            timeout=render_timeout,
                            check=False,
                        )
                        actual_encoder_used = "libx264"
                    except JobCancelledError:
                        if temp_mp4.exists():
                            try:
                                temp_mp4.unlink()
                            except OSError:
                                pass
                        raise RenderError(
                            "JOB_CANCELLED",
                            "Video rendering was cancelled by user request.",
                            "Job processing has stopped.",
                        )
                    except subprocess.TimeoutExpired:
                        if temp_mp4.exists():
                            try:
                                temp_mp4.unlink()
                            except OSError:
                                pass
                        raise RenderError(
                            "RENDER_TIMEOUT",
                            f"Video rendering exceeded timeout limit ({render_timeout}s).",
                            "Try selecting a shorter clip duration.",
                        )
                    except Exception as exc:
                        if temp_mp4.exists():
                            try:
                                temp_mp4.unlink()
                            except OSError:
                                pass
                        raise RenderError(
                            "EXECUTION_ERROR",
                            f"Failed to execute fallback FFmpeg render: {exc}",
                            "Check system resources and permissions.",
                        )

                if result.returncode != 0:
                    if temp_mp4.exists():
                        try:
                            temp_mp4.unlink()
                        except OSError:
                            pass
                    stderr_preview = result.stderr.strip()
                    # Strip potential user paths from error message for security
                    clean_err = re.sub(r"[A-Za-z]:\\[\w\\\.\-]+", "[internal_path]", stderr_preview)
                    last_lines = "\n".join(clean_err.splitlines()[-4:]) if clean_err else "Non-zero exit code"
                    logger.error("FFmpeg render failed for job %s: %s", clean_job_id, last_lines)
                    raise RenderError(
                        "RENDER_FAILED",
                        f"FFmpeg rendering failed: {last_lines}",
                        "Check video format compatibility and retry.",
                    )

            # Atomic and validated publish with Windows retry and fallback
            final_output = promote_temp_mp4_to_final(temp_mp4, final_mp4)

            # Extract real representative thumbnail frame from rendered clip if not custom
            thumb_file = clip_dir / "thumbnail.jpg"
            existing_thumb_rec = get_clip_thumbnail_record(clean_job_id, clean_cand_id)
            is_custom = existing_thumb_rec and existing_thumb_rec.get("source_type") in ("custom_frame", "uploaded")

            has_thumb = False
            if not is_custom or not thumb_file.exists():
                has_thumb = extract_clip_thumbnail(
                    clip_path=final_output,
                    thumbnail_path=thumb_file,
                    clip_duration=duration_sec,
                    job_id=clean_job_id,
                )
                # Sync to project thumbnails folder and update SQLite
                try:
                    job_data = get_job(clean_job_id)
                    proj_id = job_data.get("project_id") if job_data else None
                    if proj_id:
                        proj = get_project(proj_id)
                        if proj:
                            proj_thumb_dir = Path(proj["folder_path"]) / "thumbnails"
                            proj_thumb_dir.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(thumb_file, proj_thumb_dir / f"{clean_job_id}_{clean_cand_id}.jpg")
                    save_clip_thumbnail_record(
                        job_id=clean_job_id,
                        clip_id=clean_cand_id,
                        project_id=proj_id,
                        thumbnail_path=str(thumb_file),
                        source_type="auto",
                        status="ready",
                    )
                except Exception as sync_err:
                    logger.debug("Render thumbnail sync note: %s", sync_err)
            else:
                has_thumb = True

            # Write clip metadata
            clip_meta = {
                "job_id": clean_job_id,
                "candidate_id": clean_cand_id,
                "start_seconds": start_sec,
                "end_seconds": end_sec,
                "duration_seconds": duration_sec,
                "aspect_ratio": target_ratio,
                "dimensions": {"width": target_w, "height": target_h},
                "caption_style": target_style,
                "video_encoder": actual_encoder_used,
                "has_captions": caption_info.get("has_captions", False),
                "caption_segment_count": caption_info.get("segment_count", 0),
                "has_audio": has_audio,
                "has_thumbnail": has_thumb,
                "thumbnail_file": "thumbnail.jpg" if has_thumb else None,
                "smart_framing": use_smart_framing,
                "is_trimmed": is_trimmed,
                "score": cand_data.get("score"),
                "score_reasons": cand_data.get("score_reasons", []),
                "score_breakdown": cand_data.get("score_breakdown"),
                "context_warnings": cand_data.get("context_warnings", []),
                "transcript_excerpt": cand_data.get("transcript_excerpt", ""),
                "speech_boundary_quality": cand_data.get("speech_boundary_quality", "safe"),
                "speech_boundary_warning": cand_data.get("speech_boundary_warning"),
                "suggested_title": cand_data.get("suggested_title"),
                "suggested_description": cand_data.get("suggested_description"),
                "suggested_hashtags": cand_data.get("suggested_hashtags", []),
                "target_platform": cand_data.get("target_platform"),
                "custom_title": cand_data.get("custom_title"),
                "custom_description": cand_data.get("custom_description"),
                "custom_hashtags": cand_data.get("custom_hashtags"),
                "custom_target_platform": cand_data.get("custom_target_platform"),
                "framing": {
                    "mode": framing_res.mode,
                    "has_subject": framing_res.has_subject,
                    "subject_type": framing_res.subject_type,
                    "norm_x": framing_res.norm_x,
                    "norm_y": framing_res.norm_y,
                    "crop_x": framing_res.crop_x,
                    "crop_y": framing_res.crop_y,
                    "movement_spread": framing_res.movement_spread,
                },
                "video_file": final_output.name,
                "file_size_bytes": final_output.stat().st_size,
                "source_identity": src_id,
                "encoder": actual_encoder_used,
                "rendered_at": datetime.now(timezone.utc).isoformat(),
            }

            # Atomically write metadata
            from app.storage import atomic_write_json
            atomic_write_json(meta_json, clip_meta, indent=2)

            return {
                "job_id": clean_job_id,
                "candidate_id": clean_cand_id,
                "file_path": final_output,
                "clip_path": str(final_output),
                "encoder": actual_encoder_used,
                "thumbnail_path": thumb_file if has_thumb else None,
                "metadata": clip_meta,
                "cached": False,
            }
    finally:
        cancellation_registry.unregister_render(clean_job_id, clean_cand_id)
        if not cancellation_registry.has_active_work(clean_job_id):
            curr_job = get_job(clean_job_id)
            if curr_job and curr_job.get("status") in ("completed", "failed"):
                cancellation_registry.clear_job(clean_job_id)


def invalidate_job_clips_cache(job_id: str) -> int:
    """
    Remove rendered clip MP4 and subtitle artifacts for a job when transcript is edited.
    Preserves thumbnails and candidates.json. Returns count of invalidated clip directories.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clips_dir = settings.JOBS_DIR / clean_job_id / "clips"
    if not clips_dir.exists():
        return 0

    count = 0
    for cand_folder in clips_dir.iterdir():
        if cand_folder.is_dir():
            targets = list(cand_folder.glob("clip*.mp4")) + [
                cand_folder / f for f in ("captions.ass", "captions.srt", "clip.json")
            ]
            for target in targets:
                if target.exists():
                    try:
                        target.unlink()
                        invalidated = True
                    except OSError:
                        pass
            if invalidated:
                count += 1
    return count
