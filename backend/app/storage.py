import json
import logging
import os
import re
import shutil
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings

logger = logging.getLogger("clipper.storage")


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


def sanitize_project_name(name: str) -> str:
    """Sanitize project display name for Windows-safe directory naming."""
    clean = re.sub(r'[<>:"/\\|?*]', "", name).strip()
    clean = re.sub(r"\s+", "_", clean)
    clean = clean[:48]
    return clean if clean else "project"


def is_safe_project_dir(target_dir: Path) -> bool:
    """Validate that target_dir is strictly inside the configured PROJECTS_DIR."""
    try:
        resolved_target = target_dir.resolve()
        resolved_root = settings.PROJECTS_DIR.resolve()
        return resolved_target != resolved_root and (resolved_root in resolved_target.parents)
    except Exception:
        return False


def get_project_dir(project_id: str, project_name: Optional[str] = None) -> Path:
    """Resolve project directory path under settings.PROJECTS_DIR."""
    settings.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    clean_name = sanitize_project_name(project_name or "project")
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    folder_name = f"{clean_name}_{clean_id}"
    proj_dir = settings.PROJECTS_DIR / folder_name
    proj_dir.mkdir(parents=True, exist_ok=True)
    for sub in ("sources", "clips", "thumbnails", "temp", "logs"):
        (proj_dir / sub).mkdir(parents=True, exist_ok=True)
    return proj_dir


def init_db():
    """Initialize SQLite tables and run schema migrations."""
    with get_db() as conn:
        # 1. Projects table
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                project_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT,
                folder_path TEXT NOT NULL,
                hardware_preference TEXT NOT NULL DEFAULT 'auto',
                default_clip_count INTEGER NOT NULL DEFAULT 3,
                default_duration INTEGER NOT NULL DEFAULT 30,
                default_aspect_ratio TEXT NOT NULL DEFAULT '9:16',
                default_caption_style TEXT NOT NULL DEFAULT 'clean',
                source_media_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_projects_updated ON projects(updated_at)")

        # 2. Jobs table
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                project_id TEXT,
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
                target_clip_count INTEGER DEFAULT 3,
                hardware_mode TEXT DEFAULT 'cpu',
                actual_device TEXT DEFAULT 'cpu',
                actual_compute_type TEXT DEFAULT 'int8',
                cancellation_reason TEXT,
                cancelled_at TEXT,
                eta_seconds REAL,
                elapsed_seconds REAL,
                stage_progress REAL,
                completed_clips_count INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        # Migrations: Ensure newer columns exist on existing databases
        cursor = conn.execute("PRAGMA table_info(jobs)")
        columns = [row["name"] for row in cursor.fetchall()]
        migrations = [
            ("transcript_summary_json", "TEXT"),
            ("candidate_summary_json", "TEXT"),
            ("project_id", "TEXT"),
            ("target_clip_count", "INTEGER DEFAULT 3"),
            ("hardware_mode", "TEXT DEFAULT 'cpu'"),
            ("actual_device", "TEXT DEFAULT 'cpu'"),
            ("actual_compute_type", "TEXT DEFAULT 'int8'"),
            ("cancellation_reason", "TEXT"),
            ("cancelled_at", "TEXT"),
            ("eta_seconds", "REAL"),
            ("elapsed_seconds", "REAL"),
            ("stage_progress", "REAL"),
            ("completed_clips_count", "INTEGER DEFAULT 0"),
        ]
        for col_name, col_type in migrations:
            if col_name not in columns:
                try:
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {col_name} {col_type}")
                except Exception as exc:
                    logger.debug(f"Migration note for column {col_name}: {exc}")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_project_id ON jobs(project_id)")

        # Legacy project bridge: ensure at least one default project exists if unlinked jobs exist
        cursor = conn.execute("SELECT COUNT(*) FROM jobs WHERE project_id IS NULL")
        unassigned_count = cursor.fetchone()[0]
        if unassigned_count > 0:
            cursor = conn.execute("SELECT project_id FROM projects WHERE project_id = 'proj_default'")
            if not cursor.fetchone():
                default_dir = get_project_dir("proj_default", "Default_Workspace")
                now = get_iso_now()
                conn.execute(
                    """
                    INSERT INTO projects (
                        project_id, name, description, folder_path,
                        hardware_preference, default_clip_count, default_duration,
                        default_aspect_ratio, default_caption_style,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "proj_default",
                        "Default Workspace",
                        "Default workspace preserving historical jobs",
                        str(default_dir.resolve()),
                        "auto",
                        3,
                        30,
                        "9:16",
                        "clean",
                        now,
                        now,
                    ),
                )
            # Link legacy jobs to default project
            conn.execute("UPDATE jobs SET project_id = 'proj_default' WHERE project_id IS NULL")

        # 3. Clip thumbnails table (Phase 22)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS clip_thumbnails (
                job_id TEXT NOT NULL,
                clip_id TEXT NOT NULL,
                project_id TEXT,
                thumbnail_path TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'auto',
                timestamp_seconds REAL,
                status TEXT NOT NULL DEFAULT 'ready',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (job_id, clip_id)
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_clip_thumbs_proj ON clip_thumbnails(project_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_clip_thumbs_job ON clip_thumbnails(job_id)")


def recover_interrupted_jobs():
    """Mark any jobs left in active status during previous server run as failed."""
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


def count_active_jobs(auto_recover_stale: bool = True) -> int:
    """Count jobs currently in active processing status, auto-recovering stale jobs."""
    with get_db() as conn:
        if auto_recover_stale:
            try:
                now_dt = datetime.now(timezone.utc)
                cursor = conn.execute(
                    "SELECT job_id, updated_at, created_at FROM jobs WHERE status IN ('queued', 'validating', 'downloading', 'transcribing', 'selecting')"
                )
                rows = cursor.fetchall()
                for r in rows:
                    ts = r["updated_at"] or r["created_at"]
                    if not ts:
                        continue
                    try:
                        dt = datetime.fromisoformat(ts)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        if (now_dt - dt).total_seconds() > 900:  # 15 minutes
                            conn.execute(
                                """
                                UPDATE jobs SET
                                    status = 'failed',
                                    stage = 'Timed out',
                                    message = 'Job timed out after exceeding maximum inactive threshold.',
                                    error_code = 'JOB_TIMEOUT',
                                    error_message = 'Job remained inactive in processing status for over 15 minutes.',
                                    error_action = 'Resubmit the job with CPU mode.'
                                WHERE job_id = ?
                                """,
                                (r["job_id"],),
                            )
                            logger.warning(f"Auto-recovered stale active job {r['job_id']} to failed status.")
                    except Exception:
                        pass
            except Exception as exc:
                logger.error(f"Error checking stale jobs: {exc}")

        cursor = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'validating', 'downloading', 'transcribing', 'selecting')"
        )
        return cursor.fetchone()[0]


# ---------------------------------------------------------------------------
# Project Management Functions (Feature 5, 8, 9)
# ---------------------------------------------------------------------------

def create_project(
    name: str,
    description: Optional[str] = None,
    hardware_preference: str = "auto",
    default_clip_count: int = 3,
    default_duration: int = 30,
    default_aspect_ratio: str = "9:16",
    default_caption_style: str = "clean",
) -> Dict[str, Any]:
    project_id = f"proj_{uuid.uuid4().hex[:12]}"
    folder = get_project_dir(project_id, name)
    now = get_iso_now()

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO projects (
                project_id, name, description, folder_path,
                hardware_preference, default_clip_count, default_duration,
                default_aspect_ratio, default_caption_style,
                source_media_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                name.strip() or "Untitled Project",
                description.strip() if description else None,
                str(folder.resolve()),
                hardware_preference if hardware_preference in ("auto", "cpu", "gpu") else "auto",
                max(1, min(30, default_clip_count)),
                default_duration if default_duration in settings.ALLOWED_DURATIONS else 30,
                default_aspect_ratio if default_aspect_ratio in settings.ALLOWED_ASPECT_RATIOS else "9:16",
                default_caption_style if default_caption_style in settings.ALLOWED_CAPTION_STYLES else "clean",
                json.dumps([]),
                now,
                now,
            ),
        )
    sync_project_json(project_id)
    return get_project(project_id)  # type: ignore


def get_project(project_id: str) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        cursor = conn.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,))
        row = cursor.fetchone()
        if not row:
            return None
        data = dict(row)
        data["source_media"] = json.loads(data["source_media_json"]) if data.get("source_media_json") else []

        # Fetch associated jobs
        cursor_jobs = conn.execute(
            "SELECT job_id, safe_filename, original_filename, status, stage, progress, created_at, target_clip_count FROM jobs WHERE project_id = ? ORDER BY created_at DESC",
            (project_id,),
        )
        data["jobs"] = [dict(j) for j in cursor_jobs.fetchall()]
        data["job_count"] = len(data["jobs"])
        return data


def list_projects() -> List[Dict[str, Any]]:
    with get_db() as conn:
        cursor = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC")
        rows = cursor.fetchall()
        projects = []
        for r in rows:
            data = dict(r)
            data["source_media"] = json.loads(data["source_media_json"]) if data.get("source_media_json") else []
            # Job counts
            c = conn.execute("SELECT COUNT(*) FROM jobs WHERE project_id = ?", (data["project_id"],)).fetchone()[0]
            data["job_count"] = c
            projects.append(data)
        return projects


def update_project(
    project_id: str,
    name: Optional[str] = None,
    description: Optional[str] = None,
    hardware_preference: Optional[str] = None,
    default_clip_count: Optional[int] = None,
    default_duration: Optional[int] = None,
    default_aspect_ratio: Optional[str] = None,
    default_caption_style: Optional[str] = None,
    source_media: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    current = get_project(project_id)
    if not current:
        return None

    now = get_iso_now()
    new_name = name.strip() if (name and name.strip()) else current["name"]
    new_folder_path = current["folder_path"]

    # If display name changes, attempt safe directory rename
    if name and name.strip() and name.strip() != current["name"]:
        old_dir = Path(current["folder_path"])
        new_dir = settings.PROJECTS_DIR / f"{sanitize_project_name(new_name)}_{project_id}"
        if old_dir.exists() and old_dir != new_dir and not new_dir.exists():
            try:
                old_dir.rename(new_dir)
                new_folder_path = str(new_dir.resolve())
            except Exception as exc:
                logger.warning(f"Could not rename project directory: {exc}")

    with get_db() as conn:
        conn.execute(
            """
            UPDATE projects SET
                name = ?,
                description = COALESCE(?, description),
                folder_path = ?,
                hardware_preference = COALESCE(?, hardware_preference),
                default_clip_count = COALESCE(?, default_clip_count),
                default_duration = COALESCE(?, default_duration),
                default_aspect_ratio = COALESCE(?, default_aspect_ratio),
                default_caption_style = COALESCE(?, default_caption_style),
                source_media_json = COALESCE(?, source_media_json),
                updated_at = ?
            WHERE project_id = ?
            """,
            (
                new_name,
                description,
                new_folder_path,
                hardware_preference,
                default_clip_count,
                default_duration,
                default_aspect_ratio,
                default_caption_style,
                json.dumps(source_media) if source_media is not None else None,
                now,
                project_id,
            ),
        )
    sync_project_json(project_id)
    return get_project(project_id)


def delete_project(project_id: str) -> bool:
    """Safely delete project and remove its project folder inside PROJECTS_DIR."""
    proj = get_project(project_id)
    if not proj:
        return False

    # Check for actively running jobs
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE project_id = ? AND status IN ('queued', 'validating', 'downloading', 'transcribing', 'selecting')",
            (project_id,),
        )
        if cursor.fetchone()[0] > 0:
            raise RuntimeError(f"Cannot delete project '{proj['name']}': active job is currently running.")

    # Remove project directory safely
    folder = Path(proj["folder_path"]).resolve()
    if is_safe_project_dir(folder) and folder.exists():
        try:
            shutil.rmtree(folder, ignore_errors=True)
        except Exception as exc:
            logger.warning(f"Failed to fully delete project directory {folder}: {exc}")

    # Remove database entries
    with get_db() as conn:
        conn.execute("DELETE FROM jobs WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM projects WHERE project_id = ?", (project_id,))

    return True


def sync_project_json(project_id: str):
    """Atomically export project.json into the project directory."""
    proj = get_project(project_id)
    if not proj:
        return
    folder = Path(proj["folder_path"])
    folder.mkdir(parents=True, exist_ok=True)
    target_json = folder / "project.json"
    tmp_json = folder / "project.tmp.json"
    try:
        with open(tmp_json, "w", encoding="utf-8") as f:
            json.dump(proj, f, indent=2, ensure_ascii=False)
        tmp_json.replace(target_json)
    except Exception as exc:
        logger.warning(f"Error syncing project.json for {project_id}: {exc}")
    finally:
        if tmp_json.exists():
            try:
                tmp_json.unlink()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Job Storage Functions
# ---------------------------------------------------------------------------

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
    project_id: Optional[str] = None,
    target_clip_count: int = 3,
    hardware_mode: str = "cpu",
    actual_device: str = "cpu",
    actual_compute_type: str = "int8",
) -> Dict[str, Any]:
    now = get_iso_now()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO jobs (
                job_id, project_id, original_filename, safe_filename, source_path,
                file_size_bytes, durations_json, aspect_ratio, caption_style,
                instructions, status, stage, progress, message,
                metadata_json, transcript_summary_json, candidate_summary_json,
                target_clip_count, hardware_mode, actual_device, actual_compute_type,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                project_id,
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
                target_clip_count,
                hardware_mode,
                actual_device,
                actual_compute_type,
                now,
                now,
            ),
        )
    if project_id:
        sync_project_json(project_id)
    return get_job(job_id)  # type: ignore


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
    eta_seconds: Optional[float] = None,
    elapsed_seconds: Optional[float] = None,
    stage_progress: Optional[float] = None,
    completed_clips_count: Optional[int] = None,
    actual_device: Optional[str] = None,
    actual_compute_type: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    # Protect terminal states: once cancelled or failed, job must not revert to active or completed
    current = get_job(job_id)
    if current:
        curr_status = current.get("status")
        if curr_status in ("cancelled", "failed") and status not in ("cancelled", "failed"):
            logger.info(f"Ignoring non-terminal status update '{status}' for job {job_id} already in terminal state '{curr_status}'")
            return current
        if curr_status == "cancelled" and status != "cancelled":
            logger.info(f"Ignoring status update '{status}' for cancelled job {job_id}")
            return current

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
                eta_seconds = COALESCE(?, eta_seconds),
                elapsed_seconds = COALESCE(?, elapsed_seconds),
                stage_progress = COALESCE(?, stage_progress),
                completed_clips_count = COALESCE(?, completed_clips_count),
                actual_device = COALESCE(?, actual_device),
                actual_compute_type = COALESCE(?, actual_compute_type),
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
                eta_seconds,
                elapsed_seconds,
                stage_progress,
                completed_clips_count,
                actual_device,
                actual_compute_type,
                now,
                job_id,
            ),
        )
    return get_job(job_id)


def cancel_job_in_db(job_id: str, reason: str = "User requested cancellation") -> Optional[Dict[str, Any]]:
    """Persist cancelled state in SQLite."""
    now = get_iso_now()
    with get_db() as conn:
        conn.execute(
            """
            UPDATE jobs SET
                status = 'cancelled',
                stage = 'Cancelled',
                message = ?,
                cancellation_reason = ?,
                cancelled_at = ?,
                eta_seconds = NULL,
                updated_at = ?
            WHERE job_id = ?
            """,
            (
                f"Job was cancelled: {reason}",
                reason,
                now,
                now,
                job_id,
            ),
        )
    return get_job(job_id)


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
        cursor = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,))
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


def save_clip_thumbnail_record(
    job_id: str,
    clip_id: str,
    project_id: Optional[str],
    thumbnail_path: str,
    source_type: str = "auto",
    timestamp_seconds: Optional[float] = None,
    status: str = "ready",
) -> Dict[str, Any]:
    """Persist or update clip thumbnail record in SQLite."""
    now = get_iso_now()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO clip_thumbnails (
                job_id, clip_id, project_id, thumbnail_path,
                source_type, timestamp_seconds, status,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id, clip_id) DO UPDATE SET
                project_id = coalesce(excluded.project_id, clip_thumbnails.project_id),
                thumbnail_path = excluded.thumbnail_path,
                source_type = excluded.source_type,
                timestamp_seconds = excluded.timestamp_seconds,
                status = excluded.status,
                updated_at = excluded.updated_at
            """,
            (
                job_id,
                clip_id,
                project_id,
                str(thumbnail_path),
                source_type,
                timestamp_seconds,
                status,
                now,
                now,
            ),
        )
    return get_clip_thumbnail_record(job_id, clip_id) or {}


def get_clip_thumbnail_record(job_id: str, clip_id: str) -> Optional[Dict[str, Any]]:
    """Retrieve thumbnail record for a clip."""
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT * FROM clip_thumbnails WHERE job_id = ? AND clip_id = ?",
            (job_id, clip_id),
        )
        row = cursor.fetchone()
        return dict(row) if row else None


def list_project_thumbnails(project_id: str) -> List[Dict[str, Any]]:
    """Retrieve all thumbnail records associated with a project."""
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT * FROM clip_thumbnails WHERE project_id = ? ORDER BY updated_at DESC",
            (project_id,),
        )
        return [dict(r) for r in cursor.fetchall()]

