import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.config import settings
from app.media import sanitize_filename, probe_video, MediaValidationError
from app.storage import get_job, init_db, recover_interrupted_jobs, create_job, update_job_status
from app.transcription import (
    TranscriptionError,
    validate_and_normalize_segments,
    save_transcript_atomic,
    extract_audio_wav,
)


def run_command(args):
    res = subprocess.run(args, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(args)}\n{res.stderr}")
    return res


def test_transcription_config():
    print("\n--- Test 1: Transcription Configuration ---")
    assert settings.WHISPER_MODEL in ("small", "tiny", "base", "medium", "large-v3")
    assert settings.WHISPER_DEVICE in ("cpu", "cuda")
    assert settings.WHISPER_COMPUTE_TYPE in ("int8", "float16", "float32", "int8_float16")
    assert settings.WHISPER_MODELS_DIR == settings.DATA_DIR / "models"
    print("  -> PASS: Configuration defaults and types verified")


def test_timestamp_normalization():
    print("\n--- Test 2: Timestamp Normalization & Validation ---")
    raw_mock_segments = [
        MagicMock(start=-2.5, end=3.0, text="  Leading whitespace and negative start  ", avg_logprob=-0.2, no_speech_prob=0.01),
        MagicMock(start=5.0, end=4.0, text="Inverted timestamps", avg_logprob=-0.5, no_speech_prob=0.05),
        MagicMock(start=6.0, end=7.0, text="   ", avg_logprob=-0.1, no_speech_prob=0.9),  # empty text
        MagicMock(start=8.0, end=15.0, text="Clamped to video duration", avg_logprob=-0.3, no_speech_prob=0.02),
        MagicMock(start=20.0, end=25.0, text="Beyond duration completely", avg_logprob=-0.4, no_speech_prob=0.03),
    ]

    normalized = validate_and_normalize_segments(raw_mock_segments, video_duration=10.0)
    assert len(normalized) == 3, f"Expected 3 valid segments, got {len(normalized)}"

    # Check first segment: clamped start >= 0
    assert normalized[0]["start"] == 0.0
    assert normalized[0]["end"] == 3.0
    assert normalized[0]["text"] == "Leading whitespace and negative start"

    # Check second segment: inverted fixed
    assert normalized[1]["start"] == 5.0
    assert normalized[1]["end"] == 5.1

    # Check third segment: clamped to video duration 10.0
    assert normalized[2]["start"] == 8.0
    assert normalized[2]["end"] == 10.0

    print("  -> PASS: Timestamp normalization, boundary clamping, and filtering verified")


def test_transcript_persistence(tmp_path):
    print("\n--- Test 3: Transcript JSON Persistence ---")
    transcript_file = tmp_path / "transcript.json"
    dummy_data = {
        "job_id": "job_test_persist",
        "language": "en",
        "language_probability": 0.99,
        "duration": 5.0,
        "model": "small",
        "segments": [{"id": 0, "start": 0.0, "end": 2.0, "text": "Persistence test"}],
    }

    save_transcript_atomic(dummy_data, transcript_file)
    assert transcript_file.exists()
    loaded = json.loads(transcript_file.read_text(encoding="utf-8"))
    assert loaded["job_id"] == "job_test_persist"
    assert loaded["segments"][0]["text"] == "Persistence test"
    print("  -> PASS: Atomic JSON persistence verified")


def test_interrupted_recovery():
    print("\n--- Test 9: Interrupted Job Recovery ---")
    job_id = f"job_test_interrupted_{int(time.time() * 1000)}"
    create_job(
        job_id=job_id,
        original_filename="test.mp4",
        safe_filename="test.mp4",
        source_path=Path("dummy.mp4"),
        file_size_bytes=100,
        durations=[30],
        aspect_ratio="9:16",
        caption_style="clean",
        status="transcribing",
        stage="Transcribing speech with faster-whisper",
    )
    job_rec = get_job(job_id)
    assert job_rec["status"] == "transcribing"

    # Simulate restart recovery
    recover_interrupted_jobs()
    job_rec_after = get_job(job_id)
    assert job_rec_after["status"] == "failed"
    assert job_rec_after["error_code"] == "SERVER_INTERRUPTED"
    print("  -> PASS: Orphaned transcribing jobs safely transitioned to failed upon restart")


def test_model_init_error():
    print("\n--- Test 10 & 11: Model Failure Handling ---")
    with patch("faster_whisper.WhisperModel", side_effect=Exception("Failed to download model weights")):
        # Clear cache for testing
        import app.transcription as tr
        tr._cached_model = None
        tr._cached_model_key = None
        try:
            tr.get_whisper_model()
            assert False, "Should have raised TranscriptionError"
        except tr.TranscriptionError as err:
            assert err.code in ("MODEL_DOWNLOAD_FAILED", "MODEL_INIT_FAILED")
            print("  -> PASS: Model download/init errors caught and mapped to TranscriptionError")


def main():
    print("=== STARTING PHASE 3 COMPREHENSIVE TEST SUITE ===")
    test_dir = Path(tempfile.mkdtemp(prefix="clipper_phase3_test_"))
    ffmpeg_bin = shutil.which("ffmpeg")
    assert ffmpeg_bin, "FFmpeg required"
    server_proc = None

    try:
        # Run DB migration on existing DB first
        init_db()

        # Unit tests
        test_transcription_config()
        test_timestamp_normalization()
        test_transcript_persistence(test_dir)
        test_interrupted_recovery()
        test_model_init_error()

        # Generate test video fixtures
        print("\n--- Generating synthetic test fixtures ---")
        fixture_valid = test_dir / "valid_voice.mp4"
        run_command([
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=3:size=640x360:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=1000:duration=3",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            str(fixture_valid)
        ])

        fixture_silent = test_dir / "silent.mp4"
        run_command([
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=24",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-an",
            str(fixture_silent)
        ])

        # Test audio extraction helper
        print("\n--- Testing Audio Extraction Helper ---")
        extracted_wav = test_dir / "extracted.wav"
        extract_audio_wav(fixture_valid, extracted_wav)
        assert extracted_wav.exists() and extracted_wav.stat().st_size > 0
        print("  -> PASS: 16kHz mono audio extracted successfully")

        # Test audio extraction failure on silent video
        silent_wav = test_dir / "silent.wav"
        try:
            extract_audio_wav(fixture_silent, silent_wav)
            assert False, "Should fail extracting audio from silent video"
        except TranscriptionError as err:
            assert err.code == "NO_AUDIO_TRACK"
            print("  -> PASS: Extraction correctly raised NO_AUDIO_TRACK for silent video")

        # Start isolated FastAPI test server
        orig_data_dir = settings.DATA_DIR
        orig_jobs_dir = settings.JOBS_DIR
        orig_db_path = settings.DB_PATH
        test_data_dir = test_dir / "test_data"
        test_data_dir.mkdir(parents=True, exist_ok=True)
        settings.DATA_DIR = test_data_dir
        settings.JOBS_DIR = test_data_dir / "jobs"
        settings.DB_PATH = test_data_dir / "clipper.db"
        init_db()

        print(f"\n--- Starting FastAPI Test Server on port 8009 (DATA_DIR={test_data_dir}) ---")
        python_bin = sys.executable
        env = dict(os.environ)
        env["DATA_DIR"] = str(test_data_dir)
        env["MOCK_TRANSCRIPTION"] = "1"
        server_proc = subprocess.Popen(
            [python_bin, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8009"],
            cwd=str(backend_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        time.sleep(2.5)
        base_url = "http://127.0.0.1:8009"

        import urllib.request
        import urllib.error

        def http_post_multipart(url, fields, files):
            import uuid
            boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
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

        def wait_for_job(job_id, timeout=15):
            start = time.time()
            while time.time() - start < timeout:
                _, jdata = http_get(f"{base_url}/api/jobs/{job_id}")
                if jdata and jdata.get("status") in ("completed", "failed"):
                    return jdata
                time.sleep(0.5)
            return None

        # Test 13: Phase 1 Health Endpoint check
        print("\nTest 13: Phase 1 Health Endpoint Check...")
        code, data = http_get(f"{base_url}/api/health")
        assert code == 200
        assert data["status"] == "ok"
        print("  -> PASS: Health check returns status=ok")

        # Test 5: Unknown job transcript request
        print("\nTest 5: Unknown Job Transcript Request...")
        code, data = http_get(f"{base_url}/api/jobs/job_unknown_nonexistent/transcript")
        assert code == 404, f"Expected 404, got {code}"
        assert data["error"]["code"] == "JOB_NOT_FOUND"
        print("  -> PASS: Unknown job transcript returns 404 JOB_NOT_FOUND")

        # Test 7: Silent video upload (NO_AUDIO_TRACK)
        print("\nTest 7: Silent Video Upload Handling...")
        code, data = http_post_multipart(
            f"{base_url}/api/jobs",
            {},
            {"file": ("silent.mp4", fixture_silent.read_bytes(), "video/mp4")}
        )
        assert code == 202
        silent_job_id = data["job_id"]
        job_data = wait_for_job(silent_job_id)
        assert job_data["status"] == "failed"
        assert job_data["error"]["code"] == "NO_AUDIO_TRACK"
        print("  -> PASS: Silent video failed transcription with code=NO_AUDIO_TRACK")

        # Test 8: Transcript request on failed job
        print("\nTest 8: Transcript Request on Failed Job...")
        code, data = http_get(f"{base_url}/api/jobs/{silent_job_id}/transcript")
        assert code == 400
        assert data["error"]["code"] == "NO_AUDIO_TRACK"
        print("  -> PASS: Failed job returns HTTP 400 with failure explanation")

        # Test 6: Transcript request before completion
        print("\nTest 6: Transcript Request Before Completion (Simulated In-Progress)...")
        # Manually create a job in transcribing status in test db
        in_progress_job_id = "job_in_progress_test"
        create_job(
            job_id=in_progress_job_id,
            original_filename="progress.mp4",
            safe_filename="progress.mp4",
            source_path=Path("progress.mp4"),
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="transcribing",
            stage="Transcribing speech with faster-whisper",
        )
        code, data = http_get(f"{base_url}/api/jobs/{in_progress_job_id}/transcript")
        assert code == 409, f"Expected 409, got {code}: {data}"
        assert data["error"]["code"] == "TRANSCRIPTION_NOT_READY"
        print("  -> PASS: In-progress job returns HTTP 409 TRANSCRIPTION_NOT_READY")

        # Test 4: Completed job transcript retrieval
        print("\nTest 4: Completed Job Transcript Retrieval...")
        completed_job_id = "job_completed_test"
        create_job(
            job_id=completed_job_id,
            original_filename="completed.mp4",
            safe_filename="completed.mp4",
            source_path=Path("completed.mp4"),
            file_size_bytes=2000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Transcription complete",
        )
        # Write dummy transcript.json to completed_job_id workspace
        comp_dir = test_data_dir / "jobs" / completed_job_id
        comp_dir.mkdir(parents=True, exist_ok=True)
        dummy_transcript = {
            "job_id": completed_job_id,
            "language": "en",
            "language_probability": 0.98,
            "duration": 3.0,
            "model": "small",
            "segments": [
                {"id": 0, "start": 0.0, "end": 1.5, "text": "Welcome to Clipper AI.", "avg_logprob": -0.2, "no_speech_prob": 0.01},
                {"id": 1, "start": 1.5, "end": 3.0, "text": "Short-form video clips made simple.", "avg_logprob": -0.15, "no_speech_prob": 0.02}
            ],
            "created_at": "2026-10-09T22:00:00Z"
        }
        (comp_dir / "transcript.json").write_text(json.dumps(dummy_transcript), encoding="utf-8")

        code, data = http_get(f"{base_url}/api/jobs/{completed_job_id}/transcript")
        assert code == 200, f"Expected 200, got {code}"
        assert data["job_id"] == completed_job_id
        assert data["language"] == "en"
        assert len(data["segments"]) == 2
        assert data["segments"][0]["text"] == "Welcome to Clipper AI."
        print("  -> PASS: Completed job returns full structured transcript with segments")

        print("\n=== ALL UNIT AND API TEST CASES PASSED SUCCESSFULLY! ===")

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
