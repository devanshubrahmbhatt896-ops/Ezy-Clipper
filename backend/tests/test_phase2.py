import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.config import settings
from app.media import sanitize_filename, probe_video, MediaValidationError
from app.storage import get_job, init_db


def run_command(args):
    res = subprocess.run(args, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(args)}\n{res.stderr}")
    return res


def main():
    print("=== STARTING PHASE 2 COMPREHENSIVE TEST SUITE ===")
    test_dir = Path(tempfile.mkdtemp(prefix="clipper_phase2_test_"))
    ffmpeg_bin = shutil.which("ffmpeg")
    assert ffmpeg_bin, "FFmpeg binary must be available"

    try:
        init_db()

        print("\n--- Generating synthetic test fixtures ---")
        fixture_valid = test_dir / "valid.mp4"
        run_command([
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=1000:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            str(fixture_valid)
        ])
        print(f"Generated valid fixture: {fixture_valid.name} ({fixture_valid.stat().st_size} bytes)")

        # Generate a > 1.2 MB file to test 1 MB max upload limit
        fixture_oversized = test_dir / "oversized.mp4"
        valid_bytes = fixture_valid.read_bytes()
        # Pad with 1.5 MB of bytes
        fixture_oversized.write_bytes(valid_bytes + b"\x00" * 1_500_000)
        print(f"Generated oversized fixture: {fixture_oversized.name} ({fixture_oversized.stat().st_size} bytes)")

        fixture_no_audio = test_dir / "no_audio.mp4"
        run_command([
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=24",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-an",
            str(fixture_no_audio)
        ])
        print(f"Generated no-audio fixture: {fixture_no_audio.name}")

        fixture_audio_only = test_dir / "audio_only.mp4"
        run_command([
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:a", "aac",
            "-vn",
            str(fixture_audio_only)
        ])
        print(f"Generated audio-only fixture: {fixture_audio_only.name}")

        fixture_malformed = test_dir / "malformed.mp4"
        fixture_malformed.write_bytes(b"CORRUPTED_MOOV_ATOM_AND_INVALID_DATA" * 50)
        print(f"Generated malformed fixture: {fixture_malformed.name}")

        fixture_text = test_dir / "invalid.txt"
        fixture_text.write_text("This is not a video file.")
        print(f"Generated non-video text fixture: {fixture_text.name}")

        # Start live test server with MAX_UPLOAD_MB=1 and isolated test DATA_DIR
        orig_data_dir = settings.DATA_DIR
        orig_jobs_dir = settings.JOBS_DIR
        orig_db_path = settings.DB_PATH
        test_data_dir = test_dir / "test_data"
        test_data_dir.mkdir(parents=True, exist_ok=True)
        settings.DATA_DIR = test_data_dir
        settings.JOBS_DIR = test_data_dir / "jobs"
        settings.DB_PATH = test_data_dir / "clipper.db"
        init_db()

        print(f"\n--- Starting FastAPI Test Server (port 8008, MAX_UPLOAD_MB=1, DATA_DIR={test_data_dir}) ---")
        python_bin = sys.executable
        env = dict(os.environ)
        env["MAX_UPLOAD_MB"] = "1"
        env["DATA_DIR"] = str(test_data_dir)
        env["MOCK_TRANSCRIPTION"] = "1"
        server_proc = subprocess.Popen(
            [python_bin, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8008"],
            cwd=str(backend_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        time.sleep(2.5)
        base_url = "http://127.0.0.1:8008"

        import urllib.request
        import urllib.error

        def http_post_multipart(url, fields, files):
            boundary = f"----WebKitFormBoundary{uuid_hex()}"
            body = bytearray()
            for k, v in fields.items():
                body.extend(f"--{boundary}\r\n".encode())
                body.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode())
                body.extend(f"{v}\r\n".encode())
            for field_name, (filename, content, content_type) in files.items():
                body.extend(f"--{boundary}\r\n".encode())
                body.extend(f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode())
                body.extend(f"Content-Type: {content_type}\r\n\r\n".encode())
                body.extend(content)
                body.extend(b"\r\n")
            body.extend(f"--{boundary}--\r\n".encode())

            req = urllib.request.Request(url, data=bytes(body), method="POST")
            req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    return resp.status, json.loads(resp.read().decode())
            except urllib.error.HTTPError as err:
                raw = err.read().decode()
                try:
                    data = json.loads(raw)
                except Exception:
                    data = {"raw": raw}
                return err.code, data

        def http_get(url):
            try:
                with urllib.request.urlopen(url, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode())
            except urllib.error.HTTPError as err:
                raw = err.read().decode()
                try:
                    data = json.loads(raw)
                except Exception:
                    data = {"raw": raw}
                return err.code, data

        def uuid_hex():
            import uuid
            return uuid.uuid4().hex

        def wait_for_job(job_id, timeout=25):
            start = time.time()
            while time.time() - start < timeout:
                _, jdata = http_get(f"{base_url}/api/jobs/{job_id}")
                if jdata and jdata.get("status") in ("ready", "completed", "failed"):
                    return jdata
                time.sleep(0.5)
            return None

        # Test 16: Phase 1 Health Endpoint Check
        print("\nTest 16: Verifying existing Phase 1 Health Endpoint...")
        code, data = http_get(f"{base_url}/api/health")
        assert code == 200, f"Expected 200, got {code}"
        assert data["status"] == "ok"
        assert data["ffmpeg_available"] is True
        assert data["ffprobe_available"] is True
        assert data["storage_writable"] is True
        print("  -> PASS: Health endpoint returns status=ok and tools available")

        # Test 1: Valid Video Upload
        print("\nTest 1: Valid Video Upload...")
        code, data = http_post_multipart(
            f"{base_url}/api/jobs",
            {"durations": "[10, 20]", "aspect_ratio": "9:16", "caption_style": "bold", "instructions": "Hook focus"},
            {"file": ("sample.mp4", fixture_valid.read_bytes(), "video/mp4")}
        )
        assert code == 202, f"Expected 202, got {code}: {data}"
        valid_job_id = data["job_id"]
        assert valid_job_id.startswith("job_")
        print(f"  -> Upload accepted, job_id: {valid_job_id}")

        job_data = wait_for_job(valid_job_id)
        assert job_data["status"] in ("ready", "completed"), f"Expected ready or completed, got {job_data['status']}"
        assert job_data["metadata"]["has_video"] is True
        assert job_data["metadata"]["has_audio"] is True
        assert job_data["metadata"]["width"] == 640
        assert job_data["metadata"]["height"] == 360
        assert job_data["metadata"]["duration_seconds"] >= 1.9
        assert job_data["durations"] == [10, 20]
        assert job_data["aspect_ratio"] == "9:16"
        assert job_data["caption_style"] == "bold"
        print("  -> PASS: Valid video successfully processed and status is ready with metadata")

        # Test 2 & 3: Unsupported Extension (.txt)
        print("\nTest 2 & 3: Unsupported Extension (.txt)...")
        code, data = http_post_multipart(
            f"{base_url}/api/jobs",
            {},
            {"file": ("notes.txt", fixture_text.read_bytes(), "text/plain")}
        )
        assert code in (415, 422), f"Expected 415/422, got {code}: {data}"
        assert data["error"]["code"] == "UNSUPPORTED_MEDIA"
        print("  -> PASS: Rejected unsupported extension with UNSUPPORTED_MEDIA")

        # Test 5: Missing Video Stream (Audio Only)
        print("\nTest 5: Missing Video Stream (Audio-only file with .mp4 extension)...")
        code, data = http_post_multipart(
            f"{base_url}/api/jobs",
            {},
            {"file": ("podcast.mp4", fixture_audio_only.read_bytes(), "video/mp4")}
        )
        assert code == 202
        audio_job_id = data["job_id"]
        job_data = wait_for_job(audio_job_id)
        assert job_data["status"] == "failed"
        assert job_data["error"]["code"] == "NO_VIDEO_STREAM"
        print("  -> PASS: Correctly detected no video stream (status=failed, code=NO_VIDEO_STREAM)")

        # Test 6: Video Without Audio (Accepted with has_audio: false)
        print("\nTest 6: Video Without Audio...")
        code, data = http_post_multipart(
            f"{base_url}/api/jobs",
            {},
            {"file": ("silent.mp4", fixture_no_audio.read_bytes(), "video/mp4")}
        )
        assert code == 202
        silent_job_id = data["job_id"]
        job_data = wait_for_job(silent_job_id)
        assert job_data["status"] in ("ready", "failed")
        assert job_data["metadata"]["has_video"] is True
        assert job_data["metadata"]["has_audio"] is False
        assert job_data["metadata"]["audio_codec"] is None
        print("  -> PASS: Silent video handled with has_audio=False")

        # Test 7: Malformed Video
        print("\nTest 7: Malformed Video File...")
        code, data = http_post_multipart(
            f"{base_url}/api/jobs",
            {},
            {"file": ("corrupt.mp4", fixture_malformed.read_bytes(), "video/mp4")}
        )
        assert code == 202
        malformed_job_id = data["job_id"]
        job_data = wait_for_job(malformed_job_id)
        assert job_data["status"] == "failed"
        assert job_data["error"]["code"] in ("UNSUPPORTED_MEDIA", "NO_VIDEO_STREAM")
        print("  -> PASS: Malformed file failed validation gracefully")

        # Test 9 & 10: Valid and Invalid Duration Settings
        print("\nTest 9 & 10: Valid and Invalid Duration Settings...")
        code, data = http_post_multipart(
            f"{base_url}/api/jobs",
            {"durations": "[10, 999]"},  # 999 is invalid
            {"file": ("valid.mp4", fixture_valid.read_bytes(), "video/mp4")}
        )
        assert code == 422, f"Expected 422, got {code}"
        assert data["error"]["code"] == "INVALID_DURATIONS"
        print("  -> PASS: Rejected unsupported duration value 999")

        # Test 11: Valid and Invalid Aspect Ratios
        print("\nTest 11: Valid and Invalid Aspect Ratios...")
        code, data = http_post_multipart(
            f"{base_url}/api/jobs",
            {"aspect_ratio": "4:3"},  # invalid ratio
            {"file": ("valid.mp4", fixture_valid.read_bytes(), "video/mp4")}
        )
        assert code == 422, f"Expected 422, got {code}"
        assert data["error"]["code"] == "INVALID_ASPECT_RATIO"
        print("  -> PASS: Rejected invalid aspect ratio 4:3")

        # Test 12 & 13: Job Status Retrieval and Unknown Job ID
        print("\nTest 12 & 13: Job Status Retrieval & Unknown Job ID...")
        code, data = http_get(f"{base_url}/api/jobs/job_nonexistent999")
        assert code == 404, f"Expected 404, got {code}"
        assert data["error"]["code"] == "JOB_NOT_FOUND"
        print("  -> PASS: Unknown job returns 404 JOB_NOT_FOUND")

        # Test 14: Upload Cleanup after Failure
        print("\nTest 14: Upload Workspace Cleanup after Failure...")
        job_dir = settings.JOBS_DIR / malformed_job_id
        temp_audio = job_dir / "temp_audio_16k.wav"
        assert not temp_audio.exists(), f"Expected temporary audio file {temp_audio} to be cleaned up"
        # Verify job failure status and history are preserved for inspection
        code, data = http_get(f"{base_url}/api/jobs/{malformed_job_id}")
        assert code == 200, f"Expected 200, got {code}"
        assert data["status"] == "failed"
        assert data["error"]["code"] in ("UNSUPPORTED_MEDIA", "NO_VIDEO_STREAM")
        print("  -> PASS: Failed job cleaned up temporary audio files while preserving job error records")

        # Test 15: Path Traversal Attempt
        print("\nTest 15: Path Traversal Protection...")
        traversal_filename = "../../../../Windows/System32/cmd.exe.mp4"
        sanitized = sanitize_filename(traversal_filename)
        assert ".." not in sanitized
        assert "/" not in sanitized
        assert "\\" not in sanitized
        assert sanitized == "cmd.exe.mp4"

        code, data = http_post_multipart(
            f"{base_url}/api/jobs",
            {},
            {"file": (traversal_filename, fixture_valid.read_bytes(), "video/mp4")}
        )
        assert code == 202
        trav_job_id = data["job_id"]
        job_data = wait_for_job(trav_job_id)
        assert job_data["status"] in ("ready", "completed")
        job_rec = get_job(trav_job_id)
        assert str(settings.JOBS_DIR) in job_rec["source_path"]
        print("  -> PASS: Path traversal stripped; file saved in isolated workspace")

        # Test 4: Oversized Upload Handling (1.5 MB file with MAX_UPLOAD_MB=1)
        print("\nTest 4: Oversized Upload Limit Enforcement...")
        code, data = http_post_multipart(
            f"{base_url}/api/jobs",
            {},
            {"file": ("oversized.mp4", fixture_oversized.read_bytes(), "video/mp4")}
        )
        assert code == 413, f"Expected 413, got {code}: {data}"
        assert data["error"]["code"] == "FILE_TOO_LARGE"
        print("  -> PASS: Oversized upload stream aborted with HTTP 413 FILE_TOO_LARGE")

        # Test 8: Video Duration Limit Enforcement
        print("\nTest 8: Video Duration Limit Enforcement...")
        orig_dur_max = settings.MAX_VIDEO_DURATION_SECONDS
        try:
            settings.MAX_VIDEO_DURATION_SECONDS = 1  # 1 second max
            try:
                probe_video(fixture_valid)
                assert False, "Should have raised MediaValidationError"
            except MediaValidationError as err:
                assert err.code == "DURATION_EXCEEDED"
                print("  -> PASS: probe_video correctly raised DURATION_EXCEEDED for video > max limit")
        finally:
            settings.MAX_VIDEO_DURATION_SECONDS = orig_dur_max

        print("\n=== ALL 16 BACKEND TEST CASES PASSED SUCCESSFULLY! ===")

    finally:
        if server_proc:
            server_proc.terminate()
            server_proc.wait()
        settings.DATA_DIR = orig_data_dir
        settings.JOBS_DIR = orig_jobs_dir
        settings.DB_PATH = orig_db_path
        shutil.rmtree(test_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
