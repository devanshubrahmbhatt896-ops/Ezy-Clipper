import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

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
from fastapi.responses import JSONResponse, StreamingResponse

from app.config import settings
from app.jobs import (
    cleanup_job_workspace,
    get_job_dir,
    get_job_source_dir,
    process_job_pipeline,
)
from app.media import sanitize_filename
from app.render import RenderError, render_candidate_clip
from app.schemas import (
    CandidateClip,
    CandidateSummary,
    CandidatesResponse,
    ClipsListResponse,
    ErrorDetail,
    ErrorResponse,
    HealthResponse,
    JobCreateResponse,
    JobFromUrlRequest,
    JobStatusResponse,
    RenderedClipItem,
    TranscriptResponse,
    TranscriptSummary,
    VideoMetadata,
    YouTubeInspectRequest,
    YouTubeMetadataResponse,
)
from app.storage import (
    count_active_jobs,
    create_job,
    get_job,
    init_db,
    recover_interrupted_jobs,
)
from app.youtube import inspect_youtube_source, is_youtube_url


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize SQLite database on startup and recover any interrupted jobs
    init_db()
    recover_interrupted_jobs()
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    settings.JOBS_DIR.mkdir(parents=True, exist_ok=True)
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
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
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
):
    """Receive video file upload, stream to isolated workspace, and trigger validation."""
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
        original_filename=raw_filename,
        safe_filename=safe_filename,
        source_path=target_path,
        file_size_bytes=bytes_written,
        durations=validated_durations,
        aspect_ratio=ratio_val,
        caption_style=style_val,
        instructions=cleaned_instructions,
        status="validating",
        stage="Validating media with FFprobe",
        message="Video received and queued for stream inspection.",
    )

    # 7. Dispatch background job pipeline (validation -> transcription)
    background_tasks.add_task(process_job_pipeline, job_id, target_path)

    return JobCreateResponse(
        job_id=job_id,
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

    # 5. Record job in SQLite storage
    create_job(
        job_id=job_id,
        original_filename=request_data.url,
        safe_filename=placeholder_filename,
        source_path=target_path,
        file_size_bytes=0,
        durations=validated_durations,
        aspect_ratio=ratio_val,
        caption_style=style_val,
        instructions=cleaned_instructions,
        status="downloading",
        stage="Downloading video from URL",
        message="Video URL accepted and queued for download.",
    )

    # 6. Dispatch background task
    from app.jobs import process_url_import_job

    background_tasks.add_task(process_url_import_job, job_id, request_data.url)

    return JobCreateResponse(
        job_id=job_id,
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

    return JobStatusResponse(
        job_id=job_record["job_id"],
        status=job_record["status"],
        stage=job_record["stage"],
        progress=job_record.get("progress"),
        message=job_record["message"],
        original_filename=job_record["original_filename"],
        durations=job_record["durations"],
        aspect_ratio=job_record["aspect_ratio"],
        caption_style=job_record["caption_style"],
        instructions=job_record.get("instructions"),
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



if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        reload=False,
    )
