import os
from pathlib import Path
import threading
import time
from typing import Callable, Optional
import urllib.parse
import urllib.request

from app.config import settings
from app.ingestion.base import (
    BaseMediaIngestionAdapter,
    IngestionError,
    IngestionMetadata,
    IngestResult,
    check_cancellation,
    check_disk_space,
)
from app.media import sanitize_filename


class LocalFileAdapter(BaseMediaIngestionAdapter):
    """
    Adapter for local filesystem media files and file:// URIs.
    Safely validates path existence, type, extension, size, permissions,
    and copies media into the isolated job workspace using atomic publishing.
    """

    @property
    def name(self) -> str:
        return "local_file"

    def can_handle(self, source: str) -> bool:
        if not source or not isinstance(source, str):
            return False
        clean = source.strip()
        if "\x00" in clean:
            return False

        if clean.startswith("file://"):
            return True

        # If it has a remote URL scheme, not handled by local_file
        try:
            parsed = urllib.parse.urlsplit(clean)
            if parsed.scheme and parsed.scheme.lower() in (
                "http",
                "https",
                "ftp",
                "sftp",
                "ws",
                "wss",
            ):
                return False
        except Exception:
            return False

        # Check if clean looks like a filesystem path with a supported extension or exists
        try:
            p = Path(clean)
            if p.suffix.lower() in settings.ALLOWED_EXTENSIONS:
                return True
            if p.exists() and p.is_file():
                return True
        except Exception:
            return False

        return False

    def _resolve_path(self, source: str) -> Path:
        clean = source.strip()
        if "\x00" in clean:
            raise IngestionError(
                "INVALID_LOCAL_PATH",
                "Path contains null bytes.",
                "Provide a valid file path.",
            )

        if clean.startswith("file://"):
            parsed = urllib.parse.urlsplit(clean)
            local_str = urllib.request.url2pathname(parsed.path)
            # On Windows url2pathname on /D:/foo might give \D:\foo, normalize it
            if os.name == "nt" and local_str.startswith(("\\", "/")) and len(local_str) > 2 and local_str[2] == ":":
                local_str = local_str[1:]
            target = Path(local_str)
        else:
            target = Path(clean)

        resolved = target.resolve()

        if not resolved.exists():
            raise IngestionError(
                "FILE_NOT_FOUND",
                f"Local media file not found: '{source}'.",
                "Ensure the file exists at the specified path.",
            )

        if not resolved.is_file():
            raise IngestionError(
                "INVALID_LOCAL_PATH",
                f"Specified path is a directory or special device, not a file: '{source}'.",
                "Provide a path to a regular video file.",
            )

        ext = resolved.suffix.lower()
        if ext not in settings.ALLOWED_EXTENSIONS:
            raise IngestionError(
                "UNSUPPORTED_MEDIA_TYPE",
                f"File extension '{ext}' is not supported. Supported extensions: {sorted(settings.ALLOWED_EXTENSIONS)}.",
                f"Convert the file to one of {sorted(settings.ALLOWED_EXTENSIONS)} before ingesting.",
            )

        return resolved

    def probe_metadata(self, source: str) -> IngestionMetadata:
        path = self._resolve_path(source)
        stat_res = path.stat()
        size_bytes = stat_res.st_size

        if size_bytes == 0:
            raise IngestionError(
                "EMPTY_FILE",
                f"Local file '{path.name}' is empty (0 bytes).",
                "Provide a video file containing media content.",
            )

        if settings.MAX_UPLOAD_BYTES is not None and size_bytes > settings.MAX_UPLOAD_BYTES:
            max_mb = settings.MAX_UPLOAD_MB or (settings.MAX_UPLOAD_BYTES // (1024 * 1024))
            file_mb = size_bytes // (1024 * 1024)
            raise IngestionError(
                "FILE_TOO_LARGE",
                f"Local video file size ({file_mb} MB) exceeds maximum allowed limit of {max_mb} MB.",
                f"Choose a video file smaller than {max_mb} MB.",
            )

        return IngestionMetadata(
            source_url=source,
            title=path.stem,
            expected_size_bytes=size_bytes,
            mime_type=None,
            extra={"absolute_path": str(path)},
        )

    def ingest(
        self,
        source: str,
        destination_dir: Path,
        progress_cb: Optional[Callable[[float, int, int], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        job_id: Optional[str] = None,
    ) -> IngestResult:
        check_cancellation(cancel_event)
        path = self._resolve_path(source)
        size_bytes = path.stat().st_size

        if size_bytes == 0:
            raise IngestionError(
                "EMPTY_FILE",
                f"Local file '{path.name}' is empty (0 bytes).",
                "Provide a video file containing media content.",
            )

        if settings.MAX_UPLOAD_BYTES is not None and size_bytes > settings.MAX_UPLOAD_BYTES:
            max_mb = settings.MAX_UPLOAD_MB or (settings.MAX_UPLOAD_BYTES // (1024 * 1024))
            file_mb = size_bytes // (1024 * 1024)
            raise IngestionError(
                "FILE_TOO_LARGE",
                f"Local video file size ({file_mb} MB) exceeds maximum allowed limit of {max_mb} MB.",
                f"Choose a video file smaller than {max_mb} MB.",
            )

        check_disk_space(destination_dir, required_bytes=size_bytes)

        destination_dir.mkdir(parents=True, exist_ok=True)
        safe_filename = sanitize_filename(path.name)
        part_path = destination_dir / f"{safe_filename}.part"
        final_path = destination_dir / safe_filename

        chunk_size = 64 * 1024
        bytes_copied = 0
        overall_timeout = getattr(settings, "INGESTION_OVERALL_TIMEOUT_SECONDS", 300)
        start_time = time.monotonic()

        try:
            with open(path, "rb") as f_in, open(part_path, "wb") as f_out:
                while True:
                    check_cancellation(cancel_event)
                    if (time.monotonic() - start_time) > overall_timeout:
                        raise IngestionError(
                            "INGESTION_TIMEOUT",
                            f"File copying exceeded timeout limit of {overall_timeout} seconds.",
                            "Check disk responsiveness.",
                        )
                    chunk = f_in.read(chunk_size)
                    if not chunk:
                        break
                    f_out.write(chunk)
                    bytes_copied += len(chunk)
                    if progress_cb:
                        pct = (bytes_copied / size_bytes) * 100.0 if size_bytes > 0 else 0.0
                        progress_cb(pct, bytes_copied, size_bytes)

            part_path.replace(final_path)
            return IngestResult(
                local_path=final_path,
                safe_filename=safe_filename,
                file_size_bytes=bytes_copied,
                source_url=source,
                cleanup_needed=True,
            )
        except Exception:
            if part_path.exists():
                try:
                    part_path.unlink(missing_ok=True)
                except Exception:
                    pass
            raise
