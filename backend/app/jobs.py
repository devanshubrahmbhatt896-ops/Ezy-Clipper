import logging
import os
import shutil
import time
from pathlib import Path
from typing import Optional

from app.cancellation import cancellation_registry, JobCancelledError
from app.candidate_selection import select_and_persist_candidates
from app.config import settings
from app.eta import eta_tracker
from app.hardware import resolve_hardware_mode
from app.ingestion.base import IngestionError
from app.media import MediaValidationError, probe_video
from app.recovery import (
    CheckpointManager,
    ErrorCategory,
    classify_error,
    evaluate_recovery_action,
    get_job_pipeline_lock,
    sleep_with_cancellation_check,
)
from app.storage import get_job, get_project, save_clip_thumbnail_record, sync_project_json, update_job_status
from app.thumbnails import extract_source_candidate_thumbnail
from app.transcription import TranscriptionError, transcribe_video_job

logger = logging.getLogger("ezy_clipper.jobs")


def get_job_dir(job_id: str) -> Path:
    job_dir = settings.JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_dir


def get_job_source_dir(job_id: str) -> Path:
    source_dir = get_job_dir(job_id) / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    return source_dir


def cleanup_job_workspace(job_id: str):
    """Safely delete job temporary workspace without removing persistent user media."""
    job_dir = settings.JOBS_DIR / job_id
    if job_dir.exists() and job_dir.is_dir():
        # Keep finalized clips and source file if marked cancelled
        try:
            temp_wav = job_dir / "temp_audio_16k.wav"
            if temp_wav.exists():
                temp_wav.unlink()
        except Exception:
            pass


def process_job_pipeline(job_id: str, file_path: Path):
    """
    Execute background job pipeline across 7 real stages:
    1. Downloading/importing media (already completed if arriving here)
    2. Validating media with FFprobe
    3. Extracting audio and transcribing speech with faster-whisper
    4. Finding and ranking highlights
    5-6. Render & thumbnails (on-demand or pre-render)
    7. Finalizing project files
    """
    pipeline_lock = get_job_pipeline_lock(job_id)
    if not pipeline_lock.acquire(blocking=False):
        logger.warning("Pipeline lock already held for job %s; preventing duplicate concurrent processing.", job_id)
        return

    try:
        start_time = time.monotonic()
        job_dir = get_job_dir(job_id)

        file_path = Path(file_path).resolve()
        if file_path.is_dir() or not file_path.is_file():
            logger.error("process_job_pipeline received a directory or non-file path: %s", file_path)
            update_job_status(
                job_id=job_id,
                status="failed",
                stage="Media validation failed",
                message=f"Target media path is not a valid file: {file_path}",
                error_code="INVALID_MEDIA_PATH",
                error_message="A directory path or invalid file was provided instead of a video file.",
                error_action="Please provide a valid media file path rather than a folder.",
                last_error_category=ErrorCategory.MEDIA_CORRUPT_OR_UNSUPPORTED.value,
            )
            cleanup_job_workspace(job_id)
            return
        job_record = get_job(job_id) or {}
        durations = job_record.get("durations", [30])
        aspect_ratio = job_record.get("aspect_ratio", "9:16")
        instructions = job_record.get("instructions")
        target_clip_count = int(job_record.get("target_clip_count") or 3)
        hardware_pref = job_record.get("hardware_mode", "auto")
        project_id = job_record.get("project_id")

        # Resolve active hardware inference mode
        resolved_mode, actual_device, actual_compute, hw_warn = resolve_hardware_mode(hardware_pref)
        if hw_warn:
            logger.info("Hardware resolution note for job %s: %s", job_id, hw_warn)

        if resolved_mode == "gpu_unavailable":
            update_job_status(
                job_id=job_id,
                status="failed",
                stage="Hardware initialization failed",
                message=hw_warn or "Explicit GPU mode requested, but CUDA runtime library cublas64_12.dll is not available.",
                error_code="CUDA_UNAVAILABLE",
                error_message=hw_warn or "CUDA runtime library cublas64_12.dll is not available.",
                error_action="Switch hardware preference to CPU or Auto to process this video.",
                actual_device="cpu",
                actual_compute_type="int8",
                last_error_category=ErrorCategory.DEPENDENCY_MISSING.value,
            )
            return

        try:
            cancellation_registry.check_cancelled(job_id)

            # Stage 2: Media Validation
            update_job_status(
                job_id=job_id,
                status="validating",
                stage="Validating media stream",
                message="Inspecting media streams and audio track with FFprobe...",
                stage_progress=10.0,
                progress=0.15,
                elapsed_seconds=round(time.monotonic() - start_time, 1),
                actual_device=actual_device,
                actual_compute_type=actual_compute,
            )

            try:
                metadata = probe_video(file_path)
            except JobCancelledError:
                raise
            except MediaValidationError as err:
                cat, _, _ = classify_error(err)
                update_job_status(
                    job_id=job_id,
                    status="failed",
                    stage="Validation failed",
                    message=err.message,
                    error_code=err.code,
                    error_message=err.message,
                    error_action=err.action,
                    last_error_category=cat.value,
                )
                cleanup_job_workspace(job_id)
                return
            except Exception as exc:
                cat, _, _ = classify_error(exc)
                update_job_status(
                    job_id=job_id,
                    status="failed",
                    stage="Validation failed",
                    message=f"Unexpected error during media inspection: {exc}",
                    error_code="VALIDATION_ERROR",
                    error_message=str(exc),
                    error_action="Please try again with a different video file.",
                    last_error_category=cat.value,
                )
                cleanup_job_workspace(job_id)
                return

            cancellation_registry.check_cancelled(job_id)

            # Check audio presence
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
                    last_error_category=ErrorCategory.MEDIA_CORRUPT_OR_UNSUPPORTED.value,
                )
                return

            source_dur = float(metadata.get("duration_seconds", 0.0))

            # Stage 3: Transcription - Model Initialization & Audio Preparation
            last_transcribe_update = 0.0

            def on_transcribe_progress(pct: float):
                nonlocal last_transcribe_update
                now = time.monotonic()
                if now - last_transcribe_update < 0.5 and pct < 100.0:
                    return
                last_transcribe_update = now
                elapsed = time.monotonic() - start_time
                overall_pct, eta_sec, _ = eta_tracker.calculate_eta_and_progress(
                    job_id=job_id,
                    stage_id="transcribing",
                    stage_progress=pct,
                    elapsed_seconds=elapsed,
                    source_duration_sec=source_dur,
                    device=actual_device,
                    target_clip_count=target_clip_count,
                )
                update_job_status(
                    job_id=job_id,
                    status="transcribing",
                    stage=f"Transcribing speech ({pct:.0f}%)",
                    message=f"Extracting timestamped speech on {actual_device.upper()} ({pct:.0f}%)...",
                    stage_progress=round(pct, 1),
                    progress=round(overall_pct / 100.0, 3),
                    eta_seconds=eta_sec,
                    elapsed_seconds=round(elapsed, 1),
                    actual_device=actual_device,
                    actual_compute_type=actual_compute,
                )

            # Check if a valid transcript checkpoint already exists
            transcript_checkpoint = CheckpointManager.get_transcript_checkpoint(job_id)
            if transcript_checkpoint:
                logger.info("Found valid transcript checkpoint for job %s; reusing checkpoint.", job_id)
                transcript_data = transcript_checkpoint
                summary = {
                    "has_transcript": True,
                    "language": transcript_data.get("language", "unknown"),
                    "language_probability": transcript_data.get("language_probability", 0.0),
                    "segment_count": len(transcript_data.get("segments", [])),
                }
                update_job_status(
                    job_id=job_id,
                    status="transcribing",
                    stage="Reusing valid transcription checkpoint",
                    message=f"Valid transcript checkpoint found with {summary['segment_count']} segments.",
                    metadata=metadata,
                    transcript_summary=summary,
                    stage_progress=100.0,
                    progress=0.60,
                    last_checkpoint="transcription",
                    actual_device=actual_device,
                    actual_compute_type=actual_compute,
                )
            else:
                max_transcription_attempts = 3
                current_attempt = int(job_record.get("attempt_count") or 0)
                transcript_data = None
                summary = None

                while current_attempt < max_transcription_attempts:
                    cancellation_registry.check_cancelled(job_id)
                    update_job_status(
                        job_id=job_id,
                        status="transcribing",
                        stage="Preparing speech transcription",
                        message=f"Preparing faster-whisper model on {actual_device.upper()} ({actual_compute})...",
                        metadata=metadata,
                        stage_progress=0.0,
                        progress=0.20,
                        elapsed_seconds=round(time.monotonic() - start_time, 1),
                        actual_device=actual_device,
                        actual_compute_type=actual_compute,
                        attempt_count=current_attempt + 1,
                    )

                    try:
                        transcript_data = transcribe_video_job(
                            job_id=job_id,
                            video_path=file_path,
                            job_dir=job_dir,
                            has_audio=True,
                            video_duration=source_dur,
                            device=actual_device,
                            compute_type=actual_compute,
                            progress_cb=on_transcribe_progress,
                        )
                        summary = {
                            "has_transcript": True,
                            "language": transcript_data.get("language", "unknown"),
                            "language_probability": transcript_data.get("language_probability", 0.0),
                            "segment_count": len(transcript_data.get("segments", [])),
                        }
                        update_job_status(
                            job_id=job_id,
                            status="transcribing",
                            stage="Speech transcription complete",
                            last_checkpoint="transcription",
                            transcript_summary=summary,
                        )
                        break
                    except JobCancelledError:
                        raise
                    except Exception as exc:
                        cancellation_registry.check_cancelled(job_id)
                        cat, reason, is_retryable = classify_error(exc)
                        rec_action = evaluate_recovery_action(
                            job_id=job_id,
                            stage="transcribing",
                            exc=exc,
                            attempt_count=current_attempt,
                            elapsed_recovery_seconds=time.monotonic() - start_time,
                            current_device=actual_device,
                        )
                        logger.warning(
                            "Transcription attempt %d failed for job %s: category=%s, action=%s, error=%s",
                            current_attempt + 1, job_id, cat.value, rec_action.action, exc
                        )

                        if rec_action.action == "switch_to_cpu" and actual_device == "cuda":
                            logger.warning(
                                "GPU transcription failed. Retrying speech transcription on CPU (int8) for job %s: %s",
                                job_id, exc
                            )
                            actual_device = "cpu"
                            actual_compute = "int8"
                            current_attempt += 1
                            update_job_status(
                                job_id=job_id,
                                status="recovering",
                                stage="Switching to CPU transcription",
                                message="GPU transcription failed. Retrying speech transcription on CPU (int8)...",
                                last_error_category=cat.value,
                                attempt_count=current_attempt,
                                actual_device="cpu",
                                actual_compute_type="int8",
                            )
                            try:
                                import torch
                                if torch.cuda.is_available():
                                    torch.cuda.empty_cache()
                            except Exception:
                                pass
                            sleep_with_cancellation_check(0.2, job_id)
                            continue
                        elif rec_action.should_retry:
                            current_attempt += 1
                            delay = rec_action.backoff_seconds
                            update_job_status(
                                job_id=job_id,
                                status="retrying",
                                stage=f"Retrying transcription (attempt {current_attempt + 1})",
                                message=f"Transient failure ({cat.value}): {exc}. Retrying in {delay:.1f}s...",
                                last_error_category=cat.value,
                                attempt_count=current_attempt,
                            )
                            sleep_with_cancellation_check(delay, job_id)
                            continue
                        else:
                            err_code = getattr(exc, "code", rec_action.error_code)
                            err_msg = getattr(exc, "message", str(exc))
                            err_act = getattr(exc, "action", rec_action.error_action)
                            update_job_status(
                                job_id=job_id,
                                status="failed",
                                stage="Transcription failed",
                                message=f"Transcription failed: {err_msg}",
                                metadata=metadata,
                                error_code=err_code,
                                error_message=err_msg,
                                error_action=err_act,
                                last_error_category=cat.value,
                                attempt_count=current_attempt + 1,
                                actual_device=actual_device,
                                actual_compute_type=actual_compute,
                            )
                            return

            cancellation_registry.check_cancelled(job_id)

            # Stage 4: Candidate Selection
            candidates_checkpoint = CheckpointManager.get_candidates_checkpoint(job_id)
            if candidates_checkpoint:
                logger.info("Found valid candidates checkpoint for job %s; reusing checkpoint.", job_id)
                cand_result = candidates_checkpoint
                cand_summary = cand_result.get("summary", {})
                cand_count = cand_summary.get("candidate_count", 0)
                explanation = cand_summary.get("explanation") or f"{cand_count} of {target_clip_count} requested clips loaded from checkpoint."
                update_job_status(
                    job_id=job_id,
                    status="selecting",
                    stage="Restored from candidates checkpoint",
                    last_checkpoint="candidates",
                    candidate_summary=cand_summary,
                )
            else:
                elapsed = time.monotonic() - start_time
                overall_pct, eta_sec, _ = eta_tracker.calculate_eta_and_progress(
                    job_id=job_id,
                    stage_id="selecting",
                    stage_progress=50.0,
                    elapsed_seconds=elapsed,
                    source_duration_sec=source_dur,
                    device=actual_device,
                    target_clip_count=target_clip_count,
                )

                update_job_status(
                    job_id=job_id,
                    status="selecting",
                    stage="Finding and ranking highlights",
                    message=f"Transcription complete ({summary['segment_count']} segments). Scoring and selecting up to {target_clip_count} clips...",
                    metadata=metadata,
                    transcript_summary=summary,
                    stage_progress=50.0,
                    progress=round(overall_pct / 100.0, 3),
                    eta_seconds=eta_sec,
                    elapsed_seconds=round(elapsed, 1),
                    actual_device=actual_device,
                    actual_compute_type=actual_compute,
                )

                try:
                    cand_result = select_and_persist_candidates(
                        job_id=job_id,
                        job_dir=job_dir,
                        source_duration=source_dur,
                        durations=durations,
                        aspect_ratio=aspect_ratio,
                        instructions=instructions,
                        target_clip_count=target_clip_count,
                    )
                    cand_summary = cand_result["summary"]
                    cand_count = cand_summary["candidate_count"]
                    explanation = cand_summary.get("explanation") or f"{cand_count} of {target_clip_count} requested clips generated."
                    update_job_status(
                        job_id=job_id,
                        status="selecting",
                        stage="Highlights selection complete",
                        last_checkpoint="candidates",
                        candidate_summary=cand_summary,
                    )
                except JobCancelledError:
                    raise
                except Exception as exc:
                    cat, _, _ = classify_error(exc)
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
                        last_error_category=cat.value,
                    )
                    return

            cancellation_registry.check_cancelled(job_id)

            # Stage 6: Keyframe Thumbnails Extraction
            update_job_status(
                job_id=job_id,
                status="selecting",
                stage="Generating clip thumbnails",
                message="Extracting representative keyframe thumbnails from media...",
                stage_progress=90.0,
                progress=0.92,
            )
            candidates_list = cand_result.get("candidates", {}).get("candidates", [])
            for cand in candidates_list:
                cid = str(cand.get("candidate_id"))
                clip_dir = job_dir / "clips" / cid
                clip_dir.mkdir(parents=True, exist_ok=True)
                thumb_file = clip_dir / "thumbnail.jpg"
                if not thumb_file.exists() or thumb_file.stat().st_size == 0:
                    extract_source_candidate_thumbnail(
                        source_path=file_path,
                        start_seconds=float(cand.get("start_seconds", 0.0)),
                        end_seconds=float(cand.get("end_seconds", 10.0)),
                        aspect_ratio=str(cand.get("aspect_ratio", aspect_ratio)),
                        thumbnail_path=thumb_file,
                        job_id=job_id,
                    )
                # If thumbnail exists, persist in database
                if thumb_file.exists() and thumb_file.stat().st_size > 0:
                    try:
                        save_clip_thumbnail_record(
                            job_id=job_id,
                            clip_id=cid,
                            project_id=project_id,
                            thumbnail_path=str(thumb_file),
                            source_type="auto",
                            status="ready",
                        )
                    except Exception as err:
                        logger.debug("DB thumbnail save note: %s", err)

                # If project exists, also sync to project's thumbnails folder
                if project_id and thumb_file.exists() and thumb_file.stat().st_size > 0:
                    try:
                        proj = get_project(project_id)
                        if proj:
                            proj_thumb_dir = Path(proj["folder_path"]) / "thumbnails"
                            proj_thumb_dir.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(thumb_file, proj_thumb_dir / f"{job_id}_{cid}.jpg")
                    except Exception as err:
                        logger.debug("Project thumbnail sync note: %s", err)

            cancellation_registry.check_cancelled(job_id)

            # Clean incomplete temporary files without deleting valid checkpoints
            CheckpointManager.clean_incomplete_temporary_outputs(job_dir)

            # Stage 7: Processing Complete
            total_elapsed = round(time.monotonic() - start_time, 1)
            update_job_status(
                job_id=job_id,
                status="completed",
                stage="Candidate selection complete",
                message=f"Processing complete: {explanation}",
                metadata=metadata,
                transcript_summary=summary,
                candidate_summary=cand_summary,
                progress=1.0,
                stage_progress=100.0,
                eta_seconds=0.0,
                elapsed_seconds=total_elapsed,
                actual_device=actual_device,
                actual_compute_type=actual_compute,
                last_checkpoint="completed",
            )

            if project_id:
                sync_project_json(project_id)

        except JobCancelledError:
            logger.info("Job %s was cancelled by user.", job_id)
            cleanup_job_workspace(job_id)
            update_job_status(
                job_id=job_id,
                status="cancelled",
                stage="Cancelled",
                message="Processing was cancelled by user request.",
                progress=None,
                eta_seconds=None,
                last_error_category=ErrorCategory.CANCELLATION.value,
            )
        except Exception as exc:
            cat, _, _ = classify_error(exc)
            logger.exception("Unexpected error in job pipeline: %s", exc)
            update_job_status(
                job_id=job_id,
                status="failed",
                stage="Processing failed",
                message=f"Pipeline error: {exc}",
                error_code="PIPELINE_ERROR",
                error_message=str(exc),
                error_action="Review logs or retry the job.",
                last_error_category=cat.value,
            )
    finally:
        eta_tracker.clear(job_id)
        cancellation_registry.clear_job(job_id)
        pipeline_lock.release()


def process_url_import_job(job_id: str, url: str):
    """
    Execute background media ingestion job:
    1. Resolve appropriate media adapter via registry.
    2. Safely ingest source into centralized downloads folder and job directory.
    3. Update job record with ingested file metadata.
    4. Seamlessly run validation, transcription, and candidate selection.
    """
    pipeline_lock = get_job_pipeline_lock(job_id)
    if not pipeline_lock.acquire(blocking=False):
        logger.warning("Pipeline lock already held for import job %s; preventing duplicate execution.", job_id)
        return

    try:
        start_time = time.monotonic()
        source_dir = get_job_source_dir(job_id)
        job_record = get_job(job_id) or {}
        project_id = job_record.get("project_id")
        target_clip_count = int(job_record.get("target_clip_count") or 3)

        cancellation_registry.check_cancelled(job_id)

        from app.ingestion.registry import registry

        adapter = registry.get_adapter_or_raise(url)

        update_job_status(
            job_id=job_id,
            status="downloading",
            stage="Downloading or importing media",
            message=f"Ingesting media safely using {adapter.name} adapter into local workspace...",
            stage_progress=0.0,
            progress=0.05,
            elapsed_seconds=0.0,
        )

        last_progress_time = 0.0

        def on_progress(pct: float, written: int, total: int):
            cancellation_registry.check_cancelled(job_id)
            nonlocal last_progress_time
            now = time.monotonic()
            if now - last_progress_time < 0.5 and pct < 100.0:
                return
            last_progress_time = now
            elapsed = time.monotonic() - start_time
            overall_pct, eta_sec, _ = eta_tracker.calculate_eta_and_progress(
                job_id=job_id,
                stage_id="downloading",
                stage_progress=pct,
                elapsed_seconds=elapsed,
                file_size_bytes=total,
                target_clip_count=target_clip_count,
            )
            mb_written = round(written / (1024 * 1024), 1)
            mb_total = round(total / (1024 * 1024), 1) if total > 0 else 0
            detail = f" ({mb_written} MB / {mb_total} MB)" if mb_total > 0 else f" ({mb_written} MB)"
            msg = f"Downloading video... {pct:.0f}%{detail}"
            update_job_status(
                job_id=job_id,
                status="downloading",
                stage=f"Downloading media ({pct:.0f}%)",
                message=msg,
                stage_progress=round(pct, 1),
                progress=round(overall_pct / 100.0, 3),
                eta_seconds=eta_sec,
                elapsed_seconds=round(elapsed, 1),
            )

        cancel_ev = cancellation_registry.get_or_create_cancel_event(job_id)
        result = adapter.ingest(
            source=url,
            destination_dir=source_dir,
            progress_cb=on_progress,
            cancel_event=cancel_ev,
            job_id=job_id,
        )

        cancellation_registry.check_cancelled(job_id)

        result_path = Path(result.local_path).resolve()
        if result_path.is_dir() or not result_path.is_file():
            raise IngestionError(
                code="INVALID_MEDIA_PATH",
                message=f"Ingestion adapter returned a directory path instead of a media file: {result_path}",
                action="Verify that the downloader output template produces a valid file with an extension.",
            )

        # Feature 7: Ensure canonical media exists in centralized Downloads directory
        try:
            settings.DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
            central_dest = (settings.DOWNLOADS_DIR / result.safe_filename).resolve()
            if not central_dest.exists() or central_dest != result.local_path.resolve():
                shutil.copy2(result.local_path, central_dest)
        except Exception as exc:
            logger.warning(f"Failed to copy acquired video to centralized downloads: {exc}")
            central_dest = result.local_path.resolve()

        # Ensure isolated job workspace source copy exists
        try:
            workspace_source = (source_dir / result.safe_filename).resolve()
            if not workspace_source.exists() or workspace_source != central_dest:
                shutil.copy2(central_dest, workspace_source)
        except Exception as exc:
            logger.warning(f"Failed to copy acquired video to workspace source: {exc}")

        # If associated with a project, also copy into project's sources directory
        if project_id:
            try:
                from app.storage import get_project, update_project
                proj = get_project(project_id)
                if proj:
                    proj_sources_dir = Path(proj["folder_path"]) / "sources"
                    proj_sources_dir.mkdir(parents=True, exist_ok=True)
                    proj_target = proj_sources_dir / result.safe_filename
                    if not proj_target.exists():
                        shutil.copy2(central_dest, proj_target)
                    sources_list = proj.get("source_media") or []
                    sources_list.append({
                        "url": url,
                        "filename": result.safe_filename,
                        "file_size_bytes": result.file_size_bytes,
                        "imported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    })
                    update_project(project_id, source_media=sources_list)
            except Exception as exc:
                logger.warning(f"Failed to register source with project {project_id}: {exc}")

        from app.storage import update_job_file_info

        update_job_file_info(
            job_id=job_id,
            safe_filename=result.safe_filename,
            source_path=central_dest,
            file_size_bytes=result.file_size_bytes,
        )

        # Release import lock before entering pipeline so pipeline lock can be acquired
        pipeline_lock.release()

        # Proceed into the existing media processing pipeline with canonical path
        process_job_pipeline(job_id, central_dest)

    except JobCancelledError:
        logger.info("Import job %s was cancelled by user.", job_id)
        update_job_status(
            job_id=job_id,
            status="cancelled",
            stage="Cancelled",
            message="Media download was cancelled by user request.",
            progress=None,
            eta_seconds=None,
            last_error_category=ErrorCategory.CANCELLATION.value,
        )
        cleanup_job_workspace(job_id)
        try:
            pipeline_lock.release()
        except RuntimeError:
            pass
    except Exception as exc:
        cat, _, _ = classify_error(exc)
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
            last_error_category=cat.value,
        )
        cleanup_job_workspace(job_id)
        try:
            pipeline_lock.release()
        except RuntimeError:
            pass
    finally:
        cancellation_registry.clear_job(job_id)
