import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from contextlib import asynccontextmanager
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
from app.config import settings
from app.hardware import get_hardware_info_dict
from app.jobs import (
    cleanup_job_workspace,
    get_job_dir,
    get_job_source_dir,
    process_job_pipeline,
)
from app.media import sanitize_filename
from app.render import RenderError, find_source_video_path, render_candidate_clip
from app.schemas import (
    CandidateClip,
    CandidateSummary,
    CandidatesResponse,
    ClipsListResponse,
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
    RenderedClipItem,
    ThumbnailResponse,
    ThumbnailStatusResponse,
    TranscriptResponse,
    TranscriptSummary,
    VideoMetadata,
    YouTubeInspectRequest,
    YouTubeMetadataResponse,
)
from app.storage import (
    cancel_job_in_db,
    count_active_jobs,
    create_job,
    create_project,
    delete_project,
    get_clip_thumbnail_record,
    get_iso_now,
    get_job,
    get_project,
    init_db,
    is_safe_project_dir,
    list_project_thumbnails,
    list_projects,
    recover_interrupted_jobs,
    save_clip_thumbnail_record,
    update_project,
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
    yield


app = FastAPI(
    title="Clipper AI Backend",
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


@app.get("/")
def read_root():
    return {
        "name": "Clipper AI API",
        "status": "online",
        "health": "/api/health",
        "jobs": "/api/jobs",
        "docs": "/docs",
    }


@app.get("/api/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    ffmpeg_ok = is_executable_available("ffmpeg")
    ffprobe_ok = is_executable_available("ffprobe")
    storage_ok = is_storage_writable(settings.DATA_DIR)

    all_healthy = ffmpeg_ok and ffprobe_ok and storage_ok
    status_str = "ok" if all_healthy else "degraded"

    return HealthResponse(
        status=status_str,
        ffmpeg_available=ffmpeg_ok,
        ffprobe_available=ffprobe_ok,
        storage_writable=storage_ok,
        transcription_model=settings.WHISPER_MODEL,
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

    # 5. Stream upload to disk while enforcing size limit
    bytes_written = 0
    try:
        with open(target_path, "wb") as out_file:
            while True:
                chunk = await file.read(settings.CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                bytes_written += len(chunk)
                if bytes_written > settings.MAX_UPLOAD_BYTES:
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
    except HTTPException:
        raise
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
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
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


def stream_file_range(file_path: Path, range_header: Optional[str] = None) -> StreamingResponse:
    """Stream video file with support for HTTP 206 Partial Content byte ranges."""
    total_size = file_path.stat().st_size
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
            "Content-Type": "video/mp4",
        }
        return StreamingResponse(full_generator(), status_code=status.HTTP_200_OK, headers=headers)

    match = re.match(r"^bytes=(\d+)-(\d+)?$", range_header.strip())
    if not match:
        raise HTTPException(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{total_size}", "Accept-Ranges": "bytes"},
            detail={"code": "INVALID_RANGE", "message": "Malformed Range header."},
        )

    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) else total_size - 1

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
        "Content-Type": "video/mp4",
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
    for c in cand_data.get("candidates", []):
        cid = c.get("candidate_id")
        clip_dir = get_job_dir(clean_job_id) / "clips" / cid
        clip_mp4 = clip_dir / "clip.mp4"
        is_rendered = clip_mp4.exists() and clip_mp4.stat().st_size > 0
        thumb_file = clip_dir / "thumbnail.jpg"
        has_thumb = thumb_file.exists() and thumb_file.stat().st_size > 0
        thumb_url = f"/api/jobs/{clean_job_id}/clips/{cid}/thumbnail" if (has_thumb or is_rendered) else None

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
        clip_mp4 = clip_dir / "clip.mp4"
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
    clip_mp4 = clip_dir / "clip.mp4"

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
        clip_mp4 = clip_dir / "clip.mp4"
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
    clip_mp4 = clip_dir / "clip.mp4"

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
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "INVALID_JOB_TRANSITION",
                "message": f"Job '{job_id}' is already in terminal state '{current_status}' and cannot be cancelled.",
                "action": "Only active or queued jobs can be cancelled.",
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
    "/api/system/hardware",
    response_model=HardwareInfoResponse,
)
def get_hardware_endpoint():
    """Retrieve runtime GPU/CPU inference capability and recommended mode."""
    info = get_hardware_info_dict()
    return HardwareInfoResponse(**info)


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



if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        reload=False,
    )
