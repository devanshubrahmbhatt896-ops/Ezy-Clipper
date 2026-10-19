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

import threading

logger = logging.getLogger("ezy_clipper.storage")

_job_candidates_locks: Dict[str, threading.Lock] = {}
_job_candidates_guard = threading.Lock()


def get_job_candidates_lock(job_id: str) -> threading.Lock:
    """Return a mutex lock for candidates.json modifications within a specific job."""
    clean_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    with _job_candidates_guard:
        if clean_id not in _job_candidates_locks:
            _job_candidates_locks[clean_id] = threading.Lock()
        return _job_candidates_locks[clean_id]


def atomic_write_json(output_path: Path, data: Any, indent: int = 2, ensure_ascii: bool = False) -> None:
    """
    Atomically write JSON data to output_path using a unique temporary file
    in the same directory, flushed and synced to disk before atomic replacement.
    Includes a brief retry loop for Windows file-sharing contention.
    """
    import time
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(f"{output_path.name}.tmp_{os.getpid()}_{uuid.uuid4().hex}")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent, ensure_ascii=ensure_ascii)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(6):
            try:
                os.replace(tmp_path, output_path)
                break
            except (PermissionError, OSError) as exc:
                if attempt == 5:
                    raise
                time.sleep(0.01 * (attempt + 1))
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def get_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_db():
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Automatic backward-compatible migration: if legacy clipper.db exists and ezy_clipper.db does not, migrate
    legacy_db = settings.DATA_DIR / "clipper.db"
    new_db = settings.DATA_DIR / "ezy_clipper.db"
    if legacy_db.exists() and not new_db.exists() and settings.DB_PATH == new_db:
        try:
            shutil.copy2(legacy_db, new_db)
            logger.info("Migrated legacy database %s to %s", legacy_db, new_db)
        except Exception as mig_err:
            logger.warning("Could not auto-migrate legacy database: %s", mig_err)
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
            ("smart_framing", "INTEGER DEFAULT 1"),
            ("attempt_count", "INTEGER DEFAULT 0"),
            ("last_checkpoint", "TEXT"),
            ("last_error_category", "TEXT"),
            ("recovery_history_json", "TEXT"),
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

        # 4. Editor Projects table (Phase 11 & 12)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS editor_projects (
                project_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                aspect_ratio TEXT NOT NULL DEFAULT '9:16',
                width INTEGER NOT NULL DEFAULT 1080,
                height INTEGER NOT NULL DEFAULT 1920,
                fps REAL NOT NULL DEFAULT 30.0,
                playhead_seconds REAL NOT NULL DEFAULT 0.0,
                selected_clip_id TEXT,
                media_pool_json TEXT NOT NULL DEFAULT '[]',
                tracks_json TEXT NOT NULL DEFAULT '[]',
                clips_json TEXT NOT NULL DEFAULT '[]',
                text_elements_json TEXT NOT NULL DEFAULT '[]',
                parent_job_id TEXT,
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_editor_projects_updated ON editor_projects(updated_at)")
        cursor_ep = conn.execute("PRAGMA table_info(editor_projects)")
        ep_cols = [row["name"] for row in cursor_ep.fetchall()]
        if "version" not in ep_cols:
            try:
                conn.execute("ALTER TABLE editor_projects ADD COLUMN version INTEGER NOT NULL DEFAULT 1")
            except Exception as exc:
                logger.debug(f"Migration note for editor_projects version column: {exc}")
        if "text_elements_json" not in ep_cols:
            try:
                conn.execute("ALTER TABLE editor_projects ADD COLUMN text_elements_json TEXT NOT NULL DEFAULT '[]'")
            except Exception as exc:
                logger.debug(f"Migration note for editor_projects text_elements_json column: {exc}")

        # 5. Editor Render Jobs table (Phase 13 Multitrack Composition)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS editor_render_jobs (
                render_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                project_version INTEGER NOT NULL,
                status TEXT NOT NULL,
                stage TEXT NOT NULL,
                progress REAL DEFAULT 0.0,
                error_code TEXT,
                error_message TEXT,
                error_action TEXT,
                encoder_used TEXT,
                output_path TEXT,
                file_size_bytes INTEGER DEFAULT 0,
                duration_seconds REAL DEFAULT 0.0,
                width INTEGER DEFAULT 1080,
                height INTEGER DEFAULT 1920,
                fps REAL DEFAULT 30.0,
                settings_json TEXT NOT NULL DEFAULT '{}',
                composition_manifest_json TEXT NOT NULL DEFAULT '{}',
                attempt_count INTEGER DEFAULT 0,
                last_checkpoint TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_editor_render_jobs_proj ON editor_render_jobs(project_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_editor_render_jobs_status ON editor_render_jobs(status)")



def recover_interrupted_jobs() -> int:
    """Inspect and recover any jobs left in active status during previous server run."""
    try:
        from app.recovery import recover_interrupted_jobs_safely
        return recover_interrupted_jobs_safely()
    except Exception as exc:
        logger.error("Error in recover_interrupted_jobs_safely, falling back: %s", exc)
        with get_db() as conn:
            cur = conn.execute(
                """
                UPDATE jobs SET
                    status = 'failed',
                    stage = 'Interrupted',
                    message = 'Job was interrupted by unexpected server restart',
                    error_code = 'SERVER_INTERRUPTED',
                    error_message = 'Job did not finish processing before server restart.'
                WHERE status IN ('queued', 'validating', 'downloading', 'transcribing', 'selecting', 'rendering')
                """
            )
            return cur.rowcount


def count_active_jobs(auto_recover_stale: bool = True) -> int:
    """Count jobs currently in active processing status, auto-recovering stale jobs."""
    with get_db() as conn:
        if auto_recover_stale:
            try:
                now_dt = datetime.now(timezone.utc)
                cursor = conn.execute(
                    "SELECT job_id, updated_at, created_at FROM jobs WHERE status IN ('queued', 'validating', 'downloading', 'transcribing', 'selecting', 'rendering')"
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
    target_json = folder / "project.json"
    try:
        atomic_write_json(target_json, proj, indent=2, ensure_ascii=False)
    except Exception as exc:
        logger.warning(f"Error syncing project.json for {project_id}: {exc}")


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
    smart_framing: bool = True,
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
                smart_framing, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                1 if smart_framing else 0,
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
    attempt_count: Optional[int] = None,
    last_checkpoint: Optional[str] = None,
    last_error_category: Optional[str] = None,
    recovery_history: Optional[List[Dict[str, Any]]] = None,
    force_reopen: bool = False,
) -> Optional[Dict[str, Any]]:
    # Protect terminal states: once completed, cancelled, or failed, job must not be overwritten by late updates
    current = get_job(job_id)
    if current:
        curr_status = current.get("status")
        # Cancelled is strictly permanent: never reopened under any circumstances
        if curr_status == "cancelled" and status != "cancelled":
            logger.info(f"Ignoring status update '{status}' for cancelled job {job_id}")
            return current
        # Completed jobs must never be changed back to running or recovering
        if curr_status == "completed" and status != "completed" and not force_reopen:
            logger.info(f"Ignoring status update '{status}' for completed job {job_id}")
            return current
        # Failed jobs cannot transition to running without explicit recovery
        if curr_status == "failed" and status not in ("failed", "recovering", "retrying") and not force_reopen:
            logger.info(f"Ignoring non-terminal status update '{status}' for job {job_id} already in terminal state '{curr_status}'")
            return current

    now = get_iso_now()
    with get_db() as conn:
        metadata_str = json.dumps(metadata) if metadata is not None else None
        transcript_str = json.dumps(transcript_summary) if transcript_summary is not None else None
        candidate_str = json.dumps(candidate_summary) if candidate_summary is not None else None
        recovery_str = json.dumps(recovery_history) if recovery_history is not None else None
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
                attempt_count = COALESCE(?, attempt_count),
                last_checkpoint = COALESCE(?, last_checkpoint),
                last_error_category = COALESCE(?, last_error_category),
                recovery_history_json = COALESCE(?, recovery_history_json),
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
                attempt_count,
                last_checkpoint,
                last_error_category,
                recovery_str,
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
        data["smart_framing"] = bool(data.get("smart_framing", 1))
        data["attempt_count"] = int(data.get("attempt_count") or 0)
        data["last_checkpoint"] = data.get("last_checkpoint")
        data["last_error_category"] = data.get("last_error_category")
        data["recovery_history"] = (
            json.loads(data["recovery_history_json"])
            if data.get("recovery_history_json")
            else []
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


# ---------------------------------------------------------------------------
# Phase 11 Built-in Video Editor Persistence
# ---------------------------------------------------------------------------

def get_editor_project_dir(project_id: str) -> Path:
    """Resolve and create isolated directory for an editor project."""
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    proj_dir = settings.DATA_DIR / "editor_projects" / clean_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    return proj_dir


def create_editor_project(
    name: str,
    aspect_ratio: str = "9:16",
    width: Optional[int] = None,
    height: Optional[int] = None,
    fps: float = 30.0,
    parent_job_id: Optional[str] = None,
    media_pool: Optional[List[Dict[str, Any]]] = None,
    tracks: Optional[List[Dict[str, Any]]] = None,
    clips: Optional[List[Dict[str, Any]]] = None,
    text_elements: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Create and persist a new non-destructive editor project."""
    project_id = f"edproj_{uuid.uuid4().hex[:12]}"
    clean_name = name.strip() if name and name.strip() else "Untitled Project"

    # Default dimensions based on aspect ratio
    ratio_dims = {
        "9:16": (1080, 1920),
        "16:9": (1920, 1080),
        "1:1": (1080, 1080),
        "4:5": (1080, 1350),
    }
    def_w, def_h = ratio_dims.get(aspect_ratio, (1080, 1920))
    resolved_w = width if (width and width >= 120) else def_w
    resolved_h = height if (height and height >= 120) else def_h

    # Default tracks if none supplied (Video, Audio, and Text tracks)
    default_tracks = [
        {"track_id": "track_v1", "name": "Video 1", "track_type": "video", "z_order": 0, "muted": False, "locked": False},
        {"track_id": "track_a1", "name": "Audio 1", "track_type": "audio", "z_order": 1, "muted": False, "locked": False},
        {"track_id": "track_txt_1", "name": "Captions & Text", "track_type": "text", "z_order": 2, "muted": False, "locked": False},
    ]
    resolved_tracks = tracks if tracks is not None else default_tracks
    resolved_media = media_pool if media_pool is not None else []
    resolved_clips = clips if clips is not None else []
    resolved_text = text_elements if text_elements is not None else []

    now = get_iso_now()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO editor_projects (
                project_id, name, aspect_ratio, width, height, fps,
                playhead_seconds, selected_clip_id, media_pool_json,
                tracks_json, clips_json, text_elements_json, parent_job_id, version,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                clean_name,
                aspect_ratio,
                resolved_w,
                resolved_h,
                float(fps) if fps > 0 else 30.0,
                0.0,
                None,
                json.dumps(resolved_media),
                json.dumps(resolved_tracks),
                json.dumps(resolved_clips),
                json.dumps(resolved_text),
                parent_job_id,
                1,
                now,
                now,
            ),
        )

    sync_editor_project_json(project_id)
    proj = get_editor_project(project_id)
    if not proj:
        raise RuntimeError(f"Failed retrieving newly created editor project {project_id}")
    return proj


def get_editor_project(project_id: str) -> Optional[Dict[str, Any]]:
    """Retrieve editor project with parsed JSON and runtime media availability check."""
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    with get_db() as conn:
        cursor = conn.execute("SELECT * FROM editor_projects WHERE project_id = ?", (clean_id,))
        row = cursor.fetchone()
        if not row:
            return None
        data = dict(row)
        try:
            data["media_pool"] = json.loads(data["media_pool_json"]) if data.get("media_pool_json") else []
        except Exception:
            data["media_pool"] = []
        try:
            data["tracks"] = json.loads(data["tracks_json"]) if data.get("tracks_json") else []
        except Exception:
            data["tracks"] = []
        try:
            data["clips"] = json.loads(data["clips_json"]) if data.get("clips_json") else []
        except Exception:
            data["clips"] = []
        try:
            data["text_elements"] = json.loads(data["text_elements_json"]) if data.get("text_elements_json") else []
        except Exception:
            data["text_elements"] = []

        # Runtime source file availability check
        for asset in data["media_pool"]:
            fpath = asset.get("file_path")
            if fpath:
                asset["exists"] = Path(fpath).exists()
            else:
                asset["exists"] = False

        return data


def list_editor_projects() -> List[Dict[str, Any]]:
    """List all editor projects sorted by last updated timestamp."""
    with get_db() as conn:
        cursor = conn.execute("SELECT * FROM editor_projects ORDER BY updated_at DESC")
        rows = cursor.fetchall()
        result = []
        for r in rows:
            data = dict(r)
            try:
                data["media_pool"] = json.loads(data["media_pool_json"]) if data.get("media_pool_json") else []
            except Exception:
                data["media_pool"] = []
            try:
                data["tracks"] = json.loads(data["tracks_json"]) if data.get("tracks_json") else []
            except Exception:
                data["tracks"] = []
            try:
                data["clips"] = json.loads(data["clips_json"]) if data.get("clips_json") else []
            except Exception:
                data["clips"] = []
            try:
                data["text_elements"] = json.loads(data["text_elements_json"]) if data.get("text_elements_json") else []
            except Exception:
                data["text_elements"] = []
            result.append(data)
        return result


def update_editor_project(
    project_id: str,
    updates: Dict[str, Any],
    expected_version: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Update an editor project with optimistic concurrency protection.
    Raises ValueError on version mismatch.
    """
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    current = get_editor_project(clean_id)
    if not current:
        return None

    if expected_version is not None and current.get("version") != expected_version:
        raise ValueError(
            f"CONCURRENCY_CONFLICT: Project was modified by another operation (current version: {current.get('version')}, expected: {expected_version})."
        )

    now = get_iso_now()
    new_version = int(current.get("version", 1)) + 1

    new_name = updates.get("name", current["name"])
    if isinstance(new_name, str):
        new_name = new_name.strip() or current["name"]

    new_aspect_ratio = updates.get("aspect_ratio", current["aspect_ratio"])
    new_width = updates.get("width", current["width"])
    new_height = updates.get("height", current["height"])
    new_fps = updates.get("fps", current["fps"])
    new_playhead = updates.get("playhead_seconds", current["playhead_seconds"])
    new_selected = updates.get("selected_clip_id", current.get("selected_clip_id"))

    media_pool = updates.get("media_pool")
    media_json = json.dumps(media_pool) if media_pool is not None else current.get("media_pool_json")

    tracks = updates.get("tracks")
    tracks_json = json.dumps(tracks) if tracks is not None else current.get("tracks_json")

    clips = updates.get("clips")
    clips_json = json.dumps(clips) if clips is not None else current.get("clips_json")

    text_elements = updates.get("text_elements")
    text_elements_json = json.dumps(text_elements) if text_elements is not None else current.get("text_elements_json", "[]")

    with get_db() as conn:
        conn.execute(
            """
            UPDATE editor_projects SET
                name = ?,
                aspect_ratio = ?,
                width = ?,
                height = ?,
                fps = ?,
                playhead_seconds = ?,
                selected_clip_id = ?,
                media_pool_json = ?,
                tracks_json = ?,
                clips_json = ?,
                text_elements_json = ?,
                version = ?,
                updated_at = ?
            WHERE project_id = ?
            """,
            (
                new_name,
                new_aspect_ratio,
                new_width,
                new_height,
                new_fps,
                new_playhead,
                new_selected,
                media_json,
                tracks_json,
                clips_json,
                text_elements_json,
                new_version,
                now,
                clean_id,
            ),
        )

    sync_editor_project_json(clean_id)
    return get_editor_project(clean_id)


def delete_editor_project(project_id: str) -> bool:
    """
    Safely delete editor project record and its project.json folder.
    Leaves original source media files in editor_media or jobs untouched.
    """
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    proj = get_editor_project(clean_id)
    if not proj:
        return False

    with get_db() as conn:
        conn.execute("DELETE FROM editor_projects WHERE project_id = ?", (clean_id,))

    # Remove the dedicated editor project folder
    proj_dir = settings.DATA_DIR / "editor_projects" / clean_id
    if proj_dir.exists():
        try:
            shutil.rmtree(proj_dir, ignore_errors=True)
        except Exception as exc:
            logger.warning(f"Failed deleting editor project folder {proj_dir}: {exc}")

    return True


def sync_editor_project_json(project_id: str) -> None:
    """Atomically export editor project state to project.json in its directory."""
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    proj = get_editor_project(clean_id)
    if not proj:
        return
    proj_dir = get_editor_project_dir(clean_id)
    target_json = proj_dir / "project.json"
    try:
        atomic_write_json(target_json, proj, indent=2, ensure_ascii=False)
    except Exception as exc:
        logger.warning(f"Error syncing editor project.json for {clean_id}: {exc}")


# ---------------------------------------------------------------------------
# Phase 13 Multitrack Composition Render Jobs Storage
# ---------------------------------------------------------------------------

def create_editor_render_job(
    render_id: str,
    project_id: str,
    project_version: int,
    settings_dict: Dict[str, Any],
    composition_manifest: Dict[str, Any],
    width: int,
    height: int,
    fps: float,
) -> Dict[str, Any]:
    """Create a new editor render job record in queued status."""
    clean_render_id = re.sub(r"[^a-zA-Z0-9_\-]", "", render_id)
    clean_proj_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    now = get_iso_now()

    settings_json = json.dumps(settings_dict or {})
    manifest_json = json.dumps(composition_manifest or {})

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO editor_render_jobs (
                render_id, project_id, project_version,
                status, stage, progress,
                settings_json, composition_manifest_json,
                width, height, fps,
                attempt_count, last_checkpoint,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_render_id,
                clean_proj_id,
                int(project_version),
                "queued",
                "Queued for multitrack render",
                0.0,
                settings_json,
                manifest_json,
                int(width),
                int(height),
                float(fps),
                0,
                "created",
                now,
                now,
            ),
        )

    return get_editor_render_job(clean_render_id)  # type: ignore[return-value]


def get_editor_render_job(render_id: str) -> Optional[Dict[str, Any]]:
    """Retrieve editor render job record by ID."""
    clean_render_id = re.sub(r"[^a-zA-Z0-9_\-]", "", render_id)
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT * FROM editor_render_jobs WHERE render_id = ?",
            (clean_render_id,),
        )
        row = cursor.fetchone()
        if not row:
            return None
        data = dict(row)

    # Attach download_url if completed and file exists
    if data["status"] == "completed" and data.get("output_path"):
        data["download_url"] = f"/api/editor/projects/{data['project_id']}/render/{clean_render_id}/download"
    else:
        data["download_url"] = None

    return data


def list_editor_render_jobs(project_id: str) -> List[Dict[str, Any]]:
    """List all render jobs associated with an editor project."""
    clean_proj_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT * FROM editor_render_jobs WHERE project_id = ? ORDER BY created_at DESC",
            (clean_proj_id,),
        )
        rows = cursor.fetchall()

    results = []
    for r in rows:
        data = dict(r)
        if data["status"] == "completed" and data.get("output_path"):
            data["download_url"] = f"/api/editor/projects/{data['project_id']}/render/{data['render_id']}/download"
        else:
            data["download_url"] = None
        results.append(data)
    return results


def update_editor_render_job(
    render_id: str,
    status: Optional[str] = None,
    stage: Optional[str] = None,
    progress: Optional[float] = None,
    error_code: Optional[str] = None,
    error_message: Optional[str] = None,
    error_action: Optional[str] = None,
    encoder_used: Optional[str] = None,
    output_path: Optional[str] = None,
    file_size_bytes: Optional[int] = None,
    duration_seconds: Optional[float] = None,
    last_checkpoint: Optional[str] = None,
    attempt_increment: bool = False,
) -> Optional[Dict[str, Any]]:
    """Atomically update editor render job progress, state, or results."""
    clean_render_id = re.sub(r"[^a-zA-Z0-9_\-]", "", render_id)
    current = get_editor_render_job(clean_render_id)
    if not current:
        return None

    now = get_iso_now()
    new_status = status if status is not None else current["status"]
    new_stage = stage if stage is not None else current["stage"]
    new_progress = float(progress) if progress is not None else current["progress"]
    new_err_code = error_code if error_code is not None else current["error_code"]
    new_err_msg = error_message if error_message is not None else current["error_message"]
    new_err_act = error_action if error_action is not None else current["error_action"]
    new_encoder = encoder_used if encoder_used is not None else current["encoder_used"]
    new_output = output_path if output_path is not None else current["output_path"]
    new_size = int(file_size_bytes) if file_size_bytes is not None else current["file_size_bytes"]
    new_duration = float(duration_seconds) if duration_seconds is not None else current["duration_seconds"]
    new_checkpoint = last_checkpoint if last_checkpoint is not None else current["last_checkpoint"]
    new_attempts = current["attempt_count"] + 1 if attempt_increment else current["attempt_count"]

    with get_db() as conn:
        conn.execute(
            """
            UPDATE editor_render_jobs SET
                status = ?,
                stage = ?,
                progress = ?,
                error_code = ?,
                error_message = ?,
                error_action = ?,
                encoder_used = ?,
                output_path = ?,
                file_size_bytes = ?,
                duration_seconds = ?,
                attempt_count = ?,
                last_checkpoint = ?,
                updated_at = ?
            WHERE render_id = ?
            """,
            (
                new_status,
                new_stage,
                new_progress,
                new_err_code,
                new_err_msg,
                new_err_act,
                new_encoder,
                new_output,
                new_size,
                new_duration,
                new_attempts,
                new_checkpoint,
                now,
                clean_render_id,
            ),
        )

    return get_editor_render_job(clean_render_id)


def recover_interrupted_editor_render_jobs() -> int:
    """Recover editor render jobs left in active state across server restarts."""
    active_statuses = ("queued", "validating", "rendering", "finalizing")
    with get_db() as conn:
        cursor = conn.execute(
            f"SELECT * FROM editor_render_jobs WHERE status IN ({','.join('?' for _ in active_statuses)})",
            active_statuses,
        )
        active_jobs = [dict(r) for r in cursor.fetchall()]

    recovered_count = 0
    for rj in active_jobs:
        rid = rj["render_id"]
        out_p = rj.get("output_path")
        # If output file exists, is non-empty, and valid, mark as completed
        if out_p and Path(out_p).exists() and Path(out_p).stat().st_size > 1024:
            try:
                from app.media import probe_video
                meta = probe_video(Path(out_p))
                if meta and meta.get("duration_seconds", 0) > 0:
                    update_editor_render_job(
                        render_id=rid,
                        status="completed",
                        stage="Render finalized (recovered from disk)",
                        progress=1.0,
                        file_size_bytes=Path(out_p).stat().st_size,
                        duration_seconds=float(meta["duration_seconds"]),
                        last_checkpoint="finalized",
                    )
                    recovered_count += 1
                    continue
            except Exception:
                pass

        # Otherwise mark as failed due to server restart
        update_editor_render_job(
            render_id=rid,
            status="failed",
            stage="Interrupted",
            progress=rj.get("progress", 0.0),
            error_code="SERVER_INTERRUPTED",
            error_message="Render job was interrupted by server restart.",
            error_action="Click Retry Render to restart rendering.",
            last_checkpoint="interrupted",
        )
        recovered_count += 1

    return recovered_count
