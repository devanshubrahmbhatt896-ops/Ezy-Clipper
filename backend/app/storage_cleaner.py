import logging
import os
import re
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings

logger = logging.getLogger("ezy_clipper.storage_cleaner")

# Job statuses considered actively running
ACTIVE_JOB_STATUSES = {
    "queued",
    "validating",
    "downloading",
    "transcribing",
    "selecting",
    "rendering",
}


def get_path_size(path: Path) -> int:
    """Calculate recursive size of file or directory in bytes safely."""
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    try:
        for entry in path.rglob("*"):
            if entry.is_file() and not entry.is_symlink():
                try:
                    total += entry.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def get_jobs_status_map() -> Dict[str, Dict[str, Any]]:
    """Query jobs table from SQLite to map job_id -> status and project_id."""
    if not settings.DB_PATH.exists():
        return {}
    try:
        conn = sqlite3.connect(str(settings.DB_PATH), timeout=5.0)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT job_id, status, project_id, safe_filename, created_at FROM jobs")
        rows = {row["job_id"]: dict(row) for row in cursor.fetchall()}
        conn.close()
        return rows
    except Exception as exc:
        logger.warning(f"Failed to query jobs status for storage cleaner: {exc}")
        return {}


def is_path_safe_for_deletion(target_path: Path) -> bool:
    """
    Validate that target_path is strictly within permitted temporary or job directories,
    never escaping into projects, system directories, or database.
    """
    try:
        resolved = target_path.resolve()
        # Reject UNC paths
        str_p = str(resolved)
        if str_p.startswith("\\\\") or str_p.startswith("//"):
            return False

        # Strictly reject root directory, database path, and model weights
        if resolved == settings.DB_PATH.resolve():
            return False
        if resolved == settings.WHISPER_MODELS_DIR.resolve() or settings.WHISPER_MODELS_DIR.resolve() in resolved.parents:
            return False
        if resolved == settings.PROJECTS_DIR.resolve() or settings.PROJECTS_DIR.resolve() in resolved.parents:
            return False

        # Permitted boundaries: strictly within JOBS_DIR or system temp dir
        allowed_parents = [
            settings.JOBS_DIR.resolve(),
            Path(os.environ.get("TEMP", "/tmp")).resolve(),
        ]
        return any(parent in resolved.parents for parent in allowed_parents)
    except Exception:
        return False


def get_storage_stats() -> Dict[str, Any]:
    """
    Comprehensive disk usage analysis across jobs, projects, models, and temporary files.
    """
    jobs_dir_size = get_path_size(settings.JOBS_DIR)
    projects_dir_size = get_path_size(settings.PROJECTS_DIR)
    downloads_dir_size = get_path_size(settings.DOWNLOADS_DIR)
    models_dir_size = get_path_size(settings.WHISPER_MODELS_DIR)
    db_size = get_path_size(settings.DB_PATH)
    data_dir_total = get_path_size(settings.DATA_DIR)

    # Disk volume statistics
    try:
        disk_usage = shutil.disk_usage(str(settings.DATA_DIR))
        disk_total = disk_usage.total
        disk_free = disk_usage.free
        disk_used = disk_usage.used
    except Exception:
        disk_total, disk_free, disk_used = 0, 0, 0

    jobs_map = get_jobs_status_map()
    active_jobs = [jid for jid, info in jobs_map.items() if info.get("status") in ACTIVE_JOB_STATUSES]
    failed_jobs = [jid for jid, info in jobs_map.items() if info.get("status") in ("failed", "cancelled")]

    # Calculate failed jobs storage
    failed_jobs_bytes = 0
    for fid in failed_jobs:
        fdir = settings.JOBS_DIR / fid
        if fdir.exists():
            failed_jobs_bytes += get_path_size(fdir)

    # Calculate temporary files storage
    temp_files_count = 0
    temp_files_bytes = 0
    temp_patterns = ("*.tmp", "*.part", "*.temp", "*.tmp_*", "temp_*.mp4", "clip_temp_*.mp4", "clipper_export_*.zip", "ezy_clipper_export_*.zip")

    if settings.JOBS_DIR.exists():
        for pattern in temp_patterns:
            for tf in settings.JOBS_DIR.rglob(pattern):
                if tf.is_file() and not tf.is_symlink():
                    try:
                        temp_files_count += 1
                        temp_files_bytes += tf.stat().st_size
                    except OSError:
                        pass

    return {
        "data_dir": str(settings.DATA_DIR),
        "total_used_bytes": data_dir_total,
        "breakdown": {
            "jobs_bytes": jobs_dir_size,
            "projects_bytes": projects_dir_size,
            "downloads_bytes": downloads_dir_size,
            "models_bytes": models_dir_size,
            "db_bytes": db_size,
            "temp_artifacts_bytes": temp_files_bytes,
            "failed_jobs_bytes": failed_jobs_bytes,
        },
        "volume": {
            "total_bytes": disk_total,
            "free_bytes": disk_free,
            "used_bytes": disk_used,
        },
        "counts": {
            "total_jobs": len(jobs_map),
            "active_jobs": len(active_jobs),
            "failed_jobs": len(failed_jobs),
            "temp_files": temp_files_count,
        },
        "active_jobs": active_jobs,
    }


def clean_storage_artifacts(
    clean_temp: bool = True,
    clean_failed_jobs: bool = False,
    job_id: Optional[str] = None,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """
    Safely clean temporary files and obsolete job workspaces.
    Strictly preserves saved projects, original source media, and active jobs.
    """
    jobs_map = get_jobs_status_map()
    active_job_ids = {jid for jid, info in jobs_map.items() if info.get("status") in ACTIVE_JOB_STATUSES}

    items_to_delete: List[Dict[str, Any]] = []
    active_skipped = 0

    # 1. Specific job workspace cleanup
    if job_id:
        clean_jid = re.sub(r"[^a-zA-Z0-9_\-]", "", job_id)
        if clean_jid in active_job_ids:
            return {
                "success": False,
                "error": {
                    "code": "JOB_ACTIVE",
                    "message": f"Cannot clean job '{clean_jid}' while it is actively processing.",
                    "action": "Wait for job completion or cancel it before cleanup.",
                },
                "dry_run": dry_run,
                "reclaimed_bytes": 0,
                "deleted_files_count": 0,
                "deleted_dirs_count": 0,
                "items": [],
            }
        target_job_dir = settings.JOBS_DIR / clean_jid
        if target_job_dir.exists() and is_path_safe_for_deletion(target_job_dir):
            sz = get_path_size(target_job_dir)
            items_to_delete.append(
                {
                    "path": str(target_job_dir),
                    "name": target_job_dir.name,
                    "type": "directory",
                    "category": "specific_job",
                    "size_bytes": sz,
                }
            )

    # 2. Failed job workspaces cleanup
    if clean_failed_jobs:
        failed_ids = {jid for jid, info in jobs_map.items() if info.get("status") in ("failed", "cancelled")}
        for fid in failed_ids:
            if fid in active_job_ids:
                active_skipped += 1
                continue
            fdir = settings.JOBS_DIR / fid
            if fdir.exists() and is_path_safe_for_deletion(fdir):
                sz = get_path_size(fdir)
                items_to_delete.append(
                    {
                        "path": str(fdir),
                        "name": fdir.name,
                        "type": "directory",
                        "category": "failed_job",
                        "size_bytes": sz,
                    }
                )

    # 3. Temporary files cleanup (.tmp, .part, .temp, temp_*.mp4)
    if clean_temp and settings.JOBS_DIR.exists():
        temp_patterns = ("*.tmp", "*.part", "*.temp", "*.tmp_*", "temp_*.mp4", "clip_temp_*.mp4", "clipper_export_*.zip", "ezy_clipper_export_*.zip")
        for pattern in temp_patterns:
            for tf in settings.JOBS_DIR.rglob(pattern):
                if not tf.is_file() or tf.is_symlink():
                    continue

                # Check if this temporary file belongs to an active job workspace
                parent_job = None
                for p in tf.parents:
                    if p.parent == settings.JOBS_DIR:
                        parent_job = p.name
                        break

                if parent_job and parent_job in active_job_ids:
                    active_skipped += 1
                    continue

                if is_path_safe_for_deletion(tf):
                    try:
                        sz = tf.stat().st_size
                    except OSError:
                        sz = 0
                    items_to_delete.append(
                        {
                            "path": str(tf),
                            "name": tf.name,
                            "type": "file",
                            "category": "temp_artifact",
                            "size_bytes": sz,
                        }
                    )

    # Execute deletion if not dry run
    reclaimed_bytes = 0
    deleted_files = 0
    deleted_dirs = 0

    if not dry_run:
        for item in items_to_delete:
            p = Path(item["path"])
            sz = item.get("size_bytes", 0)
            if not p.exists() or not is_path_safe_for_deletion(p):
                continue
            try:
                if p.is_dir():
                    shutil.rmtree(p)
                    deleted_dirs += 1
                    reclaimed_bytes += sz
                elif p.is_file():
                    p.unlink()
                    deleted_files += 1
                    reclaimed_bytes += sz
            except Exception as exc:
                logger.warning(f"Could not delete {p} during cleanup: {exc}")
    else:
        reclaimed_bytes = sum(i["size_bytes"] for i in items_to_delete)
        deleted_dirs = sum(1 for i in items_to_delete if i["type"] == "directory")
        deleted_files = sum(1 for i in items_to_delete if i["type"] == "file")

    return {
        "success": True,
        "dry_run": dry_run,
        "reclaimed_bytes": reclaimed_bytes,
        "deleted_files_count": deleted_files,
        "deleted_dirs_count": deleted_dirs,
        "active_jobs_skipped": active_skipped,
        "items": items_to_delete,
        "message": (
            f"Dry run: {len(items_to_delete)} item(s) would be cleaned ({reclaimed_bytes} bytes)."
            if dry_run
            else f"Storage cleanup complete: {deleted_files} file(s) and {deleted_dirs} folder(s) removed ({reclaimed_bytes} bytes reclaimed)."
        ),
    }
