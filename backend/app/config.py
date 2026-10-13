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
    DB_PATH: Path = DATA_DIR / "clipper.db"
    WHISPER_MODELS_DIR: Path = DATA_DIR / "models"

    # User centralized video & project storage (Phase 21)
    _user_profile: Path = Path(os.getenv("USERPROFILE") or Path.home()).resolve()
    DEFAULT_STORAGE_ROOT: Path = _user_profile / "Videos" / "Clipper AI"
    DOWNLOADS_DIR: Path = Path(
        os.getenv("CLIPPER_DOWNLOADS_DIR", str(DEFAULT_STORAGE_ROOT / "Downloaded videos"))
    ).resolve()
    PROJECTS_DIR: Path = Path(
        os.getenv("CLIPPER_PROJECTS_DIR", str(DEFAULT_STORAGE_ROOT / "Projects"))
    ).resolve()

    # Clip count controls (Phase 21)
    DEFAULT_CLIPS_PER_JOB: int = int(os.getenv("DEFAULT_CLIPS_PER_JOB", "3"))
    MIN_CLIPS_PER_JOB: int = 1
    MAX_CLIPS_PER_JOB: int = int(os.getenv("MAX_CLIPS_PER_JOB", "30"))

    # Hardware preference defaults (Phase 21)
    DEFAULT_HARDWARE_PREFERENCE: str = os.getenv("HARDWARE_PREFERENCE", "auto")  # auto, cpu, gpu

    # Ingestion & resource limits
    MAX_UPLOAD_MB: int = int(os.getenv("MAX_UPLOAD_MB", "1000"))
    MAX_UPLOAD_BYTES: int = MAX_UPLOAD_MB * 1024 * 1024
    MAX_VIDEO_DURATION_SECONDS: int = int(os.getenv("MAX_VIDEO_DURATION_SECONDS", "7200"))
    MIN_VIDEO_DURATION_SECONDS: float = 1.0
    MAX_CONCURRENT_JOBS: int = int(os.getenv("MAX_CONCURRENT_JOBS", "1"))
    CHUNK_SIZE_BYTES: int = 1024 * 1024  # 1 MB stream chunk
    FFPROBE_TIMEOUT_SECONDS: int = 20

    # Validation constraints
    ALLOWED_EXTENSIONS: set[str] = {".mp4", ".mov", ".webm", ".mkv"}
    ALLOWED_DURATIONS: set[int] = {10, 20, 30, 45, 60}
    ALLOWED_ASPECT_RATIOS: set[str] = {"9:16", "1:1", "16:9"}
    ALLOWED_CAPTION_STYLES: set[str] = {"clean", "bold", "minimal", "none"}
    MAX_INSTRUCTIONS_LENGTH: int = 1000

    # URL import settings (Phase 7)
    URL_IMPORT_TIMEOUT_SECONDS: int = int(os.getenv("URL_IMPORT_TIMEOUT_SECONDS", "30"))
    URL_IMPORT_CONNECT_TIMEOUT_SECONDS: int = int(os.getenv("URL_IMPORT_CONNECT_TIMEOUT_SECONDS", "10"))
    URL_IMPORT_MAX_REDIRECTS: int = int(os.getenv("URL_IMPORT_MAX_REDIRECTS", "3"))
    ALLOW_LOCAL_URL_IMPORT: bool = os.getenv("ALLOW_LOCAL_URL_IMPORT", "false").lower() in ("true", "1", "yes")
    MAX_URL_LENGTH: int = int(os.getenv("MAX_URL_LENGTH", "2048"))

    # Media Ingestion Adapter settings (Phase 11 & 12)
    INGESTION_OVERALL_TIMEOUT_SECONDS: int = int(os.getenv("INGESTION_OVERALL_TIMEOUT_SECONDS", "300"))
    INGESTION_MIN_DISK_FREE_MB: int = int(os.getenv("INGESTION_MIN_DISK_FREE_MB", "2048"))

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
