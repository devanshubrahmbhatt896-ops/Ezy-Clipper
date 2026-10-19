"""
Ezy-Clipper — Phase 6.4 Release Candidate Packaging & Isolated Validation Script
Packages clipper-ai-v0.2.0-rc6.zip under dist/ and validates it in an isolated runtime environment.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

RELEASE_NAME = "clipper-ai-v0.2.0-rc6"
DIST_DIR = Path("dist")
STAGING_DIR = Path(f"dist/{RELEASE_NAME}")
ARCHIVE_PATH = Path(f"dist/{RELEASE_NAME}.zip")
SHA256_PATH = Path(f"dist/{RELEASE_NAME}.zip.sha256")
ISOLATED_DIR = Path("scratch/isolated_release_test")
ISOLATED_PORT = 8009

def log(msg):
    print(f"[RELEASE] {msg}", flush=True)

def sha256_file(filepath):
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()

def build_package():
    log(f"1. Packaging Release Candidate: {RELEASE_NAME}...")
    DIST_DIR.mkdir(exist_ok=True)
    if STAGING_DIR.exists():
        shutil.rmtree(STAGING_DIR)
    STAGING_DIR.mkdir(parents=True)

    # A. Build frontend production assets
    npm_cmd = "npm.cmd" if sys.platform == "win32" else "npm"
    subprocess.run([npm_cmd, "run", "build"], cwd="frontend", check=True)

    # B. Stage files
    log("   Staging release files...")

    # 1. Backend application
    backend_stage = STAGING_DIR / "backend"
    shutil.copytree(
        "backend/app",
        backend_stage / "app",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    shutil.copy2("backend/requirements.txt", backend_stage / "requirements.txt")
    if os.path.exists("backend/requirements-lock.txt"):
        shutil.copy2("backend/requirements-lock.txt", backend_stage / "requirements-lock.txt")

    # 2. Frontend distribution
    frontend_stage = STAGING_DIR / "frontend"
    shutil.copytree("frontend/dist", frontend_stage / "dist")

    # 3. Root launch and documentation scripts
    root_files = [
        "run-ezy-clipper.cmd",
        "setup-ezy-clipper.cmd",
        "stop-ezy-clipper.cmd",
        "start-ezy-clipper.ps1",
        "setup-ezy-clipper.ps1",
        "stop-ezy-clipper.ps1",
        "run-clipper.cmd",
        "setup-clipper.cmd",
        "stop-clipper.cmd",
        "setup-clipper.ps1",
        "start-clipper.ps1",
        "stop-clipper.ps1",
        "README.md",
        "RELEASE_GUIDE.md",
        "PACKAGING.md",
    ]
    for rf in root_files:
        if os.path.exists(rf):
            shutil.copy2(rf, STAGING_DIR / rf)

    # C. Create ZIP Archive
    log(f"   Compressing into {ARCHIVE_PATH}...")
    if ARCHIVE_PATH.exists():
        ARCHIVE_PATH.unlink()

    with zipfile.ZipFile(ARCHIVE_PATH, "w", zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(STAGING_DIR):
            for file in files:
                full_path = Path(root) / file
                rel_path = full_path.relative_to(DIST_DIR)
                zipf.write(full_path, rel_path)

    archive_size_bytes = ARCHIVE_PATH.stat().st_size
    archive_size_mb = archive_size_bytes / (1024 * 1024)
    checksum = sha256_file(ARCHIVE_PATH)
    SHA256_PATH.write_text(f"{checksum} *{ARCHIVE_PATH.name}\n", encoding="utf-8")

    log(f"   [OK] Release archive generated: {ARCHIVE_PATH}")
    log(f"   - File size: {archive_size_mb:.2f} MB ({archive_size_bytes} bytes)")
    log(f"   - SHA-256: {checksum}")

    # Clean up staging directory
    shutil.rmtree(STAGING_DIR)
    return checksum, archive_size_bytes

def test_isolated_package(checksum):
    log("\n2. Testing Release Package in Isolated Sandbox...")
    if ISOLATED_DIR.exists():
        shutil.rmtree(ISOLATED_DIR)
    ISOLATED_DIR.mkdir(parents=True)

    # Extract
    log(f"   Extracting {ARCHIVE_PATH} into {ISOLATED_DIR}...")
    with zipfile.ZipFile(ARCHIVE_PATH, "r") as zipf:
        zipf.extractall(ISOLATED_DIR)

    extracted_root = ISOLATED_DIR / RELEASE_NAME
    assert extracted_root.exists(), f"Expected root folder {RELEASE_NAME} inside archive!"
    log(f"   [OK] Extracted archive root: {extracted_root}")

    # Start backend server in isolated directory on ISOLATED_PORT
    log(f"   Starting isolated backend instance on port {ISOLATED_PORT}...")
    python_exe = str(Path("backend/.venv/Scripts/python.exe").resolve())
    env = os.environ.copy()
    env["PYTHONPATH"] = str((extracted_root / "backend").resolve())
    env["DATA_DIR"] = str((extracted_root / "data").resolve())
    env["PORT"] = str(ISOLATED_PORT)

    server_cmd = [
        python_exe,
        "-m", "uvicorn",
        "app.main:app",
        "--host", "127.0.0.1",
        "--port", str(ISOLATED_PORT),
    ]

    proc = subprocess.Popen(
        server_cmd,
        cwd=str(extracted_root / "backend"),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    try:
        # Wait for server ready
        ready = False
        base_url = f"http://127.0.0.1:{ISOLATED_PORT}"
        log(f"   Waiting for isolated server at {base_url}...")
        for _ in range(30):
            time.sleep(0.5)
            try:
                with urllib.request.urlopen(f"{base_url}/api/health", timeout=1) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        log(f"   [OK] Isolated backend is healthy: version={data.get('version')} status={data.get('status')}")
                        ready = True
                        break
            except Exception:
                pass

        if not ready:
            proc_out, _ = proc.communicate(timeout=2)
            log(f"   [ERROR] Isolated server stdout:\n{proc_out}")
            raise AssertionError("Isolated backend failed to start within timeout!")

        # Test A: Frontend Delivery
        with urllib.request.urlopen(f"{base_url}/", timeout=2) as resp:
            html = resp.read().decode("utf-8")
            assert "Ezy-Clipper" in html, "Frontend index.html was not delivered at /"
            log("   [OK] Frontend index.html served at /")

        # Test B: Media Upload
        fixture_file = Path("data/test_sample.mov")
        assert fixture_file.exists(), "Test fixture data/test_sample.mov missing!"

        boundary = "----WebKitFormBoundaryIsoTest"
        body = bytearray()
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="file"; filename="test_sample.mov"\r\n'.encode("utf-8"))
        body.extend(b"Content-Type: video/quicktime\r\n\r\n")
        body.extend(fixture_file.read_bytes())
        body.extend(f"\r\n--{boundary}--\r\n".encode("utf-8"))

        req = urllib.request.Request(
            f"{base_url}/api/editor/media/upload",
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            upload_res = json.loads(resp.read().decode("utf-8"))
            asset = upload_res.get("media_asset", {})
            source_id = asset.get("source_id")
            assert source_id, f"Upload failed in isolated instance: {upload_res}"
            log(f"   [OK] Isolated media upload succeeded: source_id={source_id}")

        # Test C: HTTP 206 Partial Content Streaming
        req_range = urllib.request.Request(f"{base_url}/api/editor/media/{source_id}/stream", headers={"Range": "bytes=0-511"})
        with urllib.request.urlopen(req_range) as resp:
            assert resp.status == 206, f"Expected 206, got {resp.status}"
            slice_bytes = resp.read()
            assert len(slice_bytes) == 512, f"Expected 512 bytes, got {len(slice_bytes)}"
            log(f"   [OK] Isolated HTTP 206 range streaming verified ({len(slice_bytes)} bytes)")

        # Test D: Project Creation, State Persistence & Real Export
        proj_req = json.dumps({"name": "Isolated Release Verification", "aspect_ratio": "9:16"}).encode("utf-8")
        req_p = urllib.request.Request(f"{base_url}/api/editor/projects", data=proj_req, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req_p) as resp:
            proj = json.loads(resp.read().decode("utf-8"))
            project_id = proj["project_id"]
            log(f"   [OK] Isolated project created: {project_id}")

        # Add clip and text overlay
        proj["media_pool"] = [asset]
        proj["clips"] = [{
            "clip_id": "clip_iso_1",
            "source_id": source_id,
            "name": "Isolated Test Clip",
            "track_id": "track_v1",
            "timeline_start": 0.0,
            "duration": 3.0,
            "source_start": 0.0,
            "source_end": 3.0,
            "volume": 1.0,
            "muted": False,
            "transform": {"position_x": 0, "position_y": 0, "scale": 1.0, "rotation": 0},
            "color_adjustments": {"brightness": 0, "contrast": 1, "saturation": 1, "enabled": True},
            "effects": {"vignette": 0, "grayscale": False},
        }]
        proj["text_elements"] = [{
            "element_id": "txt_iso_1",
            "element_type": "caption",
            "text": "Isolated Release Verification",
            "timeline_start": 0.5,
            "duration": 2.0,
            "track_id": "track_txt_1",
            "font_family": "Arial",
            "font_size": 40,
            "font_weight": "bold",
            "color": "#FFFFFF",
            "position_x": 0,
            "position_y": 200,
            "scale": 1.0,
            "rotation": 0,
        }]

        save_body = json.dumps(proj).encode("utf-8")
        req_save = urllib.request.Request(f"{base_url}/api/editor/projects/{project_id}", data=save_body, headers={"Content-Type": "application/json"}, method="PUT")
        with urllib.request.urlopen(req_save) as resp:
            saved = json.loads(resp.read().decode("utf-8"))
            assert saved["version"] == 2
            log(f"   [OK] Isolated project saved. Version bumped to {saved['version']}")

        # Trigger Render
        render_body = json.dumps({
            "expected_version": 2,
            "settings": {
                "width": 1080,
                "height": 1920,
                "fps": 30.0,
                "encoder": "auto",
                "quality": "high",
                "audio_bitrate": "192k",
                "burn_captions": True,
            }
        }).encode("utf-8")
        req_r = urllib.request.Request(f"{base_url}/api/editor/projects/{project_id}/render", data=render_body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req_r) as resp:
            r_info = json.loads(resp.read().decode("utf-8"))
            render_id = r_info["render_id"]
            log(f"   [OK] Isolated render started: {render_id}")

        # Poll render completion
        start_t = time.time()
        completed = False
        while time.time() - start_t < 40:
            time.sleep(1.0)
            with urllib.request.urlopen(f"{base_url}/api/editor/projects/{project_id}/render/{render_id}") as resp:
                poll_res = json.loads(resp.read().decode("utf-8"))
                if poll_res.get("status") == "completed":
                    completed = True
                    break
                elif poll_res.get("status") == "failed":
                    raise AssertionError(f"Isolated render failed: {poll_res}")

        assert completed, "Isolated render timed out!"
        log(f"   [OK] Isolated project render completed in {time.time() - start_t:.1f}s")

        # Download rendered MP4
        dl_url = f"{base_url}/api/editor/projects/{project_id}/render/{render_id}/download"
        with urllib.request.urlopen(dl_url) as resp:
            mp4_bytes = resp.read()
            assert len(mp4_bytes) > 10000, "Downloaded MP4 is suspiciously small!"
            log(f"   [OK] Downloaded isolated render MP4 ({len(mp4_bytes)} bytes)")

        log("\n=================================================================")
        log(f" RELEASE CANDIDATE {RELEASE_NAME} VERIFIED 100% IN ISOLATION!")
        log("=================================================================")

    finally:
        log("   Stopping isolated backend process...")
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        log("   Isolated process terminated cleanly.")

if __name__ == "__main__":
    checksum, size = build_package()
    test_isolated_package(checksum)
