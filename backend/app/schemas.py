from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = Field(description="Health status of the system: ok or degraded")
    ffmpeg_available: bool = Field(description="Indicates whether FFmpeg executable is available and functional")
    ffprobe_available: bool = Field(description="Indicates whether FFprobe executable is available and functional")
    storage_writable: bool = Field(description="Indicates whether data storage directory is writable")
    transcription_model: str = Field(default="small", description="Configured default local transcription model")


class VideoMetadata(BaseModel):
    duration_seconds: float = Field(description="Total video duration in seconds")
    width: int = Field(description="Video width in pixels")
    height: int = Field(description="Video height in pixels")
    fps: float = Field(description="Frames per second")
    video_codec: str = Field(description="Video stream codec name")
    has_video: bool = Field(default=True, description="Indicates presence of valid video stream")
    has_audio: bool = Field(default=False, description="Indicates presence of audio stream")
    audio_codec: Optional[str] = Field(default=None, description="Audio stream codec name if audio is present")


class TranscriptSegment(BaseModel):
    id: int = Field(description="Sequential segment index")
    start: float = Field(description="Segment start time in seconds")
    end: float = Field(description="Segment end time in seconds")
    text: str = Field(description="Recognized spoken text")
    avg_logprob: Optional[float] = Field(default=None, description="Average log probability (confidence metric)")
    no_speech_prob: Optional[float] = Field(default=None, description="Probability that segment contains no speech")


class TranscriptSummary(BaseModel):
    has_transcript: bool = Field(default=True, description="Indicates if transcript has been generated")
    language: str = Field(description="Detected language code, e.g. 'en'")
    language_probability: float = Field(description="Confidence of detected language")
    segment_count: int = Field(description="Number of speech segments recognized")


class TranscriptResponse(BaseModel):
    job_id: str = Field(description="Associated job ID")
    language: str = Field(description="Detected speech language code")
    language_probability: float = Field(description="Language detection confidence")
    duration: float = Field(description="Audio duration in seconds")
    model: str = Field(description="Whisper model name used")
    segments: List[TranscriptSegment] = Field(description="Timestamped speech segments")
    created_at: str = Field(description="ISO 8601 generation timestamp")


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
    cancellation_reason: Optional[str] = Field(default=None, description="Cancellation reason if cancelled")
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


class ClipsListResponse(BaseModel):
    job_id: str = Field(description="Associated job ID")
    clips: List[RenderedClipItem] = Field(description="List of exportable candidate clips")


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
    supported_modes: List[str]
    recommended_mode: str
    active_device: str
    active_compute_type: str
    details: str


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


