from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
import shutil
import threading
from typing import Any, Callable, Dict, Optional


class IngestionError(Exception):
    """Structured exception for media ingestion failures."""

    def __init__(self, code: str, message: str, action: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.action = action

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "action": self.action,
        }


@dataclass
class IngestionMetadata:
    """Pre-ingestion metadata probed or extracted from a media source."""

    source_url: str
    title: Optional[str] = None
    duration_sec: Optional[float] = None
    expected_size_bytes: Optional[int] = None
    mime_type: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class IngestResult:
    """Outcome of successfully ingesting media into the local job workspace."""

    local_path: Path
    safe_filename: str
    file_size_bytes: int
    duration_sec: Optional[float] = None
    mime_type: Optional[str] = None
    source_url: Optional[str] = None
    cleanup_needed: bool = True

    def __post_init__(self):
        if not isinstance(self.local_path, Path):
            self.local_path = Path(self.local_path)
        self.local_path = self.local_path.resolve()
        if self.local_path.is_dir():
            raise IngestionError(
                "INVALID_MEDIA_PATH",
                f"Ingestion result path is a directory, not a media file: '{self.local_path}'.",
                "Ensure media downloader outputs a concrete media file, not a folder path.",
            )
        if not self.local_path.exists():
            raise IngestionError(
                "FILE_NOT_FOUND",
                f"Ingestion result file does not exist on disk: '{self.local_path}'.",
                "Check that download completed successfully and target file is present.",
            )
        if not self.local_path.is_file():
            raise IngestionError(
                "INVALID_MEDIA_PATH",
                f"Ingestion result path is not a regular file: '{self.local_path}'.",
                "Ensure the downloaded target is a regular file.",
            )


def check_disk_space(
    dest_dir: Path, required_bytes: int = 0, min_free_mb: Optional[int] = None
) -> None:
    """
    Check if the target storage drive has sufficient free space.
    Raises IngestionError('INSUFFICIENT_DISK_SPACE') if below threshold.
    """
    from app.config import settings

    min_mb = (
        min_free_mb
        if min_free_mb is not None
        else getattr(settings, "INGESTION_MIN_DISK_FREE_MB", 250)
    )
    min_free_bytes = min_mb * 1024 * 1024

    dest_dir_resolved = dest_dir.resolve()
    target = dest_dir_resolved
    while not target.exists() and target.parent != target:
        target = target.parent

    try:
        usage = shutil.disk_usage(target)
        free_bytes = usage.free
    except Exception:
        # Proceed safely if filesystem does not support disk_usage in test environments
        return

    if min_free_mb is not None:
        needed_bytes = max(min_free_bytes, required_bytes + (50 * 1024 * 1024))
    else:
        # Baseline buffer when required_bytes is not specified, or required_bytes + safety margin
        safety_margin = 50 * 1024 * 1024
        needed_bytes = max(min_free_bytes, required_bytes + safety_margin) if required_bytes == 0 else (required_bytes + safety_margin)

    if free_bytes < needed_bytes:
        free_mb = free_bytes // (1024 * 1024)
        needed_mb = needed_bytes // (1024 * 1024)
        raise IngestionError(
            "INSUFFICIENT_DISK_SPACE",
            f"Insufficient disk space in workspace: {free_mb} MB available, requires at least {needed_mb} MB.",
            "Free up disk space on the storage drive and try again.",
        )


def check_runtime_free_space(dest_dir: Path, min_buffer_bytes: int = 50 * 1024 * 1024) -> None:
    """
    Actively inspect available free disk space on the storage drive during streaming writes.
    Raises IngestionError('INSUFFICIENT_DISK_SPACE') if available free space drops below min_buffer_bytes.
    """
    dest_dir_resolved = dest_dir.resolve()
    target = dest_dir_resolved
    while not target.exists() and target.parent != target:
        target = target.parent

    try:
        usage = shutil.disk_usage(target)
        free_bytes = usage.free
    except Exception:
        return

    if free_bytes < min_buffer_bytes:
        free_mb = free_bytes // (1024 * 1024)
        req_mb = min_buffer_bytes // (1024 * 1024)
        raise IngestionError(
            "INSUFFICIENT_DISK_SPACE",
            f"Disk space exhausted during media transfer: only {free_mb} MB remaining (safety buffer requires at least {req_mb} MB).",
            "Free up disk space on the target storage drive and try again.",
        )


def check_cancellation(cancel_event: Optional[threading.Event]) -> None:
    """Check if cancellation was requested and raise IngestionError('OPERATION_CANCELLED')."""
    if cancel_event is not None and cancel_event.is_set():
        raise IngestionError(
            "OPERATION_CANCELLED",
            "Media ingestion operation was cancelled by the user or system.",
            "Restart the job if you wish to retry.",
        )


class BaseMediaIngestionAdapter(ABC):
    """Abstract interface for media ingestion adapters."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Adapter identifier."""
        pass

    @abstractmethod
    def can_handle(self, source: str) -> bool:
        """Return True if this adapter can process the given source."""
        pass

    @abstractmethod
    def probe_metadata(self, source: str) -> IngestionMetadata:
        """Inspect source metadata without downloading the full audiovisual file."""
        pass

    @abstractmethod
    def ingest(
        self,
        source: str,
        destination_dir: Path,
        progress_cb: Optional[Callable[[float, int, int], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        job_id: Optional[str] = None,
    ) -> IngestResult:
        """
        Download or copy source media to destination_dir.
        Must enforce timeout, file size, disk limits, cancellation, and clean up on failure.
        """
        pass
