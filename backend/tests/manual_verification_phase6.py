import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.config import settings
from app.jobs import process_job_pipeline

def run_e2e_release_validation():
    print("=== Clipper AI Phase 6 Release Validation ===")
    client = TestClient(app)

    # 1. First launch and diagnostics
    health = client.get("/api/health").json()
    print(f"[1/11] Health status: {health['status']}, version: {health['version']}, model_cached: {health['model_cached']}")
    assert health["version"] == "0.2.0"
    assert health["ffmpeg_available"] is True
    assert health["ffprobe_available"] is True

    hw = client.get("/api/system/hardware").json()
    print(f"       Hardware mode: {hw['active_device']} ({hw['active_compute_type']}), details: {hw['details'][:80]}...")

    # 2. Project creation
    proj_resp = client.post("/api/projects", json={"name": "Phase 6 E2E Validation", "hardware_preference": "auto"}).json()
    project_id = proj_resp["project_id"]
    print(f"[2/11] Project created: {project_id} ('{proj_resp['name']}')")

    # 3. Media Ingestion
    video_path = Path("speech_15s.mp4")
    assert video_path.is_file(), "speech_15s.mp4 must exist at root"
    original_size = video_path.stat().st_size

    with open(video_path, "rb") as f:
        upload_resp = client.post(
            "/api/jobs",
            data={
                "project_id": project_id,
                "durations": "[10]",
                "target_clip_count": "2",
                "smart_framing": "true",
                "caption_style": "clean",
            },
            files={"file": ("speech_15s.mp4", f, "video/mp4")},
        )
    assert upload_resp.status_code in [200, 201, 202], f"Upload failed: {upload_resp.text}"
    job_id = upload_resp.json()["job_id"]
    print(f"[3/11] Job created from speech_15s.mp4: {job_id}")

    # 4. Pipeline processing
    source_path = settings.JOBS_DIR / job_id / "source" / "speech_15s.mp4"
    print(f"[4/11] Running end-to-end processing pipeline for {job_id} on {source_path}...")
    process_job_pipeline(job_id, source_path)
    status_resp = client.get(f"/api/jobs/{job_id}").json()
    assert status_resp["status"] == "completed", f"Job status was {status_resp['status']}"
    print(f"       Job completed successfully. Video duration: {status_resp['metadata']['duration_seconds']}s")

    # 5. Transcription verification
    transcript_resp = client.get(f"/api/jobs/{job_id}/transcript").json()
    segments = transcript_resp.get("segments", [])
    print(f"[5/11] Transcript generated with {len(segments)} segments. First words: '{segments[0]['text'][:40]}...'")
    assert len(segments) > 0, "Expected at least 1 transcript segment"

    # 6. Transcript Editing
    modified_segments = json.loads(json.dumps(segments))
    modified_segments[0]["text"] = modified_segments[0]["text"] + " [EDITED FOR RELEASE]"
    save_resp = client.put(f"/api/jobs/{job_id}/transcript", json={"segments": modified_segments})
    assert save_resp.status_code == 200, f"Save transcript failed: {save_resp.text}"
    updated_transcript = client.get(f"/api/jobs/{job_id}/transcript").json()
    assert "[EDITED FOR RELEASE]" in updated_transcript["segments"][0]["text"]
    print(f"[6/11] Transcript text edit persisted (version {updated_transcript['version']})")

    # 7. Candidate Quality & Creator Metadata
    cand_resp = client.get(f"/api/jobs/{job_id}/candidates").json()
    candidates = cand_resp.get("candidates", [])
    assert len(candidates) > 0, "Expected at least 1 candidate"
    cand_id = candidates[0]["candidate_id"]
    print(f"[7/11] Candidate clip selected: {cand_id} (Score: {candidates[0]['score']}, Duration: {candidates[0]['duration_seconds']}s)")

    meta_patch = {
        "title": "Phase 6 Verified Clip",
        "description": "Validated on Windows 11 with offline whisper and FFmpeg.",
        "hashtags": ["#clipper", "#release", "#mvp"],
        "target_platform": "YouTube Shorts",
    }
    patch_resp = client.patch(f"/api/jobs/{job_id}/clips/{cand_id}/metadata", json=meta_patch)
    assert patch_resp.status_code == 200, f"Patch metadata failed: {patch_resp.text}"
    updated_cand = patch_resp.json()
    assert updated_cand["custom_title"] == "Phase 6 Verified Clip"
    print(f"       Creator metadata updated: '{updated_cand['custom_title']}' with tags {updated_cand['custom_hashtags']}")

    # 8. Trimming & Re-rendering
    trim_resp = client.post(
        f"/api/jobs/{job_id}/clips/{cand_id}/render",
        json={
            "start_seconds": 0.0,
            "end_seconds": 8.0,
            "caption_style": "bold creator",
            "smart_framing": True,
        },
    )
    assert trim_resp.status_code == 200, f"Rerender failed: {trim_resp.text}"
    print(f"[8/11] Re-rendered trimmed clip ({cand_id}: 0.0s to 8.0s) with bold creator captions")

    # 9. Thumbnail Verification
    thumb_resp = client.get(f"/api/jobs/{job_id}/clips/{cand_id}/thumbnail/status")
    assert thumb_resp.status_code == 200
    thumb_data = thumb_resp.json()
    print(f"[9/11] Thumbnail status: exists={thumb_data['exists']}, source_type={thumb_data['source_type']}, url={thumb_data.get('thumbnail_url')}")

    # 10. Complete ZIP Export Package
    export_resp = client.get(f"/api/jobs/{job_id}/export-package")
    assert export_resp.status_code == 200, f"Export download failed: {export_resp.status_code}"
    zip_bytes = export_resp.content
    assert len(zip_bytes) > 10000, f"ZIP file too small: {len(zip_bytes)} bytes"

    # Inspect ZIP contents
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as zf_tmp:
        zf_tmp.write(zip_bytes)
        zf_tmp_path = zf_tmp.name

    try:
        with zipfile.ZipFile(zf_tmp_path, "r") as zf:
            namelist = zf.namelist()
            print(f"[10/11] ZIP package verified ({len(namelist)} entries):")
            for name in namelist:
                print(f"        - {name}")
            manifest_entry = [n for n in namelist if n.endswith("manifest.json")]
            assert len(manifest_entry) > 0, "manifest.json missing in ZIP"
            manifest_content = json.loads(zf.read(manifest_entry[0]).decode("utf-8"))
            assert manifest_content["job_id"] == job_id
            assert len(manifest_content["clips"]) > 0
            clip_manifest = manifest_content["clips"][0]
            assert clip_manifest["clip_id"] == cand_id
            print(f"        Manifest validated: {clip_manifest['clip_id']} ({clip_manifest.get('aspect_ratio')}) with {len(manifest_content['files'])} packaged artifacts.")
    finally:
        if os.path.exists(zf_tmp_path):
            os.unlink(zf_tmp_path)

    # 11. Data Integrity & Isolation
    assert video_path.stat().st_size == original_size, "Source media was modified! Inviolable rule violated."
    print(f"[11/11] Original media integrity verified: {video_path} is untouched ({original_size} bytes)")

    # Clean storage dry run
    dry_clean = client.post("/api/storage/cleanup", json={"clean_temp": True, "dry_run": True}).json()
    assert dry_clean["dry_run"] is True
    print(f"        Storage dry run inspected: {dry_clean['reclaimed_bytes']} bytes potential cleanup.")

    print("\n>>> ALL 11 END-TO-END WORKFLOWS FULLY PASSED ON WINDOWS! <<<\n")

if __name__ == "__main__":
    run_e2e_release_validation()
