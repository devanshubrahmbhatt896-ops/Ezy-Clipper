from pathlib import Path
import threading
from typing import Callable, Optional
import urllib.parse

from app.config import settings
from app.ingestion.base import (
    BaseMediaIngestionAdapter,
    IngestionMetadata,
    IngestResult,
    check_cancellation,
    check_disk_space,
)
from app.youtube import is_youtube_url


class DirectUrlAdapter(BaseMediaIngestionAdapter):
    """
    Adapter for direct HTTP and HTTPS media URLs.
    Leverages SSRF protection, DNS validation, safe TLS connection wrapping,
    bounded streaming, and atomic local publication.
    """

    @property
    def name(self) -> str:
        return "direct_url"

    def can_handle(self, source: str) -> bool:
        if not source or not isinstance(source, str):
            return False
        clean = source.strip()
        try:
            parsed = urllib.parse.urlsplit(clean)
            scheme = (parsed.scheme or "").lower()
            if scheme not in ("http", "https"):
                return False

            host = (parsed.hostname or "").lower()
            if not host:
                return False

            # Exclude known proprietary streaming portal hosts
            if is_youtube_url(clean):
                return False
            unsupported_domains = ("tiktok.com", "instagram.com", "vimeo.com", "twitch.tv")
            if any(host == d or host.endswith("." + d) for d in unsupported_domains):
                return False

            return True
        except Exception:
            return False

    def probe_metadata(self, source: str) -> IngestionMetadata:
        """
        Validate destination IP and scheme against SSRF policies.
        Extracts candidate filename from URL path if available.
        """
        from app.url_import import validate_url

        scheme, hostname, port, resolved_ip = validate_url(
            source, allow_local=settings.ALLOW_LOCAL_URL_IMPORT
        )
        parsed = urllib.parse.urlsplit(source)
        path_name = Path(parsed.path or "").name
        title = urllib.parse.unquote(path_name) if path_name else None

        return IngestionMetadata(
            source_url=source,
            title=title,
            expected_size_bytes=None,
            mime_type=None,
            extra={"resolved_ip": resolved_ip, "port": port},
        )

    def ingest(
        self,
        source: str,
        destination_dir: Path,
        progress_cb: Optional[Callable[[float, int, int], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        job_id: Optional[str] = None,
    ) -> IngestResult:
        """
        Download media from URL safely to destination_dir with all resource guards.
        """
        from app.url_import import download_video_from_url

        check_cancellation(cancel_event)
        check_disk_space(destination_dir)

        final_path, safe_filename, bytes_written = download_video_from_url(
            job_id=job_id or "job_direct_url",
            url=source,
            job_source_dir=destination_dir,
            allow_local=settings.ALLOW_LOCAL_URL_IMPORT,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
            overall_timeout_seconds=getattr(settings, "INGESTION_OVERALL_TIMEOUT_SECONDS", 300),
        )

        return IngestResult(
            local_path=final_path,
            safe_filename=safe_filename,
            file_size_bytes=bytes_written,
            source_url=source,
            cleanup_needed=True,
        )
