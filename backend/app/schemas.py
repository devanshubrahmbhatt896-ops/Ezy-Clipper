from typing import Optional, List, Union, Dict, Any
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


class JobFromUrlRequest(BaseModel):
    url: str = Field(description="Direct video URL to import (HTTP or HTTPS)")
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
    durations: List[int] = Field(description="Target durations covered")
    top_score: Optional[float] = Field(default=None, description="Highest candidate heuristic score")
    instructions_applied: bool = Field(default=False, description="Whether natural-language instructions were applied")


class CandidatesResponse(BaseModel):
    job_id: str = Field(description="Associated job ID")
    source_duration: float = Field(description="Total video duration in seconds")
    aspect_ratio: str = Field(description="Target aspect ratio")
    candidates: List[CandidateClip] = Field(description="Ranked candidate clips")
    instructions_summary: Optional[dict] = Field(default=None, description="Summary of interpreted instructions and preferences")
    created_at: str = Field(description="ISO 8601 generation timestamp")


class JobStatusResponse(BaseModel):
    job_id: str = Field(description="Unique identifier for the job")
    status: str = Field(description="Current status: queued, validating, downloading, transcribing, selecting, completed, failed, cancelled")
    stage: str = Field(description="Current human-readable processing stage")
    progress: Optional[float] = Field(default=None, description="Measured progress percentage (0.0 to 1.0) or null")
    message: str = Field(description="Status description")
    original_filename: str = Field(description="Display filename of the uploaded video")
    durations: List[int] = Field(description="Selected clip durations")
    aspect_ratio: str = Field(description="Target aspect ratio")
    caption_style: str = Field(description="Selected subtitle/caption preset")
    instructions: Optional[str] = Field(default=None, description="User instruction prompt")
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
    is_rendered: bool = Field(default=False, description="Whether the clip has already been rendered on disk")


class ClipsListResponse(BaseModel):
    job_id: str = Field(description="Associated job ID")
    clips: List[RenderedClipItem] = Field(description="List of exportable candidate clips")


class YouTubeInspectRequest(BaseModel):
    url: str = Field(description="YouTube video URL or video ID to inspect")
    api_key: Optional[str] = Field(default=None, description="Optional YouTube Data API v3 key")


class YouTubeMetadataResponse(BaseModel):
    is_youtube: bool = Field(description="Whether the URL belongs to YouTube")
    video_id: Optional[str] = Field(default=None, description="11-character YouTube video ID")
    canonical_url: Optional[str] = Field(default=None, description="Canonical watch URL")
    has_metadata: bool = Field(default=False, description="Whether public metadata was successfully fetched")
    title: Optional[str] = Field(default=None, description="Video title")
    author_name: Optional[str] = Field(default=None, description="Video author / channel name")
    author_url: Optional[str] = Field(default=None, description="Channel URL")
    thumbnail_url: Optional[str] = Field(default=None, description="Video thumbnail image URL")
    duration_seconds: Optional[float] = Field(default=None, description="Video duration in seconds if available")
    metadata_source: str = Field(default="none", description="Metadata source: data_api_v3, oembed, or none")
    media_access_permitted: bool = Field(default=False, description="Whether raw media download is permitted by official YouTube APIs")
    media_access_message: str = Field(description="Explanation of YouTube API and ToS media download restrictions")
    supported_action: str = Field(default="authorized_upload", description="Actionable supported workflow recommendation")
    guidance: str = Field(description="User guidance on how to process this video via authorized file upload")
    error: Optional[str] = Field(default=None, description="Error detail if metadata lookup was unsuccessful")

