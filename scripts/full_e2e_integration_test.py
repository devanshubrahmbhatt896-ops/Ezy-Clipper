"""
Ezy-Clipper — Phase 5.3 Comprehensive End-to-End Integration & Export Acceptance Test
Validates all backend and media processing contracts:
1. Multi-format media ingestion (MP4, MOV, MKV, WebM) + safe failure on corrupt file.
2. HTTP 206 partial content media streaming.
3. Project state persistence, version counter, and optimistic concurrency (HTTP 409).
4. SRT caption import and export roundtrip.
5. AI clipping candidate import into editor project.
6. Real FFmpeg project render, export completion, and FFprobe stream verification.
"""

import json
import os
import subprocess
import time
import urllib.request
import urllib.error
from pathlib import Path

BASE_URL = "http://127.0.0.1:8000"

def log(msg):
    print(f"[E2E] {msg}", flush=True)

def api_get(endpoint, headers=None):
    req = urllib.request.Request(f"{BASE_URL}{endpoint}", headers=headers or {})
    with urllib.request.urlopen(req) as resp:
        return resp.status, dict(resp.headers), resp.read()

def api_post(endpoint, data=None, headers=None):
    hdrs = headers or {}
    body = None
    if isinstance(data, dict):
        body = json.dumps(data).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    elif isinstance(data, (bytes, bytearray)):
        body = data
    req = urllib.request.Request(f"{BASE_URL}{endpoint}", data=body, headers=hdrs, method="POST")
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as err:
        err_msg = err.read().decode("utf-8")
        log(f"   [API_POST_ERROR] {endpoint} returned {err.code}: {err_msg}")
        raise

def api_put(endpoint, data=None):
    body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}{endpoint}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as err:
        err_msg = err.read().decode("utf-8")
        log(f"   [API_PUT_ERROR] {endpoint} returned {err.code}: {err_msg}")
        raise

def upload_multipart(endpoint, filepath, form_name="file"):
    boundary = "----WebKitFormBoundaryE2ETestSuite"
    path_obj = Path(filepath)
    filename = path_obj.name
    content_type = "video/mp4" if filename.endswith(".mp4") else "video/quicktime" if filename.endswith(".mov") else "video/x-matroska" if filename.endswith(".mkv") else "video/webm"
    file_bytes = path_obj.read_bytes()

    body = bytearray()
    body.extend(f"--{boundary}\r\n".encode("utf-8"))
    body.extend(f'Content-Disposition: form-data; name="{form_name}"; filename="{filename}"\r\n'.encode("utf-8"))
    body.extend(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
    body.extend(file_bytes)
    body.extend(f"\r\n--{boundary}--\r\n".encode("utf-8"))

    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Content-Length": str(len(body)),
    }
    req = urllib.request.Request(f"{BASE_URL}{endpoint}", data=bytes(body), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))

def run_e2e_tests():
    log("=================================================================")
    log(" Starting Phase 5.3 Comprehensive End-to-End Acceptance Runner")
    log("=================================================================")

    # 1. Multi-format Media Ingestion
    log("1. Testing Multi-format Media Ingestion...")
    formats = [
        ("MP4", "data/test_sample.mov", "data/temp_test.mp4"),
        ("MOV", "data/test_sample.mov", None),
        ("MKV", "data/test_sample.mkv", None),
        ("WebM", "data/test_sample.webm", None),
    ]

    # Ensure mp4 copy exists
    if not os.path.exists("data/temp_test.mp4"):
        subprocess.run(["ffmpeg", "-y", "-i", "data/test_sample.mov", "-c", "copy", "data/temp_test.mp4"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    uploaded_assets = {}
    uploaded_assets_meta = {}
    for fmt, orig, alt in formats:
        target = alt if alt else orig
        status, data = upload_multipart("/api/editor/media/upload", target)
        assert status == 200, f"Upload {fmt} failed: {data}"
        asset = data.get("media_asset", {})
        source_id = asset.get("source_id") or data.get("source_id") or data.get("asset_id")
        assert source_id, f"No asset ID for {fmt}: {data}"
        uploaded_assets[fmt] = source_id
        uploaded_assets_meta[fmt] = asset
        log(f"   [OK] {fmt} Ingestion Passed: source_id={source_id} duration={asset.get('duration_seconds')}s res={asset.get('width')}x{asset.get('height')}")

    # Corrupt file rejection test
    corrupt_path = "data/corrupt_file.mp4"
    Path(corrupt_path).write_bytes(b"CORRUPT_INVALID_HEADER_DATA_NOT_A_REAL_VIDEO")
    try:
        c_status, c_data = upload_multipart("/api/editor/media/upload", corrupt_path)
        assert c_status in (400, 422), f"Corrupt file was not safely rejected: {c_status} {c_data}"
        log(f"   [OK] Corrupt media upload safely rejected with HTTP {c_status}: {c_data.get('detail', {}).get('code', 'REJECTED')}")
    finally:
        if os.path.exists(corrupt_path):
            os.remove(corrupt_path)

    # 2. HTTP 206 Partial Content Streaming
    log("2. Testing HTTP 206 Partial Content Range Streaming...")
    mp4_id = uploaded_assets["MP4"]
    stream_url = f"/api/editor/media/{mp4_id}/stream"
    s_status, s_headers, s_body = api_get(stream_url, headers={"Range": "bytes=0-1023"})
    assert s_status == 206, f"Expected HTTP 206, got {s_status}"
    assert "bytes 0-1023" in s_headers.get("content-range", ""), f"Bad Content-Range header: {s_headers.get('content-range')}"
    assert len(s_body) == 1024, f"Expected 1024 bytes slice, got {len(s_body)}"
    log("   [OK] HTTP 206 Partial Content verified (1024-byte slice received)")

    # 3. Create Project & Multi-Track Editing
    log("3. Testing Project Creation & Track Manipulation...")
    _, _, p_create_raw = api_post("/api/editor/projects", {"name": "Phase 5.3 Acceptance E2E", "aspect_ratio": "9:16"})
    proj = json.loads(p_create_raw.decode("utf-8"))
    project_id = proj["project_id"]
    log(f"   [OK] Created Project {project_id} (version={proj.get('version', 1)})")

    # Add clip from uploaded MP4
    new_clip = {
        "clip_id": "clip_acc_1",
        "source_id": mp4_id,
        "name": "Acceptance Test Clip",
        "track_id": "track_v1",
        "timeline_start": 0.0,
        "duration": 4.0,
        "source_start": 0.0,
        "source_end": 4.0,
        "volume": 0.9,
        "muted": False,
        "transform": {"position_x": 0, "position_y": 0, "scale": 1.0, "rotation": 0},
        "color_adjustments": {"brightness": 0.05, "contrast": 1.1, "saturation": 1.1, "enabled": True},
        "effects": {"vignette": 10, "grayscale": False},
    }

    # Add text overlay
    new_text = {
        "element_id": "txt_acc_1",
        "element_type": "caption",
        "text": "Acceptance Test Subtitle",
        "timeline_start": 0.5,
        "duration": 3.0,
        "track_id": "track_txt_1",
        "font_family": "Arial",
        "font_size": 42,
        "font_weight": "bold",
        "color": "#FFD700",
        "position_x": 0,
        "position_y": 250,
        "scale": 1.0,
        "rotation": 0,
    }

    proj["media_pool"] = [uploaded_assets_meta["MP4"]]
    proj["clips"] = [new_clip]
    proj["text_elements"] = [new_text]
    proj["tracks"] = [
        {"track_id": "track_txt_1", "name": "Captions & Text", "track_type": "text", "z_order": 10},
        {"track_id": "track_v1", "name": "Video 1", "track_type": "video", "z_order": 1},
        {"track_id": "track_a1", "name": "Audio 1", "track_type": "audio", "z_order": 0},
    ]

    _, _, p_save_raw = api_put(f"/api/editor/projects/{project_id}", proj)
    saved_proj = json.loads(p_save_raw.decode("utf-8"))
    assert saved_proj["version"] == proj.get("version", 1) + 1, f"Expected version increment: {saved_proj['version']}"
    log(f"   [OK] Project saved with clip and text element. New version={saved_proj['version']}")

    # 4. Optimistic Concurrency Conflict (HTTP 409)
    log("4. Testing Optimistic Concurrency Conflict (HTTP 409)...")
    stale_payload = dict(saved_proj)
    stale_payload["version"] = 1 # intentionally stale version
    try:
        api_put(f"/api/editor/projects/{project_id}", stale_payload)
        raise AssertionError("Expected HTTP 409 conflict was not raised!")
    except urllib.error.HTTPError as err:
        assert err.code == 409, f"Expected HTTP 409, got {err.code}"
        log("   [OK] Stale version safely rejected with HTTP 409 Conflict.")

    # 5. SRT Caption Import & Export Roundtrip
    log("5. Testing SRT Caption Import & Export Roundtrip...")
    test_srt = "1\n00:00:01,000 --> 00:00:03,500\nHello from imported SRT subtitle!\n"
    import_body = json.dumps({"srt_content": test_srt, "style_preset": "social_bold"}).encode("utf-8")
    req = urllib.request.Request(f"{BASE_URL}/api/editor/projects/{project_id}/captions/import-srt", data=import_body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as resp:
        assert resp.status == 200
        import_res = json.loads(resp.read().decode("utf-8"))
        assert import_res.get("imported_count", 0) >= 1
        log(f"   [OK] SRT imported: {import_res.get('imported_count')} caption element(s)")

    export_status, _, export_raw = api_get(f"/api/editor/projects/{project_id}/captions/export-srt")
    assert export_status == 200
    srt_text = export_raw.decode("utf-8")
    assert "Hello from imported SRT" in srt_text
    log("   [OK] SRT exported successfully with matching content.")

    # 6. AI Clipping Integration — Import Candidate Clip into Editor
    log("6. Testing AI Candidate Clip Import into Editor...")
    import sqlite3
    test_job_id = None
    test_clip_id = None
    if os.path.exists("data/clipper.db"):
        conn = sqlite3.connect("data/clipper.db")
        c = conn.cursor()
        rows = c.execute("SELECT job_id FROM jobs WHERE status='completed' ORDER BY created_at DESC").fetchall()
        for (j_id,) in rows:
            try:
                c_status, _, clips_raw = api_get(f"/api/jobs/{j_id}/clips")
                if c_status == 200:
                    clips_data = json.loads(clips_raw.decode("utf-8"))
                    if clips_data.get("clips") and len(clips_data["clips"]) > 0:
                        test_job_id = j_id
                        test_clip_id = clips_data["clips"][0].get("clip_id")
                        break
            except Exception:
                continue

    if test_job_id and test_clip_id:
        log(f"   Found candidate clip: job={test_job_id}, clip={test_clip_id}")
        import_clip_body = {"job_id": test_job_id, "clip_id": test_clip_id, "project_id": project_id}
        ic_status, _, ic_raw = api_post("/api/editor/media/import-clip", import_clip_body)
        assert ic_status == 200, f"Candidate clip import failed: {ic_raw}"
        ic_data = json.loads(ic_raw.decode("utf-8"))
        log(f"   [OK] AI Candidate imported successfully: clip_id={ic_data.get('clip', {}).get('clip_id')}")
    else:
        log("   [NOTE] No existing job clips found; skipping candidate import test.")

    # 7. Render & Export Acceptance
    log("7. Testing Project Render & Export...")
    _, _, p_latest_raw = api_get(f"/api/editor/projects/{project_id}")
    curr_proj = json.loads(p_latest_raw.decode("utf-8"))
    curr_version = curr_proj.get("version", 1)

    render_req = {
        "expected_version": curr_version,
        "settings": {
            "width": 1080,
            "height": 1920,
            "fps": 30.0,
            "encoder": "auto",
            "quality": "high",
            "audio_bitrate": "192k",
            "burn_captions": True,
        },
    }
    _, _, r_post_raw = api_post(f"/api/editor/projects/{project_id}/render", render_req)
    render_job = json.loads(r_post_raw.decode("utf-8"))
    render_id = render_job["render_id"]
    log(f"   Render started: render_id={render_id} (expected_version={curr_version})")

    # Poll render completion
    max_wait = 60
    poll_start = time.time()
    final_render = None
    while time.time() - poll_start < max_wait:
        time.sleep(1.0)
        _, _, r_poll_raw = api_get(f"/api/editor/projects/{project_id}/render/{render_id}")
        final_render = json.loads(r_poll_raw.decode("utf-8"))
        status = final_render.get("status")
        pct = final_render.get("progress_percent", 0)
        log(f"   Render progress: {pct}% ({status})")
        if status in ("completed", "failed"):
            break

    assert final_render.get("status") == "completed", f"Render did not complete successfully: {final_render}"
    log(f"   [OK] Render completed in {time.time() - poll_start:.1f}s")

    # Download output video
    download_url = f"/api/editor/projects/{project_id}/render/{render_id}/download"
    out_dir = Path("scratch")
    out_dir.mkdir(exist_ok=True)
    out_file = out_dir / "p53_acceptance_render.mp4"

    d_status, _, d_bytes = api_get(download_url)
    assert d_status == 200, f"Download failed with status {d_status}"
    out_file.write_bytes(d_bytes)
    log(f"   [OK] Downloaded exported MP4: {out_file} ({len(d_bytes)} bytes)")

    # 8. FFprobe Verification
    log("8. Verifying Exported MP4 with FFprobe...")
    ffprobe_cmd = [
        "ffprobe",
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(out_file),
    ]
    probe_res = subprocess.run(ffprobe_cmd, capture_output=True, text=True, check=True)
    probe_data = json.loads(probe_res.stdout)

    video_streams = [s for s in probe_data.get("streams", []) if s.get("codec_type") == "video"]
    audio_streams = [s for s in probe_data.get("streams", []) if s.get("codec_type") == "audio"]

    assert len(video_streams) > 0, "No video stream in exported file!"
    assert len(audio_streams) > 0, "No audio stream in exported file!"

    v_stream = video_streams[0]
    a_stream = audio_streams[0]
    fmt = probe_data.get("format", {})

    width = int(v_stream.get("width"))
    height = int(v_stream.get("height"))
    v_codec = v_stream.get("codec_name")
    a_codec = a_stream.get("codec_name")
    duration = float(fmt.get("duration", 0.0))

    log(f"   [FFPROBE RESULT]")
    log(f"   - Dimensions: {width}x{height} (expected 1080x1920)")
    log(f"   - Video Codec: {v_codec}")
    log(f"   - Audio Codec: {a_codec}")
    log(f"   - Duration: {duration:.2f}s")
    log(f"   - File Size: {fmt.get('size')} bytes")

    assert width == 1080 and height == 1920, f"Unexpected dimensions: {width}x{height}"
    assert duration > 2.0, f"Duration too short: {duration}"
    assert v_codec in ("h264", "hevc"), f"Unexpected video codec: {v_codec}"
    assert a_codec in ("aac", "mp3"), f"Unexpected audio codec: {a_codec}"

    log("=================================================================")
    log(" ALL ACCEPTANCE VERIFICATIONS PASSED SUCCESSFULLY!")
    log("=================================================================")

if __name__ == "__main__":
    run_e2e_tests()
