import logging
import shutil
from pathlib import Path
from typing import Optional

from app.config import settings
from app.candidate_selection import select_and_persist_candidates
from app.media import MediaValidationError, probe_video
from app.storage import get_job, update_job_status
from app.transcription import TranscriptionError, transcribe_video_job

logger = logging.getLogger("clipper.jobs")


def get_job_dir(job_id: str) -> Path:
    job_dir = settings.JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_dir


def get_job_source_dir(job_id: str) -> Path:
    source_dir = get_job_dir(job_id) / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    return source_dir


def cleanup_job_workspace(job_id: str):
    """Safely delete job directory and temporary artifacts."""
    job_dir = settings.JOBS_DIR / job_id
    if job_dir.exists() and job_dir.is_dir():
        try:
            shutil.rmtree(job_dir, ignore_errors=True)
        except Exception:
            pass


def process_job_pipeline(job_id: str, file_path: Path):
    """
    Execute background job pipeline:
    1. Media validation with FFprobe
    2. Local speech transcription with faster-whisper
    3. Transcript persistence
    4. Heuristic candidate clip selection and deduplication
    5. Candidate persistence
    """
    job_dir = get_job_dir(job_id)
    job_record = get_job(job_id)
    durations = job_record.get("durations", [30]) if job_record else [30]
    aspect_ratio = job_record.get("aspect_ratio", "9:16") if job_record else "9:16"
    instructions = job_record.get("instructions") if job_record else None

    # Stage 1: Validation
    try:
        metadata = probe_video(file_path)
    except MediaValidationError as err:
        update_job_status(
            job_id=job_id,
            status="failed",
            stage="Validation failed",
            message=err.message,
            error_code=err.code,
            error_message=err.message,
            error_action=err.action,
        )
        cleanup_job_workspace(job_id)
        return
    except Exception as exc:
        update_job_status(
            job_id=job_id,
            status="failed",
            stage="Validation failed",
            message=f"Unexpected error during media inspection: {exc}",
            error_code="VALIDATION_ERROR",
            error_message=str(exc),
            error_action="Please try again with a different video file.",
        )
        cleanup_job_workspace(job_id)
        return

    # Check for audio presence
    if not metadata.get("has_audio"):
        update_job_status(
            job_id=job_id,
            status="failed",
            stage="Transcription failed",
            message="Uploaded video has no audio stream to transcribe.",
            metadata=metadata,
            error_code="NO_AUDIO_TRACK",
            error_message="Video does not contain an audio track.",
            error_action="Upload a video file with an active spoken audio track.",
        )
        return

    # Stage 2: Transcription
    update_job_status(
        job_id=job_id,
        status="transcribing",
        stage="Transcribing speech with faster-whisper",
        message="Extracting audio and generating timestamped segments with local faster-whisper model.",
        metadata=metadata,
    )

    try:
        transcript_data = transcribe_video_job(
            job_id=job_id,
            video_path=file_path,
            job_dir=job_dir,
            has_audio=True,
            video_duration=metadata.get("duration_seconds"),
        )

        summary = {
            "has_transcript": True,
            "language": transcript_data.get("language", "unknown"),
            "language_probability": transcript_data.get("language_probability", 0.0),
            "segment_count": len(transcript_data.get("segments", [])),
        }

    except TranscriptionError as err:
        update_job_status(
            job_id=job_id,
            status="failed",
            stage="Transcription failed",
            message=err.message,
            metadata=metadata,
            error_code=err.code,
            error_message=err.message,
            error_action=err.action,
        )
        return
    except Exception as exc:
        logger.exception("Unexpected error during speech transcription")
        update_job_status(
            job_id=job_id,
            status="failed",
            stage="Transcription failed",
            message=f"Transcription failed: {exc}",
            metadata=metadata,
            error_code="TRANSCRIPTION_FAILED",
            error_message=str(exc),
            error_action="Try again or check model configuration.",
        )
        return

    # Stage 3: Candidate Selection
    update_job_status(
        job_id=job_id,
        status="selecting",
        stage="Selecting candidate clips",
        message=f"Transcription complete ({summary['segment_count']} segments). Scoring and selecting candidate clips...",
        metadata=metadata,
        transcript_summary=summary,
    )

    try:
        cand_result = select_and_persist_candidates(
            job_id=job_id,
            job_dir=job_dir,
            source_duration=float(metadata.get("duration_seconds", 0.0)),
            durations=durations,
            aspect_ratio=aspect_ratio,
            instructions=instructions,
        )

        cand_summary = cand_result["summary"]
        cand_count = cand_summary["candidate_count"]

        # Stage 4: Completed
        update_job_status(
            job_id=job_id,
            status="completed",
            stage="Candidate selection complete",
            message=f"Processing complete: {cand_count} candidate clips ranked and available.",
            metadata=metadata,
            transcript_summary=summary,
            candidate_summary=cand_summary,
        )

    except Exception as exc:
        logger.exception("Unexpected error during candidate selection")
        update_job_status(
            job_id=job_id,
            status="failed",
            stage="Candidate selection failed",
            message=f"Candidate selection failed: {exc}",
            metadata=metadata,
            transcript_summary=summary,
            error_code="SELECTION_FAILED",
            error_message=str(exc),
            error_action="Check transcript segments and requested durations.",
        )


def process_url_import_job(job_id: str, url: str):
    """
    Execute background media ingestion job:
    1. Resolve appropriate media adapter via registry.
    2. Safely ingest source into job directory with resource guards.
    3. Update job record with ingested file metadata.
    4. Seamlessly run validation, transcription, and candidate selection.
    """
    source_dir = get_job_source_dir(job_id)
    try:
        from app.ingestion.registry import registry

        adapter = registry.get_adapter_or_raise(url)

        update_job_status(
            job_id=job_id,
            status="downloading",
            stage="Downloading video from URL",
            message=f"Ingesting media safely using {adapter.name} adapter into local workspace...",
        )

        import time

        last_progress_time = 0.0

        def on_progress(pct: float, written: int, total: int):
            nonlocal last_progress_time
            now = time.monotonic()
            if now - last_progress_time < 0.5 and pct < 100.0:
                return
            last_progress_time = now
            mb_written = round(written / (1024 * 1024), 1)
            mb_total = round(total / (1024 * 1024), 1) if total > 0 else 0
            detail = f" ({mb_written} MB / {mb_total} MB)" if mb_total > 0 else f" ({mb_written} MB)"
            msg = f"Downloading video... {pct:.0f}%{detail}"
            update_job_status(
                job_id=job_id,
                status="downloading",
                stage="Downloading video from URL",
                message=msg,
            )

        result = adapter.ingest(
            source=url,
            destination_dir=source_dir,
            progress_cb=on_progress,
            job_id=job_id,
        )

        from app.storage import update_job_file_info

        update_job_file_info(
            job_id=job_id,
            safe_filename=result.safe_filename,
            source_path=result.local_path,
            file_size_bytes=result.file_size_bytes,
        )

        # Proceed into the existing media processing pipeline
        process_job_pipeline(job_id, result.local_path)

    except Exception as exc:
        err_code = getattr(exc, "code", "DOWNLOAD_FAILED")
        err_msg = getattr(exc, "message", str(exc))
        err_action = getattr(
            exc,
            "action",
            "Verify the video URL is directly accessible or upload the video directly.",
        )
        logger.warning(f"Media import failed for job {job_id}: {err_code} - {err_msg}")
        update_job_status(
            job_id=job_id,
            status="failed",
            stage="Import failed",
            message=err_msg,
            error_code=err_code,
            error_message=err_msg,
            error_action=err_action,
        )
        cleanup_job_workspace(job_id)

