import logging
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any, Callable, Dict, Optional

from app.config import get_max_download_bytes, get_max_download_mb, settings
from app.ingestion.base import (
    BaseMediaIngestionAdapter,
    IngestionError,
    IngestionMetadata,
    IngestResult,
    check_cancellation,
    check_disk_space,
    check_runtime_free_space,
)
from app.media import MediaValidationError, probe_video, sanitize_filename
from app.youtube import extract_youtube_video_id, is_youtube_url

logger = logging.getLogger("ezy_clipper.ingestion.youtube")


def estimate_ytdlp_filesize(info: Any) -> Optional[int]:
    """Estimate video size in bytes from yt-dlp metadata."""
    if not isinstance(info, dict):
        return None

    # Direct filesize or approximate filesize
    sz = info.get("filesize") or info.get("filesize_approx")
    if sz and isinstance(sz, (int, float)) and sz > 0:
        return int(sz)

    # If requested_formats (bestvideo + bestaudio) present
    req_formats = info.get("requested_formats")
    if req_formats and isinstance(req_formats, list):
        total = 0
        has_size = False
        for f in req_formats:
            if isinstance(f, dict):
                f_sz = f.get("filesize") or f.get("filesize_approx")
                if f_sz and isinstance(f_sz, (int, float)) and f_sz > 0:
                    total += int(f_sz)
                    has_size = True
                elif f.get("tbr") and info.get("duration"):
                    try:
                        total += int((float(f["tbr"]) * 1000 / 8) * float(info["duration"]))
                        has_size = True
                    except (ValueError, TypeError):
                        pass
        if has_size and total > 0:
            return total

    # Fallback to duration and total bitrate (tbr in kbps)
    duration = info.get("duration")
    tbr = info.get("tbr")
    if duration and tbr:
        try:
            return int((float(tbr) * 1000 / 8) * float(duration))
        except (ValueError, TypeError):
            pass

    return None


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
        max_mb = get_max_download_mb()
        return IngestionError(
            "FILE_TOO_LARGE",
            f"Remote YouTube video exceeds maximum limit of {max_mb} MB.",
            f"Choose a video smaller than {max_mb} MB.",
        )

    return IngestionError(
        "DOWNLOAD_FAILED",
        f"Could not acquire media from YouTube: {msg.strip()}",
        "Verify the URL points to a public video, or upload the original video file directly.",
    )


class YtDlpCaptureLogger:
    """Capture yt-dlp internal messages, warnings, and errors for diagnostics."""

    def __init__(self):
        self.messages: list[str] = []
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def debug(self, msg: str) -> None:
        self.messages.append(str(msg))

    def info(self, msg: str) -> None:
        self.messages.append(str(msg))

    def warning(self, msg: str) -> None:
        self.warnings.append(str(msg))
        self.messages.append(str(msg))

    def error(self, msg: str) -> None:
        self.errors.append(str(msg))
        self.messages.append(str(msg))

    def get_all_logs(self) -> str:
        return "\n".join(self.messages)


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

                max_bytes = get_max_download_bytes()
                max_mb = get_max_download_mb()
                est_size = estimate_ytdlp_filesize(info)
                if max_bytes is not None and est_size is not None and est_size > max_bytes:
                    est_str = f"{est_size / (1024 * 1024):.1f} MB" if est_size >= 1024 * 1024 else f"{est_size / (1024 * 1024):.2f} MB"
                    raise IngestionError(
                        "FILE_TOO_LARGE",
                        f"Estimated video size ({est_str}) exceeds maximum limit of {max_mb} MB.",
                        f"Choose a video smaller than {max_mb} MB.",
                    )

                return IngestionMetadata(
                    source_url=source,
                    title=title,
                    duration_sec=duration,
                    expected_size_bytes=est_size,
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
        Download media from YouTube safely using yt-dlp API, persist to centralized
        Downloads storage, create a safe job workspace copy, and validate with FFprobe.
        """
        check_cancellation(cancel_event)
        check_disk_space(destination_dir, min_free_mb=getattr(settings, "INGESTION_MIN_DISK_FREE_MB", 250))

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

        # Ensure both destination workspace and centralized downloads directory exist
        destination_dir = destination_dir.resolve()
        destination_dir.mkdir(parents=True, exist_ok=True)
        target_dir = settings.DOWNLOADS_DIR.resolve()
        target_dir.mkdir(parents=True, exist_ok=True)

        logger.info(
            "YouTube ingestion starting: video_id=%s, target_dir=%s (is_dir=%s), workspace=%s",
            video_id,
            target_dir,
            target_dir.is_dir(),
            destination_dir,
        )

        # Expected output filename and template in centralized target directory
        out_tmpl = str(target_dir / f"youtube_{video_id}.%(ext)s")
        max_bytes = get_max_download_bytes()
        max_mb = get_max_download_mb()
        last_disk_check_bytes = 0

        def progress_hook(d: Dict[str, Any]) -> None:
            nonlocal last_disk_check_bytes
            check_cancellation(cancel_event)
            status = d.get("status")
            if status == "downloading":
                downloaded = d.get("downloaded_bytes", 0)
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if max_bytes is not None:
                    if total > 0 and total > max_bytes:
                        total_str = f"{total / (1024 * 1024):.1f} MB" if total >= 1024 * 1024 else f"{total / (1024 * 1024):.2f} MB"
                        raise IngestionError(
                            "FILE_TOO_LARGE",
                            f"Remote video size ({total_str}) exceeds maximum limit of {max_mb} MB.",
                            f"Choose a video smaller than {max_mb} MB.",
                        )
                    if downloaded > max_bytes:
                        dl_str = f"{downloaded / (1024 * 1024):.1f} MB" if downloaded >= 1024 * 1024 else f"{downloaded / (1024 * 1024):.2f} MB"
                        raise IngestionError(
                            "FILE_TOO_LARGE",
                            f"Downloaded stream ({dl_str}) exceeded maximum limit of {max_mb} MB.",
                            f"Choose a video smaller than {max_mb} MB.",
                        )

                # Periodic runtime disk space check every ~32 MB
                if downloaded - last_disk_check_bytes > (32 * 1024 * 1024):
                    last_disk_check_bytes = downloaded
                    check_runtime_free_space(target_dir)

                if progress_cb and total > 0:
                    pct = min(100.0, max(0.0, (downloaded / total) * 100.0))
                    progress_cb(pct, downloaded, total)
            elif status == "finished":
                downloaded = d.get("downloaded_bytes", 0)
                if max_bytes is not None and downloaded > max_bytes:
                    dl_str = f"{downloaded / (1024 * 1024):.1f} MB" if downloaded >= 1024 * 1024 else f"{downloaded / (1024 * 1024):.2f} MB"
                    raise IngestionError(
                        "FILE_TOO_LARGE",
                        f"Downloaded stream ({dl_str}) exceeded maximum limit of {max_mb} MB.",
                        f"Choose a video smaller than {max_mb} MB.",
                    )
                if progress_cb:
                    total = d.get("total_bytes") or downloaded or 0
                    progress_cb(100.0, total, total)

        captured_paths: list[str] = []

        def post_hook(d: Dict[str, Any]) -> None:
            check_cancellation(cancel_event)
            fp = d.get("filepath") or (d.get("info_dict") or {}).get("filepath")
            if fp and not Path(fp).is_dir():
                captured_paths.append(str(fp))

        capture_logger = YtDlpCaptureLogger()
        ffmpeg_bin = shutil.which("ffmpeg")
        # Format selector: Prioritize 1080p MP4 to avoid oversized 4K/8K stream downloads
        ydl_opts: Dict[str, Any] = {
            "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/bestvideo+bestaudio/best",
            "merge_output_format": "mp4",
            "outtmpl": out_tmpl,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": getattr(settings, "URL_IMPORT_TIMEOUT_SECONDS", 30),
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [post_hook],
            "logger": capture_logger,
        }
        if max_bytes is not None:
            ydl_opts["max_filesize"] = max_bytes
        if ffmpeg_bin:
            ydl_opts["ffmpeg_location"] = str(Path(ffmpeg_bin).parent)

        try:
            import yt_dlp

            info = None
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([source])
                try:
                    info = ydl.extract_info(source, download=False)
                except Exception:
                    info = None
        except IngestionError:
            self._cleanup_temp_files(target_dir, video_id)
            if destination_dir.resolve() != target_dir.resolve():
                self._cleanup_temp_files(destination_dir, video_id)
            raise
        except Exception as exc:
            self._cleanup_temp_files(target_dir, video_id)
            if destination_dir.resolve() != target_dir.resolve():
                self._cleanup_temp_files(destination_dir, video_id)
            raise _map_ytdlp_error_to_ingestion_error(exc)

        # Check if yt-dlp aborted internally due to max-filesize constraint (if configured)
        if max_bytes is not None:
            for msg in capture_logger.messages:
                if "larger than max-filesize" in msg.lower():
                    self._cleanup_temp_files(target_dir, video_id)
                    if destination_dir.resolve() != target_dir.resolve():
                        self._cleanup_temp_files(destination_dir, video_id)
                    raise IngestionError(
                        "FILE_TOO_LARGE",
                        f"Remote video stream exceeded maximum allowed limit of {max_mb} MB.",
                        f"Choose a shorter video or one smaller than {max_mb} MB.",
                    )

        # Locate downloaded output file via yt-dlp API and fallback searches
        candidate_paths: list[Path] = []

        # 1. Postprocessor hook captured paths
        for p_str in captured_paths:
            if p_str:
                p = Path(p_str).resolve()
                if not p.is_dir() and p.exists() and p.is_file() and p.stat().st_size > 0:
                    candidate_paths.append(p)

        # 2. requested_downloads or root filename from yt-dlp info dict
        if isinstance(info, dict):
            for item in (info.get("requested_downloads") or []):
                if isinstance(item, dict):
                    for key in ("filepath", "_filename"):
                        fp = item.get(key)
                        if fp:
                            p = Path(fp).resolve()
                            if not p.is_dir() and p.exists() and p.is_file() and p.stat().st_size > 0:
                                candidate_paths.append(p)
            for key in ("_filename", "filepath"):
                fp = info.get(key)
                if fp:
                    p = Path(fp).resolve()
                    if not p.is_dir() and p.exists() and p.is_file() and p.stat().st_size > 0:
                        candidate_paths.append(p)

            # 3. prepare_filename
            try:
                prep = ydl.prepare_filename(info)
                if prep:
                    p = Path(prep).resolve()
                    if not p.is_dir() and p.exists() and p.is_file() and p.stat().st_size > 0:
                        candidate_paths.append(p)
            except Exception:
                pass

        # 4. Target directory scans for video extensions (files only, never dirs!)
        for ext in (".mp4", ".webm", ".mkv", ".mov"):
            for p in target_dir.glob(f"youtube_{video_id}{ext}"):
                if p.is_file() and not p.is_dir() and p.stat().st_size > 0:
                    candidate_paths.append(p.resolve())
            for p in target_dir.glob(f"*{video_id}*{ext}"):
                if p.is_file() and not p.is_dir() and p.stat().st_size > 0:
                    candidate_paths.append(p.resolve())

        # 5. Destination directory scans if different
        if destination_dir.resolve() != target_dir.resolve():
            for ext in (".mp4", ".webm", ".mkv", ".mov"):
                for p in destination_dir.glob(f"youtube_{video_id}{ext}"):
                    if p.is_file() and not p.is_dir() and p.stat().st_size > 0:
                        candidate_paths.append(p.resolve())
                for p in destination_dir.glob(f"yt_raw_{video_id}_*{ext}"):
                    if p.is_file() and not p.is_dir() and p.stat().st_size > 0:
                        candidate_paths.append(p.resolve())
                for p in destination_dir.glob(f"*{video_id}*{ext}"):
                    if p.is_file() and not p.is_dir() and p.stat().st_size > 0:
                        candidate_paths.append(p.resolve())

        # Find first existing, non-empty regular file
        downloaded_file: Optional[Path] = None
        seen = set()
        for cand in candidate_paths:
            cp = cand.resolve()
            if cp not in seen and cp.exists() and cp.is_file() and not cp.is_dir() and cp.stat().st_size > 0:
                downloaded_file = cp
                break
            seen.add(cp)

        if not downloaded_file:
            self._cleanup_temp_files(target_dir, video_id)
            if destination_dir.resolve() != target_dir.resolve():
                self._cleanup_temp_files(destination_dir, video_id)
            expected_file = target_dir / f"youtube_{video_id}.mp4"
            last_err = capture_logger.errors[-1] if capture_logger.errors else None
            err_msg = f"yt-dlp error: {last_err}" if last_err else f"Expected media file '{expected_file}' was not created."
            logger.error(
                "Target media file could not be found for video_id %s in directory %s. Expected: %s. Candidates checked: %s. yt-dlp logs: %s",
                video_id,
                target_dir,
                expected_file,
                candidate_paths,
                capture_logger.messages[-10:] if capture_logger.messages else [],
            )
            raise IngestionError(
                "FILE_NOT_FOUND",
                f"Target media file could not be found after YouTube download completed: {err_msg}",
                "Try submitting the video again or upload the local master file.",
            )

        if downloaded_file.is_dir():
            raise IngestionError(
                "INVALID_MEDIA_PATH",
                f"Downloader reported directory path '{downloaded_file}' instead of a video file.",
                "Check output template and download configuration.",
            )

        # Standardize downloaded filename to youtube_{video_id}{ext}
        safe_ext = downloaded_file.suffix.lower() if downloaded_file.suffix else ".mp4"
        safe_filename = f"youtube_{video_id}{safe_ext}"
        if downloaded_file.name != safe_filename:
            std_path = downloaded_file.parent / safe_filename
            if std_path.exists() and std_path != downloaded_file:
                std_path.unlink(missing_ok=True)
            downloaded_file.rename(std_path)
            downloaded_file = std_path

        # Validate with FFprobe
        try:
            metadata = probe_video(downloaded_file)
        except MediaValidationError as mve:
            downloaded_file.unlink(missing_ok=True)
            self._cleanup_temp_files(destination_dir, video_id)
            if target_dir.resolve() != destination_dir.resolve():
                self._cleanup_temp_files(target_dir, video_id)
            raise IngestionError(
                "CORRUPTED_MEDIA",
                f"Downloaded media failed FFprobe validation: {mve.message}",
                "Upload the original master file directly.",
            )
        except Exception as exc:
            downloaded_file.unlink(missing_ok=True)
            self._cleanup_temp_files(destination_dir, video_id)
            if target_dir.resolve() != destination_dir.resolve():
                self._cleanup_temp_files(target_dir, video_id)
            raise IngestionError(
                "VALIDATION_ERROR",
                f"Validation error: {exc}",
                "Try again or upload the original file.",
            )

        # Enforce audio stream presence
        if not metadata.get("has_audio"):
            downloaded_file.unlink(missing_ok=True)
            self._cleanup_temp_files(destination_dir, video_id)
            if target_dir.resolve() != destination_dir.resolve():
                self._cleanup_temp_files(target_dir, video_id)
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
            if target_dir.resolve() != destination_dir.resolve():
                self._cleanup_temp_files(target_dir, video_id)
            raise IngestionError(
                "VIDEO_TOO_LONG",
                f"Video duration ({duration:.1f}s) exceeds maximum allowed limit of {settings.MAX_VIDEO_DURATION_SECONDS}s.",
                "Choose a shorter video under 2 hours.",
            )
        if duration < settings.MIN_VIDEO_DURATION_SECONDS:
            downloaded_file.unlink(missing_ok=True)
            self._cleanup_temp_files(destination_dir, video_id)
            if target_dir.resolve() != destination_dir.resolve():
                self._cleanup_temp_files(target_dir, video_id)
            raise IngestionError(
                "VIDEO_TOO_SHORT",
                f"Video duration ({duration:.1f}s) is too short (minimum {settings.MIN_VIDEO_DURATION_SECONDS}s).",
                "Choose a longer video.",
            )

        # Establish canonical copy in centralized target_dir
        if downloaded_file.parent.resolve() != target_dir.resolve():
            canonical_file = (target_dir / downloaded_file.name).resolve()
            if not canonical_file.exists() or canonical_file != downloaded_file.resolve():
                shutil.copy2(downloaded_file, canonical_file)
        else:
            canonical_file = downloaded_file.resolve()

        # Ensure explicit workspace copy exists in destination_dir if distinct
        if destination_dir.resolve() != canonical_file.parent.resolve():
            workspace_copy = (destination_dir / canonical_file.name).resolve()
            if not workspace_copy.exists() or workspace_copy != canonical_file:
                shutil.copy2(canonical_file, workspace_copy)

        file_size = canonical_file.stat().st_size
        final_filename = canonical_file.name

        return IngestResult(
            local_path=canonical_file,
            safe_filename=final_filename,
            file_size_bytes=file_size,
            duration_sec=duration,
            mime_type="video/mp4" if canonical_file.suffix.lower() == ".mp4" else f"video/{canonical_file.suffix.lower().lstrip('.')}",
            source_url=source,
            cleanup_needed=False,
        )

    def _cleanup_temp_files(self, destination_dir: Path, video_id: str) -> None:
        """Safely remove leftover partial or temporary files without deleting finalized media."""
        try:
            for pattern in (
                f"youtube_{video_id}.*",
                f"yt_raw_{video_id}_*",
                f"*{video_id}*.part",
                f"*{video_id}*.ytdl",
                f"*{video_id}*.temp",
                "*.part",
                "*.ytdl",
                "*.temp",
            ):
                for p in destination_dir.glob(pattern):
                    if p.is_file():
                        p.unlink(missing_ok=True)
        except Exception:
            pass
