from typing import List, Optional
import urllib.parse

from app.config import settings
from app.ingestion.base import BaseMediaIngestionAdapter, IngestionError
from app.ingestion.direct_url import DirectUrlAdapter
from app.ingestion.local_file import LocalFileAdapter
from app.ingestion.youtube import YouTubeIngestionAdapter
from app.youtube import extract_youtube_video_id, is_youtube_url


class IngestionAdapterRegistry:
    """
    Registry that deterministically selects media ingestion adapters
    and explicitly rejects unsupported streaming platforms and schemes.
    """

    def __init__(self):
        self._adapters: List[BaseMediaIngestionAdapter] = []
        self._register_defaults()

    def _register_defaults(self) -> None:
        self.register(YouTubeIngestionAdapter())
        self.register(DirectUrlAdapter())
        self.register(LocalFileAdapter())

    def register(self, adapter: BaseMediaIngestionAdapter) -> None:
        """Register an adapter at the end of the chain."""
        self._adapters.append(adapter)

    def list_adapters(self) -> List[BaseMediaIngestionAdapter]:
        """Return a copy of registered adapters."""
        return list(self._adapters)

    def clear(self) -> None:
        """Clear all registered adapters (useful for test isolation)."""
        self._adapters.clear()

    def get_adapter(self, source: str) -> Optional[BaseMediaIngestionAdapter]:
        """Return the first adapter that can handle source, or None."""
        if not source or not isinstance(source, str):
            return None
        clean = source.strip()
        for adapter in self._adapters:
            if adapter.can_handle(clean):
                return adapter
        return None

    def get_adapter_or_raise(self, source: str) -> BaseMediaIngestionAdapter:
        """
        Deterministically resolve an adapter or raise structured IngestionError.
        Explicitly identifies YouTube and unsupported video portals.
        """
        if not source or not isinstance(source, str) or not source.strip():
            raise IngestionError(
                "INVALID_SOURCE",
                "Media source must be a non-empty string.",
                "Provide a valid video URL or local file path.",
            )

        clean = source.strip()

        # 1. YouTube handling
        if is_youtube_url(clean):
            if not getattr(settings, "ENABLE_YOUTUBE_MEDIA_INGESTION", True):
                raise IngestionError(
                    "UNSUPPORTED_PLATFORM",
                    "Direct web pages from YouTube cannot be downloaded directly because streaming portal pages are not direct media streams, and official YouTube APIs and Terms of Service do not provide raw video files (.mp4) for local rendering.",
                    "If you own or have permission to edit this video, download the source file from YouTube Studio and upload it using the File Upload tab. Public metadata can be inspected via the YouTube inspector.",
                )

            # Check if video ID can be parsed
            if not extract_youtube_video_id(clean):
                raise IngestionError(
                    "INVALID_YOUTUBE_URL",
                    "Could not extract a valid 11-character YouTube video ID.",
                    "Provide a standard YouTube watch, Shorts, or youtu.be URL.",
                )

            for adapter in self._adapters:
                if adapter.name == "youtube" and adapter.can_handle(clean):
                    return adapter

            # Fallback if adapter unregistered
            raise IngestionError(
                "UNSUPPORTED_PLATFORM",
                "YouTube ingestion adapter is not currently registered.",
                "Provide a direct video URL or upload a local file.",
            )

        # 2. Explicit unsupported streaming portal checks
        try:
            parsed = urllib.parse.urlsplit(clean)
            host = (parsed.hostname or "").lower()
            unsupported_domains = ("tiktok.com", "instagram.com", "vimeo.com", "twitch.tv")
            if any(host == d or host.endswith("." + d) for d in unsupported_domains):
                raise IngestionError(
                    "UNSUPPORTED_PLATFORM",
                    f"Direct web pages from '{host}' cannot be downloaded directly because streaming portal pages are not direct media streams.",
                    "Please upload the authorized video file (.mp4, .mov, or .webm) directly using the upload tab.",
                )
        except IngestionError:
            raise
        except Exception:
            pass

        # 3. Deterministic adapter match
        for adapter in self._adapters:
            if adapter.can_handle(clean):
                return adapter

        # 4. Check for unsupported URL schemes
        try:
            parsed = urllib.parse.urlsplit(clean)
            scheme = (parsed.scheme or "").lower()
            if scheme and scheme not in ("http", "https", "file"):
                raise IngestionError(
                    "UNSUPPORTED_SCHEME",
                    f"Scheme '{scheme}' is not supported. Only HTTP, HTTPS, and local files are permitted.",
                    "Provide a URL starting with http:// or https://, or a local file path.",
                )
        except IngestionError:
            raise
        except Exception:
            pass

        # 5. Unsupported source fallback
        raise IngestionError(
            "UNSUPPORTED_SOURCE",
            f"No ingestion adapter available for media source: '{clean}'.",
            "Provide a direct video URL (.mp4, .mov, or .webm) or upload a local video file.",
        )


# Global default registry instance
registry = IngestionAdapterRegistry()
