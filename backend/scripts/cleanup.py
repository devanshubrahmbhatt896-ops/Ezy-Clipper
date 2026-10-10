#!/usr/bin/env python3
"""
Storage cleanup and maintenance utility for Clipper AI.

Provides transparent disk usage inspection and safe, user-confirmed cleanup
of failed or obsolete job workspaces and temporary files.

Usage:
    python backend/scripts/cleanup.py [--dry-run] [--clean-failed] [--clean-temp] [--clean-job <id>] [--yes]
"""

import argparse
import os
import shutil
import sqlite3
import sys
from pathlib import Path

# Add backend directory to sys.path so config can be imported
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

try:
    from app.config import settings
except ImportError:
    print("[ERROR] Could not import app.config. Ensure this is run from the project environment.")
    sys.exit(1)


def get_dir_size(path: Path) -> int:
    """Calculate total size of directory or file in bytes."""
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            fp = Path(root) / f
            try:
                total += fp.stat().st_size
            except OSError:
                pass
    return total


def format_bytes(bytes_count: int) -> str:
    """Human-readable format for byte sizes."""
    if bytes_count < 1024:
        return f"{bytes_count} B"
    elif bytes_count < 1024 * 1024:
        return f"{bytes_count / 1024:.2f} KB"
    elif bytes_count < 1024 * 1024 * 1024:
        return f"{bytes_count / (1024 * 1024):.2f} MB"
    else:
        return f"{bytes_count / (1024 * 1024 * 1024):.2f} GB"


def get_jobs_from_db() -> dict:
    """Return dictionary of job_id -> job status and safe_filename from sqlite."""
    if not settings.DB_PATH.exists():
        return {}
    try:
        conn = sqlite3.connect(str(settings.DB_PATH))
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT job_id, status, safe_filename, created_at FROM jobs")
        jobs = {row["job_id"]: dict(row) for row in cursor.fetchall()}
        conn.close()
        return jobs
    except Exception as e:
        print(f"[WARN] Failed to read database: {e}")
        return {}


def inspect_storage():
    """Display comprehensive overview of data directory storage."""
    print("=" * 65)
    print(" Clipper AI — Storage & Disk Usage Audit")
    print("=" * 65)
    data_dir = settings.DATA_DIR
    print(f"Data Root Directory : {data_dir}")

    db_size = get_dir_size(settings.DB_PATH)
    models_size = get_dir_size(settings.WHISPER_MODELS_DIR)
    jobs_size = get_dir_size(settings.JOBS_DIR)
    total_data_size = get_dir_size(data_dir)

    print(f"Database File       : {settings.DB_PATH.name} ({format_bytes(db_size)})")
    print(f"Whisper Model Cache : {settings.WHISPER_MODELS_DIR} ({format_bytes(models_size)})")
    print(f"Jobs Workspace Dir  : {settings.JOBS_DIR} ({format_bytes(jobs_size)})")
    print(f"Total Disk Usage    : {format_bytes(total_data_size)}")
    print("-" * 65)

    jobs_in_db = get_jobs_from_db()

    if not settings.JOBS_DIR.exists():
        print("No job directories found on disk.")
        return

    job_dirs = [d for d in settings.JOBS_DIR.iterdir() if d.is_dir()]
    if not job_dirs:
        print("No job workspaces currently exist in jobs directory.")
        return

    print(f"Found {len(job_dirs)} job workspace(s):")
    for jd in sorted(job_dirs, key=lambda x: x.name):
        size = get_dir_size(jd)
        db_info = jobs_in_db.get(jd.name, None)
        status = db_info["status"] if db_info else "ORPHAN (not in DB)"
        filename = db_info.get("safe_filename", "unknown") if db_info else "-"
        print(f"  • Job ID: {jd.name} | Status: {status:<12} | Size: {format_bytes(size):<10} | File: {filename}")
    print("=" * 65)


def clean_workspaces(target_dirs: list[Path], action_name: str, auto_confirm: bool = False):
    """Safely delete target directories after confirmation."""
    if not target_dirs:
        print(f"No targets found for {action_name}.")
        return

    total_bytes = sum(get_dir_size(d) for d in target_dirs)
    print(f"\n{len(target_dirs)} item(s) selected for deletion ({format_bytes(total_bytes)} to reclaim):")
    for d in target_dirs:
        print(f"  - {d.name} ({format_bytes(get_dir_size(d))})")

    if not auto_confirm:
        confirm = input(f"\nAre you sure you want to permanently delete these {len(target_dirs)} item(s)? [y/N]: ").strip().lower()
        if confirm != "y":
            print("Operation cancelled. No files were deleted.")
            return

    deleted_count = 0
    reclaimed = 0
    for d in target_dirs:
        sz = get_dir_size(d)
        try:
            if d.is_dir():
                shutil.rmtree(d)
            elif d.is_file():
                d.unlink()
            deleted_count += 1
            reclaimed += sz
        except Exception as e:
            print(f"[ERROR] Failed to delete {d}: {e}")

    print(f"Successfully cleaned {deleted_count} item(s). Reclaimed {format_bytes(reclaimed)}.")


def main():
    parser = argparse.ArgumentParser(
        description="Clipper AI local storage management and cleanup utility."
    )
    parser.add_argument("--dry-run", action="store_true", default=False, help="Inspect only; do not delete any files.")
    parser.add_argument("--clean-failed", action="store_true", help="Delete workspaces for failed or interrupted jobs.")
    parser.add_argument("--clean-temp", action="store_true", help="Delete temporary render / download artifacts (.part, .temp).")
    parser.add_argument("--clean-job", type=str, metavar="JOB_ID", help="Delete workspace for a specific job ID.")
    parser.add_argument("--yes", "-y", action="store_true", help="Bypass interactive confirmation prompt.")

    args = parser.parse_args()

    inspect_storage()

    if args.dry_run or (not args.clean_failed and not args.clean_temp and not args.clean_job):
        print("\nDry run completed. To clean, specify --clean-failed, --clean-temp, or --clean-job <id>.")
        return

    jobs_in_db = get_jobs_from_db()
    to_delete: list[Path] = []

    if args.clean_failed:
        for jd in settings.JOBS_DIR.iterdir():
            if jd.is_dir():
                info = jobs_in_db.get(jd.name)
                if info and info["status"] == "failed":
                    to_delete.append(jd)
        clean_workspaces(to_delete, "cleaning failed job workspaces", auto_confirm=args.yes)

    elif args.clean_temp:
        temp_files: list[Path] = []
        for root, _, files in os.walk(settings.JOBS_DIR):
            for f in files:
                if f.endswith((".part", ".temp", ".temp.mp4")) or f.startswith("temp_"):
                    temp_files.append(Path(root) / f)
        clean_workspaces(temp_files, "cleaning temporary files", auto_confirm=args.yes)

    elif args.clean_job:
        target = settings.JOBS_DIR / args.clean_job
        if target.exists():
            clean_workspaces([target], f"cleaning job {args.clean_job}", auto_confirm=args.yes)
        else:
            print(f"[ERROR] Job directory for '{args.clean_job}' does not exist.")


if __name__ == "__main__":
    main()
