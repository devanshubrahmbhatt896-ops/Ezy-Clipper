import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from app.config import settings


class MediaValidationError(Exception):
    def __init__(self, code: str, message: str, action: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.action = action


def sanitize_filename(filename: str) -> str:
    """Safely sanitize an incoming filename, stripping traversal and unsafe characters."""
    # Strip any directory path components
    base_name = Path(filename).name
    # Remove null bytes and control chars
    cleaned = base_name.replace("\x00", "").strip()
    # Replace whitespace and unsafe characters with underscores
    cleaned = re.sub(r"[^\w\.\-]", "_", cleaned)
    # Collapse consecutive dots or underscores
    cleaned = re.sub(r"\.{2,}", ".", cleaned)
    cleaned = re.sub(r"_{2,}", "_", cleaned)
    if not cleaned or cleaned.startswith("."):
        return "source_video.mp4"
    return cleaned


def parse_fps(r_frame_rate: str) -> float:
    """Parse FFprobe r_frame_rate like '30000/1001' or '30/1' safely."""
    try:
        if "/" in r_frame_rate:
            num, den = r_frame_rate.split("/", 1)
            den_val = float(den)
            if den_val == 0:
                return 0.0
            return round(float(num) / den_val, 2)
        return round(float(r_frame_rate), 2)
    except (ValueError, ZeroDivisionError):
        return 0.0


def probe_video(file_path: Path) -> Dict[str, Any]:
    """Validate video file with FFprobe and extract stream metadata."""
    if not isinstance(file_path, Path):
        file_path = Path(file_path)

    if file_path.is_dir():
        raise MediaValidationError(
            "INVALID_MEDIA_PATH",
            f"Expected media file path, but received directory: '{file_path}'.",
            "Provide a path to a regular video file, not a directory."
        )

    if not file_path.exists():
        raise MediaValidationError(
            "FILE_NOT_FOUND",
            f"Uploaded file could not be found on disk: '{file_path}'.",
            "Please try uploading the file again."
        )

    if not file_path.is_file():
        raise MediaValidationError(
            "INVALID_MEDIA_PATH",
            f"Expected regular file, but received special filesystem node: '{file_path}'.",
            "Provide a valid regular video file."
        )

    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        raise MediaValidationError(
            "DEPENDENCY_MISSING",
            "FFprobe is not installed or not available in the system PATH.",
            "Install FFprobe and ensure it is in the system PATH."
        )

    # Build safe argument array
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-show_entries", "format=duration,format_name:stream=index,codec_type,codec_name,width,height,r_frame_rate,duration",
        "-of", "json",
        str(file_path.resolve()),
    ]

    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=settings.FFPROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise MediaValidationError(
            "VALIDATION_TIMEOUT",
            "Media inspection timed out while probing video streams.",
            "The file may be corrupted or unusually complex."
        )
    except OSError as err:
        raise MediaValidationError(
            "EXECUTION_ERROR",
            f"Failed to execute FFprobe: {err}",
            "Check system permissions and FFprobe installation."
        )

    if result.returncode != 0:
        err_msg = result.stderr.strip() or "FFprobe returned a non-zero exit code"
        raise MediaValidationError(
            "UNSUPPORTED_MEDIA",
            "This file does not contain a supported video stream or is corrupted.",
            "Try uploading an MP4, MOV, or WebM file."
        )

    try:
        probe_data = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise MediaValidationError(
            "MALFORMED_METADATA",
            "Unable to parse media metadata from FFprobe.",
            "Verify the file is not corrupted."
        )

    streams = probe_data.get("streams", [])
    format_info = probe_data.get("format", {})

    # 1. Identify video stream
    video_stream = None
    for s in streams:
        if s.get("codec_type") == "video":
            # Verify stream has nonzero dimensions
            w = int(s.get("width") or 0)
            h = int(s.get("height") or 0)
            if w > 0 and h > 0:
                video_stream = s
                break

    if not video_stream:
        raise MediaValidationError(
            "NO_VIDEO_STREAM",
            "This file does not contain a usable video stream.",
            "Ensure the file is a video with visual frames, not an audio-only file."
        )

    # 2. Extract Duration
    duration = 0.0
    if "duration" in format_info and format_info["duration"] is not None:
        try:
            duration = float(format_info["duration"])
        except ValueError:
            pass

    if duration <= 0 and "duration" in video_stream and video_stream["duration"] is not None:
        try:
            duration = float(video_stream["duration"])
        except ValueError:
            pass

    if duration < settings.MIN_VIDEO_DURATION_SECONDS:
        raise MediaValidationError(
            "VIDEO_TOO_SHORT",
            f"Video duration ({duration:.2f}s) is too short. Minimum duration is {settings.MIN_VIDEO_DURATION_SECONDS}s.",
            "Upload a video longer than 1 second."
        )

    if duration > settings.MAX_VIDEO_DURATION_SECONDS:
        raise MediaValidationError(
            "DURATION_EXCEEDED",
            f"Video duration ({duration:.1f}s) exceeds the maximum allowed limit of {settings.MAX_VIDEO_DURATION_SECONDS} seconds.",
            "Please upload a video under 2 hours in length."
        )

    # 3. Identify audio stream
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    has_audio = audio_stream is not None
    audio_codec = audio_stream.get("codec_name") if audio_stream else None

    # 4. Extract dimensions & fps
    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    fps = parse_fps(video_stream.get("r_frame_rate", "0/1"))
    video_codec = video_stream.get("codec_name", "unknown")

    return {
        "duration_seconds": round(duration, 2),
        "width": width,
        "height": height,
        "fps": fps,
        "video_codec": video_codec,
        "has_video": True,
        "has_audio": has_audio,
        "audio_codec": audio_codec,
    }


def compute_source_identity(file_path: Path) -> str:
    """
    Generate a deterministic source identity token based on file size and high-resolution modification time.
    Format: '<size_bytes>_<mtime_ns>'
    Returns empty string if file does not exist or stat fails.

    Trade-off note:
    Computing a cryptographic hash (e.g. SHA-256) on multi-gigabyte video files requires tens of seconds of disk I/O
    on every cache validation. In contrast, size + high-resolution nanosecond modification time via os.stat
    is instantaneous (<0.1 ms), non-blocking, and reliably changes whenever a source file is replaced, overwritten,
    or re-encoded.
    """
    try:
        p = Path(file_path).resolve()
        st = p.stat()
        mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))
        return f"{st.st_size}_{mtime_ns}"
    except Exception:
        return ""
