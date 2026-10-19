import os
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv

# Search for .env in current working directory and project root
root_env = Path(__file__).resolve().parent.parent.parent / ".env"
load_dotenv(dotenv_path=root_env)
load_dotenv()  # fallback to standard search

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent.parent


class Settings:
    APP_HOST: str = os.getenv("APP_HOST", "127.0.0.1")
    APP_PORT: int = int(os.getenv("APP_PORT", "8000"))

    # Storage paths
    _raw_data_dir: str = os.getenv("DATA_DIR", "./data")
    DATA_DIR: Path = (
        PROJECT_ROOT / _raw_data_dir
        if not Path(_raw_data_dir).is_absolute()
        else Path(_raw_data_dir)
    ).resolve()
    JOBS_DIR: Path = DATA_DIR / "jobs"
    _legacy_db: Path = DATA_DIR / "clipper.db"
    _new_db: Path = DATA_DIR / "ezy_clipper.db"
    DB_PATH: Path = Path(os.getenv("EZY_CLIPPER_DB_PATH", os.getenv("CLIPPER_DB_PATH", str(_new_db if _new_db.exists() or not _legacy_db.exists() else _legacy_db)))).resolve()
    WHISPER_MODELS_DIR: Path = DATA_DIR / "models"
    CUDA_BIN_DIR: Path = Path(os.getenv("EZY_CLIPPER_CUDA_BIN_DIR", os.getenv("CLIPPER_CUDA_BIN_DIR", str(DATA_DIR / "bin" / "cuda")))).resolve()

    # User centralized video & project storage (Phase 21)
    _user_profile: Path = Path(os.getenv("USERPROFILE") or Path.home()).resolve()
    _legacy_storage_root: Path = _user_profile / "Videos" / "Clipper AI"
    _new_storage_root: Path = _user_profile / "Videos" / "Ezy-Clipper"
    DEFAULT_STORAGE_ROOT: Path = _new_storage_root if _new_storage_root.exists() or not _legacy_storage_root.exists() else _legacy_storage_root
    DOWNLOADS_DIR: Path = Path(
        os.getenv("EZY_CLIPPER_DOWNLOADS_DIR", os.getenv("CLIPPER_DOWNLOADS_DIR", str(DEFAULT_STORAGE_ROOT / "Downloaded videos")))
    ).resolve()
    PROJECTS_DIR: Path = Path(
        os.getenv("EZY_CLIPPER_PROJECTS_DIR", os.getenv("CLIPPER_PROJECTS_DIR", str(DEFAULT_STORAGE_ROOT / "Projects")))
    ).resolve()
    EDITOR_MEDIA_DIR: Path = DATA_DIR / "editor_media"
    EDITOR_EXPORTS_DIR: Path = DATA_DIR / "editor_exports"


    # Clip count controls (Phase 21)
    DEFAULT_CLIPS_PER_JOB: int = int(os.getenv("DEFAULT_CLIPS_PER_JOB", "3"))
    MIN_CLIPS_PER_JOB: int = 1
    MAX_CLIPS_PER_JOB: int = int(os.getenv("MAX_CLIPS_PER_JOB", "30"))

    # Hardware preference defaults (Phase 21)
    DEFAULT_HARDWARE_PREFERENCE: str = os.getenv("HARDWARE_PREFERENCE", "auto")  # auto, cpu, gpu
    ENABLE_NVENC: bool = os.getenv("ENABLE_NVENC", "true").lower() in ("true", "1", "yes")

    # Face detection settings (Phase 3B)
    YUNET_MODEL_PATH: Path = DATA_DIR / "models" / "yunet" / "face_detection_yunet_2023mar.onnx"
    YUNET_SCORE_THRESHOLD: float = float(os.getenv("YUNET_SCORE_THRESHOLD", "0.60"))
    YUNET_NMS_THRESHOLD: float = float(os.getenv("YUNET_NMS_THRESHOLD", "0.30"))

    # Audio energy analysis settings (Phase 4B)
    ENABLE_AUDIO_ENERGY_SCORING: bool = os.getenv("ENABLE_AUDIO_ENERGY_SCORING", "true").lower() in ("true", "1", "yes")
    AUDIO_ENERGY_WINDOW_SECONDS: float = float(os.getenv("AUDIO_ENERGY_WINDOW_SECONDS", "0.5"))

    # Ingestion & resource limits (application-level size caps removed; governed by host disk space)
    _raw_upload_mb = os.getenv("MAX_UPLOAD_MB")
    MAX_UPLOAD_MB: Optional[int] = int(_raw_upload_mb) if _raw_upload_mb and _raw_upload_mb.strip() and int(_raw_upload_mb) > 0 else None
    MAX_UPLOAD_BYTES: Optional[int] = (MAX_UPLOAD_MB * 1024 * 1024) if MAX_UPLOAD_MB is not None else None

    _raw_download_mb = os.getenv("MAX_DOWNLOAD_SIZE_MB")
    MAX_DOWNLOAD_SIZE_MB: Optional[int] = int(_raw_download_mb) if _raw_download_mb and _raw_download_mb.strip() and int(_raw_download_mb) > 0 else None
    MAX_DOWNLOAD_SIZE_BYTES: Optional[int] = (MAX_DOWNLOAD_SIZE_MB * 1024 * 1024) if MAX_DOWNLOAD_SIZE_MB is not None else None

    MAX_VIDEO_DURATION_SECONDS: int = int(os.getenv("MAX_VIDEO_DURATION_SECONDS", "7200"))
    MIN_VIDEO_DURATION_SECONDS: float = 1.0
    MAX_CONCURRENT_JOBS: int = int(os.getenv("MAX_CONCURRENT_JOBS", "1"))
    CHUNK_SIZE_BYTES: int = 1024 * 1024  # 1 MB stream chunk
    FFPROBE_TIMEOUT_SECONDS: int = 20

    def __init__(self):
        raw_up = os.getenv("MAX_UPLOAD_MB")
        self.MAX_UPLOAD_MB = int(raw_up) if raw_up and raw_up.strip() and int(raw_up) > 0 else None
        self.MAX_UPLOAD_BYTES = (self.MAX_UPLOAD_MB * 1024 * 1024) if self.MAX_UPLOAD_MB is not None else None

        raw_dl = os.getenv("MAX_DOWNLOAD_SIZE_MB")
        self.MAX_DOWNLOAD_SIZE_MB = int(raw_dl) if raw_dl and raw_dl.strip() and int(raw_dl) > 0 else None
        self.MAX_DOWNLOAD_SIZE_BYTES = (self.MAX_DOWNLOAD_SIZE_MB * 1024 * 1024) if self.MAX_DOWNLOAD_SIZE_MB is not None else None

    # Validation constraints
    ALLOWED_EXTENSIONS: set[str] = {".mp4", ".mov", ".webm", ".mkv"}
    ALLOWED_DURATIONS: set[int] = {10, 20, 30, 45, 60}
    ALLOWED_ASPECT_RATIOS: set[str] = {"9:16", "1:1", "16:9"}
    ALLOWED_CAPTION_STYLES: set[str] = {"clean", "bold", "bold creator", "cinematic", "gaming", "minimal", "none"}
    MAX_INSTRUCTIONS_LENGTH: int = 1000

    # URL import settings (Phase 7)
    URL_IMPORT_TIMEOUT_SECONDS: int = int(os.getenv("URL_IMPORT_TIMEOUT_SECONDS", "30"))
    URL_IMPORT_CONNECT_TIMEOUT_SECONDS: int = int(os.getenv("URL_IMPORT_CONNECT_TIMEOUT_SECONDS", "10"))
    URL_IMPORT_MAX_REDIRECTS: int = int(os.getenv("URL_IMPORT_MAX_REDIRECTS", "3"))
    ALLOW_LOCAL_URL_IMPORT: bool = os.getenv("ALLOW_LOCAL_URL_IMPORT", "false").lower() in ("true", "1", "yes")
    MAX_URL_LENGTH: int = int(os.getenv("MAX_URL_LENGTH", "2048"))

    # Media Ingestion Adapter settings (Phase 11 & 12)
    INGESTION_OVERALL_TIMEOUT_SECONDS: int = int(os.getenv("INGESTION_OVERALL_TIMEOUT_SECONDS", "300"))
    INGESTION_MIN_DISK_FREE_MB: int = int(os.getenv("INGESTION_MIN_DISK_FREE_MB", "250"))

    # Local transcription defaults
    WHISPER_MODEL: str = os.getenv("WHISPER_MODEL", "small")
    WHISPER_DEVICE: str = os.getenv("WHISPER_DEVICE", "cpu")
    WHISPER_COMPUTE_TYPE: str = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
    MOCK_TRANSCRIPTION: bool = os.getenv("MOCK_TRANSCRIPTION", "false").lower() in ("true", "1", "yes")

    # Candidate selection defaults (Phase 4)
    MAX_CANDIDATES_PER_DURATION: int = int(os.getenv("MAX_CANDIDATES_PER_DURATION", "3"))
    MAX_TOTAL_CANDIDATES: int = int(os.getenv("MAX_TOTAL_CANDIDATES", "12"))
    CANDIDATE_OVERLAP_IOU_THRESHOLD: float = float(os.getenv("CANDIDATE_OVERLAP_IOU_THRESHOLD", "0.5"))

    # YouTube integration settings (Phase 9 & 15)
    YOUTUBE_API_KEY: Optional[str] = os.getenv("YOUTUBE_API_KEY", None)
    YOUTUBE_METADATA_TIMEOUT_SECONDS: int = int(os.getenv("YOUTUBE_METADATA_TIMEOUT_SECONDS", "10"))
    ENABLE_YOUTUBE_MEDIA_INGESTION: bool = os.getenv("ENABLE_YOUTUBE_MEDIA_INGESTION", "true").lower() in ("true", "1", "yes")

    # Allowed CORS origins
    CORS_ORIGINS: list[str] = [
        os.getenv("FRONTEND_ORIGIN", "http://127.0.0.1:5173"),
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


settings = Settings()
YUNET_MODEL_PATH = settings.YUNET_MODEL_PATH
YUNET_SCORE_THRESHOLD = settings.YUNET_SCORE_THRESHOLD
YUNET_NMS_THRESHOLD = settings.YUNET_NMS_THRESHOLD
ENABLE_AUDIO_ENERGY_SCORING = settings.ENABLE_AUDIO_ENERGY_SCORING
AUDIO_ENERGY_WINDOW_SECONDS = settings.AUDIO_ENERGY_WINDOW_SECONDS
MAX_DOWNLOAD_SIZE_MB = settings.MAX_DOWNLOAD_SIZE_MB
MAX_DOWNLOAD_SIZE_BYTES = settings.MAX_DOWNLOAD_SIZE_BYTES


def get_max_download_bytes() -> Optional[int]:
    """Return the effective maximum download size in bytes, or None if uncapped.
    Respects MAX_DOWNLOAD_SIZE_BYTES or MAX_UPLOAD_BYTES if explicitly configured or patched.
    """
    download_bytes = getattr(settings, "MAX_DOWNLOAD_SIZE_BYTES", None)
    upload_bytes = getattr(settings, "MAX_UPLOAD_BYTES", None)

    if download_bytes is not None:
        return download_bytes
    if upload_bytes is not None:
        return upload_bytes
    mb = getattr(settings, "MAX_DOWNLOAD_SIZE_MB", None)
    return (mb * 1024 * 1024) if mb is not None else None


def get_max_download_mb() -> Optional[int]:
    """Return the effective maximum download size in megabytes, or None if uncapped."""
    mb_val = getattr(settings, "MAX_DOWNLOAD_SIZE_MB", None)
    if mb_val is not None:
        return mb_val
    bytes_val = get_max_download_bytes()
    if bytes_val is not None:
        return max(1, bytes_val // (1024 * 1024))
    return None
