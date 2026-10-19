import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.config import settings
from app.jobs import process_job_pipeline, process_url_import_job
from app.storage import (
    count_active_jobs,
    create_job,
    get_job,
    init_db,
    recover_interrupted_jobs,
    update_job_status,
)
from app.url_import import (
    UrlImportError,
    download_video_from_url,
    extract_filename_from_cd,
    is_ip_allowed,
    validate_url,
)


def create_synthetic_video(output_path: Path, duration: int = 12, has_audio: bool = True):
    """Generate a clean synthetic MP4 using FFmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg not found in PATH")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={duration}:size=1280x720:rate=24",
    ]
    if has_audio:
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:duration={duration}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                str(output_path),
            ]
        )
    else:
        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-an",
                str(output_path),
            ]
        )
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if res.returncode != 0:
        raise RuntimeError("Failed to create synthetic test video")


class MockMediaHttpHandler(http.server.BaseHTTPRequestHandler):
    """Custom HTTP handler simulating various remote server responses."""

    valid_video_bytes = b""

    def log_message(self, format, *args):
        # Suppress routine HTTP server logs during testing
        pass

    def do_GET(self):
        parsed_path = self.path.split("?")[0]

        if parsed_path == "/valid_video.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(self.valid_video_bytes)))
            self.send_header(
                "Content-Disposition", 'attachment; filename="presentation_clip.mp4"'
            )
            self.end_headers()
            self.wfile.write(self.valid_video_bytes)

        elif parsed_path == "/redirect_to_valid":
            self.send_response(302)
            self.send_header("Location", "/valid_video.mp4")
            self.end_headers()

        elif parsed_path == "/redirect_loop":
            self.send_response(302)
            self.send_header("Location", "/redirect_loop")
            self.end_headers()

        elif parsed_path == "/redirect_to_private":
            self.send_response(302)
            self.send_header("Location", "http://10.0.0.1/secret_video.mp4")
            self.end_headers()

        elif parsed_path == "/not_found":
            self.send_response(404)
            self.end_headers()

        elif parsed_path == "/forbidden":
            self.send_response(403)
            self.end_headers()

        elif parsed_path == "/server_error":
            self.send_response(500)
            self.end_headers()

        elif parsed_path == "/webpage.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            content = b"<!DOCTYPE html><html><body><h1>Streaming Portal Webpage</h1></body></html>"
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        elif parsed_path == "/no_content_length.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.end_headers()
            self.wfile.write(self.valid_video_bytes)

        elif parsed_path == "/oversized.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", "2000000000")  # 2 GB
            self.end_headers()
            # Send 500 KB chunks until client closes
            chunk = b"X" * (64 * 1024)
            for _ in range(50):
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break

        elif parsed_path == "/slow_stream.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.end_headers()
            time.sleep(4.0)
            try:
                self.wfile.write(b"slow bytes")
            except Exception:
                pass

        elif parsed_path == "/corrupt_video.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"NOT_A_VALID_MOOV_ATOM_CORRUPTED_VIDEO_BYTES_1234567890" * 2)

        else:
            self.send_response(404)
            self.end_headers()


def start_test_media_server():
    """Start local mock media server on ephemeral port."""
    server = http.server.HTTPServer(("127.0.0.1", 0), MockMediaHttpHandler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_ssrf_and_url_validation():
    print("\n--- Test: SSRF, Destination Validation & Scheme Checks ---")

    # 1. Non-HTTP schemes
    for bad_scheme in ["file:///etc/passwd", "ftp://example.com/video.mp4", "gopher://evil.com"]:
        try:
            validate_url(bad_scheme, allow_local=False)
            assert False, f"Expected {bad_scheme} to be rejected"
        except UrlImportError as err:
            assert err.code == "UNSUPPORTED_SCHEME"
    print("  -> PASS: Rejected non-HTTP(S) schemes (file, ftp, gopher)")

    # 2. URLs with embedded credentials
    for cred_url in ["http://user:pass@example.com/video.mp4", "https://admin@example.com/video.mp4"]:
        try:
            validate_url(cred_url, allow_local=False)
            assert False, f"Expected {cred_url} to be rejected"
        except UrlImportError as err:
            assert err.code == "CREDENTIALS_NOT_ALLOWED"
    print("  -> PASS: Rejected URLs with embedded credentials")

    # 3. Malformed URLs and missing hostnames
    for malformed in ["http://", "not-a-url", "http://?query=1", "   "]:
        try:
            validate_url(malformed, allow_local=False)
            assert False, f"Expected {malformed} to be rejected"
        except UrlImportError as err:
            assert err.code in ("INVALID_URL", "UNSUPPORTED_SCHEME", "DNS_RESOLUTION_FAILED")
    print("  -> PASS: Rejected malformed and host-less URLs")

    # 4. Localhost and private IPv4/IPv6 destinations (with allow_local=False)
    private_destinations = [
        "http://127.0.0.1/video.mp4",
        "http://127.0.0.1:8080/clip.mp4",
        "http://localhost/video.mp4",
        "http://10.0.0.1/video.mp4",
        "http://192.168.1.100/video.mp4",
        "http://172.16.0.50/video.mp4",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/video.mp4",
        "http://0.0.0.0/video.mp4",
        "http://100.64.0.1/video.mp4",  # CGNAT
    ]
    for priv_url in private_destinations:
        try:
            validate_url(priv_url, allow_local=False)
            assert False, f"Expected private destination {priv_url} to be rejected"
        except UrlImportError as err:
            assert err.code == "PROHIBITED_DESTINATION", f"Got code {err.code} for {priv_url}"
    print("  -> PASS: Blocked loopback, RFC1918 private, link-local, and IPv6 loopback addresses")

    # 5. Unsupported proprietary video platforms (e.g. YouTube web player pages)
    unsupported_platforms = [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://m.youtube.com/watch?v=123",
        "https://www.tiktok.com/@creator/video/12345",
        "https://www.instagram.com/reel/12345",
    ]
    for plat_url in unsupported_platforms:
        try:
            validate_url(plat_url, allow_local=False)
            assert False, f"Expected unsupported platform {plat_url} to be rejected"
        except UrlImportError as err:
            assert err.code == "UNSUPPORTED_PLATFORM"
            assert "direct media" in err.message.lower() or "portal" in err.message.lower()
    print("  -> PASS: Flagged YouTube and streaming portal web pages with honest guidance")

    # 6. Mock DNS resolving to private IP (DNS rebinding simulation)
    with patch("socket.getaddrinfo") as mock_dns:
        mock_dns.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.50", 80))
        ]
        try:
            validate_url("http://apparently-public-domain.com/video.mp4", allow_local=False)
            assert False, "Expected DNS rebinding to private IP to be blocked"
        except UrlImportError as err:
            assert err.code == "PROHIBITED_DESTINATION"
    print("  -> PASS: DNS resolving to private IP strictly blocked")

    # 7. DNS resolution failure
    with patch("socket.getaddrinfo", side_effect=socket.gaierror):
        try:
            validate_url("http://nonexistent-domain-xyz987654.org/video.mp4", allow_local=False)
            assert False, "Expected DNS resolution failure"
        except UrlImportError as err:
            assert err.code == "DNS_RESOLUTION_FAILED"
    print("  -> PASS: Handled DNS resolution failure gracefully")


def test_download_and_failure_modes(server_port: int, test_dir: Path):
    print("\n--- Test: Download Handling, HTTP Errors, Timeouts & Limits ---")

    base_url = f"http://127.0.0.1:{server_port}"
    job_src_dir = test_dir / "download_test_workspace"
    job_src_dir.mkdir(parents=True, exist_ok=True)

    # 1. Successful download and Content-Disposition filename extraction
    dest_path, filename, bytes_dl = download_video_from_url(
        job_id="job_dl_1",
        url=f"{base_url}/valid_video.mp4",
        job_source_dir=job_src_dir,
        allow_local=True,
    )
    assert dest_path.exists()
    assert filename == "presentation_clip.mp4"
    assert bytes_dl > 0
    print("  -> PASS: Valid direct video URL downloaded with extracted filename")

    # 2. Redirect following to valid video
    dest_path2, filename2, bytes_dl2 = download_video_from_url(
        job_id="job_dl_2",
        url=f"{base_url}/redirect_to_valid",
        job_source_dir=job_src_dir,
        allow_local=True,
    )
    assert dest_path2.exists()
    assert bytes_dl2 > 0
    print("  -> PASS: Safely followed redirect to valid media")

    # 3. Redirect loop enforcement (TOO_MANY_REDIRECTS)
    try:
        download_video_from_url(
            job_id="job_dl_loop",
            url=f"{base_url}/redirect_loop",
            job_source_dir=job_src_dir,
            allow_local=True,
            max_redirects=2,
        )
        assert False, "Expected redirect loop error"
    except UrlImportError as err:
        assert err.code == "TOO_MANY_REDIRECTS"
    print("  -> PASS: Enforced redirect count limit")

    # 4. Redirect to prohibited destination (SSRF via redirect)
    try:
        download_video_from_url(
            job_id="job_dl_priv_redir",
            url=f"{base_url}/redirect_to_private",
            job_source_dir=job_src_dir,
            allow_local=False,  # Enforce SSRF checks on redirect
        )
        assert False, "Expected redirect to private destination to fail"
    except UrlImportError as err:
        assert err.code == "PROHIBITED_DESTINATION"
    print("  -> PASS: Redirect-based SSRF attempt blocked on target re-evaluation")

    # 5. HTTP Error responses (404, 403, 500)
    for path, exp_code in [("/not_found", "HTTP_NOT_FOUND"), ("/forbidden", "HTTP_FORBIDDEN"), ("/server_error", "HTTP_ERROR")]:
        try:
            download_video_from_url(
                job_id="job_err",
                url=f"{base_url}{path}",
                job_source_dir=job_src_dir,
                allow_local=True,
            )
            assert False, f"Expected HTTP error on {path}"
        except UrlImportError as err:
            assert err.code == exp_code
    print("  -> PASS: Mapped HTTP 404, 403, and 500 responses to structured errors")

    # 6. Non-video content type (text/html)
    try:
        download_video_from_url(
            job_id="job_html",
            url=f"{base_url}/webpage.html",
            job_source_dir=job_src_dir,
            allow_local=True,
        )
        assert False, "Expected non-video content type error"
    except UrlImportError as err:
        assert err.code == "NOT_A_VIDEO"
    print("  -> PASS: Rejected non-video MIME type (text/html)")

    # 7. Video without Content-Length header
    dest_path_nocl, _, bytes_nocl = download_video_from_url(
        job_id="job_nocl",
        url=f"{base_url}/no_content_length.mp4",
        job_source_dir=job_src_dir,
        allow_local=True,
    )
    assert dest_path_nocl.exists()
    assert bytes_nocl > 0
    print("  -> PASS: Handled missing Content-Length header safely via bounded streaming")

    # 8. Download size limit enforcement (oversized)
    orig_limit = settings.MAX_UPLOAD_BYTES
    try:
        settings.MAX_UPLOAD_BYTES = 100 * 1024  # 100 KB limit for test
        download_video_from_url(
            job_id="job_oversized",
            url=f"{base_url}/oversized.mp4",
            job_source_dir=job_src_dir,
            allow_local=True,
        )
        assert False, "Expected oversized file error"
    except UrlImportError as err:
        assert err.code == "FILE_TOO_LARGE"
    finally:
        settings.MAX_UPLOAD_BYTES = orig_limit
    print("  -> PASS: Aborted stream when size limit exceeded")

    # 9. Download timeout and cleanup
    try:
        download_video_from_url(
            job_id="job_timeout",
            url=f"{base_url}/slow_stream.mp4",
            job_source_dir=job_src_dir,
            allow_local=True,
            timeout_seconds=1,
        )
        assert False, "Expected timeout error"
    except UrlImportError as err:
        assert err.code == "DOWNLOAD_TIMEOUT"

    # Verify temp file was cleaned up
    temp_file = job_src_dir / "download.tmp"
    assert not temp_file.exists(), "Temporary download file must be cleaned up after failure"
    print("  -> PASS: Timeout enforced and temporary files deleted on failure")


def test_api_pipeline_integration(server_port: int, test_dir: Path):
    print("\n--- Test: FastAPI Pipeline Integration (/api/jobs/from-url) ---")

    from starlette.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    base_url = f"http://127.0.0.1:{server_port}"

    # 1. Test POST /api/jobs/from-url with invalid scheme
    resp_scheme = client.post(
        "/api/jobs/from-url",
        json={"url": "ftp://bad.com/vid.mp4", "durations": [30]},
    )
    assert resp_scheme.status_code == 422
    assert resp_scheme.json()["error"]["code"] == "UNSUPPORTED_SCHEME"
    print("  -> PASS: POST /api/jobs/from-url returns 422 UNSUPPORTED_SCHEME")

    # 2. Test POST /api/jobs/from-url with SSRF loopback target (ALLOW_LOCAL_URL_IMPORT=False)
    settings.ALLOW_LOCAL_URL_IMPORT = False
    resp_ssrf = client.post(
        "/api/jobs/from-url",
        json={"url": "http://127.0.0.1/video.mp4", "durations": [30]},
    )
    assert resp_ssrf.status_code == 422
    assert resp_ssrf.json()["error"]["code"] == "PROHIBITED_DESTINATION"
    print("  -> PASS: POST /api/jobs/from-url strictly blocks SSRF destinations")

    # 3. Test POST /api/jobs/from-url with unsupported streaming portal and invalid YouTube syntax
    resp_unsupported = client.post(
        "/api/jobs/from-url",
        json={"url": "https://www.tiktok.com/@creator/video/12345", "durations": [30]},
    )
    assert resp_unsupported.status_code == 422
    assert resp_unsupported.json()["error"]["code"] == "UNSUPPORTED_PLATFORM"
    print("  -> PASS: POST /api/jobs/from-url blocks unsupported portals with UNSUPPORTED_PLATFORM")

    resp_yt = client.post(
        "/api/jobs/from-url",
        json={"url": "https://www.youtube.com/watch?v=123", "durations": [30]},
    )
    assert resp_yt.status_code == 422
    assert resp_yt.json()["error"]["code"] == "INVALID_YOUTUBE_URL"
    print("  -> PASS: POST /api/jobs/from-url validates YouTube URL syntax with INVALID_YOUTUBE_URL")

    # 4. Valid URL Import into full pipeline (ALLOW_LOCAL_URL_IMPORT=True for local test server)
    settings.ALLOW_LOCAL_URL_IMPORT = True
    settings.MOCK_TRANSCRIPTION = True

    resp_valid = client.post(
        "/api/jobs/from-url",
        json={
            "url": f"{base_url}/valid_video.mp4",
            "durations": [10],
            "aspect_ratio": "9:16",
            "caption_style": "clean",
            "instructions": "Focus on reliable video processing.",
        },
    )
    assert resp_valid.status_code == 202
    job_id = resp_valid.json()["job_id"]
    print(f"  -> Accepted URL import job: {job_id}")

    # Verify job status reaches completed
    job_record = get_job(job_id)
    assert job_record["status"] == "completed"
    assert job_record["metadata"] is not None
    assert job_record["metadata"]["has_video"] is True
    assert job_record["metadata"]["has_audio"] is True
    print("  -> PASS: Job processed successfully from URL through transcription & candidates")

    # 5. Verify candidates endpoint works for URL-imported job
    cand_resp = client.get(f"/api/jobs/{job_id}/candidates")
    assert cand_resp.status_code == 200
    cands_data = cand_resp.json()
    assert len(cands_data["candidates"]) >= 1
    clip_id = cands_data["candidates"][0]["candidate_id"]
    print(f"  -> PASS: Generated {len(cands_data['candidates'])} candidates from imported URL")

    # 6. Verify rendering, streaming, and downloading for URL-imported job
    stream_resp = client.get(
        f"/api/jobs/{job_id}/clips/{clip_id}/stream?aspect_ratio=9:16&caption_style=clean",
        headers={"Range": "bytes=0-1023"},
    )
    assert stream_resp.status_code == 206
    print("  -> PASS: Rendered and streamed candidate clip from URL-imported job")

    dl_resp = client.get(
        f"/api/jobs/{job_id}/clips/{clip_id}/download?aspect_ratio=9:16&caption_style=clean"
    )
    assert dl_resp.status_code == 200
    assert "attachment" in dl_resp.headers.get("content-disposition", "")
    print("  -> PASS: Downloaded captioned clip from URL-imported job")

    # 7. Corrupt downloaded media handling
    resp_corrupt = client.post(
        "/api/jobs/from-url",
        json={"url": f"{base_url}/corrupt_video.mp4", "durations": [10]},
    )
    assert resp_corrupt.status_code == 202
    corrupt_job_id = resp_corrupt.json()["job_id"]
    corrupt_record = get_job(corrupt_job_id)
    assert corrupt_record["status"] == "failed"
    assert corrupt_record["error_code"] in (
        "UNSUPPORTED_MEDIA",
        "INVALID_MEDIA",
        "FFPROBE_FAILED",
        "VALIDATION_ERROR",
    )
    print("  -> PASS: Corrupt media from URL handled gracefully with status=failed")

    # 8. Verify direct file upload still works seamlessly
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        tf.write(MockMediaHttpHandler.valid_video_bytes)
        tf_path = Path(tf.name)

    try:
        with open(tf_path, "rb") as f:
            upload_resp = client.post(
                "/api/jobs",
                files={"file": ("direct_upload.mp4", f, "video/mp4")},
                data={"durations": "10", "aspect_ratio": "9:16"},
            )
        assert upload_resp.status_code == 202
        upload_job_id = upload_resp.json()["job_id"]
        upload_record = get_job(upload_job_id)
        assert upload_record["status"] == "completed"
        print("  -> PASS: Existing direct file upload still works identically")
    finally:
        if tf_path.exists():
            tf_path.unlink()


def main():
    print("=== STARTING PHASE 7 COMPREHENSIVE TEST SUITE ===")

    test_data_dir = Path(tempfile.mkdtemp(prefix="clipper_phase7_"))
    orig_data_dir = settings.DATA_DIR
    orig_jobs_dir = settings.JOBS_DIR
    orig_db_path = settings.DB_PATH
    orig_allow_local = settings.ALLOW_LOCAL_URL_IMPORT
    orig_mock_trans = settings.MOCK_TRANSCRIPTION
    try:
        settings.DATA_DIR = test_data_dir
        settings.JOBS_DIR = test_data_dir / "jobs"
        settings.DB_PATH = test_data_dir / "clipper.db"
        settings.ALLOW_LOCAL_URL_IMPORT = False
        settings.MOCK_TRANSCRIPTION = True

        init_db()

        # Generate synthetic fixture for local mock server
        fixture_mp4 = test_data_dir / "synthetic_fixture.mp4"
        print(f"Generating synthetic fixture at {fixture_mp4.name}...")
        create_synthetic_video(fixture_mp4, duration=12, has_audio=True)
        MockMediaHttpHandler.valid_video_bytes = fixture_mp4.read_bytes()

        # Start local mock media server
        server, port = start_test_media_server()
        print(f"Started local test media server on 127.0.0.1:{port}")

        # Run test suites
        test_ssrf_and_url_validation()
        test_download_and_failure_modes(port, test_data_dir)
        test_api_pipeline_integration(port, test_data_dir)

        server.shutdown()
        server.server_close()

        print("\n=== ALL PHASE 7 URL IMPORT TESTS PASSED SUCCESSFULLY! ===")

    finally:
        settings.DATA_DIR = orig_data_dir
        settings.JOBS_DIR = orig_jobs_dir
        settings.DB_PATH = orig_db_path
        settings.ALLOW_LOCAL_URL_IMPORT = orig_allow_local
        settings.MOCK_TRANSCRIPTION = orig_mock_trans
        shutil.rmtree(test_data_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
