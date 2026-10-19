from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = Field(description="Health status of the system: ok or degraded")
    version: str = Field(default="0.2.0", description="Application backend version")
    ffmpeg_available: bool = Field(description="Indicates whether FFmpeg executable is available and functional")
    ffprobe_available: bool = Field(description="Indicates whether FFprobe executable is available and functional")
    storage_writable: bool = Field(description="Indicates whether data storage directory is writable")
    transcription_model: str = Field(default="small", description="Configured default local transcription model")
    model_cached: bool = Field(default=False, description="Whether local whisper weights are downloaded and ready for offline use")


class VideoMetadata(BaseModel):
    duration_seconds: float = Field(description="Total video duration in seconds")
    width: int = Field(description="Video width in pixels")
    height: int = Field(description="Video height in pixels")
    fps: float = Field(description="Frames per second")
    video_codec: str = Field(description="Video stream codec name")
    has_video: bool = Field(default=True, description="Indicates presence of valid video stream")
    has_audio: bool = Field(default=False, description="Indicates presence of audio stream")
    audio_codec: Optional[str] = Field(default=None, description="Audio stream codec name if audio is present")


class TranscriptWord(BaseModel):
    word: str = Field(description="Recognized spoken word text")
    start: float = Field(description="Word start timestamp in seconds")
    end: float = Field(description="Word end timestamp in seconds")
    probability: Optional[float] = Field(default=None, description="Confidence probability (0.0 to 1.0)")


class TranscriptSegment(BaseModel):
    id: int = Field(description="Sequential segment index")
    start: float = Field(description="Segment start time in seconds")
    end: float = Field(description="Segment end time in seconds")
    text: str = Field(description="Recognized spoken text")
    avg_logprob: Optional[float] = Field(default=None, description="Average log probability (confidence metric)")
    no_speech_prob: Optional[float] = Field(default=None, description="Probability that segment contains no speech")
    words: Optional[List[TranscriptWord]] = Field(default=None, description="Synchronized word-level timestamps")


class TranscriptSummary(BaseModel):
    has_transcript: bool = Field(default=True, description="Indicates if transcript has been generated")
    language: str = Field(description="Detected language code, e.g. 'en'")
    language_probability: float = Field(description="Confidence of detected language")
    segment_count: int = Field(description="Number of speech segments recognized")


class TranscriptUpdateRequest(BaseModel):
    segments: List[TranscriptSegment] = Field(description="Updated timestamped speech segments")
    version: Optional[int] = Field(default=None, description="Optimistic concurrency version counter")


class TranscriptResponse(BaseModel):
    job_id: str = Field(description="Associated job ID")
    source_identity: Optional[str] = Field(default=None, description="Deterministic source media identity token")
    language: str = Field(description="Detected speech language code")
    language_probability: float = Field(description="Language detection confidence")
    duration: float = Field(description="Audio duration in seconds")
    model: str = Field(description="Whisper model name used")
    segments: List[TranscriptSegment] = Field(description="Timestamped speech segments")
    created_at: str = Field(description="ISO 8601 generation timestamp")
    updated_at: Optional[str] = Field(default=None, description="ISO 8601 update timestamp")
    version: Optional[int] = Field(default=1, description="Transcript version counter")


class JobCreateResponse(BaseModel):
    job_id: str = Field(description="Unique identifier for the created job")
    status: str = Field(description="Initial job status: queued, validating, or downloading")
    message: str = Field(description="Status description message")
    project_id: Optional[str] = Field(default=None, description="Associated project ID")


class JobFromUrlRequest(BaseModel):
    url: str = Field(description="Direct video URL to import (HTTP or HTTPS)")
    project_id: Optional[str] = Field(default=None, description="Target project ID")
    target_clip_count: Optional[int] = Field(default=3, ge=1, le=30, description="Requested number of clips (1 to 30)")
    hardware_preference: Optional[str] = Field(default="auto", description="Preferred hardware mode: auto, cpu, or gpu")
    durations: Optional[Union[List[int], str]] = Field(default=None, description="Target clip durations in seconds")
    aspect_ratio: Optional[str] = Field(default="9:16", description="Target aspect ratio: 9:16, 1:1, or 16:9")
    caption_style: Optional[str] = Field(default="clean", description="Caption style: clean, bold, minimal, or none")
    instructions: Optional[str] = Field(default=None, description="Optional natural language guidance")
    smart_framing: Optional[bool] = Field(default=True, description="Enable smart subject-aware reframing for vertical/square exports")


class ErrorDetail(BaseModel):
    code: str = Field(description="Machine-readable error code")
    message: str = Field(description="Human-readable error description")
    action: Optional[str] = Field(default=None, description="Suggested user action to resolve error")


class CandidateClip(BaseModel):
    candidate_id: str = Field(description="Unique candidate identifier within job")
    start_seconds: float = Field(description="Start time in seconds")
    end_seconds: float = Field(description="End time in seconds")
    duration_seconds: float = Field(description="Actual window duration in seconds")
    target_duration: int = Field(description="Requested target duration in seconds")
    score: float = Field(description="Normalized heuristic score between 0.0 and 1.0")
    score_reasons: List[str] = Field(description="Transparent heuristic score explanations")
    transcript_excerpt: str = Field(description="Text spoken within this candidate window")
    aspect_ratio: str = Field(default="9:16", description="Target aspect ratio setting")
    speech_boundary_quality: Optional[str] = Field(default="safe", description="Speech boundary alignment status: safe, adjusted, or truncation_risk")
    speech_boundary_warning: Optional[str] = Field(default=None, description="Warning message if speech boundary might be abrupt")
    score_breakdown: Optional[Dict[str, float]] = Field(default=None, description="Component heuristic scores: hook, context, conclusion, speech_density, insight, duration_fit")
    context_warnings: List[str] = Field(default_factory=list, description="Specific warnings for incomplete context, repetitive content, or risky boundaries")
    suggested_title: Optional[str] = Field(default=None, description="Suggested clip title based on transcript excerpt")
    suggested_description: Optional[str] = Field(default=None, description="Suggested summary description")
    suggested_hashtags: List[str] = Field(default_factory=list, description="Suggested relevant social hashtags")
    target_platform: Optional[str] = Field(default=None, description="Recommended target platform (e.g. YouTube Shorts, TikTok, Reels)")
    custom_title: Optional[str] = Field(default=None, description="User-edited clip title")
    custom_description: Optional[str] = Field(default=None, description="User-edited clip description")
    custom_hashtags: Optional[List[str]] = Field(default=None, description="User-edited hashtags")
    custom_target_platform: Optional[str] = Field(default=None, description="User-edited target platform")


class CandidateSummary(BaseModel):
    has_candidates: bool = Field(default=True, description="Indicates if candidate selection has completed")
    candidate_count: int = Field(description="Total number of candidates generated")
    requested_clip_count: Optional[int] = Field(default=3, description="Requested number of clips")
    explanation: Optional[str] = Field(default=None, description="Explanation of generated vs requested clip count")
    durations: List[int] = Field(description="Target durations covered")
    top_score: Optional[float] = Field(default=None, description="Highest candidate heuristic score")
    instructions_applied: bool = Field(default=False, description="Whether natural-language instructions were applied")


class CandidatesResponse(BaseModel):
    job_id: str = Field(description="Associated job ID")
    source_identity: Optional[str] = Field(default=None, description="Deterministic source media identity token")
    source_duration: float = Field(description="Total video duration in seconds")
    aspect_ratio: str = Field(description="Target aspect ratio")
    requested_clip_count: Optional[int] = Field(default=3, description="Requested number of clips")
    candidate_count: int = Field(description="Number of candidate clips")
    explanation: Optional[str] = Field(default=None, description="Explanation of count generation")
    candidates: List[CandidateClip] = Field(description="Ranked candidate clips")
    instructions_summary: Optional[dict] = Field(default=None, description="Summary of interpreted instructions and preferences")
    created_at: str = Field(description="ISO 8601 generation timestamp")


class JobStatusResponse(BaseModel):
    job_id: str = Field(description="Unique identifier for the job")
    project_id: Optional[str] = Field(default=None, description="Associated project ID")
    status: str = Field(description="Current status: queued, validating, downloading, transcribing, selecting, completed, failed, cancelled")
    stage: str = Field(description="Current human-readable processing stage")
    stage_index: Optional[int] = Field(default=None, description="Current stage index (1 to 7)")
    total_stages: int = Field(default=7, description="Total pipeline stages")
    stage_progress: Optional[float] = Field(default=None, description="Progress within current stage (0 to 100%)")
    progress: Optional[float] = Field(default=None, description="Measured overall progress percentage (0.0 to 1.0) or null")
    elapsed_seconds: Optional[float] = Field(default=None, description="Elapsed wall-clock processing time in seconds")
    eta_seconds: Optional[float] = Field(default=None, description="Estimated remaining seconds or null if calculating")
    message: str = Field(description="Status description")
    original_filename: str = Field(description="Display filename of the uploaded video")
    durations: List[int] = Field(description="Selected clip durations")
    aspect_ratio: str = Field(description="Target aspect ratio")
    caption_style: str = Field(description="Selected subtitle/caption preset")
    instructions: Optional[str] = Field(default=None, description="User instruction prompt")
    target_clip_count: int = Field(default=3, description="Target requested number of clips")
    completed_clips_count: int = Field(default=0, description="Completed rendered clips count")
    hardware_mode: str = Field(default="cpu", description="Configured hardware mode: auto, cpu, or gpu")
    actual_device: str = Field(default="cpu", description="Actual runtime device: cpu or cuda")
    actual_compute_type: str = Field(default="int8", description="Actual compute quantization type")
    smart_framing: bool = Field(default=True, description="Intelligent subject reframing enabled")
    cancellation_reason: Optional[str] = Field(default=None, description="Cancellation reason if cancelled")
    attempt_count: int = Field(default=0, description="Processing attempt or recovery attempt counter")
    last_checkpoint: Optional[str] = Field(default=None, description="Last verified processing checkpoint")
    last_error_category: Optional[str] = Field(default=None, description="Classified error category if failure/recovery occurred")
    recovery_history: List[Dict[str, Any]] = Field(default_factory=list, description="Structured log of recovery events")
    metadata: Optional[VideoMetadata] = Field(default=None, description="Probed video stream metadata")
    transcript: Optional[TranscriptSummary] = Field(default=None, description="Summary of generated transcript if available")
    candidates: Optional[CandidateSummary] = Field(default=None, description="Summary of generated candidates if available")
    error: Optional[ErrorDetail] = Field(default=None, description="Error details if the job failed")
    created_at: str = Field(description="ISO 8601 creation timestamp")


class ErrorResponse(BaseModel):
    error: ErrorDetail = Field(description="Standard error structure")


class RenderedClipItem(BaseModel):
    clip_id: str = Field(description="Unique candidate / clip identifier")
    duration_seconds: float = Field(description="Duration in seconds")
    start_seconds: float = Field(description="Start time in seconds")
    end_seconds: float = Field(description="End time in seconds")
    aspect_ratio: str = Field(description="Aspect ratio of the clip")
    transcript_excerpt: str = Field(description="Text excerpt")
    score: float = Field(description="Heuristic ranking score")
    score_reasons: List[str] = Field(description="Score reasons")
    preview_url: str = Field(description="Streaming preview endpoint URL")
    download_url: str = Field(description="Direct download endpoint URL")
    thumbnail_url: Optional[str] = Field(default=None, description="Actual extracted JPEG thumbnail endpoint URL")
    is_rendered: bool = Field(default=False, description="Whether the clip has already been rendered on disk")
    smart_framing: Optional[bool] = Field(default=True, description="Whether smart subject reframing was used")
    speech_boundary_quality: Optional[str] = Field(default="safe", description="Speech boundary quality: safe, adjusted, or truncation_risk")
    speech_boundary_warning: Optional[str] = Field(default=None, description="Speech boundary warning message")
    framing_info: Optional[Dict[str, Any]] = Field(default=None, description="Detailed reframing metadata")
    score_breakdown: Optional[Dict[str, float]] = Field(default=None, description="Component heuristic scores")
    context_warnings: List[str] = Field(default_factory=list, description="Warnings for incomplete context, repetitive content, or speech cuts")
    suggested_title: Optional[str] = Field(default=None, description="Suggested clip title based on transcript excerpt")
    suggested_description: Optional[str] = Field(default=None, description="Suggested summary description")
    suggested_hashtags: List[str] = Field(default_factory=list, description="Suggested relevant social hashtags")
    target_platform: Optional[str] = Field(default=None, description="Recommended target distribution platform")
    custom_title: Optional[str] = Field(default=None, description="User-customized title")
    custom_description: Optional[str] = Field(default=None, description="User-customized description")
    custom_hashtags: Optional[List[str]] = Field(default=None, description="User-customized hashtags")
    custom_target_platform: Optional[str] = Field(default=None, description="User-customized target platform")


class ClipsListResponse(BaseModel):
    job_id: str = Field(description="Associated job ID")
    clips: List[RenderedClipItem] = Field(description="List of exportable candidate clips")


class RenderClipRequest(BaseModel):
    aspect_ratio: Optional[str] = Field(default=None, description="Target aspect ratio: 9:16, 1:1, or 16:9")
    caption_style: Optional[str] = Field(default=None, description="Caption preset: clean, bold creator, cinematic, gaming, minimal, none")
    force: bool = Field(default=True, description="Force re-rendering even if cached clip exists")
    options: Optional[Dict[str, Any]] = Field(default=None, description="Caption options: font_size, text_position, highlight_color, etc.")
    smart_framing: Optional[bool] = Field(default=True, description="Enable smart subject-aware reframing for vertical/square exports")
    start_seconds: Optional[float] = Field(default=None, ge=0.0, description="Custom trimmed start timestamp in seconds")
    end_seconds: Optional[float] = Field(default=None, ge=0.0, description="Custom trimmed end timestamp in seconds")


class RenderClipResponse(BaseModel):
    status: str = Field(default="rendered", description="Render status")
    job_id: str
    clip_id: str
    preview_url: str
    download_url: str
    thumbnail_url: Optional[str] = None
    cached: bool = False
    metadata: Dict[str, Any]
    message: str


class ClipMetadataUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=150, description="Custom clip title")
    description: Optional[str] = Field(default=None, max_length=1000, description="Custom clip description")
    hashtags: Optional[List[str]] = Field(default=None, description="Custom list of hashtags")
    target_platform: Optional[str] = Field(default=None, max_length=60, description="Target platform")
    aspect_ratio: Optional[str] = Field(default=None, description="Aspect ratio")


class ReselectCandidatesRequest(BaseModel):
    target_clip_count: Optional[int] = Field(default=None, ge=1, le=30, description="Requested number of clips (1-30)")
    durations: Optional[List[int]] = Field(default=None, description="Target clip durations in seconds")
    instructions: Optional[str] = Field(default=None, max_length=500, description="Natural-language prompt preferences")



class YouTubeInspectRequest(BaseModel):
    url: str = Field(description="YouTube video URL or video ID to inspect")
    api_key: Optional[str] = Field(default=None, description="Optional YouTube Data API v3 key")


class YouTubeMetadataResponse(BaseModel):
    is_youtube: bool = Field(default=True, description="Whether the URL is a recognized YouTube video")
    video_id: str = Field(description="Standard 11-character YouTube video ID")
    title: Optional[str] = Field(default=None, description="Video title")
    author_name: Optional[str] = Field(default=None, description="Channel / uploader name")
    duration_seconds: Optional[float] = Field(default=None, description="Video duration in seconds if available")
    thumbnail_url: Optional[str] = Field(default=None, description="Thumbnail URL")
    aspect_ratio: Optional[str] = Field(default=None, description="Detected aspect ratio: 9:16 (Shorts) or 16:9")
    is_shorts: bool = Field(default=False, description="True if URL is a YouTube Shorts video")
    metadata_source: str = Field(default="none", description="Metadata source: data_api_v3, oembed, or none")
    canonical_url: Optional[str] = Field(default=None)
    has_metadata: bool = Field(default=True)
    author_url: Optional[str] = Field(default=None)
    media_access_permitted: bool = Field(default=False)
    media_access_message: Optional[str] = Field(default=None)
    supported_action: Optional[str] = Field(default=None)
    guidance: Optional[str] = Field(default=None)
    error: Optional[Dict[str, Any]] = Field(default=None)


# ---------------------------------------------------------------------------
# Phase 21 Project & Hardware Schemas
# ---------------------------------------------------------------------------

class ProjectCreate(BaseModel):
    name: str = Field(description="User-defined project display name", min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    hardware_preference: Optional[str] = Field(default="auto", description="Preferred hardware mode: auto, cpu, or gpu")
    default_clip_count: Optional[int] = Field(default=3, ge=1, le=30, description="Default requested clip count (1-30)")
    default_duration: Optional[int] = Field(default=30, description="Default clip duration in seconds")
    default_aspect_ratio: Optional[str] = Field(default="9:16", description="Default aspect ratio")
    default_caption_style: Optional[str] = Field(default="clean", description="Default caption style")


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    hardware_preference: Optional[str] = Field(default=None, description="Hardware mode: auto, cpu, or gpu")
    default_clip_count: Optional[int] = Field(default=None, ge=1, le=30)
    default_duration: Optional[int] = Field(default=None)
    default_aspect_ratio: Optional[str] = Field(default=None)
    default_caption_style: Optional[str] = Field(default=None)


class ProjectResponse(BaseModel):
    project_id: str = Field(description="Stable internal project identifier")
    name: str = Field(description="Project display name")
    description: Optional[str] = Field(default=None)
    folder_path: str = Field(description="Filesystem location under configured projects root")
    hardware_preference: str = Field(default="auto")
    default_clip_count: int = Field(default=3)
    default_duration: int = Field(default=30)
    default_aspect_ratio: str = Field(default="9:16")
    default_caption_style: str = Field(default="clean")
    source_media: List[Dict[str, Any]] = Field(default_factory=list)
    jobs: Optional[List[Dict[str, Any]]] = Field(default=None)
    job_count: Optional[int] = Field(default=0)
    created_at: str
    updated_at: str


class ProjectListResponse(BaseModel):
    projects: List[ProjectResponse]


class HardwareInfoResponse(BaseModel):
    gpu_detected: bool
    gpu_name: str
    cuda_device_count: int
    ctranslate2_cuda_supported: bool
    cuda_available: bool = Field(default=False, description="Whether CUDA execution is verified and usable")
    detected_device: str = Field(default="CPU", description="Display name of detected hardware")
    transcription_model: str = Field(default="faster-whisper", description="Model engine name")
    model_cached: bool = Field(default=False, description="Whether local whisper weights are cached on disk")
    version: str = Field(default="0.2.0", description="Application backend version")
    supported_modes: List[str]
    recommended_mode: str
    active_device: str
    active_compute_type: str
    details: str


class GPUCapability(BaseModel):
    status: str = Field(description="'available', 'unavailable', 'not_tested', or 'error'")
    gpu_detected: bool = Field(default=False)
    gpu_name: Optional[str] = Field(default=None)
    driver_version: Optional[str] = Field(default=None)
    vram_total_mb: Optional[int] = Field(default=None)
    vram_free_mb: Optional[int] = Field(default=None)
    details: str = Field(default="")
    error_reason: Optional[str] = Field(default=None)


class NVENCCapability(BaseModel):
    status: str = Field(description="'available', 'unavailable', 'not_tested', or 'error'")
    encoder_name: str = Field(default="h264_nvenc")
    test_passed: bool = Field(default=False)
    fallback_encoder: str = Field(default="libx264")
    details: str = Field(default="")
    error_reason: Optional[str] = Field(default=None)


class TranscriptionCapability(BaseModel):
    cuda_status: str = Field(description="'available', 'unavailable', 'not_tested', or 'error'")
    cpu_status: str = Field(description="'available', 'unavailable', or 'error'")
    active_device: str = Field(default="cpu")
    active_compute_type: str = Field(default="int8")
    cuda_device_count: int = Field(default=0)
    cublas_loadable: bool = Field(default=False)
    inference_ready: bool = Field(default=False)
    model_cached: bool = Field(default=False)
    model_name: str = Field(default="small")
    details: str = Field(default="")
    cuda_error_reason: Optional[str] = Field(default=None)


class FFmpegCapability(BaseModel):
    status: str = Field(description="'available', 'unavailable', or 'error'")
    ffmpeg_available: bool = Field(default=False)
    ffprobe_available: bool = Field(default=False)
    ffmpeg_version: Optional[str] = Field(default=None)
    details: str = Field(default="")
    error_reason: Optional[str] = Field(default=None)


class StorageCapability(BaseModel):
    status: str = Field(description="'available', 'unavailable', or 'error'")
    storage_writable: bool = Field(default=False)
    data_dir: str = Field(default="")
    jobs_dir_writable: bool = Field(default=False)
    details: str = Field(default="")
    error_reason: Optional[str] = Field(default=None)


class SystemCapabilitiesResponse(BaseModel):
    overall_status: str = Field(description="'gpu_ready', 'partial_gpu', 'cpu_fallback', 'degraded', or 'error'")
    summary: str = Field(description="User-facing summary of system processing capability")
    checked_at: str = Field(description="ISO 8601 timestamp of when audit was executed")
    gpu: GPUCapability
    nvenc: NVENCCapability
    transcription: TranscriptionCapability
    ffmpeg: FFmpegCapability
    storage: StorageCapability
    recommended_mode: str = Field(default="auto")


class CUDARuntimeComponentStatus(BaseModel):
    name: str
    filename: str
    installed: bool
    path: Optional[str] = None
    size_bytes: int
    is_valid: bool
    source_type: str
    error: Optional[str] = None


class CUDADependencyStatusResponse(BaseModel):
    hardware_detected: bool
    gpu_name: Optional[str] = None
    cuda_driver_version: Optional[str] = None
    runtime_dir: str
    manifest_exists: bool
    manifest_version: Optional[str] = None
    is_complete: bool
    dlls_loadable: bool
    inference_ready: bool
    missing_components: List[str]
    corrupted_components: List[str]
    components: Dict[str, CUDARuntimeComponentStatus]
    cudnn_existing_location: Optional[str] = None
    message: str


class CUDAInstallProgress(BaseModel):
    current_step: str
    current_component: Optional[str] = None
    bytes_downloaded: int = 0
    total_bytes: int = 0
    progress_percent: Optional[float] = None
    message: str


class CUDAInstallStatusResponse(BaseModel):
    status: str  # not_installed, checking, downloading, verifying, installing, completed, failed, cancelled
    is_running: bool
    progress: Optional[CUDAInstallProgress] = None
    error: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    repaired_components: List[str] = Field(default_factory=list)
    message: str


class CUDAInstallTriggerResponse(BaseModel):
    started: bool
    already_running: bool
    status: str
    message: str


class CUDACancelResponse(BaseModel):
    success: bool
    status: str
    message: str


class CUDAVerifyResponse(BaseModel):
    success: bool
    inference_ready: bool
    device: str = "cuda"
    compute_type: Optional[str] = None
    elapsed_seconds: Optional[float] = None
    transcribed_sample: Optional[str] = None
    synthetic_compute_passed: bool = False
    whisper_gpu_transcription_passed: bool = False
    vram_free_mb: Optional[int] = None
    error: Optional[str] = None
    message: str


class JobCancelResponse(BaseModel):
    job_id: str
    status: str
    message: str
    cancelled_at: str


class OpenFolderRequest(BaseModel):
    target_type: Optional[str] = Field(
        default="downloads",
        description="'downloads', 'projects', 'projects_root', 'project', 'clips', 'thumbnails', 'sources', or 'clip'",
    )
    project_id: Optional[str] = Field(default=None, description="Specific project ID when target_type is project or subfolder")
    job_id: Optional[str] = Field(default=None, description="Specific job ID when target_type is clip")
    clip_id: Optional[str] = Field(default=None, description="Specific clip ID when target_type is clip")
    path: Optional[str] = Field(default=None, description="Specific filesystem path inside allowed roots")


class OpenFolderResponse(BaseModel):
    status: str
    path: str
    message: str


class CustomThumbnailRequest(BaseModel):
    timestamp_seconds: float = Field(..., ge=0.0, description="Exact seek position in seconds")


class ThumbnailResponse(BaseModel):
    status: str
    job_id: str
    clip_id: str
    thumbnail_url: str
    is_custom: bool = False
    source_type: str = "auto"
    timestamp_seconds: Optional[float] = None
    message: str


class ThumbnailStatusResponse(BaseModel):
    job_id: str
    clip_id: str
    exists: bool
    is_custom: bool = False
    source_type: str = "auto"
    timestamp_seconds: Optional[float] = None
    thumbnail_url: Optional[str] = None
    file_size_bytes: Optional[int] = None
    updated_at: Optional[str] = None


class StorageStatsBreakdown(BaseModel):
    jobs_bytes: int
    projects_bytes: int
    downloads_bytes: int
    models_bytes: int
    db_bytes: int
    temp_artifacts_bytes: int
    failed_jobs_bytes: int


class StorageVolume(BaseModel):
    total_bytes: int
    free_bytes: int
    used_bytes: int


class StorageCounts(BaseModel):
    total_jobs: int
    active_jobs: int
    failed_jobs: int
    temp_files: int


class StorageStatsResponse(BaseModel):
    data_dir: str
    total_used_bytes: int
    breakdown: StorageStatsBreakdown
    volume: StorageVolume
    counts: StorageCounts
    active_jobs: List[str]


class StorageCleanupRequest(BaseModel):
    clean_temp: bool = Field(default=True, description="Clean temporary files (.tmp, .part, .temp, temp renders)")
    clean_failed_jobs: bool = Field(default=False, description="Clean failed and cancelled job workspaces")
    job_id: Optional[str] = Field(default=None, description="Clean a specific completed or failed job workspace")
    dry_run: bool = Field(default=False, description="Preview items to clean without actually deleting")


class StorageCleanupResponse(BaseModel):
    success: bool
    dry_run: bool
    reclaimed_bytes: int
    deleted_files_count: int
    deleted_dirs_count: int
    active_jobs_skipped: int
    message: str
    items: Optional[List[Dict[str, Any]]] = None


# ---------------------------------------------------------------------------
# Phase 11 Built-in Video Editor Schemas
# ---------------------------------------------------------------------------

class EditorCrop(BaseModel):
    left: float = Field(default=0.0, ge=0.0, le=1.0, description="Left crop fraction 0.0-1.0")
    top: float = Field(default=0.0, ge=0.0, le=1.0, description="Top crop fraction 0.0-1.0")
    right: float = Field(default=0.0, ge=0.0, le=1.0, description="Right crop fraction 0.0-1.0")
    bottom: float = Field(default=0.0, ge=0.0, le=1.0, description="Bottom crop fraction 0.0-1.0")


class EditorTransform(BaseModel):
    scale: float = Field(default=1.0, ge=0.05, le=10.0, description="Scale factor (1.0 = 100%)")
    position_x: float = Field(default=0.0, description="Horizontal pixel offset from center")
    position_y: float = Field(default=0.0, description="Vertical pixel offset from center")
    rotation: float = Field(default=0.0, description="Rotation degrees")
    opacity: float = Field(default=1.0, ge=0.0, le=1.0, description="Opacity 0.0 to 1.0")
    crop: EditorCrop = Field(default_factory=EditorCrop, description="Crop boundaries")


class EditorMediaAsset(BaseModel):
    source_id: str = Field(description="Unique source media identifier, e.g. src_abc123")
    name: str = Field(default="Untitled Media", description="Display filename of the media asset")
    file_path: str = Field(default="", description="Internal storage path of the media file")
    file_size_bytes: int = Field(default=0, ge=0, description="File size in bytes")
    duration_seconds: float = Field(default=0.0, description="Total media duration in seconds", ge=0.0)
    width: Optional[int] = Field(default=1080, ge=1, description="Source video width in pixels")
    height: Optional[int] = Field(default=1920, ge=1, description="Source video height in pixels")
    fps: Optional[float] = Field(default=30.0, ge=1.0, description="Source frames per second")
    has_audio: bool = Field(default=True, description="Whether media contains an audio track")
    audio_codec: Optional[str] = Field(default=None, description="Audio codec if present")
    video_codec: Optional[str] = Field(default=None, description="Video stream codec")
    stream_url: Optional[str] = Field(default="", description="Direct or range-capable streaming endpoint URL")
    is_ai_generated: bool = Field(default=False, description="True if imported from Ezy-Clipper output")
    origin_job_id: Optional[str] = Field(default=None, description="Job ID if from AI clipping")
    origin_clip_id: Optional[str] = Field(default=None, description="Candidate clip ID if from AI clipping")
    exists: bool = Field(default=True, description="Runtime check: whether source file exists on disk")
    created_at: Optional[str] = Field(default=None, description="ISO 8601 creation timestamp")


class EditorKeyframe(BaseModel):
    keyframe_id: str = Field(description="Unique keyframe identifier, e.g. kf_abc123")
    property: str = Field(description="Animatable property: 'position_x', 'position_y', 'scale', 'rotation', 'opacity', or 'volume'")
    time_offset: float = Field(default=0.0, ge=0.0, description="Clip-relative time offset in seconds from clip start")
    value: float = Field(description="Numeric value at this keyframe timestamp")
    interpolation: str = Field(default="linear", description="Interpolation mode: 'linear', 'hold', or 'smooth'")


class EditorColorAdjustments(BaseModel):
    brightness: float = Field(default=0.0, ge=-1.0, le=1.0, description="Brightness offset: -1.0 to 1.0 (0.0 = neutral)")
    contrast: float = Field(default=1.0, ge=0.0, le=3.0, description="Contrast multiplier: 0.0 to 3.0 (1.0 = neutral)")
    saturation: float = Field(default=1.0, ge=0.0, le=3.0, description="Saturation multiplier: 0.0 to 3.0 (1.0 = neutral)")
    temperature: float = Field(default=0.0, ge=-100.0, le=100.0, description="Color temperature: -100 (cool blue) to 100 (warm yellow)")
    tint: float = Field(default=0.0, ge=-100.0, le=100.0, description="Tint: -100 (green) to 100 (magenta)")
    highlights: float = Field(default=0.0, ge=-1.0, le=1.0, description="Highlight adjustment: -1.0 to 1.0 (0.0 = neutral)")
    shadows: float = Field(default=0.0, ge=-1.0, le=1.0, description="Shadow adjustment: -1.0 to 1.0 (0.0 = neutral)")
    enabled: bool = Field(default=True, description="Whether color adjustments are enabled for this clip")


class EditorEffects(BaseModel):
    blur: float = Field(default=0.0, ge=0.0, le=50.0, description="Gaussian blur radius (0.0 = disabled)")
    sharpen: float = Field(default=0.0, ge=0.0, le=50.0, description="Sharpen amount (0.0 = disabled)")
    vignette: float = Field(default=0.0, ge=0.0, le=100.0, description="Vignette strength 0-100 (0.0 = disabled)")
    grayscale: bool = Field(default=False, description="Convert clip to monochrome black & white")
    sepia: bool = Field(default=False, description="Apply warm vintage sepia tone")
    fade_in: float = Field(default=0.0, ge=0.0, le=10.0, description="Fade-in duration in seconds from clip start")
    fade_out: float = Field(default=0.0, ge=0.0, le=10.0, description="Fade-out duration in seconds before clip end")
    fitting_mode: str = Field(default="fit", description="Canvas fitting mode: 'fit', 'fill', or 'stretch'")


class EditorClip(BaseModel):
    clip_id: str = Field(description="Unique clip instance identifier, e.g. clip_xyz789")
    source_id: str = Field(description="Reference to EditorMediaAsset.source_id")
    track_id: str = Field(description="Target track ID")
    name: str = Field(description="Display label of this clip instance")
    timeline_start: float = Field(default=0.0, ge=0.0, description="Start timestamp on timeline in seconds")
    duration: float = Field(gt=0.0, description="Duration on timeline in seconds")
    source_start: float = Field(default=0.0, ge=0.0, description="In-point offset into source media in seconds")
    source_end: float = Field(gt=0.0, description="Out-point offset into source media in seconds")
    transform: EditorTransform = Field(default_factory=EditorTransform, description="Transform and crop settings")
    volume: float = Field(default=1.0, ge=0.0, le=2.0, description="Audio volume multiplier (1.0 = 100%)")
    muted: bool = Field(default=False, description="Whether clip audio is muted")
    color_adjustments: EditorColorAdjustments = Field(default_factory=EditorColorAdjustments, description="Color grading adjustments")
    effects: EditorEffects = Field(default_factory=EditorEffects, description="Visual effects")
    keyframes: List[EditorKeyframe] = Field(default_factory=list, description="Property animation keyframes")


class EditorTrack(BaseModel):
    track_id: str = Field(description="Unique track ID, e.g. track_v1")
    name: str = Field(description="Display label, e.g. 'Video 1'")
    track_type: str = Field(default="video", description="'video', 'audio', or 'text'")
    z_order: int = Field(default=0, description="Visual layering z-order (higher is on top)")
    muted: bool = Field(default=False, description="Whether track is muted")
    locked: bool = Field(default=False, description="Whether track is locked against editing")


class EditorTextElement(BaseModel):
    element_id: str = Field(description="Unique text element ID, e.g. txt_abc123")
    element_type: str = Field(default="caption", description="'caption', 'title', 'subtitle', or 'custom'")
    text: str = Field(default="", max_length=1500, description="Text string to display")
    timeline_start: float = Field(default=0.0, ge=0.0, description="Start time on timeline in seconds")
    duration: float = Field(default=3.0, gt=0.0, description="Duration in seconds")
    track_id: Optional[str] = Field(default="track_txt_1", description="Associated text track ID")
    font_family: str = Field(default="Arial", max_length=64, description="Font family name")
    font_size: int = Field(default=36, ge=8, le=240, description="Font size in pt/px")
    font_weight: str = Field(default="bold", description="'normal', 'bold', '600', '800'")
    italic: bool = Field(default=False, description="Italic text style")
    color: str = Field(default="#FFFFFF", max_length=16, description="Text hex color (e.g. #FFFFFF)")
    opacity: float = Field(default=1.0, ge=0.0, le=1.0, description="Text opacity 0.0-1.0")
    background_color: str = Field(default="#000000", max_length=16, description="Background pill hex color")
    background_opacity: float = Field(default=0.0, ge=0.0, le=1.0, description="Background opacity (0.0 = transparent)")
    outline_color: str = Field(default="#000000", max_length=16, description="Stroke outline hex color")
    outline_width: int = Field(default=2, ge=0, le=20, description="Outline stroke thickness in pixels")
    shadow_color: str = Field(default="#000000", max_length=16, description="Drop shadow color")
    shadow_blur: int = Field(default=4, ge=0, le=50, description="Drop shadow blur radius")
    shadow_x: int = Field(default=2, ge=-50, le=50, description="Horizontal shadow offset")
    shadow_y: int = Field(default=2, ge=-50, le=50, description="Vertical shadow offset")
    alignment: str = Field(default="center", description="Horizontal alignment: 'left', 'center', 'right'")
    vertical_alignment: str = Field(default="bottom", description="Vertical alignment: 'top', 'center', 'bottom'")
    position_x: float = Field(default=0.0, description="Horizontal pixel offset from alignment anchor")
    position_y: float = Field(default=0.0, description="Vertical pixel offset from alignment anchor")
    scale: float = Field(default=1.0, ge=0.1, le=5.0, description="Scale factor")
    rotation: float = Field(default=0.0, ge=-180.0, le=180.0, description="Rotation in degrees")
    max_width: Optional[int] = Field(default=None, ge=50, le=3840, description="Max width for word wrap")
    wrap: bool = Field(default=True, description="Enable word wrapping")
    animation_in: str = Field(default="none", description="'none', 'fade', 'pop', 'slide_up'")
    animation_out: str = Field(default="none", description="'none', 'fade', 'slide_down'")
    style_preset: Optional[str] = Field(default=None, description="Campaign style preset name")
    keyframes: List[EditorKeyframe] = Field(default_factory=list, description="Text animation keyframes")


class EditorProjectModel(BaseModel):
    project_id: str = Field(description="Unique editor project identifier, e.g. edproj_abc123")
    name: str = Field(description="User-defined project display name")
    aspect_ratio: str = Field(default="9:16", description="Target aspect ratio ('9:16', '16:9', '1:1', '4:5')")
    width: int = Field(default=1080, ge=120, le=7680, description="Canvas pixel width")
    height: int = Field(default=1920, ge=120, le=7680, description="Canvas pixel height")
    fps: float = Field(default=30.0, ge=1.0, le=120.0, description="Project frame rate")
    playhead_seconds: float = Field(default=0.0, ge=0.0, description="Current playhead position in seconds")
    selected_clip_id: Optional[str] = Field(default=None, description="Currently selected clip ID")
    media_pool: List[EditorMediaAsset] = Field(default_factory=list, description="Pool of media assets")
    tracks: List[EditorTrack] = Field(default_factory=list, description="Timeline tracks")
    clips: List[EditorClip] = Field(default_factory=list, description="Timeline clip instances")
    text_elements: List[EditorTextElement] = Field(default_factory=list, description="Timed captions and text overlay elements")
    parent_job_id: Optional[str] = Field(default=None, description="Originating AI job if created from a job")
    version: int = Field(default=1, ge=1, description="Optimistic concurrency version counter")
    created_at: str = Field(description="ISO 8601 creation timestamp")
    updated_at: str = Field(description="ISO 8601 update timestamp")


class EditorProjectCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120, description="Project display name")
    aspect_ratio: Optional[str] = Field(default="9:16", description="Target aspect ratio")
    width: Optional[int] = Field(default=None, ge=120, le=7680)
    height: Optional[int] = Field(default=None, ge=120, le=7680)
    fps: Optional[float] = Field(default=30.0, ge=1.0, le=120.0)
    parent_job_id: Optional[str] = Field(default=None)


class EditorProjectUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    aspect_ratio: Optional[str] = None
    width: Optional[int] = Field(default=None, ge=120, le=7680)
    height: Optional[int] = Field(default=None, ge=120, le=7680)
    fps: Optional[float] = Field(default=None, ge=1.0, le=120.0)
    playhead_seconds: Optional[float] = Field(default=None, ge=0.0)
    selected_clip_id: Optional[str] = None
    media_pool: Optional[List[EditorMediaAsset]] = None
    tracks: Optional[List[EditorTrack]] = None
    clips: Optional[List[EditorClip]] = None
    text_elements: Optional[List[EditorTextElement]] = None
    version: Optional[int] = Field(default=None, ge=1)


class EditorImportClipRequest(BaseModel):
    job_id: str = Field(..., min_length=1, description="Source AI job ID")
    clip_id: str = Field(..., min_length=1, description="Source candidate clip ID")
    project_id: Optional[str] = Field(default=None, description="Optional target editor project ID (creates new if omitted)")
    add_to_timeline: bool = Field(default=True, description="Whether to automatically add the imported clip to timeline")
    track_id: Optional[str] = Field(default=None, description="Target track ID if adding to timeline")


class EditorSRTImportRequest(BaseModel):
    srt_content: str = Field(..., max_length=500000, description="SRT formatted subtitle content")
    track_id: Optional[str] = Field(default="track_txt_1", description="Target text track ID")
    offset_seconds: float = Field(default=0.0, ge=0.0, description="Timeline start offset for imported subtitles")
    style_preset: Optional[str] = Field(default="social_bold", description="Campaign style preset to apply")


class EditorGenerateCaptionsRequest(BaseModel):
    job_id: Optional[str] = Field(default=None, description="Optional specific AI job ID (defaults to project's parent_job_id)")
    track_id: Optional[str] = Field(default="track_txt_1", description="Target text track ID")
    style_preset: Optional[str] = Field(default="social_bold", description="Campaign style preset name")


class EditorMediaUploadResponse(BaseModel):
    media_asset: EditorMediaAsset
    message: str
    project: Optional[EditorProjectModel] = Field(default=None, description="Updated project state if project_id was provided")


class EditorProjectListResponse(BaseModel):
    projects: List[EditorProjectModel]
    count: int


# ---------------------------------------------------------------------------
# Phase 13 Multitrack Composition and Final Video Rendering Schemas
# ---------------------------------------------------------------------------

class EditorRenderSettings(BaseModel):
    width: Optional[int] = Field(default=None, ge=120, le=7680, description="Render width in pixels (defaults to project width)")
    height: Optional[int] = Field(default=None, ge=120, le=7680, description="Render height in pixels (defaults to project height)")
    fps: Optional[float] = Field(default=None, ge=1.0, le=120.0, description="Render frame rate (defaults to project fps)")
    encoder: str = Field(default="auto", description="Video encoder preference: 'auto', 'h264_nvenc', or 'libx264'")
    quality: str = Field(default="high", description="Encoding quality profile: 'high', 'balanced', or 'fast'")
    audio_bitrate: str = Field(default="192k", description="AAC audio bitrate: '128k', '192k', or '320k'")
    burn_captions: bool = Field(default=True, description="Whether to burn timed text and captions into the video")


class EditorRenderJobCreateRequest(BaseModel):
    expected_version: int = Field(..., ge=1, description="Expected saved version of the project for concurrency protection")
    settings: Optional[EditorRenderSettings] = Field(default_factory=EditorRenderSettings, description="Render configuration settings")


class EditorRenderJobModel(BaseModel):
    render_id: str = Field(description="Unique render job identifier, e.g. rnd_abc123")
    project_id: str = Field(description="Associated editor project ID")
    project_version: int = Field(description="Project version that was rendered")
    status: str = Field(description="Job status: 'queued', 'validating', 'rendering', 'finalizing', 'completed', 'failed', 'cancelled'")
    stage: str = Field(description="Current processing stage description")
    progress: float = Field(default=0.0, ge=0.0, le=1.0, description="Progress fraction 0.0 to 1.0")
    error_code: Optional[str] = Field(default=None, description="Stable error code if failed")
    error_message: Optional[str] = Field(default=None, description="Actionable error description")
    error_action: Optional[str] = Field(default=None, description="Recommended remediation action")
    encoder_used: Optional[str] = Field(default=None, description="Actual video encoder utilized ('h264_nvenc' or 'libx264')")
    output_path: Optional[str] = Field(default=None, description="Internal path to finalized MP4 file")
    file_size_bytes: int = Field(default=0, ge=0, description="Final output MP4 file size in bytes")
    duration_seconds: float = Field(default=0.0, ge=0.0, description="Final rendered video duration in seconds")
    width: int = Field(default=1080, ge=120, le=7680, description="Rendered width in pixels")
    height: int = Field(default=1920, ge=120, le=7680, description="Rendered height in pixels")
    fps: float = Field(default=30.0, ge=1.0, le=120.0, description="Rendered frame rate")
    download_url: Optional[str] = Field(default=None, description="Secure relative endpoint to stream or download completed MP4")
    created_at: str = Field(description="ISO 8601 creation timestamp")
    updated_at: str = Field(description="ISO 8601 update timestamp")


class EditorRenderJobListResponse(BaseModel):
    renders: List[EditorRenderJobModel]
    count: int


class EditorRenderCancelResponse(BaseModel):
    success: bool
    render_id: str
    message: str
