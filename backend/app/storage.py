import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings


def get_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_db():
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(settings.DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """Initialize SQLite tables and run lightweight migrations for job metadata."""
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                original_filename TEXT NOT NULL,
                safe_filename TEXT NOT NULL,
                source_path TEXT NOT NULL,
                file_size_bytes INTEGER NOT NULL,
                durations_json TEXT NOT NULL,
                aspect_ratio TEXT NOT NULL,
                caption_style TEXT NOT NULL,
                instructions TEXT,
                status TEXT NOT NULL,
                stage TEXT NOT NULL,
                progress REAL,
                message TEXT NOT NULL,
                error_code TEXT,
                error_message TEXT,
                error_action TEXT,
                metadata_json TEXT,
                transcript_summary_json TEXT,
                candidate_summary_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status)"
        )

        # Migrations: Ensure newer columns exist on existing databases
        cursor = conn.execute("PRAGMA table_info(jobs)")
        columns = [row["name"] for row in cursor.fetchall()]
        if "transcript_summary_json" not in columns:
            conn.execute("ALTER TABLE jobs ADD COLUMN transcript_summary_json TEXT")
        if "candidate_summary_json" not in columns:
            conn.execute("ALTER TABLE jobs ADD COLUMN candidate_summary_json TEXT")


def recover_interrupted_jobs():
    """Mark any jobs left in queued/validating/downloading/transcribing/selecting status during previous server run as failed."""
    with get_db() as conn:
        conn.execute(
            """
            UPDATE jobs SET
                status = 'failed',
                stage = 'Interrupted',
                message = 'Job was interrupted by unexpected server restart',
                error_code = 'SERVER_INTERRUPTED',
                error_message = 'Job did not finish processing before server restart.'
            WHERE status IN ('queued', 'validating', 'downloading', 'transcribing', 'selecting')
            """
        )


def count_active_jobs() -> int:
    """Count jobs currently in queued, validating, downloading, transcribing, or selecting status."""
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'validating', 'downloading', 'transcribing', 'selecting')"
        )
        return cursor.fetchone()[0]


def create_job(
    job_id: str,
    original_filename: str,
    safe_filename: str,
    source_path: Path,
    file_size_bytes: int,
    durations: List[int],
    aspect_ratio: str,
    caption_style: str,
    instructions: Optional[str] = None,
    status: str = "validating",
    stage: str = "Validating media with FFprobe",
    message: str = "Media received, beginning stream validation",
) -> Dict[str, Any]:
    now = get_iso_now()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO jobs (
                job_id, original_filename, safe_filename, source_path,
                file_size_bytes, durations_json, aspect_ratio, caption_style,
                instructions, status, stage, progress, message,
                metadata_json, transcript_summary_json, candidate_summary_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                original_filename,
                safe_filename,
                str(source_path.resolve()),
                file_size_bytes,
                json.dumps(durations),
                aspect_ratio,
                caption_style,
                instructions,
                status,
                stage,
                None,
                message,
                None,
                None,
                None,
                now,
                now,
            ),
        )
    return get_job(job_id)


def update_job_status(
    job_id: str,
    status: str,
    stage: str,
    message: Optional[str] = None,
    progress: Optional[float] = None,
    metadata: Optional[Dict[str, Any]] = None,
    transcript_summary: Optional[Dict[str, Any]] = None,
    candidate_summary: Optional[Dict[str, Any]] = None,
    error_code: Optional[str] = None,
    error_message: Optional[str] = None,
    error_action: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    now = get_iso_now()
    with get_db() as conn:
        metadata_str = json.dumps(metadata) if metadata is not None else None
        transcript_str = json.dumps(transcript_summary) if transcript_summary is not None else None
        candidate_str = json.dumps(candidate_summary) if candidate_summary is not None else None
        conn.execute(
            """
            UPDATE jobs SET
                status = ?,
                stage = ?,
                message = COALESCE(?, message),
                progress = ?,
                metadata_json = COALESCE(?, metadata_json),
                transcript_summary_json = COALESCE(?, transcript_summary_json),
                candidate_summary_json = COALESCE(?, candidate_summary_json),
                error_code = ?,
                error_message = ?,
                error_action = ?,
                updated_at = ?
            WHERE job_id = ?
            """,
            (
                status,
                stage,
                message,
                progress,
                metadata_str,
                transcript_str,
                candidate_str,
                error_code,
                error_message,
                error_action,
                now,
                job_id,
            ),
        )
def update_job_file_info(
    job_id: str,
    safe_filename: str,
    source_path: Path,
    file_size_bytes: int,
) -> Optional[Dict[str, Any]]:
    """Update file details on job after URL download completes."""
    now = get_iso_now()
    with get_db() as conn:
        conn.execute(
            """
            UPDATE jobs SET
                safe_filename = ?,
                source_path = ?,
                file_size_bytes = ?,
                updated_at = ?
            WHERE job_id = ?
            """,
            (
                safe_filename,
                str(source_path.resolve()),
                file_size_bytes,
                now,
                job_id,
            ),
        )
    return get_job(job_id)


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
        )
        row = cursor.fetchone()
        if not row:
            return None

        data = dict(row)
        data["durations"] = json.loads(data["durations_json"])
        data["metadata"] = json.loads(data["metadata_json"]) if data["metadata_json"] else None
        data["transcript_summary"] = (
            json.loads(data["transcript_summary_json"])
            if data.get("transcript_summary_json")
            else None
        )
        data["candidate_summary"] = (
            json.loads(data["candidate_summary_json"])
            if data.get("candidate_summary_json")
            else None
        )
        return data
