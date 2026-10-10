import logging
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any, Callable, Dict, Optional

from app.config import settings
from app.ingestion.base import (
    BaseMediaIngestionAdapter,
    IngestionError,
    IngestionMetadata,
    IngestResult,
    check_cancellation,
    check_disk_space,
)
from app.media import MediaValidationError, probe_video, sanitize_filename
from app.youtube import extract_youtube_video_id, is_youtube_url

logger = logging.getLogger("clipper.ingestion.youtube")


def _map_ytdlp_error_to_ingestion_error(exc: Exception) -> IngestionError:
    """Map yt-dlp exception strings to structured IngestionError codes and actions."""
    msg = str(exc)
    lower = msg.lower()

    if any(k in lower for k in ("bot", "429", "too many requests", "rate limit")):
        return IngestionError(
            "RATE_LIMITED",
            "YouTube temporarily rate-limited access or requested a bot verification check.",
            "Wait a few moments before trying again, or download the master video directly from YouTube Studio and use the File Upload tab.",
        )

    if any(k in lower for k in ("private video", "sign in", "confirm your age", "members-only", "login")):
        return IngestionError(
            "ACCESS_RESTRICTED",
            "This YouTube video is private, age-restricted, or requires account authentication.",
            "Download the original video file directly from YouTube Studio and upload it using the File Upload tab.",
        )

    if any(k in lower for k in ("drm", "protected content", "encrypted")):
        return IngestionError(
            "DRM_PROTECTED",
            "This video is protected by Digital Rights Management (DRM) and cannot be downloaded.",
            "Upload the original unprotected video file directly using the File Upload tab.",
        )

    if any(k in lower for k in ("unavailable", "does not exist", "404", "not found", "removed")):
        return IngestionError(
            "SOURCE_NOT_FOUND",
            "YouTube video was not found, is unavailable, or was removed.",
            "Check the URL and ensure the video is publicly accessible.",
        )

    if "filesize" in lower or "too large" in lower:
        return IngestionError(
            "FILE_TOO_LARGE",
            f"Remote YouTube video exceeds maximum limit of {settings.MAX_UPLOAD_MB} MB.",
            f"Choose a video smaller than {settings.MAX_UPLOAD_MB} MB.",
        )

    return IngestionError(
        "DOWNLOAD_FAILED",
        f"Could not acquire media from YouTube: {msg.strip()}",
        "Verify the URL points to a public video, or upload the original video file directly.",
    )


class YouTubeIngestionAdapter(BaseMediaIngestionAdapter):
    """
    Adapter for acquiring eligible public YouTube video media via yt-dlp.
    Enforces format constraints (MP4 with audio), disk space limits, cancellation,
    timeouts, and FFprobe validation.
    """

    @property
    def name(self) -> str:
        return "youtube"

    def can_handle(self, source: str) -> bool:
        """Return True if source is a recognized YouTube URL format."""
        if not source or not isinstance(source, str):
            return False
        clean = source.strip()
        if not is_youtube_url(clean):
            return False
        # Ensure a candidate video ID can be parsed
        return extract_youtube_video_id(clean) is not None

    def probe_metadata(self, source: str) -> IngestionMetadata:
        """
        Validate URL syntax and probe video metadata without downloading full audiovisual media.
        """
        if not getattr(settings, "ENABLE_YOUTUBE_MEDIA_INGESTION", True):
            raise IngestionError(
                "UNSUPPORTED_PLATFORM",
                "Direct media ingestion from YouTube is currently disabled in system configuration.",
                "Download the source file from YouTube Studio and upload it via the File Upload tab.",
            )

        video_id = extract_youtube_video_id(source)
        if not video_id:
            raise IngestionError(
                "INVALID_YOUTUBE_URL",
                "Could not extract a valid 11-character YouTube video ID.",
                "Provide a standard YouTube watch, Shorts, or youtu.be URL.",
            )

        try:
            import yt_dlp

            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "skip_download": True,
                "socket_timeout": getattr(settings, "YOUTUBE_METADATA_TIMEOUT_SECONDS", 10),
            }

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(source, download=False)
                if not info:
                    raise IngestionError(
                        "SOURCE_NOT_FOUND",
                        "YouTube video metadata could not be retrieved.",
                        "Check that the video is public and accessible.",
                    )

                title = info.get("title")
                raw_duration = info.get("duration")
                duration = float(raw_duration) if raw_duration is not None else None

                if duration is not None and duration > settings.MAX_VIDEO_DURATION_SECONDS:
                    raise IngestionError(
                        "VIDEO_TOO_LONG",
                        f"Video duration ({duration:.0f}s) exceeds maximum allowed duration of {settings.MAX_VIDEO_DURATION_SECONDS}s.",
                        "Choose a shorter video (under 2 hours).",
                    )

                return IngestionMetadata(
                    source_url=source,
                    title=title,
                    duration_sec=duration,
                    expected_size_bytes=info.get("filesize") or info.get("filesize_approx"),
                    mime_type="video/mp4",
                    extra={
                        "video_id": video_id,
                        "uploader": info.get("uploader"),
                        "channel": info.get("channel"),
                        "thumbnail": info.get("thumbnail"),
                    },
                )
        except IngestionError:
            raise
        except Exception as exc:
            raise _map_ytdlp_error_to_ingestion_error(exc)

    def ingest(
        self,
        source: str,
        destination_dir: Path,
        progress_cb: Optional[Callable[[float, int, int], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        job_id: Optional[str] = None,
    ) -> IngestResult:
        """
        Download media from YouTube safely to destination_dir and validate with FFprobe.
        """
        check_cancellation(cancel_event)
        check_disk_space(destination_dir, min_free_mb=getattr(settings, "INGESTION_MIN_DISK_FREE_MB", 2048))

        if not getattr(settings, "ENABLE_YOUTUBE_MEDIA_INGESTION", True):
            raise IngestionError(
                "UNSUPPORTED_PLATFORM",
                "Direct media ingestion from YouTube is currently disabled in system configuration.",
                "Download the source file from YouTube Studio and upload it via the File Upload tab.",
            )

        video_id = extract_youtube_video_id(source)
        if not video_id:
            raise IngestionError(
                "INVALID_YOUTUBE_URL",
                "Could not extract a valid 11-character YouTube video ID.",
                "Provide a standard YouTube watch, Shorts, or youtu.be URL.",
            )

        destination_dir.mkdir(parents=True, exist_ok=True)
        out_tmpl = str(destination_dir / f"yt_raw_{video_id}_%(id)s.%(ext)s")

        def progress_hook(d: Dict[str, Any]) -> None:
            check_cancellation(cancel_event)
            status = d.get("status")
            if status == "downloading":
                downloaded = d.get("downloaded_bytes", 0)
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if downloaded > settings.MAX_UPLOAD_BYTES:
                    raise IngestionError(
                        "FILE_TOO_LARGE",
                        f"Downloaded stream exceeded maximum limit of {settings.MAX_UPLOAD_MB} MB.",
                        f"Choose a video smaller than {settings.MAX_UPLOAD_MB} MB.",
                    )
                if progress_cb and total > 0:
                    pct = min(100.0, max(0.0, (downloaded / total) * 100.0))
                    progress_cb(pct, downloaded, total)
            elif status == "finished":
                if progress_cb:
                    total = d.get("total_bytes") or d.get("downloaded_bytes") or 0
                    progress_cb(100.0, total, total)

        ffmpeg_bin = shutil.which("ffmpeg")
        timeout_sec = getattr(settings, "INGESTION_OVERALL_TIMEOUT_SECONDS", 300)

        ydl_opts: Dict[str, Any] = {
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "merge_output_format": "mp4",
            "outtmpl": out_tmpl,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": getattr(settings, "URL_IMPORT_TIMEOUT_SECONDS", 30),
            "progress_hooks": [progress_hook],
            "max_filesize": settings.MAX_UPLOAD_BYTES,
        }
        if ffmpeg_bin:
            ydl_opts["ffmpeg_location"] = str(Path(ffmpeg_bin).parent)

        try:
            import yt_dlp

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([source])
        except IngestionError:
            self._cleanup_temp_files(destination_dir, video_id)
            raise
        except Exception as exc:
            self._cleanup_temp_files(destination_dir, video_id)
            raise _map_ytdlp_error_to_ingestion_error(exc)

        # Locate downloaded output file
        candidates = list(destination_dir.glob(f"yt_raw_{video_id}_*.mp4"))
        if not candidates:
            # Fallback to any recently created MP4 in destination_dir
            candidates = list(destination_dir.glob("*.mp4"))

        if not candidates:
            self._cleanup_temp_files(destination_dir, video_id)
            raise IngestionError(
                "FILE_NOT_FOUND",
                "Target media file could not be found after YouTube download completed.",
                "Try submitting the video again or upload the local master file.",
            )

        downloaded_file = candidates[0]

        # Validate with FFprobe
        try:
            metadata = probe_video(downloaded_file)
        except MediaValidationError as mve:
            downloaded_file.unlink(missing_ok=True)
            self._cleanup_temp_files(destination_dir, video_id)
            raise IngestionError(
                "CORRUPTED_MEDIA",
                f"Downloaded media failed FFprobe validation: {mve.message}",
                "Upload the original master file directly.",
            )
        except Exception as exc:
            downloaded_file.unlink(missing_ok=True)
            self._cleanup_temp_files(destination_dir, video_id)
            raise IngestionError(
                "VALIDATION_ERROR",
                f"Validation error: {exc}",
                "Try again or upload the original file.",
            )

        # Enforce audio stream presence
        if not metadata.get("has_audio"):
            downloaded_file.unlink(missing_ok=True)
            self._cleanup_temp_files(destination_dir, video_id)
            raise IngestionError(
                "NO_AUDIO_TRACK",
                "Downloaded YouTube video does not contain an audio track to transcribe.",
                "Ensure the video has spoken audio.",
            )

        # Enforce duration constraints
        duration = float(metadata.get("duration_seconds", 0.0))
        if duration > settings.MAX_VIDEO_DURATION_SECONDS:
            downloaded_file.unlink(missing_ok=True)
            self._cleanup_temp_files(destination_dir, video_id)
            raise IngestionError(
                "VIDEO_TOO_LONG",
                f"Video duration ({duration:.1f}s) exceeds maximum allowed limit of {settings.MAX_VIDEO_DURATION_SECONDS}s.",
                "Choose a shorter video under 2 hours.",
            )
        if duration < settings.MIN_VIDEO_DURATION_SECONDS:
            downloaded_file.unlink(missing_ok=True)
            self._cleanup_temp_files(destination_dir, video_id)
            raise IngestionError(
                "VIDEO_TOO_SHORT",
                f"Video duration ({duration:.1f}s) is too short (minimum {settings.MIN_VIDEO_DURATION_SECONDS}s).",
                "Choose a longer video.",
            )

        # Rename to clean standardized filename
        safe_filename = f"youtube_{video_id}.mp4"
        final_path = destination_dir / safe_filename
        if downloaded_file != final_path:
            if final_path.exists():
                final_path.unlink(missing_ok=True)
            downloaded_file.rename(final_path)

        file_size = final_path.stat().st_size

        return IngestResult(
            local_path=final_path,
            safe_filename=safe_filename,
            file_size_bytes=file_size,
            duration_sec=duration,
            mime_type="video/mp4",
            source_url=source,
            cleanup_needed=True,
        )

    def _cleanup_temp_files(self, destination_dir: Path, video_id: str) -> None:
        """Safely remove leftover partial or temporary files for a failed download."""
        try:
            for pattern in (f"*{video_id}*", "*.part", "*.ytdl", "*.temp"):
                for p in destination_dir.glob(pattern):
                    if p.is_file():
                        p.unlink(missing_ok=True)
        except Exception:
            pass
