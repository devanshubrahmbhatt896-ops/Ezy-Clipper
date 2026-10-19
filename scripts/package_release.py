#!/usr/bin/env python3
"""
Ezy-Clipper — Release Packaging & Artifact Audit Script
Version: v0.2.0-rc1

Automates clean packaging of the Ezy-Clipper Windows release archive:
1. Builds frontend production assets (npm run build).
2. Collects only required runtime components, documentation, and launchers.
3. Strictly excludes virtual environments, node_modules, git, caches, test media,
   user databases, and temporary job workspaces.
4. Generates dist/clipper-ai-v0.2.0-rc1.zip and dist/clipper-ai-v0.2.0-rc1.zip.sha256.
5. Audits the resulting ZIP programmatically against a strict forbidden-patterns list.
6. Extracts to a temporary directory and validates structural readiness for production.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = PROJECT_ROOT / "dist"
RELEASE_VERSION = "0.2.0-rc1"
ARCHIVE_BASE_NAME = f"ezy-clipper-v{RELEASE_VERSION}"
ZIP_FILENAME = f"{ARCHIVE_BASE_NAME}.zip"
SHA256_FILENAME = f"{ZIP_FILENAME}.sha256"

# Forbidden patterns: if ANY entry in the ZIP matches, packaging MUST abort immediately
FORBIDDEN_REGEXES = [
    re.compile(r"(^|[/\\])\.venv([/\\]|$)", re.IGNORECASE),
    re.compile(r"(^|[/\\])node_modules([/\\]|$)", re.IGNORECASE),
    re.compile(r"(^|[/\\])\.git([/\\]|$)", re.IGNORECASE),
    re.compile(r"(^|[/\\])__pycache__([/\\]|$)", re.IGNORECASE),
    re.compile(r"\.py[cod]$", re.IGNORECASE),
    re.compile(r"\.pytest_cache", re.IGNORECASE),
    re.compile(r"(^|[/\\])data[/\\]jobs([/\\]|$)", re.IGNORECASE),
    re.compile(r"(^|[/\\])data[/\\]models([/\\]|$)", re.IGNORECASE),
    re.compile(r"(^|[/\\])data[/\\]bin([/\\]|$)", re.IGNORECASE),
    re.compile(r"\.db$", re.IGNORECASE),
    re.compile(r"\.sqlite3?$", re.IGNORECASE),
    re.compile(r"(^|[/\\])\.env$", re.IGNORECASE),  # .env is secret, .env.example is allowed
    re.compile(r"\.log$", re.IGNORECASE),
    re.compile(r"\.tmp$", re.IGNORECASE),
    re.compile(r"(^|[/\\])backend[/\\]tests([/\\]|$)", re.IGNORECASE),
    re.compile(r"(^|[/\\])frontend[/\\]tests([/\\]|$)", re.IGNORECASE),
    re.compile(r"(^|[/\\])frontend[/\\]src([/\\]|$)", re.IGNORECASE),
    re.compile(r"\.(mp4|wav|mov|webm|mkv|avi|mp3)$", re.IGNORECASE),
    re.compile(r"(^|[/\\])scratch([/\\]|$)", re.IGNORECASE),
]

# Required top-level files in project root to package
ROOT_FILES_TO_INCLUDE = [
    "run-ezy-clipper.cmd",
    "setup-ezy-clipper.cmd",
    "stop-ezy-clipper.cmd",
    "start-ezy-clipper.ps1",
    "setup-ezy-clipper.ps1",
    "stop-ezy-clipper.ps1",
    "run-clipper.cmd",
    "setup-clipper.cmd",
    "stop-clipper.cmd",
    "start-clipper.ps1",
    "setup-clipper.ps1",
    "stop-clipper.ps1",
    "README.md",
    "RELEASE_GUIDE.md",
    "PACKAGING.md",
    "API_CONTRACT.md",
    "DESIGN.md",
    "SYSTEM_ARCHITECTURE.md",
    "SECURITY.md",
    "CHANGELOG.md",
    ".env.example",
]


def run_command(cmd: list[str], cwd: Path, desc: str) -> None:
    print(f"[RUN] {desc}: {' '.join(cmd)} in {cwd}")
    res = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    if res.returncode != 0:
        print(f"[ERROR] {desc} failed with exit code {res.returncode}:")
        print(res.stdout)
        print(res.stderr)
        sys.exit(1)
    print(f"[OK] {desc} succeeded.")


def build_frontend_if_needed() -> None:
    frontend_dir = PROJECT_ROOT / "frontend"
    dist_index = frontend_dir / "dist" / "index.html"
    dist_assets = frontend_dir / "dist" / "assets"

    print("[BUILD] Compiling frontend production assets (npm run build)...")
    # On Windows, npm is npm.cmd
    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    run_command([npm_cmd, "run", "build"], cwd=frontend_dir, desc="Frontend Production Build")

    if not dist_index.is_file() or not dist_assets.is_dir():
        print(f"[ERROR] Frontend distribution not found at {dist_index}")
        sys.exit(1)
    print(f"[OK] Production build verified at {dist_index}")


def collect_release_files() -> list[tuple[Path, str]]:
    """Return list of (absolute_source_path, relative_archive_path) tuples."""
    files: list[tuple[Path, str]] = []

    # 1. Root files
    for fname in ROOT_FILES_TO_INCLUDE:
        fpath = PROJECT_ROOT / fname
        if not fpath.is_file():
            print(f"[ERROR] Required root file missing: {fpath}")
            sys.exit(1)
        files.append((fpath, f"{ARCHIVE_BASE_NAME}/{fname}"))

    # 2. Backend app source
    backend_app_dir = PROJECT_ROOT / "backend" / "app"
    for p in backend_app_dir.rglob("*"):
        if p.is_file():
            rel_to_backend = p.relative_to(PROJECT_ROOT / "backend")
            # Skip python caches
            if "__pycache__" in p.parts or p.suffix in (".pyc", ".pyo"):
                continue
            files.append((p, f"{ARCHIVE_BASE_NAME}/backend/{rel_to_backend.as_posix()}"))

    # 3. Backend requirements.txt
    req_file = PROJECT_ROOT / "backend" / "requirements.txt"
    if not req_file.is_file():
        print(f"[ERROR] requirements.txt missing: {req_file}")
        sys.exit(1)
    files.append((req_file, f"{ARCHIVE_BASE_NAME}/backend/requirements.txt"))

    # 4. Frontend dist production bundle
    frontend_dist_dir = PROJECT_ROOT / "frontend" / "dist"
    for p in frontend_dist_dir.rglob("*"):
        if p.is_file():
            rel_to_frontend = p.relative_to(PROJECT_ROOT / "frontend")
            files.append((p, f"{ARCHIVE_BASE_NAME}/frontend/{rel_to_frontend.as_posix()}"))

    # 5. Frontend package.json (metadata/version)
    pkg_json = PROJECT_ROOT / "frontend" / "package.json"
    if pkg_json.is_file():
        files.append((pkg_json, f"{ARCHIVE_BASE_NAME}/frontend/package.json"))

    return files


def validate_file_list(files: list[tuple[Path, str]]) -> None:
    """Ensure no forbidden files entered the staging list."""
    violations: list[str] = []
    for src, arcname in files:
        for regex in FORBIDDEN_REGEXES:
            if regex.search(arcname):
                violations.append(f"{arcname} (matched {regex.pattern})")
    if violations:
        print("[FATAL] Forbidden files detected in packaging queue:")
        for v in violations:
            print(f"  ! {v}")
        sys.exit(1)
    print(f"[OK] Staging list validation passed: 0 forbidden entries across {len(files)} files.")


def create_zip_archive(files: list[tuple[Path, str]], dest_zip: Path) -> None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    temp_zip = dest_zip.with_suffix(".tmp")
    if temp_zip.exists():
        temp_zip.unlink()

    print(f"[PACKAGE] Writing ZIP archive: {dest_zip}...")
    with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for src, arcname in files:
            # Normalize file timestamps for reproducible builds
            zinfo = zipfile.ZipInfo.from_file(src, arcname=arcname)
            zinfo.date_time = (2026, 1, 1, 0, 0, 0)
            with open(src, "rb") as f:
                zf.writestr(zinfo, f.read())

    # Atomically replace final zip
    shutil.move(str(temp_zip), str(dest_zip))
    print(f"[OK] ZIP archive created successfully: {dest_zip}")


def compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def audit_zip_contents(zip_path: Path) -> dict:
    """Read the ZIP file programmatically and inspect every member."""
    print(f"\n[AUDIT] Programmatically inspecting {zip_path.name}...")
    with zipfile.ZipFile(zip_path, "r") as zf:
        infolist = zf.infolist()
        total_files = len(infolist)
        total_uncompressed_bytes = sum(info.file_size for info in infolist)
        total_compressed_bytes = sum(info.compress_size for info in infolist)

        forbidden_hits = []
        file_tree = []
        for info in infolist:
            file_tree.append(info.filename)
            for regex in FORBIDDEN_REGEXES:
                if regex.search(info.filename):
                    forbidden_hits.append((info.filename, regex.pattern))

        if forbidden_hits:
            print("[FATAL] Audit failed! Found forbidden members in archive:")
            for fname, pat in forbidden_hits:
                print(f"  ! {fname} matches {pat}")
            sys.exit(1)

    stat = zip_path.stat()
    return {
        "archive_size_bytes": stat.st_size,
        "archive_size_mb": round(stat.st_size / (1024 * 1024), 2),
        "total_files": total_files,
        "uncompressed_bytes": total_uncompressed_bytes,
        "uncompressed_mb": round(total_uncompressed_bytes / (1024 * 1024), 2),
        "compressed_bytes": total_compressed_bytes,
        "file_tree": file_tree,
    }


def test_extraction_and_readiness(zip_path: Path) -> None:
    """Extract to a clean temporary directory and verify structural integrity."""
    print(f"\n[TEST] Testing extraction into fresh isolated directory...")
    temp_extract_dir = Path(tempfile.mkdtemp(prefix="ezy_clipper_rc_audit_"))
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(temp_extract_dir)

        root = temp_extract_dir / ARCHIVE_BASE_NAME
        assert root.is_dir(), f"Expected root {root} not found"

        # Verify key files exist
        required_paths = [
            root / "start-clipper.ps1",
            root / "stop-clipper.ps1",
            root / "README.md",
            root / "RELEASE_GUIDE.md",
            root / "backend" / "app" / "main.py",
            root / "backend" / "app" / "hardware.py",
            root / "backend" / "app" / "cuda_manager.py",
            root / "backend" / "app" / "transcription.py",
            root / "backend" / "requirements.txt",
            root / "frontend" / "dist" / "index.html",
            root / "frontend" / "dist" / "favicon.svg",
            root / "frontend" / "dist" / "icons.svg",
        ]

        for p in required_paths:
            assert p.is_file(), f"Required file missing from extracted archive: {p}"
        print(f"[OK] All {len(required_paths)} required structural files present in extracted bundle.")

        # Verify launcher recognize logic
        launcher_text = (root / "start-clipper.ps1").read_text(encoding="utf-8")
        assert "$hasDistBundle = (Test-Path (Join-Path $FrontendDir \"dist\\index.html\"))" in launcher_text
        assert "-Production" in launcher_text
        print("[OK] Production launcher correctly recognizes pre-built frontend distribution.")

    finally:
        shutil.rmtree(temp_extract_dir, ignore_errors=True)
        print("[OK] Cleaned up temporary extraction directory.")


def main():
    print("=" * 60)
    print(f" Ezy-Clipper — Release Packaging & Audit: {ARCHIVE_BASE_NAME}")
    print("=" * 60)

    # 1. Build frontend
    build_frontend_if_needed()

    # 2. Collect & validate file queue
    files_to_pack = collect_release_files()
    validate_file_list(files_to_pack)

    # 3. Create ZIP
    dest_zip = DIST_DIR / ZIP_FILENAME
    create_zip_archive(files_to_pack, dest_zip)

    # 4. Checksum
    sha256 = compute_sha256(dest_zip)
    sha256_path = DIST_DIR / SHA256_FILENAME
    sha256_path.write_text(f"{sha256} *{ZIP_FILENAME}\n", encoding="utf-8")
    print(f"[OK] SHA-256: {sha256}")
    print(f"[OK] Wrote checksum to: {sha256_path}")

    # 5. Programmatic Audit
    audit_results = audit_zip_contents(dest_zip)
    print("\n--- Programmatic Archive Audit Summary ---")
    print(f" Archive Name      : {ZIP_FILENAME}")
    print(f" Archive Path      : {dest_zip}")
    print(f" Archive Size      : {audit_results['archive_size_bytes']:,} bytes ({audit_results['archive_size_mb']} MB)")
    print(f" Total Files       : {audit_results['total_files']} files")
    print(f" Uncompressed Size : {audit_results['uncompressed_bytes']:,} bytes ({audit_results['uncompressed_mb']} MB)")
    print(f" SHA-256 Checksum  : {sha256}")
    print(" Forbidden Files   : 0 (Strict rejection rules passed)")

    # 6. Extraction verification test
    test_extraction_and_readiness(dest_zip)

    print("\n" + "=" * 60)
    print(" RELEASE PACKAGING & AUDIT COMPLETED SUCCESSFULLY")
    print("=" * 60)


if __name__ == "__main__":
    main()
