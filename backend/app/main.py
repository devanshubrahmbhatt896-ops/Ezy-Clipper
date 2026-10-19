import asyncio
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

from fastapi import (
    BackgroundTasks,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from app.cancellation import cancellation_registry
from app.capabilities import audit_system_capabilities, run_startup_capability_audit
from app.config import settings
from app.cuda_manager import check_cuda_dependencies, cuda_installer, verify_cuda_inference
from app.hardware import get_hardware_info_dict
from app.jobs import (
    cleanup_job_workspace,
    get_job_dir,
    get_job_source_dir,
    process_job_pipeline,
)
from app.ingestion.base import (
    IngestionError,
    check_cancellation,
    check_disk_space,
    check_runtime_free_space,
)
from app.export_package import (
    ExportPackageError,
    create_export_package,
    generate_export_manifest,
)
from app.media import sanitize_filename
from app.render import (
    RenderError,
    find_source_video_path,
    invalidate_job_clips_cache,
    render_candidate_clip,
    resolve_candidate_clip_path,
)
from app.storage_cleaner import (
    clean_storage_artifacts,
    get_storage_stats,
)
from app.transcription import save_transcript_atomic, validate_and_normalize_segments
from app.candidate_selection import select_and_persist_candidates
from app.schemas import (
    CandidateClip,
    CandidateSummary,
    CandidatesResponse,
    ClipMetadataUpdateRequest,
    ClipsListResponse,
    CUDACancelResponse,
    CUDADependencyStatusResponse,
    CUDAInstallStatusResponse,
    CUDAInstallTriggerResponse,
    CUDAVerifyResponse,
    CustomThumbnailRequest,
    ErrorDetail,
    ErrorResponse,
    HardwareInfoResponse,
    HealthResponse,
    JobCancelResponse,
    JobCreateResponse,
    JobFromUrlRequest,
    JobStatusResponse,
    OpenFolderRequest,
    OpenFolderResponse,
    ProjectCreate,
    ProjectListResponse,
    ProjectResponse,
    ProjectUpdate,
    RenderClipRequest,
    RenderClipResponse,
    RenderedClipItem,
    ReselectCandidatesRequest,
    StorageCleanupRequest,
    StorageCleanupResponse,
    StorageStatsResponse,
    SystemCapabilitiesResponse,
    ThumbnailResponse,
    ThumbnailStatusResponse,
    TranscriptResponse,
    TranscriptSummary,
    TranscriptUpdateRequest,
    VideoMetadata,
    YouTubeInspectRequest,
    YouTubeMetadataResponse,
    EditorClip,
    EditorCrop,
    EditorGenerateCaptionsRequest,
    EditorImportClipRequest,
    EditorMediaAsset,
    EditorMediaUploadResponse,
    EditorProjectCreateRequest,
    EditorProjectListResponse,
    EditorProjectModel,
    EditorProjectUpdateRequest,
    EditorSRTImportRequest,
    EditorTextElement,
    EditorTrack,
    EditorTransform,
    EditorRenderCancelResponse,
    EditorRenderJobCreateRequest,
    EditorRenderJobListResponse,
    EditorRenderJobModel,
    EditorRenderSettings,
)
from app.storage import (
    cancel_job_in_db,
    count_active_jobs,
    create_editor_project,
    create_editor_render_job,
    create_job,
    create_project,
    delete_editor_project,
    delete_project,
    get_clip_thumbnail_record,
    get_editor_project,
    get_editor_render_job,
    get_iso_now,
    get_job,
    get_project,
    init_db,
    is_safe_project_dir,
    list_editor_projects,
    list_editor_render_jobs,
    list_project_thumbnails,
    list_projects,
    recover_interrupted_jobs,
    save_clip_thumbnail_record,
    update_editor_project,
    update_editor_render_job,
    update_project,
)
from app.composition import (
    CompositionError,
    execute_multitrack_render,
    validate_composition_request,
)
from app.editor import (
    EditorError,
    calculate_source_time,
    duplicate_clip,
    export_text_elements_to_srt,
    generate_captions_from_job_transcript,
    get_campaign_presets,
    merge_text_elements,
    move_clip,
    parse_srt_to_text_elements,
    probe_and_register_media_asset,
    register_ai_clip_media_asset,
    split_clip,
    split_text_element,
    trim_clip,
    validate_editor_media_path,
)
from app.thumbnails import (
    convert_uploaded_image_to_thumbnail,
    extract_clip_thumbnail,
    extract_source_candidate_thumbnail,
)
from app.youtube import inspect_youtube_source, is_youtube_url



@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize SQLite database on startup, run migrations, and recover any interrupted jobs
    init_db()
    recover_interrupted_jobs()
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    settings.JOBS_DIR.mkdir(parents=True, exist_ok=True)
    settings.DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    settings.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    # Automatic background startup capability audit (non-blocking)
    run_startup_capability_audit()
    yield


app = FastAPI(
    title="Ezy-Clipper Backend",
    description="Local-first video clipping API",
    version="0.2.0",
    lifespan=lifespan,
)

# Configure CORS restricted to local frontend origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(dict.fromkeys(settings.CORS_ORIGINS)),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


# Standardized error exception handlers
@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    if isinstance(exc.detail, dict) and "code" in exc.detail:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.detail},
        )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": "HTTP_ERROR",
                "message": str(exc.detail),
            }
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    msg = errors[0].get("msg", "Invalid request parameter") if errors else "Validation failed"
    loc = ".".join(str(l) for l in errors[0].get("loc", [])) if errors else ""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error": {
                "code": "INVALID_REQUEST",
                "message": f"Field '{loc}': {msg}" if loc else msg,
            }
        },
    )


def is_executable_available(binary_name: str) -> bool:
    """Safely check if an executable exists in PATH and can be invoked."""
    resolved_path = shutil.which(binary_name)
    if not resolved_path:
        return False
    try:
        result = subprocess.run(
            [resolved_path, "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )
        return result.returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


def is_storage_writable(data_dir: Path) -> bool:
    """Safely check if the data directory is writable without leaving files behind."""
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        test_file = tempfile.NamedTemporaryFile(
            dir=str(data_dir),
            prefix=".health_test_",
            suffix=".tmp",
            delete=False,
        )
        try:
            test_file.write(b"ok")
            test_file.close()
        finally:
            if os.path.exists(test_file.name):
                os.unlink(test_file.name)
        return True
    except OSError:
        return False


@app.get("/api")
def api_info():
    return {
        "name": "Ezy-Clipper API",
        "version": "0.2.0",
        "status": "online",
        "health": "/api/health",
        "jobs": "/api/jobs",
        "docs": "/docs",
    }


@app.get("/")
@app.get("/index.html")
def read_root():
    frontend_dist_index = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist" / "index.html"
    if frontend_dist_index.is_file():
        return FileResponse(frontend_dist_index)
    return api_info()


@app.get("/favicon.svg")
def get_favicon():
    fav = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist" / "favicon.svg"
    if fav.is_file():
        return FileResponse(fav)
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Favicon not found")


@app.get("/icons.svg")
def get_icons():
    ic = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist" / "icons.svg"
    if ic.is_file():
        return FileResponse(ic)
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Icons not found")


@app.get("/api/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    ffmpeg_ok = is_executable_available("ffmpeg")
    ffprobe_ok = is_executable_available("ffprobe")
    storage_ok = is_storage_writable(settings.DATA_DIR)

    model_cached = False
    if settings.WHISPER_MODELS_DIR.exists():
        matches = list(settings.WHISPER_MODELS_DIR.glob(f"*{settings.WHISPER_MODEL}*"))
        model_cached = len(matches) > 0

    all_healthy = ffmpeg_ok and ffprobe_ok and storage_ok
    status_str = "ok" if all_healthy else "degraded"

    return HealthResponse(
        status=status_str,
        version="0.2.0",
        ffmpeg_available=ffmpeg_ok,
        ffprobe_available=ffprobe_ok,
        storage_writable=storage_ok,
        transcription_model=settings.WHISPER_MODEL,
        model_cached=model_cached,
    )


def parse_and_validate_durations(raw_durations: Optional[object]) -> list[int]:
    """Parse durations (list of numbers, JSON array string, or comma-separated string) and validate values."""
    if raw_durations is None:
        return [30]

    parsed_ints: list[int] = []

    if isinstance(raw_durations, list):
        try:
            parsed_ints = [int(x) for x in raw_durations]
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "INVALID_DURATIONS",
                    "message": "Durations must be a valid array of numbers, e.g. [20, 30].",
                    "action": "Select from durations: 10, 20, 30, 45, 60.",
                },
            )
    elif isinstance(raw_durations, str):
        cleaned = raw_durations.strip()
        if not cleaned:
            return [30]
        if cleaned.startswith("[") and cleaned.endswith("]"):
            try:
                items = json.loads(cleaned)
                if not isinstance(items, list):
                    raise ValueError()
                parsed_ints = [int(x) for x in items]
            except (json.JSONDecodeError, ValueError, TypeError):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "code": "INVALID_DURATIONS",
                        "message": "Durations must be a valid JSON array of numbers, e.g. [20, 30].",
                        "action": "Select from durations: 10, 20, 30, 45, 60.",
                    },
                )
        else:
            try:
                parsed_ints = [int(p.strip()) for p in cleaned.split(",") if p.strip()]
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "code": "INVALID_DURATIONS",
                        "message": "Durations must be integers separated by commas, e.g. 20, 30.",
                        "action": "Select from durations: 10, 20, 30, 45, 60.",
                    },
                )
    else:
        return [30]

    if not parsed_ints:
        return [30]

    # Validate against allowed set
    for val in parsed_ints:
        if val not in settings.ALLOWED_DURATIONS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "INVALID_DURATIONS",
                    "message": f"Duration {val}s is not supported. Supported durations: {sorted(settings.ALLOWED_DURATIONS)}.",
                    "action": "Choose from: 10, 20, 30, 45, or 60 seconds.",
                },
            )

    return sorted(list(set(parsed_ints)))


@app.post(
    "/api/jobs",
    response_model=JobCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        413: {"model": ErrorResponse},
        415: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
async def create_job_endpoint(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    durations: Optional[str] = Form(None),
    aspect_ratio: Optional[str] = Form("9:16"),
    caption_style: Optional[str] = Form("clean"),
    instructions: Optional[str] = Form(None),
    project_id: Optional[str] = Form(None),
    target_clip_count: Optional[int] = Form(3),
    hardware_preference: Optional[str] = Form("auto"),
    smart_framing: Optional[bool] = Form(True),
):
    """Receive video file upload, stream to isolated workspace, and trigger validation."""
    # 0. Validate project and clip count inputs (Phase 21)
    clip_count_val = target_clip_count if target_clip_count is not None else 3
    if clip_count_val < 1 or clip_count_val > settings.MAX_CLIPS_PER_JOB:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_CLIP_COUNT",
                "message": f"Requested clip count must be between 1 and {settings.MAX_CLIPS_PER_JOB} (received {clip_count_val}).",
                "action": f"Choose a number between 1 and {settings.MAX_CLIPS_PER_JOB}.",
            },
        )

    active_project_id = project_id
    if active_project_id:
        proj = get_project(active_project_id)
        if not proj:
            if active_project_id == "proj_default":
                create_project(name="Default Workspace")
            else:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={
                        "code": "PROJECT_NOT_FOUND",
                        "message": f"Project '{active_project_id}' does not exist.",
                        "action": "Select a valid project or create a new one.",
                    },
                )
    else:
        active_project_id = "proj_default"
        if not get_project(active_project_id):
            create_project(name="Default Workspace")

    hw_pref = (hardware_preference or "auto").strip().lower()
    if hw_pref not in ("auto", "cpu", "gpu"):
        hw_pref = "auto"

    if hw_pref == "gpu":
        from app.hardware import resolve_hardware_mode
        resolved_mode, _, _, hw_err = resolve_hardware_mode("gpu")
        if resolved_mode == "gpu_unavailable":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "CUDA_UNAVAILABLE",
                    "message": hw_err or "Explicit GPU mode requested, but CUDA runtime library cublas64_12.dll is not available.",
                    "action": "Switch hardware preference to CPU or Auto to process this video.",
                },
            )

    # 1. Concurrency limit check
    active_count = count_active_jobs()
    if active_count >= settings.MAX_CONCURRENT_JOBS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "CONCURRENCY_LIMIT_REACHED",
                "message": f"Maximum concurrent job limit ({settings.MAX_CONCURRENT_JOBS}) reached. Please wait for the current job to finish.",
                "action": "Wait for active processing to complete before uploading another video.",
            },
        )

    # 2. Validate configuration inputs
    validated_durations = parse_and_validate_durations(durations)

    ratio_val = (aspect_ratio or "9:16").strip()
    if ratio_val not in settings.ALLOWED_ASPECT_RATIOS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_ASPECT_RATIO",
                "message": f"Aspect ratio '{ratio_val}' is invalid. Supported ratios: {sorted(settings.ALLOWED_ASPECT_RATIOS)}.",
                "action": "Choose 9:16, 1:1, or 16:9.",
            },
        )

    style_val = (caption_style or "clean").strip().lower()
    if style_val not in settings.ALLOWED_CAPTION_STYLES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_CAPTION_STYLE",
                "message": f"Caption style '{style_val}' is invalid. Supported styles: {sorted(settings.ALLOWED_CAPTION_STYLES)}.",
                "action": "Choose clean, bold, minimal, or none.",
            },
        )

    cleaned_instructions: Optional[str] = None
    if instructions and instructions.strip():
        inst_text = instructions.strip()
        if len(inst_text) > settings.MAX_INSTRUCTIONS_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "INSTRUCTION_TOO_LONG",
                    "message": f"Instructions exceed maximum length of {settings.MAX_INSTRUCTIONS_LENGTH} characters (received {len(inst_text)}).",
                    "action": "Shorten your instruction prompt.",
                },
            )
        cleaned_instructions = inst_text

    # 3. Validate filename & extension safely
    raw_filename = file.filename or "uploaded_video.mp4"
    extension = Path(raw_filename).suffix.lower()
    if extension not in settings.ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={
                "code": "UNSUPPORTED_MEDIA",
                "message": f"Unsupported file extension '{extension}'. Only MP4, MOV, and WebM are permitted.",
                "action": "Upload a supported video file (.mp4, .mov, or .webm).",
            },
        )

    # 4. Generate unique Job ID and isolated per-job directory
    job_id = f"job_{uuid.uuid4().hex[:12]}"
    source_dir = get_job_source_dir(job_id)
    safe_filename = sanitize_filename(raw_filename)
    target_path = source_dir / safe_filename

    # 5. Stream upload to disk with runtime disk space safeguards (unbounded streaming)
    bytes_written = 0
    estimated_size = getattr(file, "size", None)
    if estimated_size and estimated_size > 0:
        try:
            from app.ingestion.base import check_disk_space
            check_disk_space(source_dir, required_bytes=estimated_size)
        except IngestionError as err:
            cleanup_job_workspace(job_id)
            raise HTTPException(
                status_code=getattr(status, "HTTP_507_INSUFFICIENT_STORAGE", 507),
                detail={"code": err.code, "message": err.message, "action": err.action},
            )
        except Exception:
            pass

    chunks_since_check = 0
    try:
        from app.ingestion.base import check_runtime_free_space

        with open(target_path, "wb") as out_file:
            while True:
                chunk = await file.read(settings.CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                bytes_written += len(chunk)
                chunks_since_check += 1

                # Check optional explicit admin limit if configured
                if settings.MAX_UPLOAD_BYTES is not None and bytes_written > settings.MAX_UPLOAD_BYTES:
                    out_file.close()
                    cleanup_job_workspace(job_id)
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail={
                            "code": "FILE_TOO_LARGE",
                            "message": f"Uploaded file exceeds maximum limit of {settings.MAX_UPLOAD_MB} MB.",
                            "action": f"Ensure your file is smaller than {settings.MAX_UPLOAD_MB} MB.",
                        },
                    )

                out_file.write(chunk)

                # Periodic runtime disk space check during streaming (every ~32 MB)
                if chunks_since_check >= 32:
                    chunks_since_check = 0
                    try:
                        check_runtime_free_space(source_dir)
                    except IngestionError as err:
                        out_file.close()
                        cleanup_job_workspace(job_id)
                        raise HTTPException(
                            status_code=getattr(status, "HTTP_507_INSUFFICIENT_STORAGE", 507),
                            detail={"code": err.code, "message": err.message, "action": err.action},
                        )

    except HTTPException:
        raise
    except OSError as err:
        cleanup_job_workspace(job_id)
        if getattr(err, "errno", None) in (28,):  # ENOSPC
            raise HTTPException(
                status_code=getattr(status, "HTTP_507_INSUFFICIENT_STORAGE", 507),
                detail={
                    "code": "INSUFFICIENT_DISK_SPACE",
                    "message": "Disk space exhausted while writing uploaded media to storage.",
                    "action": "Free up disk space on the storage drive and try again.",
                },
            )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "UPLOAD_IO_ERROR",
                "message": f"Failed while saving upload to disk: {err}",
                "action": "Check disk space and try again.",
            },
        )
    except Exception as exc:
        cleanup_job_workspace(job_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "UPLOAD_IO_ERROR",
                "message": f"Failed while saving upload to disk: {exc}",
                "action": "Check disk space and try again.",
            },
        )
    finally:
        await file.close()

    if bytes_written == 0:
        cleanup_job_workspace(job_id)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "EMPTY_FILE",
                "message": "Uploaded file contains 0 bytes.",
                "action": "Select a valid non-empty video file.",
            },
        )

    # 6. Record job in SQLite storage
    create_job(
        job_id=job_id,
        project_id=active_project_id,
        original_filename=raw_filename,
        safe_filename=safe_filename,
        source_path=target_path,
        file_size_bytes=bytes_written,
        durations=validated_durations,
        aspect_ratio=ratio_val,
        caption_style=style_val,
        instructions=cleaned_instructions,
        target_clip_count=clip_count_val,
        hardware_mode=hw_pref,
        smart_framing=bool(smart_framing if smart_framing is not None else True),
        status="validating",
        stage="Validating media with FFprobe",
        message="Video received and queued for stream inspection.",
    )

    # 7. Dispatch background job pipeline (validation -> transcription)
    background_tasks.add_task(process_job_pipeline, job_id, target_path)

    return JobCreateResponse(
        job_id=job_id,
        project_id=active_project_id,
        status="validating",
        message="Video accepted and queued for stream inspection.",
    )


@app.post(
    "/api/jobs/from-url",
    response_model=JobCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        413: {"model": ErrorResponse},
        415: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
async def create_job_from_url_endpoint(
    request_data: JobFromUrlRequest,
    background_tasks: BackgroundTasks,
):
    """Receive video URL, validate scheme and destination against SSRF, and dispatch background download."""
    # 1. Concurrency limit check
    active_count = count_active_jobs()
    if active_count >= settings.MAX_CONCURRENT_JOBS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "CONCURRENCY_LIMIT_REACHED",
                "message": f"Maximum concurrent job limit ({settings.MAX_CONCURRENT_JOBS}) reached. Please wait for the current job to finish.",
                "action": "Wait for active processing to complete before submitting another video.",
            },
        )

    # 2. Validate configuration inputs
    validated_durations = parse_and_validate_durations(request_data.durations)

    ratio_val = (request_data.aspect_ratio or "9:16").strip()
    if ratio_val not in settings.ALLOWED_ASPECT_RATIOS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "INVALID_ASPECT_RATIO",
                "message": f"Aspect ratio '{ratio_val}' is invalid. Supported ratios: {sorted(settings.ALLOWED_ASPECT_RATIOS)}.",
                "action": "Choose 9:16, 1:1, or 16:9.",
            },
        )

    style_val = (request_data.caption_style or "clean").strip().lower()
    if style_val not in settings.ALLOWED_CAPTION_STYLES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "INVALID_CAPTION_STYLE",
                "message": f"Caption style '{style_val}' is invalid. Supported styles: {sorted(settings.ALLOWED_CAPTION_STYLES)}.",
                "action": "Choose clean, bold, minimal, or none.",
            },
        )

    cleaned_instructions: Optional[str] = None
    if request_data.instructions and request_data.instructions.strip():
        inst_text = request_data.instructions.strip()
        if len(inst_text) > settings.MAX_INSTRUCTIONS_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "INSTRUCTION_TOO_LONG",
                    "message": f"Instructions exceed maximum length of {settings.MAX_INSTRUCTIONS_LENGTH} characters.",
                    "action": "Shorten your instruction prompt.",
                },
            )
        cleaned_instructions = inst_text

    # 3. Synchronous source validation using ingestion registry
    try:
        from app.ingestion.registry import registry
        from app.ingestion.base import IngestionError

        adapter = registry.get_adapter_or_raise(request_data.url)
        adapter.probe_metadata(request_data.url)
    except IngestionError as err:
        status_code = (
            getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413)
            if err.code == "FILE_TOO_LARGE"
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(
            status_code=status_code,
            detail={
                "code": err.code,
                "message": err.message,
                "action": err.action,
            },
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "INVALID_URL",
                "message": f"Invalid URL: {exc}",
                "action": "Provide a valid web URL.",
            },
        )

    # 4. Generate unique Job ID and isolated per-job directory
    job_id = f"job_{uuid.uuid4().hex[:12]}"
    source_dir = get_job_source_dir(job_id)
    placeholder_filename = "url_import_pending.mp4"
    target_path = source_dir / placeholder_filename

    clip_count_val = request_data.target_clip_count if request_data.target_clip_count is not None else 3
    if clip_count_val < 1 or clip_count_val > settings.MAX_CLIPS_PER_JOB:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_CLIP_COUNT",
                "message": f"Requested clip count must be between 1 and {settings.MAX_CLIPS_PER_JOB} (received {clip_count_val}).",
                "action": f"Choose a number between 1 and {settings.MAX_CLIPS_PER_JOB}.",
            },
        )

    active_project_id = request_data.project_id
    if active_project_id:
        proj = get_project(active_project_id)
        if not proj:
            if active_project_id == "proj_default":
                create_project(name="Default Workspace")
            else:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={
                        "code": "PROJECT_NOT_FOUND",
                        "message": f"Project '{active_project_id}' does not exist.",
                        "action": "Select an existing project or create a new one.",
                    },
                )
    else:
        active_project_id = "proj_default"
        if not get_project(active_project_id):
            create_project(name="Default Workspace")

    hw_pref = (request_data.hardware_preference or "auto").strip().lower()
    if hw_pref not in ("auto", "cpu", "gpu"):
        hw_pref = "auto"

    if hw_pref == "gpu":
        from app.hardware import resolve_hardware_mode
        resolved_mode, _, _, hw_err = resolve_hardware_mode("gpu")
        if resolved_mode == "gpu_unavailable":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "CUDA_UNAVAILABLE",
                    "message": hw_err or "Explicit GPU mode requested, but CUDA runtime library cublas64_12.dll is not available.",
                    "action": "Switch hardware preference to CPU or Auto to process this video.",
                },
            )

    # 5. Record job in SQLite storage
    create_job(
        job_id=job_id,
        project_id=active_project_id,
        original_filename=request_data.url,
        safe_filename=placeholder_filename,
        source_path=target_path,
        file_size_bytes=0,
        durations=validated_durations,
        aspect_ratio=ratio_val,
        caption_style=style_val,
        instructions=cleaned_instructions,
        target_clip_count=clip_count_val,
        hardware_mode=hw_pref,
        smart_framing=bool(request_data.smart_framing if request_data.smart_framing is not None else True),
        status="downloading",
        stage="Downloading video from URL",
        message="Video URL accepted and queued for download.",
    )

    # 6. Dispatch background task
    from app.jobs import process_url_import_job

    background_tasks.add_task(process_url_import_job, job_id, request_data.url)

    return JobCreateResponse(
        job_id=job_id,
        project_id=active_project_id,
        status="downloading",
        message="Video URL accepted and queued for download.",
    )


@app.post(
    "/api/youtube/inspect",
    response_model=YouTubeMetadataResponse,
    summary="Inspect YouTube video URL metadata and capability status",
)
def inspect_youtube_endpoint_post(request_data: YouTubeInspectRequest) -> YouTubeMetadataResponse:
    """
    Inspect a YouTube video URL or ID.
    Retrieves public metadata via YouTube Data API v3 (if key provided) or official oEmbed.
    Reports clear capability status explaining that official YouTube APIs
    provide public metadata but do not provide raw video files for downloading/rendering.
    """
    result = inspect_youtube_source(request_data.url, api_key=request_data.api_key)
    return YouTubeMetadataResponse(**result)


@app.get(
    "/api/youtube/inspect",
    response_model=YouTubeMetadataResponse,
    summary="Inspect YouTube video URL metadata and capability status (GET)",
)
def inspect_youtube_endpoint_get(
    url: str,
    api_key: Optional[str] = None,
) -> YouTubeMetadataResponse:
    """
    GET variant to inspect a YouTube video URL or ID.
    """
    result = inspect_youtube_source(url, api_key=api_key)
    return YouTubeMetadataResponse(**result)


@app.get(
    "/api/jobs/{job_id}",
    response_model=JobStatusResponse,
    responses={404: {"model": ErrorResponse}},
)
def get_job_endpoint(job_id: str):
    """Retrieve current processing status and metadata for a job."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    job_record = get_job(clean_job_id)
    if not job_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "JOB_NOT_FOUND",
                "message": f"Job with ID '{job_id}' does not exist.",
                "action": "Verify the job ID or submit a new upload.",
            },
        )

    video_meta = None
    if job_record.get("metadata"):
        video_meta = VideoMetadata(**job_record["metadata"])

    transcript_summary = None
    if job_record.get("transcript_summary"):
        transcript_summary = TranscriptSummary(**job_record["transcript_summary"])

    candidate_summary = None
    if job_record.get("candidate_summary"):
        candidate_summary = CandidateSummary(**job_record["candidate_summary"])

    error_detail = None
    if job_record.get("error_code") and job_record.get("error_message"):
        error_detail = ErrorDetail(
            code=job_record["error_code"],
            message=job_record["error_message"],
            action=job_record.get("error_action"),
        )

    stage_idx = 7 if job_record["status"] == "completed" else None
    if job_record["status"] == "downloading":
        stage_idx = 1
    elif job_record["status"] == "validating":
        stage_idx = 2
    elif job_record["status"] == "transcribing":
        stage_idx = 3
    elif job_record["status"] == "selecting":
        stage_idx = 4

    return JobStatusResponse(
        job_id=job_record["job_id"],
        project_id=job_record.get("project_id"),
        status=job_record["status"],
        stage=job_record["stage"],
        stage_index=stage_idx,
        total_stages=7,
        stage_progress=job_record.get("stage_progress"),
        progress=job_record.get("progress"),
        elapsed_seconds=job_record.get("elapsed_seconds"),
        eta_seconds=job_record.get("eta_seconds"),
        message=job_record["message"],
        original_filename=job_record["original_filename"],
        durations=job_record["durations"],
        aspect_ratio=job_record["aspect_ratio"],
        caption_style=job_record["caption_style"],
        instructions=job_record.get("instructions"),
        target_clip_count=int(job_record.get("target_clip_count") or 3),
        completed_clips_count=int(job_record.get("completed_clips_count") or 0),
        hardware_mode=job_record.get("hardware_mode") or "cpu",
        actual_device=job_record.get("actual_device") or "cpu",
        actual_compute_type=job_record.get("actual_compute_type") or "int8",
        smart_framing=bool(job_record.get("smart_framing", True)),
        cancellation_reason=job_record.get("cancellation_reason"),
        metadata=video_meta,
        transcript=transcript_summary,
        candidates=candidate_summary,
        error=error_detail,
        created_at=job_record["created_at"],
    )


@app.get(
    "/api/jobs/{job_id}/transcript",
    response_model=TranscriptResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def get_transcript_endpoint(job_id: str):
    """Retrieve persisted transcript for a completed job."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    job_record = get_job(clean_job_id)
    if not job_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "JOB_NOT_FOUND",
                "message": f"Job with ID '{job_id}' does not exist.",
                "action": "Verify the job ID or submit a new upload.",
            },
        )

    job_status = job_record.get("status")
    if job_status in ("queued", "validating", "transcribing"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "TRANSCRIPTION_NOT_READY",
                "message": f"Transcription is not ready yet (current stage: {job_record.get('stage')}).",
                "action": "Poll /api/jobs/{job_id} until status is completed.",
            },
        )

    if job_status == "failed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": job_record.get("error_code") or "TRANSCRIPTION_FAILED",
                "message": job_record.get("error_message") or "Transcription failed for this job.",
                "action": job_record.get("error_action") or "Check input media and try again.",
            },
        )

    transcript_file = get_job_dir(clean_job_id) / "transcript.json"
    if not transcript_file.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "TRANSCRIPT_NOT_FOUND",
                "message": "Transcript file could not be found on disk.",
                "action": "The job may need to be re-run.",
            },
        )

    try:
        with open(transcript_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return TranscriptResponse(**data)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "TRANSCRIPT_READ_ERROR",
                "message": f"Failed reading transcript file: {exc}",
                "action": "Verify filesystem permissions and retry.",
            },
        )


@app.put(
    "/api/jobs/{job_id}/transcript",
    response_model=TranscriptResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def update_transcript_endpoint(
    job_id: str,
    request_data: TranscriptUpdateRequest,
):
    """
    Update and persist edited speech segments and words for a job.
    Supports optimistic concurrency version checks and invalidates stale clip renders.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    job_record = get_job(clean_job_id)
    if not job_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "JOB_NOT_FOUND",
                "message": f"Job with ID '{job_id}' does not exist.",
                "action": "Verify the job ID or submit a new upload.",
            },
        )

    job_status = job_record.get("status")
    if job_status in ("queued", "validating", "transcribing"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "TRANSCRIPTION_NOT_READY",
                "message": f"Cannot edit transcript while job is in stage '{job_record.get('stage')}'.",
                "action": "Wait for speech transcription to complete before making edits.",
            },
        )

    transcript_file = get_job_dir(clean_job_id) / "transcript.json"
    if not transcript_file.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "TRANSCRIPT_NOT_FOUND",
                "message": "Original transcript file could not be found on disk.",
                "action": "Re-run the job transcription before editing.",
            },
        )

    try:
        with open(transcript_file, "r", encoding="utf-8") as f:
            existing_data = json.load(f)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "TRANSCRIPT_READ_ERROR",
                "message": f"Failed reading current transcript file: {exc}",
                "action": "Verify filesystem permissions and retry.",
            },
        )

    # Optimistic concurrency check: if client provided a version, ensure it matches
    current_version = int(existing_data.get("version") or 1)
    if request_data.version is not None and request_data.version != current_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "VERSION_CONFLICT",
                "message": (
                    f"Transcript was modified by another session (expected version {request_data.version}, "
                    f"current version is {current_version})."
                ),
                "action": "Reload the transcript to inspect recent changes before saving.",
            },
        )

    # Validate and normalize incoming segments
    raw_segments = [s.model_dump() for s in request_data.segments]
    meta = job_record.get("metadata") or {}
    source_duration = float(meta.get("duration_seconds", 0.0))
    normalized_segs = validate_and_normalize_segments(
        raw_segments, video_duration=source_duration if source_duration > 0 else None
    )

    if not normalized_segs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "EMPTY_TRANSCRIPT",
                "message": "Transcript update must contain at least one valid speech segment.",
                "action": "Ensure speech text and timestamps are non-empty.",
            },
        )

    # Bump version and update timestamp
    new_version = current_version + 1
    now_iso = datetime.now(timezone.utc).isoformat()
    existing_data["version"] = new_version
    existing_data["updated_at"] = now_iso
    existing_data["segments"] = normalized_segs

    # Atomically save transcript.json
    save_transcript_atomic(existing_data, transcript_file)

    # Invalidate stale rendered clip cache so re-renders pick up edited words
    invalidated_count = invalidate_job_clips_cache(clean_job_id)
    logger.info(
        f"Transcript for job {clean_job_id} updated to version {new_version} ({len(normalized_segs)} segments). "
        f"Invalidated {invalidated_count} cached clip renders."
    )

    return TranscriptResponse(**existing_data)


@app.get(
    "/api/jobs/{job_id}/candidates",
    response_model=CandidatesResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def get_candidates_endpoint(job_id: str):
    """Retrieve ranked candidate clips for a completed job."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    job_record = get_job(clean_job_id)
    if not job_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "JOB_NOT_FOUND",
                "message": f"Job with ID '{job_id}' does not exist.",
                "action": "Verify the job ID or submit a new upload.",
            },
        )

    job_status = job_record.get("status")
    if job_status in ("queued", "validating", "transcribing", "selecting"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "SELECTION_NOT_READY",
                "message": f"Candidate clip selection is not ready yet (current stage: {job_record.get('stage')}).",
                "action": "Poll /api/jobs/{job_id} until status is completed.",
            },
        )

    if job_status == "failed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": job_record.get("error_code") or "SELECTION_FAILED",
                "message": job_record.get("error_message") or "Processing failed for this job.",
                "action": job_record.get("error_action") or "Check input media and try again.",
            },
        )

    candidates_file = get_job_dir(clean_job_id) / "candidates.json"
    if not candidates_file.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CANDIDATES_NOT_FOUND",
                "message": "Candidate clips file could not be found on disk.",
                "action": "The job may need to be re-run.",
            },
        )

    try:
        with open(candidates_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return CandidatesResponse(**data)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "CANDIDATES_READ_ERROR",
                "message": f"Failed reading candidate clips file: {exc}",
                "action": "Verify filesystem permissions and retry.",
            },
        )


@app.patch(
    "/api/jobs/{job_id}/clips/{candidate_id}/metadata",
    response_model=CandidateClip,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
def update_clip_metadata_endpoint(job_id: str, candidate_id: str, req: ClipMetadataUpdateRequest):
    """Update editable creator metadata (title, description, hashtags, target platform) for a clip."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_cand_id = "".join(c for c in candidate_id if c.isalnum() or c in ("_", "-"))

    job_record = get_job(clean_job_id)
    if not job_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "JOB_NOT_FOUND",
                "message": f"Job with ID '{job_id}' does not exist.",
                "action": "Verify job ID and retry.",
            },
        )

    job_dir = get_job_dir(clean_job_id)
    candidates_file = job_dir / "candidates.json"
    if not candidates_file.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CANDIDATES_NOT_FOUND",
                "message": "Candidate clips file could not be found on disk.",
                "action": "Ensure candidate selection has run.",
            },
        )

    try:
        from app.storage import atomic_write_json, get_job_candidates_lock
        with get_job_candidates_lock(clean_job_id):
            with open(candidates_file, "r", encoding="utf-8") as f:
                cdata = json.load(f)

            cand_list = cdata.get("candidates", []) if isinstance(cdata, dict) else cdata
            target_candidate = None
            for c in cand_list:
                if c.get("candidate_id") == clean_cand_id:
                    target_candidate = c
                    break

            if not target_candidate:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={
                        "code": "CANDIDATE_NOT_FOUND",
                        "message": f"Candidate '{candidate_id}' not found in job.",
                        "action": "Verify candidate ID.",
                    },
                )

            if req.title is not None:
                target_candidate["custom_title"] = req.title.strip() if req.title.strip() else None
            if req.description is not None:
                target_candidate["custom_description"] = req.description.strip() if req.description.strip() else None
            if req.hashtags is not None:
                clean_tags = [t.strip() for t in req.hashtags if t.strip()]
                target_candidate["custom_hashtags"] = clean_tags if clean_tags else None
            if req.target_platform is not None:
                target_candidate["custom_target_platform"] = req.target_platform.strip() if req.target_platform.strip() else None
            if req.aspect_ratio is not None and req.aspect_ratio in settings.ALLOWED_ASPECT_RATIOS:
                target_candidate["aspect_ratio"] = req.aspect_ratio

            # Atomically write updated candidates.json with unique temp file
            atomic_write_json(candidates_file, cdata, indent=2)

        # Also update clip.json if it exists
        clip_meta_candidates = [
            job_dir / "clips" / clean_cand_id / "clip.json",
            job_dir / clean_cand_id / "clip.json",
        ]
        for clip_meta_file in clip_meta_candidates:
            if clip_meta_file.exists():
                try:
                    with open(clip_meta_file, "r", encoding="utf-8") as f:
                        clip_meta = json.load(f)
                    clip_meta["custom_title"] = target_candidate.get("custom_title")
                    clip_meta["custom_description"] = target_candidate.get("custom_description")
                    clip_meta["custom_hashtags"] = target_candidate.get("custom_hashtags")
                    clip_meta["custom_target_platform"] = target_candidate.get("custom_target_platform")
                    if req.aspect_ratio:
                        clip_meta["aspect_ratio"] = req.aspect_ratio
                    atomic_write_json(clip_meta_file, clip_meta, indent=2)
                except Exception as meta_exc:
                    logger.warning(f"Could not update clip.json metadata: {meta_exc}")

        target_candidate.setdefault("target_duration", int(target_candidate.get("duration_seconds", 30)))
        if "score_reasons" not in target_candidate:
            raw_r = target_candidate.get("reasons", [])
            target_candidate["score_reasons"] = [
                r.get("detail", str(r)) if isinstance(r, dict) else str(r) for r in raw_r
            ] or ["Highlight"]
        if "aspect_ratio" not in target_candidate:
            target_candidate["aspect_ratio"] = "9:16"

        return CandidateClip(**target_candidate)

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "METADATA_UPDATE_FAILED",
                "message": f"Failed updating clip metadata: {exc}",
                "action": "Try again or check filesystem permissions.",
            },
        )


@app.post(
    "/api/jobs/{job_id}/candidates/reselect",
    response_model=CandidatesResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
def reselect_candidates_endpoint(job_id: str, req: ReselectCandidatesRequest):
    """Re-run candidate highlight selection with updated target count or instructions without repeating transcription."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    job_record = get_job(clean_job_id)
    if not job_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "JOB_NOT_FOUND",
                "message": f"Job with ID '{job_id}' does not exist.",
                "action": "Verify job ID and retry.",
            },
        )

    job_dir = get_job_dir(clean_job_id)
    transcript_file = job_dir / "transcript.json"
    if not transcript_file.exists():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "TRANSCRIPT_NOT_READY",
                "message": "Transcript is not available for this job.",
                "action": "Wait for transcription to finish.",
            },
        )

    def _parse_valid_duration(raw_val: object) -> Optional[float]:
        if raw_val is None:
            return None
        try:
            val = float(raw_val)  # type: ignore[arg-type]
            if math.isfinite(val) and val > 0.0:
                return val
        except (ValueError, TypeError):
            pass
        return None

    # Retrieve duration in strict order of precedence:
    # 1. job_record["source_duration"], if present and valid
    # 2. job_record["metadata"]["duration_seconds"], if present and valid
    # 3. existing metadata-file fallback, if still applicable
    source_duration = _parse_valid_duration(job_record.get("source_duration"))

    if source_duration is None:
        meta_dict = job_record.get("metadata")
        if isinstance(meta_dict, dict):
            source_duration = _parse_valid_duration(meta_dict.get("duration_seconds"))

    if source_duration is None:
        meta_file = job_dir / "metadata.json"
        if meta_file.exists():
            try:
                with open(meta_file, "r", encoding="utf-8") as f:
                    mdata = json.load(f)
                    source_duration = _parse_valid_duration(mdata.get("duration")) or _parse_valid_duration(mdata.get("duration_seconds"))
            except Exception:
                pass

    if source_duration is None or not math.isfinite(source_duration) or source_duration <= 0.0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "INVALID_SOURCE_DURATION",
                "message": "Source video duration is missing, zero, or invalid for candidate re-selection.",
                "action": "Ensure media probing succeeded and source video metadata is available.",
            },
        )

    durations = req.durations or job_record.get("durations") or [30]
    instructions = req.instructions if req.instructions is not None else job_record.get("instructions")
    target_clip_count = req.target_clip_count or job_record.get("target_clip_count") or 3
    aspect_ratio = job_record.get("aspect_ratio") or "9:16"

    try:
        cand_result = select_and_persist_candidates(
            job_id=clean_job_id,
            job_dir=job_dir,
            source_duration=source_duration,
            durations=durations,
            aspect_ratio=aspect_ratio,
            instructions=instructions,
            target_clip_count=target_clip_count,
        )
        candidates_data = cand_result.get("candidates", {})
        return CandidatesResponse(**candidates_data)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "RESELECT_FAILED",
                "message": f"Failed re-selecting candidate clips: {exc}",
                "action": "Verify transcript and settings.",
            },
        )



def stream_file_range(file_path: Path, range_header: Optional[str] = None) -> StreamingResponse:
    """Stream video file with support for HTTP 206 Partial Content byte ranges."""
    total_size = file_path.stat().st_size
    suffix_mime_map = {
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".mkv": "video/x-matroska",
        ".avi": "video/x-msvideo",
    }
    content_type = suffix_mime_map.get(file_path.suffix.lower(), "video/mp4")

    if not range_header:
        def full_generator():
            try:
                with open(file_path, "rb") as f:
                    while chunk := f.read(settings.CHUNK_SIZE_BYTES):
                        yield chunk
            except (GeneratorExit, ConnectionResetError, BrokenPipeError):
                return

        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(total_size),
            "Content-Type": content_type,
        }
        return StreamingResponse(full_generator(), status_code=status.HTTP_200_OK, headers=headers)

    cleaned_range = range_header.strip()
    match = re.match(r"^bytes=(?:(\d+)-(\d+)?|-(\d+))$", cleaned_range)
    if not match:
        raise HTTPException(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{total_size}", "Accept-Ranges": "bytes"},
            detail={"code": "INVALID_RANGE", "message": "Malformed Range header."},
        )

    if match.group(3) is not None:
        # Suffix byte range: bytes=-N
        suffix_len = int(match.group(3))
        if suffix_len <= 0:
            raise HTTPException(
                status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
                headers={"Content-Range": f"bytes */{total_size}", "Accept-Ranges": "bytes"},
                detail={"code": "INVALID_RANGE", "message": "Invalid suffix range length."},
            )
        start = max(0, total_size - suffix_len)
        end = total_size - 1
    else:
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) is not None else total_size - 1

    if start >= total_size or end >= total_size or start > end:
        raise HTTPException(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{total_size}", "Accept-Ranges": "bytes"},
            detail={"code": "RANGE_NOT_SATISFIABLE", "message": "Requested range exceeds file bounds."},
        )

    chunk_length = end - start + 1

    def range_generator():
        try:
            with open(file_path, "rb") as f:
                f.seek(start)
                bytes_left = chunk_length
                while bytes_left > 0:
                    to_read = min(settings.CHUNK_SIZE_BYTES, bytes_left)
                    data = f.read(to_read)
                    if not data:
                        break
                    bytes_left -= len(data)
                    yield data
        except (GeneratorExit, ConnectionResetError, BrokenPipeError):
            return

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Range": f"bytes {start}-{end}/{total_size}",
        "Content-Length": str(chunk_length),
        "Content-Type": content_type,
    }
    return StreamingResponse(range_generator(), status_code=status.HTTP_206_PARTIAL_CONTENT, headers=headers)


def map_render_error_to_http(err: RenderError) -> HTTPException:
    """Map internal RenderError to structured FastAPI HTTPException."""
    if err.code in (
        "JOB_NOT_FOUND",
        "CANDIDATE_NOT_FOUND",
        "CLIP_NOT_FOUND",
        "CANDIDATES_NOT_FOUND",
        "SOURCE_NOT_FOUND",
        "SOURCE_FILE_NOT_FOUND",
    ):
        status_code = status.HTTP_404_NOT_FOUND
    elif err.code in (
        "INVALID_ASPECT_RATIO",
        "INVALID_CANDIDATE_TIMESTAMPS",
        "TIMESTAMP_OUT_OF_BOUNDS",
    ):
        status_code = status.HTTP_400_BAD_REQUEST
    elif err.code == "RENDER_TIMEOUT":
        status_code = status.HTTP_504_GATEWAY_TIMEOUT
    else:
        status_code = status.HTTP_500_INTERNAL_SERVER_ERROR

    return HTTPException(
        status_code=status_code,
        detail={"code": err.code, "message": err.message, "action": err.action},
    )


@app.get(
    "/api/jobs/{job_id}/clips",
    response_model=ClipsListResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def list_job_clips_endpoint(job_id: str):
    """List exportable candidate clips for a job, including render status and preview URLs."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    job_record = get_job(clean_job_id)
    if not job_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "JOB_NOT_FOUND",
                "message": f"Job with ID '{job_id}' does not exist.",
                "action": "Verify the job ID or submit a new upload.",
            },
        )

    candidates_file = get_job_dir(clean_job_id) / "candidates.json"
    if not candidates_file.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CANDIDATES_NOT_FOUND",
                "message": "Candidate clips file could not be found on disk.",
                "action": "Ensure candidate selection has completed.",
            },
        )

    try:
        with open(candidates_file, "r", encoding="utf-8") as f:
            cand_data = json.load(f)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "CANDIDATES_READ_ERROR",
                "message": f"Failed reading candidates file: {exc}",
                "action": "Check filesystem permissions and retry.",
            },
        )

    clips: list[RenderedClipItem] = []
    job_record = get_job(clean_job_id)
    for c in cand_data.get("candidates", []):
        cid = c.get("candidate_id")
        clip_dir = get_job_dir(clean_job_id) / "clips" / cid
        clip_mp4 = resolve_candidate_clip_path(clip_dir)
        is_rendered = clip_mp4.exists() and clip_mp4.stat().st_size > 0
        thumb_file = clip_dir / "thumbnail.jpg"
        has_thumb = thumb_file.exists() and thumb_file.stat().st_size > 0
        thumb_url = f"/api/jobs/{clean_job_id}/clips/{cid}/thumbnail" if (has_thumb or is_rendered) else None

        meta_file = clip_dir / "clip.json"
        clip_meta = {}
        if meta_file.exists():
            try:
                with open(meta_file, "r", encoding="utf-8") as mf:
                    clip_meta = json.load(mf)
            except Exception:
                pass

        framing_info = clip_meta.get("framing")
        smart_framing_val = clip_meta.get("smart_framing", bool(job_record.get("smart_framing", True))) if job_record else True

        clips.append(
            RenderedClipItem(
                clip_id=cid,
                duration_seconds=c.get("duration_seconds", 0.0),
                start_seconds=c.get("start_seconds", 0.0),
                end_seconds=c.get("end_seconds", 0.0),
                aspect_ratio=c.get("aspect_ratio", "9:16"),
                transcript_excerpt=c.get("transcript_excerpt", ""),
                score=c.get("score", 0.0),
                score_reasons=c.get("score_reasons", []),
                preview_url=f"/api/jobs/{clean_job_id}/clips/{cid}/stream",
                download_url=f"/api/jobs/{clean_job_id}/clips/{cid}/download",
                thumbnail_url=thumb_url,
                is_rendered=is_rendered,
                smart_framing=smart_framing_val,
                speech_boundary_quality=c.get("speech_boundary_quality", "safe"),
                speech_boundary_warning=c.get("speech_boundary_warning"),
                framing_info=framing_info,
            )
        )

    return ClipsListResponse(job_id=clean_job_id, clips=clips)


@app.get(
    "/api/jobs/{job_id}/clips/{clip_id}/stream",
    responses={
        200: {"description": "Full MP4 video stream"},
        206: {"description": "Partial MP4 byte-range video stream"},
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        416: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def stream_clip_endpoint(
    job_id: str,
    clip_id: str,
    request: Request,
    aspect_ratio: Optional[str] = None,
    caption_style: Optional[str] = None,
    smart_framing: Optional[bool] = None,
):
    """
    Stream a rendered candidate clip with byte-range seeking support.
    Renders the clip on demand if it has not yet been produced.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))

    try:
        render_res = render_candidate_clip(
            job_id=clean_job_id,
            candidate_id=clean_clip_id,
            aspect_ratio=aspect_ratio,
            caption_style=caption_style,
            smart_framing=smart_framing,
        )
    except RenderError as err:
        raise map_render_error_to_http(err)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "RENDER_FAILED",
                "message": f"Unexpected rendering error: {exc}",
                "action": "Retry rendering or verify source media.",
            },
        )

    file_path: Path = render_res["file_path"]
    if not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CLIP_NOT_FOUND",
                "message": "Rendered clip video file was not found on disk.",
                "action": "Retry requesting the clip.",
            },
        )

    range_header = request.headers.get("range")
    return stream_file_range(file_path=file_path, range_header=range_header)


@app.get(
    "/api/jobs/{job_id}/clips/{clip_id}/download",
    responses={
        200: {"description": "Downloadable MP4 clip file"},
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def download_clip_endpoint(
    job_id: str,
    clip_id: str,
    aspect_ratio: Optional[str] = None,
    caption_style: Optional[str] = None,
    smart_framing: Optional[bool] = None,
):
    """
    Download completed rendered MP4 clip file with safe Content-Disposition.
    Renders on demand if not yet produced.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))

    try:
        render_res = render_candidate_clip(
            job_id=clean_job_id,
            candidate_id=clean_clip_id,
            aspect_ratio=aspect_ratio,
            caption_style=caption_style,
            smart_framing=smart_framing,
        )
    except RenderError as err:
        raise map_render_error_to_http(err)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "RENDER_FAILED",
                "message": f"Unexpected rendering error: {exc}",
                "action": "Retry rendering or verify source media.",
            },
        )

    file_path: Path = render_res["file_path"]
    if not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CLIP_NOT_FOUND",
                "message": "Rendered clip video file was not found on disk.",
                "action": "Retry requesting the clip.",
            },
        )

    safe_filename = f"{clean_job_id}_{clean_clip_id}.mp4"
    total_size = file_path.stat().st_size

    def download_generator():
        with open(file_path, "rb") as f:
            while chunk := f.read(settings.CHUNK_SIZE_BYTES):
                yield chunk

    headers = {
        "Content-Disposition": f'attachment; filename="{safe_filename}"',
        "Content-Type": "video/mp4",
        "Content-Length": str(total_size),
        "Accept-Ranges": "bytes",
    }
    return StreamingResponse(download_generator(), status_code=status.HTTP_200_OK, headers=headers)


@app.get(
    "/api/jobs/{job_id}/export-package",
    responses={
        200: {"description": "ZIP archive containing rendered clips, subtitles, thumbnails, transcript, and manifest"},
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def download_export_package_endpoint(
    job_id: str,
    clip_ids: Optional[str] = None,
    include_transcript: bool = True,
    include_subtitles: bool = True,
    include_thumbnails: bool = True,
):
    """
    Download a structured ZIP export package containing all rendered clips,
    SRT and VTT subtitles, thumbnails, transcript JSON, and a manifest.json.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    selected_clips: Optional[List[str]] = None
    if clip_ids:
        selected_clips = [c.strip() for c in clip_ids.split(",") if c.strip()]

    try:
        temp_zip, manifest = create_export_package(
            job_id=clean_job_id,
            clip_ids=selected_clips,
            include_transcript=include_transcript,
            include_subtitles=include_subtitles,
            include_thumbnails=include_thumbnails,
        )
    except ExportPackageError as err:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND if err.code in ("JOB_NOT_FOUND", "JOB_DIR_NOT_FOUND") else status.HTTP_400_BAD_REQUEST,
            detail={"code": err.code, "message": err.message, "action": err.action},
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "EXPORT_FAILED", "message": f"Export packaging failed: {exc}"},
        )

    if not temp_zip.exists():
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "ARCHIVE_NOT_FOUND", "message": "Failed to create export package archive."},
        )

    total_size = temp_zip.stat().st_size
    safe_filename = f"{clean_job_id}_export_package.zip"

    def iter_zip():
        try:
            with open(temp_zip, "rb") as f:
                while chunk := f.read(settings.CHUNK_SIZE_BYTES):
                    yield chunk
        finally:
            if temp_zip.exists():
                try:
                    temp_zip.unlink()
                except OSError:
                    pass

    headers = {
        "Content-Disposition": f'attachment; filename="{safe_filename}"',
        "Content-Type": "application/zip",
        "Content-Length": str(total_size),
    }
    return StreamingResponse(iter_zip(), status_code=status.HTTP_200_OK, headers=headers)


@app.get(
    "/api/jobs/{job_id}/export-manifest",
    responses={
        200: {"description": "JSON manifest for the export package without downloading archive"},
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
def get_export_manifest_endpoint(
    job_id: str,
    clip_ids: Optional[str] = None,
):
    """
    Inspect the metadata manifest for a job export package.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    selected_clips: Optional[List[str]] = None
    if clip_ids:
        selected_clips = [c.strip() for c in clip_ids.split(",") if c.strip()]

    try:
        manifest = generate_export_manifest(
            job_id=clean_job_id,
            clip_ids=selected_clips,
            include_transcript=True,
            include_subtitles=True,
            include_thumbnails=True,
        )
        return manifest
    except ExportPackageError as err:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND if err.code in ("JOB_NOT_FOUND", "JOB_DIR_NOT_FOUND") else status.HTTP_400_BAD_REQUEST,
            detail={"code": err.code, "message": err.message, "action": err.action},
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "MANIFEST_FAILED", "message": f"Could not build export manifest: {exc}"},
        )


@app.get(
    "/api/jobs/{job_id}/clips/{clip_id}/framing",
    responses={
        200: {"description": "Smart reframing details and crop coordinates"},
        404: {"model": ErrorResponse},
    },
)
def get_clip_framing_endpoint(job_id: str, clip_id: str):
    """Return framing metadata and crop coordinates for a clip."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))
    clip_dir = get_job_dir(clean_job_id) / "clips" / clean_clip_id
    framing_file = clip_dir / "framing.json"
    if framing_file.exists():
        try:
            with open(framing_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "job_id": clean_job_id,
        "clip_id": clean_clip_id,
        "mode": "standard_center",
        "has_subject": False,
        "crop_x": 0,
        "crop_y": 0,
    }


@app.post(
    "/api/jobs/{job_id}/clips/{clip_id}/render",
    response_model=RenderClipResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def render_clip_endpoint(
    job_id: str,
    clip_id: str,
    request_data: Optional[RenderClipRequest] = None,
):
    """
    On-demand or forced re-rendering of a candidate clip with latest transcript and subtitle presets.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))

    req = request_data or RenderClipRequest()

    try:
        render_res = render_candidate_clip(
            job_id=clean_job_id,
            candidate_id=clean_clip_id,
            aspect_ratio=req.aspect_ratio,
            caption_style=req.caption_style,
            force=req.force,
            caption_options=req.options,
            smart_framing=req.smart_framing,
            start_seconds=req.start_seconds,
            end_seconds=req.end_seconds,
        )
    except RenderError as err:
        raise map_render_error_to_http(err)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "RENDER_FAILED",
                "message": f"Unexpected rendering error: {exc}",
                "action": "Retry rendering or verify source media.",
            },
        )

    preview_url = f"/api/jobs/{clean_job_id}/clips/{clean_clip_id}/stream"
    download_url = f"/api/jobs/{clean_job_id}/clips/{clean_clip_id}/download"
    thumbnail_url = f"/api/jobs/{clean_job_id}/clips/{clean_clip_id}/thumbnail"

    return RenderClipResponse(
        status="rendered",
        job_id=clean_job_id,
        clip_id=clean_clip_id,
        preview_url=preview_url,
        download_url=download_url,
        thumbnail_url=thumbnail_url,
        cached=bool(render_res.get("cached", False)),
        metadata=render_res.get("metadata", {}),
        message="Clip re-rendered successfully with updated captions." if req.force else "Clip ready.",
    )


# ---------------------------------------------------------------------------
# Phase 21: Thumbnail, Cancellation, Hardware, Project & Storage Endpoints
# ---------------------------------------------------------------------------

@app.get(
    "/api/jobs/{job_id}/clips/{clip_id}/thumbnail",
    responses={
        200: {"description": "JPEG thumbnail frame extracted from rendered clip"},
        404: {"model": ErrorResponse},
    },
)
def get_clip_thumbnail_endpoint(job_id: str, clip_id: str):
    """Serve actual extracted JPEG thumbnail frame for a clip."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))

    clip_dir = get_job_dir(clean_job_id) / "clips" / clean_clip_id
    thumb_path = clip_dir / "thumbnail.jpg"

    if not thumb_path.exists() or thumb_path.stat().st_size == 0:
        clip_mp4 = resolve_candidate_clip_path(clip_dir)
        if clip_mp4.exists() and clip_mp4.stat().st_size > 0:
            extract_clip_thumbnail(clip_mp4, thumb_path, job_id=clean_job_id)
        else:
            source_path = None
        try:
            source_path = find_source_video_path(clean_job_id)
        except Exception:
            source_path = None
            cand_data = None
            cand_file = get_job_dir(clean_job_id) / "candidates.json"
            if cand_file.exists():
                try:
                    with open(cand_file, "r", encoding="utf-8") as f:
                        cand_data = json.load(f)
                except Exception:
                    pass
            cand = next((c for c in cand_data.get("candidates", []) if c.get("candidate_id") == clean_clip_id), None) if cand_data else None
            if cand and source_path and source_path.exists():
                extract_source_candidate_thumbnail(
                    source_path=source_path,
                    start_seconds=float(cand.get("start_seconds", 0.0)),
                    end_seconds=float(cand.get("end_seconds", 10.0)),
                    aspect_ratio=str(cand.get("aspect_ratio", "9:16")),
                    thumbnail_path=thumb_path,
                    job_id=clean_job_id,
                )

    if not thumb_path.exists() or thumb_path.stat().st_size == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "THUMBNAIL_NOT_FOUND",
                "message": f"Thumbnail for clip '{clean_clip_id}' is not yet available.",
                "action": "Ensure clip has been rendered.",
            },
        )

    # Persist in DB and sync to project if possible
    try:
        job_rec = get_job(clean_job_id)
        proj_id = job_rec.get("project_id") if job_rec else None
        save_clip_thumbnail_record(
            job_id=clean_job_id,
            clip_id=clean_clip_id,
            project_id=proj_id,
            thumbnail_path=str(thumb_path),
            source_type="auto",
            status="ready",
        )
    except Exception:
        pass

    return FileResponse(thumb_path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@app.get(
    "/api/jobs/{job_id}/clips/{clip_id}/thumbnail/status",
    response_model=ThumbnailStatusResponse,
)
def get_clip_thumbnail_status_endpoint(job_id: str, clip_id: str):
    """Retrieve current thumbnail status and metadata for a clip."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))

    thumb_rec = get_clip_thumbnail_record(clean_job_id, clean_clip_id)
    clip_dir = get_job_dir(clean_job_id) / "clips" / clean_clip_id
    thumb_path = clip_dir / "thumbnail.jpg"

    exists = thumb_path.exists() and thumb_path.stat().st_size > 0
    is_custom = bool(thumb_rec and thumb_rec.get("source_type") in ("custom_frame", "uploaded"))
    source_type = thumb_rec.get("source_type", "auto") if thumb_rec else "auto"
    timestamp_sec = thumb_rec.get("timestamp_seconds") if thumb_rec else None
    file_size = thumb_path.stat().st_size if exists else None
    updated_at = thumb_rec.get("updated_at") if thumb_rec else None

    return ThumbnailStatusResponse(
        job_id=clean_job_id,
        clip_id=clean_clip_id,
        exists=exists,
        is_custom=is_custom,
        source_type=source_type,
        timestamp_seconds=timestamp_sec,
        thumbnail_url=f"/api/jobs/{clean_job_id}/clips/{clean_clip_id}/thumbnail" if exists else None,
        file_size_bytes=file_size,
        updated_at=updated_at,
    )


@app.post(
    "/api/jobs/{job_id}/clips/{clip_id}/thumbnail/custom",
    response_model=ThumbnailResponse,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def custom_clip_thumbnail_endpoint(job_id: str, clip_id: str, req: CustomThumbnailRequest):
    """Capture and save an exact video frame as the custom thumbnail."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))

    clip_dir = get_job_dir(clean_job_id) / "clips" / clean_clip_id
    clip_dir.mkdir(parents=True, exist_ok=True)
    thumb_path = clip_dir / "thumbnail.jpg"
    clip_mp4 = resolve_candidate_clip_path(clip_dir)

    extracted = False
    if clip_mp4.exists() and clip_mp4.stat().st_size > 0:
        extracted = extract_clip_thumbnail(
            clip_path=clip_mp4,
            thumbnail_path=thumb_path,
            job_id=clean_job_id,
            exact_timestamp=req.timestamp_seconds,
        )
    else:
        source_path = None
        try:
            source_path = find_source_video_path(clean_job_id)
        except Exception:
            source_path = None
        cand_data = None
        cand_file = get_job_dir(clean_job_id) / "candidates.json"
        if cand_file.exists():
            try:
                with open(cand_file, "r", encoding="utf-8") as f:
                    cand_data = json.load(f)
            except Exception:
                pass
        cand = next((c for c in cand_data.get("candidates", []) if c.get("candidate_id") == clean_clip_id), None) if cand_data else None
        start_sec = float(cand.get("start_seconds", 0.0)) if cand else 0.0
        end_sec = float(cand.get("end_seconds", start_sec + 10.0)) if cand else start_sec + 10.0
        aspect_ratio = str(cand.get("aspect_ratio", "9:16")) if cand else "9:16"

        if source_path and source_path.exists():
            extracted = extract_source_candidate_thumbnail(
                source_path=source_path,
                start_seconds=start_sec,
                end_seconds=end_sec,
                aspect_ratio=aspect_ratio,
                thumbnail_path=thumb_path,
                job_id=clean_job_id,
                exact_offset=req.timestamp_seconds,
            )

    if not extracted or not thumb_path.exists() or thumb_path.stat().st_size == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "THUMBNAIL_EXTRACTION_FAILED",
                "message": f"Could not capture frame at timestamp {req.timestamp_seconds:.2f}s.",
                "action": "Ensure video has valid frames at the requested timecode.",
            },
        )

    # Save custom backup
    custom_thumb = clip_dir / "custom_thumbnail.jpg"
    try:
        shutil.copy2(thumb_path, custom_thumb)
    except Exception:
        pass

    # Sync with project thumbnails folder
    job_rec = get_job(clean_job_id)
    proj_id = job_rec.get("project_id") if job_rec else None
    if proj_id:
        proj = get_project(proj_id)
        if proj:
            proj_thumb_dir = Path(proj["folder_path"]) / "thumbnails"
            proj_thumb_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(thumb_path, proj_thumb_dir / f"{clean_job_id}_{clean_clip_id}.jpg")

    save_clip_thumbnail_record(
        job_id=clean_job_id,
        clip_id=clean_clip_id,
        project_id=proj_id,
        thumbnail_path=str(thumb_path),
        source_type="custom_frame",
        timestamp_seconds=req.timestamp_seconds,
        status="ready",
    )

    return ThumbnailResponse(
        status="updated",
        job_id=clean_job_id,
        clip_id=clean_clip_id,
        thumbnail_url=f"/api/jobs/{clean_job_id}/clips/{clean_clip_id}/thumbnail",
        is_custom=True,
        source_type="custom_frame",
        timestamp_seconds=req.timestamp_seconds,
        message=f"Custom thumbnail captured at {req.timestamp_seconds:.2f}s",
    )


@app.post(
    "/api/jobs/{job_id}/clips/{clip_id}/thumbnail/upload",
    response_model=ThumbnailResponse,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def upload_clip_thumbnail_endpoint(job_id: str, clip_id: str, file: UploadFile = File(...)):
    """Upload a custom JPEG or PNG image to use as clip thumbnail."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))

    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "INVALID_IMAGE_FORMAT",
                "message": "Only JPEG, PNG, or WebP images are supported.",
                "action": "Upload a valid JPEG or PNG file.",
            },
        )

    clip_dir = get_job_dir(clean_job_id) / "clips" / clean_clip_id
    clip_dir.mkdir(parents=True, exist_ok=True)
    temp_upload = clip_dir / f"upload_tmp_{uuid.uuid4().hex[:8]}{ext}"
    thumb_path = clip_dir / "thumbnail.jpg"

    try:
        content = await file.read()
        if len(content) > 15 * 1024 * 1024:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "FILE_TOO_LARGE", "message": "Thumbnail must be under 15MB.", "action": "Choose a smaller image."},
            )
        temp_upload.write_bytes(content)

        ok = convert_uploaded_image_to_thumbnail(temp_upload, thumb_path)
        if not ok or not thumb_path.exists() or thumb_path.stat().st_size == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "IMAGE_CONVERSION_FAILED", "message": "Failed to decode and optimize image.", "action": "Ensure the image file is valid."},
            )

        custom_thumb = clip_dir / "custom_thumbnail.jpg"
        try:
            shutil.copy2(thumb_path, custom_thumb)
        except Exception:
            pass

        job_rec = get_job(clean_job_id)
        proj_id = job_rec.get("project_id") if job_rec else None
        if proj_id:
            proj = get_project(proj_id)
            if proj:
                proj_thumb_dir = Path(proj["folder_path"]) / "thumbnails"
                proj_thumb_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(thumb_path, proj_thumb_dir / f"{clean_job_id}_{clean_clip_id}.jpg")

        save_clip_thumbnail_record(
            job_id=clean_job_id,
            clip_id=clean_clip_id,
            project_id=proj_id,
            thumbnail_path=str(thumb_path),
            source_type="uploaded",
            status="ready",
        )

        return ThumbnailResponse(
            status="updated",
            job_id=clean_job_id,
            clip_id=clean_clip_id,
            thumbnail_url=f"/api/jobs/{clean_job_id}/clips/{clean_clip_id}/thumbnail",
            is_custom=True,
            source_type="uploaded",
            message="Custom thumbnail uploaded successfully",
        )
    finally:
        if temp_upload.exists():
            try:
                temp_upload.unlink()
            except Exception:
                pass


@app.post(
    "/api/jobs/{job_id}/clips/{clip_id}/thumbnail/reset",
    response_model=ThumbnailResponse,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def reset_clip_thumbnail_endpoint(job_id: str, clip_id: str):
    """Reset custom thumbnail to the automatically generated keyframe."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))

    clip_dir = get_job_dir(clean_job_id) / "clips" / clean_clip_id
    thumb_path = clip_dir / "thumbnail.jpg"
    auto_thumb = clip_dir / "auto_thumbnail.jpg"
    custom_thumb = clip_dir / "custom_thumbnail.jpg"

    if auto_thumb.exists() and auto_thumb.stat().st_size > 0:
        shutil.copy2(auto_thumb, thumb_path)
    else:
        clip_mp4 = resolve_candidate_clip_path(clip_dir)
        if clip_mp4.exists() and clip_mp4.stat().st_size > 0:
            extract_clip_thumbnail(clip_mp4, thumb_path, job_id=clean_job_id)
        else:
            source_path = None
            try:
                source_path = find_source_video_path(clean_job_id)
            except Exception:
                source_path = None
            cand_data = None
            cand_file = get_job_dir(clean_job_id) / "candidates.json"
            if cand_file.exists():
                try:
                    with open(cand_file, "r", encoding="utf-8") as f:
                        cand_data = json.load(f)
                except Exception:
                    pass
            cand = next((c for c in cand_data.get("candidates", []) if c.get("candidate_id") == clean_clip_id), None) if cand_data else None
            if cand and source_path and source_path.exists():
                extract_source_candidate_thumbnail(
                    source_path=source_path,
                    start_seconds=float(cand.get("start_seconds", 0.0)),
                    end_seconds=float(cand.get("end_seconds", 10.0)),
                    aspect_ratio=str(cand.get("aspect_ratio", "9:16")),
                    thumbnail_path=thumb_path,
                    job_id=clean_job_id,
                )

    if custom_thumb.exists():
        try:
            custom_thumb.unlink()
        except Exception:
            pass

    job_rec = get_job(clean_job_id)
    proj_id = job_rec.get("project_id") if job_rec else None
    if proj_id and thumb_path.exists():
        proj = get_project(proj_id)
        if proj:
            proj_thumb_dir = Path(proj["folder_path"]) / "thumbnails"
            proj_thumb_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(thumb_path, proj_thumb_dir / f"{clean_job_id}_{clean_clip_id}.jpg")

    save_clip_thumbnail_record(
        job_id=clean_job_id,
        clip_id=clean_clip_id,
        project_id=proj_id,
        thumbnail_path=str(thumb_path),
        source_type="auto",
        status="ready",
    )

    return ThumbnailResponse(
        status="reset",
        job_id=clean_job_id,
        clip_id=clean_clip_id,
        thumbnail_url=f"/api/jobs/{clean_job_id}/clips/{clean_clip_id}/thumbnail",
        is_custom=False,
        source_type="auto",
        message="Reset to automatically generated thumbnail",
    )


@app.post(
    "/api/jobs/{job_id}/clips/{clip_id}/thumbnail/regenerate",
    response_model=ThumbnailResponse,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def regenerate_clip_thumbnail_endpoint(job_id: str, clip_id: str):
    """Regenerate representative thumbnail frame without re-rendering the clip MP4."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))

    clip_dir = get_job_dir(clean_job_id) / "clips" / clean_clip_id
    clip_dir.mkdir(parents=True, exist_ok=True)
    thumb_path = clip_dir / "thumbnail.jpg"
    clip_mp4 = resolve_candidate_clip_path(clip_dir)

    extracted = False
    if clip_mp4.exists() and clip_mp4.stat().st_size > 0:
        extracted = extract_clip_thumbnail(clip_mp4, thumb_path, job_id=clean_job_id)
    else:
        source_path = None
        try:
            source_path = find_source_video_path(clean_job_id)
        except Exception:
            source_path = None
        cand_data = None
        cand_file = get_job_dir(clean_job_id) / "candidates.json"
        if cand_file.exists():
            try:
                with open(cand_file, "r", encoding="utf-8") as f:
                    cand_data = json.load(f)
            except Exception:
                pass
        cand = next((c for c in cand_data.get("candidates", []) if c.get("candidate_id") == clean_clip_id), None) if cand_data else None
        if cand and source_path and source_path.exists():
            extracted = extract_source_candidate_thumbnail(
                source_path=source_path,
                start_seconds=float(cand.get("start_seconds", 0.0)),
                end_seconds=float(cand.get("end_seconds", 10.0)),
                aspect_ratio=str(cand.get("aspect_ratio", "9:16")),
                thumbnail_path=thumb_path,
                job_id=clean_job_id,
            )

    if not extracted or not thumb_path.exists() or thumb_path.stat().st_size == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "THUMBNAIL_REGENERATION_FAILED",
                "message": "Failed to extract thumbnail frame.",
                "action": "Ensure source media exists.",
            },
        )

    job_rec = get_job(clean_job_id)
    proj_id = job_rec.get("project_id") if job_rec else None
    if proj_id:
        proj = get_project(proj_id)
        if proj:
            proj_thumb_dir = Path(proj["folder_path"]) / "thumbnails"
            proj_thumb_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(thumb_path, proj_thumb_dir / f"{clean_job_id}_{clean_clip_id}.jpg")

    save_clip_thumbnail_record(
        job_id=clean_job_id,
        clip_id=clean_clip_id,
        project_id=proj_id,
        thumbnail_path=str(thumb_path),
        source_type="auto",
        status="ready",
    )

    return ThumbnailResponse(
        status="regenerated",
        job_id=clean_job_id,
        clip_id=clean_clip_id,
        thumbnail_url=f"/api/jobs/{clean_job_id}/clips/{clean_clip_id}/thumbnail",
        is_custom=False,
        source_type="auto",
        message="Thumbnail regenerated successfully",
    )


@app.get(
    "/api/projects/{project_id}/thumbnails/{filename}",
    responses={
        200: {"description": "Project thumbnail image"},
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
def get_project_thumbnail_endpoint(project_id: str, filename: str):
    """Serve validated thumbnail image strictly from project thumbnails directory."""
    clean_proj_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    clean_filename = sanitize_filename(filename)
    if not clean_filename or not clean_filename.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_FILENAME", "message": "Invalid thumbnail filename requested."},
        )
    proj = get_project(clean_proj_id)
    if not proj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Project '{clean_proj_id}' not found."},
        )
    proj_dir = Path(proj["folder_path"]).resolve()
    if not is_safe_project_dir(proj_dir):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "UNSAFE_PROJECT_DIR", "message": "Project directory is outside approved project storage."},
        )
    thumb_path = (proj_dir / "thumbnails" / clean_filename).resolve()
    if proj_dir not in thumb_path.parents or not thumb_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "THUMBNAIL_NOT_FOUND", "message": f"Thumbnail '{clean_filename}' was not found in project."},
        )
    media_type = "image/png" if thumb_path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(thumb_path, media_type=media_type, headers={"Cache-Control": "no-cache"})



@app.post(
    "/api/jobs/{job_id}/cancel",
    response_model=JobCancelResponse,
    responses={
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def cancel_job_endpoint(job_id: str):
    """Cancel an active or queued job, terminating its subprocesses and setting cancelled status."""
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    job_record = get_job(clean_job_id)
    if not job_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "JOB_NOT_FOUND",
                "message": f"Job with ID '{job_id}' does not exist.",
                "action": "Verify job ID.",
            },
        )

    current_status = job_record.get("status")
    if current_status == "cancelled":
        return JobCancelResponse(
            job_id=clean_job_id,
            status="cancelled",
            message="Job is already cancelled.",
            cancelled_at=job_record.get("cancelled_at") or get_iso_now(),
        )

    if current_status in ("completed", "failed"):
        # Allow cancellation if there is active on-demand render work in progress
        if cancellation_registry.has_active_work(clean_job_id):
            cancellation_registry.request_cancellation(clean_job_id)
            now_iso = get_iso_now()
            return JobCancelResponse(
                job_id=clean_job_id,
                status="cancelled",
                message="Active render cancelled by user request.",
                cancelled_at=now_iso,
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "INVALID_JOB_TRANSITION",
                "message": f"Job '{job_id}' is already in terminal state '{current_status}' and has no active render to cancel.",
                "action": "Only active jobs or in-progress renders can be cancelled.",
            },
        )

    cancellation_registry.request_cancellation(clean_job_id)
    cancel_job_in_db(clean_job_id, reason="User requested cancellation")
    now_iso = get_iso_now()

    return JobCancelResponse(
        job_id=clean_job_id,
        status="cancelled",
        message="Cancellation request accepted and processing stopped.",
        cancelled_at=now_iso,
    )


@app.get(
    "/api/system/capabilities",
    response_model=SystemCapabilitiesResponse,
)
def get_system_capabilities_endpoint(refresh: bool = False):
    """Retrieve full system capability audit (GPU, NVENC, Transcription, FFmpeg, Storage)."""
    return audit_system_capabilities(force_refresh=refresh)


@app.post(
    "/api/system/capabilities/refresh",
    response_model=SystemCapabilitiesResponse,
)
def refresh_system_capabilities_endpoint():
    """Explicitly trigger a refresh of system capability diagnostics."""
    return audit_system_capabilities(force_refresh=True)


@app.get(
    "/api/system/hardware",
    response_model=HardwareInfoResponse,
)
def get_hardware_endpoint():
    """Retrieve runtime GPU/CPU inference capability and recommended mode."""
    info = get_hardware_info_dict()
    return HardwareInfoResponse(**info)


@app.get(
    "/api/system/cuda/status",
    response_model=CUDADependencyStatusResponse,
)
def get_cuda_status_endpoint():
    """
    Read-only audit of CUDA dependencies, manifest, and component health.
    Never initiates downloads or disk mutations.
    """
    dep_status = check_cuda_dependencies(verify_load=False)
    return CUDADependencyStatusResponse(**dep_status.to_dict())


@app.post(
    "/api/system/cuda/install",
    response_model=CUDAInstallTriggerResponse,
)
def trigger_cuda_install_endpoint(force: bool = False):
    """
    Explicitly trigger installation of missing CUDA runtime dependencies.
    If an installation is already running, returns its current status without duplicating.
    """
    res = cuda_installer.start_installation(force=force)
    return CUDAInstallTriggerResponse(**res)


@app.get(
    "/api/system/cuda/install-status",
    response_model=CUDAInstallStatusResponse,
)
def get_cuda_install_status_endpoint():
    """
    Poll the current or last completed CUDA dependency installation progress.
    """
    res = cuda_installer.get_status()
    return CUDAInstallStatusResponse(**res)


@app.post(
    "/api/system/cuda/cancel",
    response_model=CUDACancelResponse,
)
def cancel_cuda_install_endpoint():
    """
    Cancel an active CUDA dependency download/installation and safely clean temporary files.
    """
    res = cuda_installer.cancel_installation()
    return CUDACancelResponse(**res)


@app.post(
    "/api/system/cuda/verify",
    response_model=CUDAVerifyResponse,
)
def verify_cuda_endpoint():
    """
    Explicitly trigger verification of CUDA CTranslate2 execution and Whisper transcription.
    Serializes attempts, verifies genuine GPU allocation and real audio transcription,
    and only marks inference_ready=True when genuine GPU inference succeeds.
    """
    res = verify_cuda_inference()
    return CUDAVerifyResponse(**res)


@app.post(
    "/api/projects",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
    responses={422: {"model": ErrorResponse}},
)
def create_project_endpoint(project_data: ProjectCreate):
    """Create a new project workspace backed by SQLite and filesystem."""
    clean_name = project_data.name.strip()
    if not clean_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_PROJECT_NAME", "message": "Project name cannot be empty."},
        )
    proj = create_project(
        name=clean_name,
        description=project_data.description,
        hardware_preference=project_data.hardware_preference or "auto",
        default_clip_count=project_data.default_clip_count or 3,
        default_duration=project_data.default_duration or 30,
        default_aspect_ratio=project_data.default_aspect_ratio or "9:16",
        default_caption_style=project_data.default_caption_style or "clean",
    )
    return ProjectResponse(**proj)


@app.get(
    "/api/projects",
    response_model=ProjectListResponse,
)
def list_projects_endpoint():
    """List all saved projects in local SQLite storage."""
    projs = list_projects()
    return ProjectListResponse(projects=[ProjectResponse(**p) for p in projs])


@app.get(
    "/api/projects/{project_id}",
    response_model=ProjectResponse,
    responses={404: {"model": ErrorResponse}},
)
def get_project_endpoint(project_id: str):
    """Get project details, storage path, source media, and job history."""
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    proj = get_project(clean_id)
    if not proj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Project '{project_id}' not found."},
        )
    return ProjectResponse(**proj)


@app.patch(
    "/api/projects/{project_id}",
    response_model=ProjectResponse,
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def update_project_endpoint(project_id: str, updates: ProjectUpdate):
    """Update project name, hardware preference, or default settings."""
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    proj = get_project(clean_id)
    if not proj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Project '{project_id}' not found."},
        )

    updated = update_project(
        project_id=clean_id,
        name=updates.name,
        description=updates.description,
        hardware_preference=updates.hardware_preference,
        default_clip_count=updates.default_clip_count,
        default_duration=updates.default_duration,
        default_aspect_ratio=updates.default_aspect_ratio,
        default_caption_style=updates.default_caption_style,
    )
    return ProjectResponse(**updated)


@app.delete(
    "/api/projects/{project_id}",
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def delete_project_endpoint(project_id: str):
    """Delete project and remove files safely inside PROJECTS_DIR."""
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    proj = get_project(clean_id)
    if not proj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Project '{project_id}' not found."},
        )
    try:
        delete_project(clean_id)
    except RuntimeError as err:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PROJECT_BUSY", "message": str(err)},
        )
    return {"status": "deleted", "project_id": clean_id, "message": f"Project '{proj['name']}' was deleted."}


@app.post(
    "/api/storage/open-folder",
    response_model=OpenFolderResponse,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)
async def open_folder_endpoint(req: OpenFolderRequest):
    """Open approved storage directory in Windows File Explorer safely without blocking event loop."""
    target_type = (req.target_type or "downloads").lower().strip()
    allowed_types = {"downloads", "projects", "projects_root", "project", "clips", "thumbnails", "sources", "clip"}
    if target_type not in allowed_types:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "INVALID_TARGET_TYPE",
                "message": f"Target type '{target_type}' is not supported.",
                "action": "Use one of: downloads, projects, project, clips, thumbnails, sources, clip.",
            },
        )

    target_path: Optional[Path] = None

    if target_type == "downloads":
        target_path = settings.DOWNLOADS_DIR
    elif target_type in ("projects", "projects_root"):
        target_path = settings.PROJECTS_DIR
    elif target_type in ("project", "sources"):
        if not req.project_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "MISSING_PROJECT_ID",
                    "message": "project_id is required to open a project directory.",
                    "action": "Provide a valid project ID.",
                },
            )
        clean_proj_id = re.sub(r"[^a-zA-Z0-9_\-]", "", req.project_id)
        proj = get_project(clean_proj_id)
        if not proj:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "PROJECT_NOT_FOUND",
                    "message": f"Project '{clean_proj_id}' was not found.",
                    "action": "Verify project ID.",
                },
            )
        proj_dir = Path(proj["folder_path"]).resolve()
        if not is_safe_project_dir(proj_dir):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "UNSAFE_PROJECT_DIR",
                    "message": "Project directory is outside approved project storage.",
                    "action": "Verify project settings.",
                },
            )
        if target_type == "sources":
            target_path = proj_dir / "sources"
        else:
            target_path = proj_dir
    elif target_type == "clips":
        if req.project_id:
            clean_proj_id = re.sub(r"[^a-zA-Z0-9_\-]", "", req.project_id)
            proj = get_project(clean_proj_id)
            if not proj:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"code": "PROJECT_NOT_FOUND", "message": f"Project '{clean_proj_id}' not found."},
                )
            target_path = Path(proj["folder_path"]).resolve() / "clips"
        elif req.job_id:
            clean_job_id = re.sub(r"[^a-zA-Z0-9_\-]", "", req.job_id)
            target_path = get_job_dir(clean_job_id) / "clips"
        else:
            target_path = settings.PROJECTS_DIR
    elif target_type == "thumbnails":
        if req.project_id:
            clean_proj_id = re.sub(r"[^a-zA-Z0-9_\-]", "", req.project_id)
            proj = get_project(clean_proj_id)
            if not proj:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"code": "PROJECT_NOT_FOUND", "message": f"Project '{clean_proj_id}' not found."},
                )
            target_path = Path(proj["folder_path"]).resolve() / "thumbnails"
        elif req.job_id:
            clean_job_id = re.sub(r"[^a-zA-Z0-9_\-]", "", req.job_id)
            target_path = get_job_dir(clean_job_id) / "clips"
        else:
            target_path = settings.PROJECTS_DIR
    elif target_type == "clip":
        clean_job_id = re.sub(r"[^a-zA-Z0-9_\-]", "", req.job_id or "")
        clean_clip_id = re.sub(r"[^a-zA-Z0-9_\-]", "", req.clip_id or "")
        if not clean_job_id or not clean_clip_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "MISSING_CLIP_IDENTIFIER",
                    "message": "Both job_id and clip_id are required to open a clip folder.",
                    "action": "Provide valid job_id and clip_id.",
                },
            )
        clip_dir = get_job_dir(clean_job_id) / "clips" / clean_clip_id
        if clip_dir.exists():
            target_path = clip_dir
        else:
            target_path = get_job_dir(clean_job_id) / "clips"

    if not target_path:
        target_path = settings.DOWNLOADS_DIR

    resolved = target_path.resolve()

    # Reject UNC paths
    str_resolved = str(resolved)
    if str_resolved.startswith("\\\\") or str_resolved.startswith("//"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "UNSAFE_PATH", "message": "UNC network paths are rejected for security.", "action": "Use local directories."},
        )

    allowed_roots = [
        settings.PROJECTS_DIR.resolve(),
        settings.DOWNLOADS_DIR.resolve(),
        settings.DATA_DIR.resolve(),
        settings.DEFAULT_STORAGE_ROOT.resolve(),
        settings.JOBS_DIR.resolve(),
    ]

    is_safe = any(
        resolved == root or (root in resolved.parents)
        for root in allowed_roots
    )

    if not is_safe:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "FORBIDDEN_PATH",
                "message": "Resolved directory is outside permitted application storage roots.",
                "action": "Access is restricted to configured project, download, and job storage.",
            },
        )

    # Ensure directory exists for approved locations
    resolved.mkdir(parents=True, exist_ok=True)

    # Execute opening on OS without blocking FastAPI event loop
    def _open_in_os(p: Path):
        if os.name == "nt":
            if hasattr(os, "startfile"):
                os.startfile(str(p))
            else:
                proc = subprocess.run(["explorer.exe", str(p)], timeout=5, check=False)
                if proc.returncode != 0:
                    raise RuntimeError(f"explorer.exe returned non-zero code {proc.returncode}")
        elif sys.platform == "darwin":
            subprocess.run(["open", str(p)], timeout=5, check=True)
        else:
            subprocess.run(["xdg-open", str(p)], timeout=5, check=True)

    try:
        await asyncio.to_thread(_open_in_os, resolved)
    except Exception as exc:
        logger.error(f"Failed to open explorer for {resolved}: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "EXPLORER_LAUNCH_FAILED",
                "message": f"Could not launch Windows File Explorer: {exc}",
                "action": "Ensure Windows Explorer is running or copy the directory path.",
            },
        )

    return OpenFolderResponse(
        status="opened",
        path=str(resolved),
        message=f"Folder opened in Windows File Explorer: {resolved}",
    )


@app.get(
    "/api/storage/stats",
    response_model=StorageStatsResponse,
)
def get_storage_stats_endpoint() -> StorageStatsResponse:
    """Retrieve storage utilization stats and disk volume capacity."""
    return StorageStatsResponse(**get_storage_stats())


@app.post(
    "/api/storage/cleanup",
    response_model=StorageCleanupResponse,
    responses={400: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def cleanup_storage_endpoint(req: Optional[StorageCleanupRequest] = None):
    """
    Safely clean temporary files and obsolete job workspaces.
    Preserves active jobs, saved projects, and user media.
    """
    options = req or StorageCleanupRequest()
    result = clean_storage_artifacts(
        clean_temp=options.clean_temp,
        clean_failed_jobs=options.clean_failed_jobs,
        job_id=options.job_id,
        dry_run=options.dry_run,
    )
    if not result.get("success", True) and "error" in result:
        err = result["error"]
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=err,
        )
    return StorageCleanupResponse(**result)


# ---------------------------------------------------------------------------
# Phase 11 Built-in Video Editor Endpoints
# ---------------------------------------------------------------------------

@app.post(
    "/api/editor/projects",
    response_model=EditorProjectModel,
    status_code=status.HTTP_201_CREATED,
    responses={400: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)
def create_editor_project_endpoint(req: EditorProjectCreateRequest):
    """Create a new non-destructive video editor project."""
    try:
        proj = create_editor_project(
            name=req.name,
            aspect_ratio=req.aspect_ratio or "9:16",
            width=req.width,
            height=req.height,
            fps=req.fps or 30.0,
            parent_job_id=req.parent_job_id,
        )
        return EditorProjectModel(**proj)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "PROJECT_CREATION_FAILED", "message": f"Could not create editor project: {exc}"},
        )


@app.get(
    "/api/editor/projects",
    response_model=EditorProjectListResponse,
    responses={500: {"model": ErrorResponse}},
)
def list_editor_projects_endpoint():
    """List all saved video editor projects."""
    try:
        projects = list_editor_projects()
        valid_models = []
        for p in projects:
            try:
                valid_models.append(EditorProjectModel(**p))
            except Exception as ve:
                logger.warning(f"Skipping malformed editor project {p.get('project_id')}: {ve}")
        return EditorProjectListResponse(
            projects=valid_models,
            count=len(valid_models),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "PROJECT_LIST_FAILED", "message": f"Failed listing editor projects: {exc}"},
        )


@app.get(
    "/api/editor/projects/{project_id}",
    response_model=EditorProjectModel,
    responses={404: {"model": ErrorResponse}},
)
def get_editor_project_endpoint(project_id: str):
    """Retrieve an editor project by ID with runtime media availability flags."""
    clean_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))
    proj = get_editor_project(clean_id)
    if not proj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Editor project '{clean_id}' not found."},
        )
    return EditorProjectModel(**proj)


@app.put(
    "/api/editor/projects/{project_id}",
    response_model=EditorProjectModel,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def update_editor_project_endpoint(project_id: str, req: EditorProjectUpdateRequest):
    """
    Save and persist editor project timeline, media pool, tracks, and metadata.
    Enforces optimistic concurrency versioning to prevent lost updates.
    """
    clean_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))
    updates = req.model_dump(exclude_unset=True)
    expected_version = req.version

    try:
        updated = update_editor_project(clean_id, updates, expected_version=expected_version)
    except ValueError as ve:
        if "CONCURRENCY_CONFLICT" in str(ve):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "CONCURRENCY_CONFLICT",
                    "message": str(ve),
                    "action": "Reload the latest project state before saving your changes.",
                },
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_PROJECT_UPDATE", "message": str(ve)},
        )

    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Editor project '{clean_id}' not found."},
        )
    return EditorProjectModel(**updated)


@app.delete(
    "/api/editor/projects/{project_id}",
    responses={404: {"model": ErrorResponse}},
)
def delete_editor_project_endpoint(project_id: str):
    """Safely delete editor project record without removing original shared media."""
    clean_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))
    deleted = delete_editor_project(clean_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Editor project '{clean_id}' not found."},
        )
    return {"success": True, "message": f"Editor project '{clean_id}' deleted."}


@app.post(
    "/api/editor/media/upload",
    response_model=EditorMediaUploadResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        507: {"model": ErrorResponse},
    },
)
async def upload_editor_media_endpoint(
    request: Request,
    file: UploadFile = File(...),
    project_id: Optional[str] = Form(None),
):
    """
    Stream and inspect an uploaded local video for the video editor media bin.
    Uses bounded chunk streaming and validates container streams with FFprobe.
    """
    settings.EDITOR_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    if not project_id and "project_id" in request.query_params:
        project_id = request.query_params["project_id"]
    clean_proj_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-")) if project_id else None

    # Check project exists if specified
    if clean_proj_id:
        proj = get_editor_project(clean_proj_id)
        if not proj:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "PROJECT_NOT_FOUND", "message": f"Editor project '{clean_proj_id}' not found."},
            )

    safe_name = sanitize_filename(file.filename or "media.mp4")
    source_id = f"src_{uuid.uuid4().hex[:12]}"
    temp_dest = settings.EDITOR_MEDIA_DIR / f"{source_id}_{safe_name}.tmp"
    final_dest = settings.EDITOR_MEDIA_DIR / f"{source_id}_{safe_name}"

    transferred = 0
    try:
        check_runtime_free_space(settings.EDITOR_MEDIA_DIR)
        with open(temp_dest, "wb") as f_out:
            while chunk := await file.read(settings.CHUNK_SIZE_BYTES):
                f_out.write(chunk)
                transferred += len(chunk)
                if settings.MAX_UPLOAD_BYTES is not None and transferred > settings.MAX_UPLOAD_BYTES:
                    max_mb = settings.MAX_UPLOAD_MB or (settings.MAX_UPLOAD_BYTES // (1024 * 1024))
                    raise IngestionError(
                        code="FILE_TOO_LARGE",
                        message=f"Uploaded file exceeds maximum limit of {max_mb} MB.",
                        action="Ensure your file is smaller than the upload limit.",
                    )
                if transferred % (32 * 1024 * 1024) < len(chunk):
                    check_runtime_free_space(settings.EDITOR_MEDIA_DIR)
            f_out.flush()
            os.fsync(f_out.fileno())

        if transferred == 0:
            raise IngestionError(
                code="EMPTY_FILE",
                message="Uploaded file is empty (0 bytes).",
                action="Select a valid video file.",
            )

        os.replace(temp_dest, final_dest)
    except IngestionError as err:
        if temp_dest.exists():
            try:
                temp_dest.unlink()
            except OSError:
                pass
        status_code = status.HTTP_507_INSUFFICIENT_STORAGE if err.code == "INSUFFICIENT_DISK_SPACE" else (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE if err.code == "FILE_TOO_LARGE" else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(
            status_code=status_code,
            detail={"code": err.code, "message": err.message, "action": err.action},
        )
    except Exception as exc:
        if temp_dest.exists():
            try:
                temp_dest.unlink()
            except OSError:
                pass
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "UPLOAD_FAILED", "message": f"Failed uploading media: {exc}"},
        )

    # Validate media with FFprobe
    try:
        asset = probe_and_register_media_asset(
            file_path=final_dest,
            display_name=safe_name,
            is_ai_generated=False,
            source_id=source_id,
        )
    except Exception as exc:
        if final_dest.exists():
            try:
                final_dest.unlink()
            except OSError:
                pass
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_MEDIA", "message": f"Uploaded file is not a supported video: {exc}"},
        )

    # Register into project if requested
    updated_proj = None
    if clean_proj_id:
        proj = get_editor_project(clean_proj_id)
        if proj:
            media_pool = proj.get("media_pool") or []
            media_pool.append(asset)
            updated_proj = update_editor_project(clean_proj_id, {"media_pool": media_pool})

    return EditorMediaUploadResponse(
        media_asset=EditorMediaAsset(**asset),
        message="Media uploaded and registered successfully.",
        project=EditorProjectModel(**updated_proj) if updated_proj else None,
    )


@app.post(
    "/api/editor/media/import-clip",
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def import_ai_clip_endpoint(req: EditorImportClipRequest):
    """
    Import an existing AI-generated candidate clip into the editor without duplicating files.
    Points directly to the rendered MP4 file on disk.
    """
    clean_job_id = "".join(c for c in req.job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in req.clip_id if c.isalnum() or c in ("_", "-"))

    try:
        asset = register_ai_clip_media_asset(clean_job_id, clean_clip_id)
    except EditorError as ee:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND if ee.code in ("JOB_NOT_FOUND", "CLIP_FILE_MISSING") else status.HTTP_400_BAD_REQUEST,
            detail={"code": ee.code, "message": ee.message, "action": ee.action},
        )

    target_project_id = req.project_id
    if target_project_id:
        clean_proj_id = "".join(c for c in target_project_id if c.isalnum() or c in ("_", "-"))
        proj = get_editor_project(clean_proj_id)
        if not proj:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "PROJECT_NOT_FOUND", "message": f"Target editor project {clean_proj_id} not found."},
            )
    else:
        proj = create_editor_project(
            name=f"Edit - Clip {clean_clip_id}",
            parent_job_id=clean_job_id,
        )
        clean_proj_id = proj["project_id"]

    media_pool = proj.get("media_pool") or []
    existing = next(
        (m for m in media_pool if m.get("source_id") == asset["source_id"] or (m.get("origin_job_id") == clean_job_id and m.get("origin_clip_id") == clean_clip_id)),
        None,
    )
    if not existing:
        media_pool.append(asset)
    else:
        asset = existing

    created_clip = None
    clips = proj.get("clips") or []
    if req.add_to_timeline:
        track_id = req.track_id or (proj["tracks"][0]["track_id"] if proj.get("tracks") else "track_v1")
        track_clips = [c for c in clips if c.get("track_id") == track_id]
        t_start = max([c["timeline_start"] + c["duration"] for c in track_clips], default=0.0)
        clip_inst = {
            "clip_id": f"clip_{uuid.uuid4().hex[:12]}",
            "source_id": asset["source_id"],
            "track_id": track_id,
            "name": asset["name"],
            "timeline_start": round(t_start, 4),
            "duration": round(asset["duration_seconds"], 4),
            "source_start": 0.0,
            "source_end": round(asset["duration_seconds"], 4),
            "transform": {
                "scale": 1.0,
                "position_x": 0.0,
                "position_y": 0.0,
                "rotation": 0.0,
                "opacity": 1.0,
                "crop": {"left": 0.0, "top": 0.0, "right": 0.0, "bottom": 0.0},
            },
        }
        clips.append(clip_inst)
        created_clip = clip_inst

    updated = update_editor_project(clean_proj_id, {"media_pool": media_pool, "clips": clips})
    return {
        "project": EditorProjectModel(**updated),
        "media_asset": EditorMediaAsset(**asset),
        "clip": EditorClip(**created_clip) if created_clip else None,
    }


@app.get("/api/editor/media/{source_id}/stream")
def stream_editor_media_endpoint(source_id: str, request: Request):
    """
    Stream editor media asset with HTTP 206 Partial Content byte range seeking.
    Validates filesystem bounds and ensures file path belongs to registered storage.
    """
    clean_src = "".join(c for c in source_id if c.isalnum() or c in ("_", "-"))

    file_path: Optional[Path] = None
    all_projects = list_editor_projects()
    for proj in all_projects:
        for m in proj.get("media_pool", []):
            if m.get("source_id") == clean_src:
                f = Path(m["file_path"])
                if f.exists():
                    file_path = f
                    break
        if file_path:
            break

    if not file_path:
        for f in settings.EDITOR_MEDIA_DIR.glob(f"*{clean_src}*"):
            if f.is_file():
                file_path = f
                break

    if not file_path or not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "MEDIA_NOT_FOUND", "message": f"Editor media source '{clean_src}' not found or offline on disk."},
        )

    validated_path = validate_editor_media_path(file_path)
    return stream_file_range(validated_path, request.headers.get("range"))


@app.get("/api/editor/campaign-presets")
def get_campaign_presets_endpoint():
    """Return campaign-specific styling presets for short-form video formats."""
    return get_campaign_presets()


@app.post(
    "/api/editor/projects/{project_id}/captions/import-srt",
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
def import_srt_captions_endpoint(project_id: str, req: EditorSRTImportRequest):
    """
    Import and parse standard SRT subtitles into timed EditorTextElement instances on the timeline.
    Validates timestamps, skips malformed entries, and prevents XSS/script injection.
    """
    clean_proj_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))
    project = get_editor_project(clean_proj_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Editor project '{clean_proj_id}' not found."},
        )

    target_track = req.track_id or "track_txt_1"
    # Ensure text track exists in project tracks
    tracks = project.get("tracks", [])
    if not any(t.get("track_id") == target_track for t in tracks):
        tracks.append({
            "track_id": target_track,
            "name": "Captions & Text",
            "track_type": "text",
            "z_order": 2,
            "muted": False,
            "locked": False,
        })

    new_elements = parse_srt_to_text_elements(
        srt_content=req.srt_content,
        track_id=target_track,
        offset_seconds=req.offset_seconds,
        style_preset=req.style_preset or "social_bold",
    )

    if not new_elements:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "INVALID_SRT_CONTENT",
                "message": "No valid subtitle intervals found in the supplied SRT content.",
                "action": "Ensure SRT has valid timestamps in format 00:00:00,000 --> 00:00:00,000.",
            },
        )

    existing_elements = project.get("text_elements", [])
    combined_elements = existing_elements + new_elements

    updated = update_editor_project(
        clean_proj_id,
        {"tracks": tracks, "text_elements": combined_elements},
    )

    return {
        "project": EditorProjectModel(**updated),
        "imported_count": len(new_elements),
        "elements": [EditorTextElement(**e) for e in new_elements],
    }


@app.get(
    "/api/editor/projects/{project_id}/captions/export-srt",
    responses={
        404: {"model": ErrorResponse},
    },
)
def export_srt_captions_endpoint(project_id: str):
    """
    Export all active project text and caption elements as a standard formatted SRT file.
    """
    clean_proj_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))
    project = get_editor_project(clean_proj_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Editor project '{clean_proj_id}' not found."},
        )

    text_elements = project.get("text_elements", [])
    srt_content = export_text_elements_to_srt(text_elements)

    from fastapi.responses import Response
    return Response(
        content=srt_content,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="captions_{clean_proj_id}.srt"',
        },
    )


@app.post(
    "/api/editor/projects/{project_id}/captions/generate-from-transcript",
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
def generate_captions_from_transcript_endpoint(project_id: str, req: EditorGenerateCaptionsRequest):
    """
    Generate timeline caption text elements directly from existing AI Whisper transcription data.
    Does not rerun transcription if transcript already exists.
    """
    clean_proj_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))
    project = get_editor_project(clean_proj_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Editor project '{clean_proj_id}' not found."},
        )

    source_job_id = req.job_id or project.get("parent_job_id")
    if not source_job_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "NO_SOURCE_JOB",
                "message": "This project was not created from an AI clipping job and no job_id was specified.",
                "action": "Select a specific AI job or upload an SRT subtitle file instead.",
            },
        )

    target_track = req.track_id or "track_txt_1"
    # Ensure text track exists
    tracks = project.get("tracks", [])
    if not any(t.get("track_id") == target_track for t in tracks):
        tracks.append({
            "track_id": target_track,
            "name": "Captions & Text",
            "track_type": "text",
            "z_order": 2,
            "muted": False,
            "locked": False,
        })

    try:
        new_elements = generate_captions_from_job_transcript(
            job_id=source_job_id,
            track_id=target_track,
            style_preset=req.style_preset or "social_bold",
        )
    except EditorError as ee:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": ee.code, "message": ee.message, "action": ee.action},
        )

    existing_elements = project.get("text_elements", [])
    combined_elements = existing_elements + new_elements

    updated = update_editor_project(
        clean_proj_id,
        {"tracks": tracks, "text_elements": combined_elements},
    )

    return {
        "project": EditorProjectModel(**updated),
        "generated_count": len(new_elements),
        "elements": [EditorTextElement(**e) for e in new_elements],
    }


# ---------------------------------------------------------------------------
# Phase 13 Multitrack Composition and Final Video Rendering Endpoints
# ---------------------------------------------------------------------------

def _spawn_render_worker(render_id: str, project_id: str, expected_version: int, settings_dict: dict) -> None:
    def _run():
        try:
            execute_multitrack_render(render_id, project_id, expected_version, settings_dict)
        except Exception as exc:
            logger.info("Render worker for %s concluded with: %s", render_id, exc)

    worker = threading.Thread(target=_run, daemon=True)
    worker.start()


@app.post(
    "/api/editor/projects/{project_id}/render",
    response_model=EditorRenderJobModel,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def start_editor_render_endpoint(project_id: str, req: EditorRenderJobCreateRequest):
    """
    Queue and start a background multitrack composition render for an editor project.
    Enforces optimistic concurrency versioning, timeline media validation, and disk space checks.
    """
    clean_proj_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))
    settings_dict = req.settings.model_dump() if req.settings else {}

    try:
        project = validate_composition_request(clean_proj_id, req.expected_version, settings_dict)
    except CompositionError as ce:
        status_code = status.HTTP_400_BAD_REQUEST
        if ce.code == "PROJECT_NOT_FOUND":
            status_code = status.HTTP_404_NOT_FOUND
        elif ce.code == "VERSION_CONFLICT":
            status_code = status.HTTP_409_CONFLICT
        raise HTTPException(
            status_code=status_code,
            detail={"code": ce.code, "message": ce.message, "action": ce.action},
        )

    render_id = f"rnd_{uuid.uuid4().hex[:12]}"
    target_w = int(settings_dict.get("width") or project.get("width", 1080))
    target_h = int(settings_dict.get("height") or project.get("height", 1920))
    target_fps = float(settings_dict.get("fps") or project.get("fps", 30.0))

    composition_manifest = {
        "clip_count": len(project.get("clips", [])),
        "text_count": len(project.get("text_elements", [])),
        "track_count": len(project.get("tracks", [])),
        "project_version": req.expected_version,
    }

    job_record = create_editor_render_job(
        render_id=render_id,
        project_id=clean_proj_id,
        project_version=req.expected_version,
        settings_dict=settings_dict,
        composition_manifest=composition_manifest,
        width=target_w,
        height=target_h,
        fps=target_fps,
    )

    # Launch background render worker safely
    _spawn_render_worker(render_id, clean_proj_id, req.expected_version, settings_dict)

    return EditorRenderJobModel(**job_record)


@app.get(
    "/api/editor/projects/{project_id}/render/{render_id}",
    response_model=EditorRenderJobModel,
    responses={404: {"model": ErrorResponse}},
)
def get_editor_render_status_endpoint(project_id: str, render_id: str):
    """Retrieve current status, stage, progress, and download URL of a render job."""
    clean_render_id = "".join(c for c in render_id if c.isalnum() or c in ("_", "-"))
    clean_proj_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))

    job_record = get_editor_render_job(clean_render_id)
    if not job_record or job_record.get("project_id") != clean_proj_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RENDER_JOB_NOT_FOUND", "message": f"Render job '{render_id}' not found."},
        )

    return EditorRenderJobModel(**job_record)


@app.get(
    "/api/editor/projects/{project_id}/renders",
    response_model=EditorRenderJobListResponse,
    responses={500: {"model": ErrorResponse}},
)
def list_editor_renders_endpoint(project_id: str):
    """List all render jobs for an editor project."""
    clean_proj_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))
    renders = list_editor_render_jobs(clean_proj_id)
    return EditorRenderJobListResponse(
        renders=[EditorRenderJobModel(**r) for r in renders],
        count=len(renders),
    )


@app.post(
    "/api/editor/projects/{project_id}/render/{render_id}/cancel",
    response_model=EditorRenderCancelResponse,
    responses={404: {"model": ErrorResponse}},
)
def cancel_editor_render_endpoint(project_id: str, render_id: str):
    """Cancel an active or queued editor composition render job."""
    clean_render_id = "".join(c for c in render_id if c.isalnum() or c in ("_", "-"))
    clean_proj_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))

    job_record = get_editor_render_job(clean_render_id)
    if not job_record or job_record.get("project_id") != clean_proj_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RENDER_JOB_NOT_FOUND", "message": f"Render job '{render_id}' not found."},
        )

    if job_record["status"] in ("completed", "failed", "cancelled"):
        return EditorRenderCancelResponse(
            success=True,
            render_id=clean_render_id,
            message=f"Render job is already in '{job_record['status']}' state.",
        )

    # Signal cancellation
    cancellation_registry.request_cancellation(clean_render_id)
    update_editor_render_job(
        render_id=clean_render_id,
        status="cancelled",
        stage="Render cancelled by user",
        progress=0.0,
        last_checkpoint="cancelled",
    )

    return EditorRenderCancelResponse(
        success=True,
        render_id=clean_render_id,
        message="Render cancellation requested.",
    )


@app.post(
    "/api/editor/projects/{project_id}/render/{render_id}/retry",
    response_model=EditorRenderJobModel,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def retry_editor_render_endpoint(project_id: str, render_id: str):
    """Retry a failed or cancelled render job using current or saved settings."""
    clean_render_id = "".join(c for c in render_id if c.isalnum() or c in ("_", "-"))
    clean_proj_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))

    job_record = get_editor_render_job(clean_render_id)
    if not job_record or job_record.get("project_id") != clean_proj_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RENDER_JOB_NOT_FOUND", "message": f"Render job '{render_id}' not found."},
        )

    project = get_editor_project(clean_proj_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": f"Editor project '{clean_proj_id}' not found."},
        )

    try:
        settings_dict = json.loads(job_record.get("settings_json") or "{}")
    except Exception:
        settings_dict = {}

    current_version = int(project.get("version", 1))

    try:
        validate_composition_request(clean_proj_id, current_version, settings_dict)
    except CompositionError as ce:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": ce.code, "message": ce.message, "action": ce.action},
        )

    # Reset render status to queued
    updated_job = update_editor_render_job(
        render_id=clean_render_id,
        status="queued",
        stage="Queued for retry",
        progress=0.0,
        error_code=None,
        error_message=None,
        error_action=None,
        last_checkpoint="retried",
        attempt_increment=True,
    )

    # Launch background render worker safely
    _spawn_render_worker(clean_render_id, clean_proj_id, current_version, settings_dict)

    return EditorRenderJobModel(**updated_job)


@app.get(
    "/api/editor/projects/{project_id}/render/{render_id}/download",
    response_class=FileResponse,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def download_editor_render_endpoint(project_id: str, render_id: str):
    """Securely download finalized MP4 render output with path traversal protections."""
    clean_render_id = "".join(c for c in render_id if c.isalnum() or c in ("_", "-"))
    clean_proj_id = "".join(c for c in project_id if c.isalnum() or c in ("_", "-"))

    job_record = get_editor_render_job(clean_render_id)
    if not job_record or job_record.get("project_id") != clean_proj_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RENDER_JOB_NOT_FOUND", "message": f"Render job '{render_id}' not found."},
        )

    if job_record["status"] != "completed" or not job_record.get("output_path"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "RENDER_NOT_COMPLETED",
                "message": f"Render job '{render_id}' is in status '{job_record['status']}'. Output file is not ready.",
                "action": "Wait for render to finish or check error details.",
            },
        )

    output_path = Path(job_record["output_path"]).resolve()

    # Verify path is inside approved exports directory
    approved_root = settings.EDITOR_EXPORTS_DIR.resolve()
    if approved_root not in output_path.parents and output_path != approved_root:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "UNAUTHORIZED_PATH", "message": "Access to file outside export root denied."},
        )

    if not output_path.exists() or not output_path.is_file() or output_path.stat().st_size == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "OUTPUT_FILE_MISSING",
                "message": f"Final rendered MP4 file was not found on disk at {output_path.name}.",
                "action": "Retry the render.",
            },
        )

    # Get project name for clean download filename
    proj = get_editor_project(clean_proj_id)
    proj_name = re.sub(r"[^a-zA-Z0-9_\-]", "_", (proj.get("name") if proj else clean_proj_id))[:50]
    filename = f"{proj_name}_{clean_render_id}.mp4"

    return FileResponse(
        path=str(output_path),
        media_type="video/mp4",
        filename=filename,
    )




# Mount static assets if frontend distribution build exists
frontend_dist_dir = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if (frontend_dist_dir / "assets").is_dir():
    from fastapi.staticfiles import StaticFiles
    app.mount("/assets", StaticFiles(directory=str(frontend_dist_dir / "assets")), name="frontend_assets")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        reload=False,
    )
