"""
Media Ingestion Subsystem for Ezy-Clipper.

Provides modular, resource-guarded adapters for retrieving local or direct
media files into job workspaces without modifying the downstream transcription
or rendering pipelines.
"""

from app.ingestion.base import (
    BaseMediaIngestionAdapter,
    IngestionError,
    IngestionMetadata,
    IngestResult,
    check_cancellation,
    check_disk_space,
)
from app.ingestion.direct_url import DirectUrlAdapter
from app.ingestion.local_file import LocalFileAdapter
from app.ingestion.registry import IngestionAdapterRegistry, registry

__all__ = [
    "BaseMediaIngestionAdapter",
    "IngestionError",
    "IngestionMetadata",
    "IngestResult",
    "DirectUrlAdapter",
    "LocalFileAdapter",
    "IngestionAdapterRegistry",
    "registry",
    "check_cancellation",
    "check_disk_space",
]
