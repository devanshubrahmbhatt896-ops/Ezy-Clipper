import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from starlette.testclient import TestClient

from app.captions import (
    escape_ass_text,
    escape_srt_text,
    filter_and_rebase_segments,
    format_ass_timestamp,
    format_srt_timestamp,
    generate_clip_captions,
)
from app.config import settings
from app.media import probe_video
from app.render import RenderError, render_candidate_clip
from app.storage import create_job, get_job, init_db, update_job_status
from app.main import app


def create_synthetic_video(output_path: Path, duration: int = 3, with_audio: bool = True):
    """Generate a lightweight synthetic MP4 video using FFmpeg test sources."""
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"testsrc=size=640x360:rate=25:duration={duration}",
    ]
    if with_audio:
        cmd.extend([
            "-f", "lavfi", "-i", f"sine=frequency=1000:duration={duration}",
            "-c:v", "libx264", "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
        ])
    else:
        cmd.extend([
            "-c:v", "libx264", "-an",
        ])
    cmd.extend(["-t", str(duration), "-pix_fmt", "yuv420p", str(output_path)])
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)


def test_srt_timestamp_formatting():
    print("\n--- Test 1: SRT Timestamp Formatting ---")
    assert format_srt_timestamp(0.0) == "00:00:00,000"
    assert format_srt_timestamp(1.234) == "00:00:01,234"
    assert format_srt_timestamp(65.5) == "00:01:05,500"
    assert format_srt_timestamp(3661.050) == "01:01:01,050"
    assert format_srt_timestamp(-5.0) == "00:00:00,000"
    print("  -> PASS: SRT timestamp formatting handles fractions, minutes, hours, and negative bounds")


def test_ass_timestamp_and_escaping():
    print("\n--- Test 2: ASS Timestamp Formatting and Subtitle Escaping ---")
    assert format_ass_timestamp(0.0) == "0:00:00.00"
    assert format_ass_timestamp(1.234) == "0:00:01.23"
    assert format_ass_timestamp(65.5) == "0:01:05.50"
    assert format_ass_timestamp(3661.05) == "1:01:01.05"

    # Escaping curly braces and line breaks in ASS
    raw = "Hello {World}! \nThis has \\ backslash."
    escaped = escape_ass_text(raw)
    assert r"\{World\}" in escaped
    assert r"\N" in escaped
    assert r"\\" in escaped

    # SRT text cleaning
    srt_raw = "  Line 1 \r\n Line 2   "
    srt_clean = escape_srt_text(srt_raw)
    assert srt_clean == "Line 1 \n Line 2"
    print("  -> PASS: ASS centisecond formatting and text escaping verified")


def test_relative_timestamps_mid_clip():
    print("\n--- Test 3: Relative Timestamps for Mid-Transcript Clips ---")
    segments = [
        {"id": 1, "start": 10.0, "end": 14.5, "text": "Clip start segment"},
        {"id": 2, "start": 14.5, "end": 20.0, "text": "Clip second segment"},
    ]
    # Clip spans [10.0, 20.0]
    rebased = filter_and_rebase_segments(segments, clip_start=10.0, clip_end=20.0)
    assert len(rebased) == 2
    assert rebased[0]["start"] == 0.0
    assert rebased[0]["end"] == 4.5
    assert rebased[1]["start"] == 4.5
    assert rebased[1]["end"] == 10.0
    print("  -> PASS: Segments converted to relative timestamps starting at 0.0")


def test_subtitle_clipping_boundaries():
    print("\n--- Test 4: Subtitle Boundary Clamping ---")
    segments = [
        {"id": 1, "start": 5.0, "end": 12.0, "text": "Overlaps start of clip"},
        {"id": 2, "start": 18.0, "end": 25.0, "text": "Overlaps end of clip"},
        {"id": 3, "start": 30.0, "end": 35.0, "text": "Completely outside clip"},
    ]
    # Candidate clip spans [10.0, 20.0] (duration 10.0s)
    rebased = filter_and_rebase_segments(segments, clip_start=10.0, clip_end=20.0)
    assert len(rebased) == 2

    # Segment 1 started before clip: relative start must clamp to 0.0, end at 12 - 10 = 2.0
    assert rebased[0]["start"] == 0.0
    assert rebased[0]["end"] == 2.0

    # Segment 2 ended after clip: relative start at 18 - 10 = 8.0, end must clamp to clip duration (10.0)
    assert rebased[1]["start"] == 8.0
    assert rebased[1]["end"] == 10.0
    print("  -> PASS: Overlapping boundaries clamped to clip boundaries and external segments discarded")


def test_empty_transcript_handling(temp_dir: Path):
    print("\n--- Test 5: Empty Transcript Handling ---")
    empty_segs = []
    res = generate_clip_captions(
        segments=empty_segs,
        clip_start=0.0,
        clip_end=10.0,
        output_dir=temp_dir / "captions_empty",
        aspect_ratio="9:16",
        style="clean",
    )
    assert res["has_captions"] is False
    assert res["segment_count"] == 0
    assert res["srt_path"] is None
    assert res["ass_path"] is None

    # Whitespace only segment
    blank_segs = [{"id": 1, "start": 1.0, "end": 3.0, "text": "   "}]
    res_blank = generate_clip_captions(
        segments=blank_segs,
        clip_start=0.0,
        clip_end=5.0,
        output_dir=temp_dir / "captions_blank",
    )
    assert res_blank["has_captions"] is False
    print("  -> PASS: Empty and blank transcripts handled cleanly without fabricated subtitles")


def test_aspect_ratios_and_metadata(test_job_id: str, job_dir: Path):
    print("\n--- Test 6, 7 & 8: Rendering 9:16, 1:1, 16:9, Dimensions & Duration ---")
    ratios = [
        ("9:16", 720, 1280),
        ("1:1", 720, 720),
        ("16:9", 1280, 720),
    ]

    for ratio, expected_w, expected_h in ratios:
        res = render_candidate_clip(
            job_id=test_job_id,
            candidate_id="cand_test_1",
            aspect_ratio=ratio,
            caption_style="clean",
        )
        out_file: Path = res["file_path"]
        assert out_file.exists()
        assert out_file.stat().st_size > 0

        # Probe output using FFprobe
        meta = probe_video(out_file)
        assert meta["width"] == expected_w
        assert meta["height"] == expected_h
        assert meta["video_codec"] in ("h264", "libx264")
        # Target candidate duration is 2.0s
        assert abs(meta["duration_seconds"] - 2.0) <= 0.3
        print(f"  -> PASS: Rendered {ratio} -> {meta['width']}x{meta['height']}, duration={meta['duration_seconds']:.2f}s")


def test_audio_and_silent_renders(test_data_dir: Path):
    print("\n--- Test 9: Audio Track Handling & Silent Video Support ---")
    # 1. Job with audio
    job_with_audio_id = "job_audio_test"
    j_dir = test_data_dir / "jobs" / job_with_audio_id
    j_src = j_dir / "source"
    j_src.mkdir(parents=True, exist_ok=True)
    src_video = j_src / "audio_source.mp4"
    create_synthetic_video(src_video, duration=3, with_audio=True)

    create_job(
        job_id=job_with_audio_id,
        original_filename="audio_source.mp4",
        safe_filename="audio_source.mp4",
        source_path=src_video,
        file_size_bytes=src_video.stat().st_size,
        durations=[2],
        aspect_ratio="9:16",
        caption_style="none",
        status="completed",
        stage="Completed",
    )
    update_job_status(
        job_id=job_with_audio_id,
        status="completed",
        stage="Completed",
        metadata={"duration_seconds": 3.0, "width": 640, "height": 360, "fps": 25.0, "video_codec": "h264", "has_audio": True, "audio_codec": "aac"},
    )
    cand_data = {
        "job_id": job_with_audio_id,
        "source_duration": 3.0,
        "aspect_ratio": "9:16",
        "candidates": [
            {
                "candidate_id": "cand_a1",
                "start_seconds": 0.5,
                "end_seconds": 2.5,
                "duration_seconds": 2.0,
                "target_duration": 2,
                "score": 0.8,
                "score_reasons": ["Test audio"],
                "transcript_excerpt": "Audio test",
                "aspect_ratio": "9:16",
            }
        ],
    }
    (j_dir / "candidates.json").write_text(json.dumps(cand_data), encoding="utf-8")

    res_audio = render_candidate_clip(job_with_audio_id, "cand_a1")
    meta_audio = probe_video(res_audio["file_path"])
    assert meta_audio["has_audio"] is True
    print("  -> PASS: Video with audio preserves active audio track")

    # 2. Silent video job (without audio)
    job_silent_id = "job_silent_test"
    js_dir = test_data_dir / "jobs" / job_silent_id
    js_src = js_dir / "source"
    js_src.mkdir(parents=True, exist_ok=True)
    silent_video = js_src / "silent_source.mp4"
    create_synthetic_video(silent_video, duration=3, with_audio=False)

    create_job(
        job_id=job_silent_id,
        original_filename="silent_source.mp4",
        safe_filename="silent_source.mp4",
        source_path=silent_video,
        file_size_bytes=silent_video.stat().st_size,
        durations=[2],
        aspect_ratio="16:9",
        caption_style="none",
        status="completed",
        stage="Completed",
    )
    update_job_status(
        job_id=job_silent_id,
        status="completed",
        stage="Completed",
        metadata={"duration_seconds": 3.0, "width": 640, "height": 360, "fps": 25.0, "video_codec": "h264", "has_audio": False, "audio_codec": None},
    )
    cand_silent_data = {
        "job_id": job_silent_id,
        "source_duration": 3.0,
        "aspect_ratio": "16:9",
        "candidates": [
            {
                "candidate_id": "cand_s1",
                "start_seconds": 0.0,
                "end_seconds": 2.0,
                "duration_seconds": 2.0,
                "target_duration": 2,
                "score": 0.7,
                "score_reasons": ["Silent test"],
                "transcript_excerpt": "",
                "aspect_ratio": "16:9",
            }
        ],
    }
    (js_dir / "candidates.json").write_text(json.dumps(cand_silent_data), encoding="utf-8")

    res_silent = render_candidate_clip(job_silent_id, "cand_s1")
    meta_silent = probe_video(res_silent["file_path"])
    assert meta_silent["has_audio"] is False
    print("  -> PASS: Silent video renders successfully without crashing or fabricated audio")


def test_invalid_parameters_and_errors(test_job_id: str):
    print("\n--- Test 10, 11, 12: Invalid Parameters, Bounds, and Not Found ---")
    # Invalid aspect ratio
    try:
        render_candidate_clip(test_job_id, "cand_test_1", aspect_ratio="4:3")
        assert False, "Should have rejected 4:3 aspect ratio"
    except RenderError as err:
        assert err.code == "INVALID_ASPECT_RATIO"
        print("  -> PASS: Invalid aspect ratio rejected with INVALID_ASPECT_RATIO")

    # Unknown job ID
    try:
        render_candidate_clip("nonexistent_job_123", "cand_test_1")
        assert False, "Should have failed for nonexistent job"
    except RenderError as err:
        assert err.code == "JOB_NOT_FOUND"
        print("  -> PASS: Unknown job ID rejected with JOB_NOT_FOUND")

    # Unknown candidate ID
    try:
        render_candidate_clip(test_job_id, "cand_unknown_xyz")
        assert False, "Should have failed for unknown candidate"
    except RenderError as err:
        assert err.code == "CANDIDATE_NOT_FOUND"
        print("  -> PASS: Unknown candidate rejected with CANDIDATE_NOT_FOUND")


def test_failed_ffmpeg_and_cleanup(test_data_dir: Path):
    print("\n--- Test 13: Failed FFmpeg Execution and Partial Output Cleanup ---")
    corrupt_job_id = "job_corrupt_test"
    c_dir = test_data_dir / "jobs" / corrupt_job_id
    c_src = c_dir / "source"
    c_src.mkdir(parents=True, exist_ok=True)
    corrupt_video = c_src / "corrupt.mp4"
    corrupt_video.write_bytes(b"NOT_A_VALID_MP4_FILE_CORRUPT_BYTES_XYZ_1234567890")

    create_job(
        job_id=corrupt_job_id,
        original_filename="corrupt.mp4",
        safe_filename="corrupt.mp4",
        source_path=corrupt_video,
        file_size_bytes=corrupt_video.stat().st_size,
        durations=[2],
        aspect_ratio="9:16",
        caption_style="clean",
        status="completed",
        stage="Completed",
    )
    update_job_status(
        job_id=corrupt_job_id,
        status="completed",
        stage="Completed",
        metadata={"duration_seconds": 10.0, "width": 640, "height": 360, "fps": 25.0, "video_codec": "h264", "has_audio": True, "audio_codec": "aac"},
    )
    cand_data = {
        "job_id": corrupt_job_id,
        "source_duration": 10.0,
        "aspect_ratio": "9:16",
        "candidates": [
            {
                "candidate_id": "cand_c1",
                "start_seconds": 0.0,
                "end_seconds": 2.0,
                "duration_seconds": 2.0,
                "target_duration": 2,
                "score": 0.5,
                "score_reasons": ["Corrupt test"],
                "transcript_excerpt": "Test",
                "aspect_ratio": "9:16",
            }
        ],
    }
    (c_dir / "candidates.json").write_text(json.dumps(cand_data), encoding="utf-8")

    clip_target = c_dir / "clips" / "cand_c1" / "clip.mp4"

    try:
        render_candidate_clip(corrupt_job_id, "cand_c1")
        assert False, "Should have failed rendering corrupt video"
    except RenderError as err:
        assert err.code == "RENDER_FAILED"
        # Confirm no corrupt target file was left behind
        assert not clip_target.exists()
        # Confirm no temporary files were left
        temp_files = list((c_dir / "clips" / "cand_c1").glob("clip_temp_*"))
        assert len(temp_files) == 0
        print("  -> PASS: Failed FFmpeg execution cleaned up partial files and raised RENDER_FAILED")


def test_out_of_bounds_timestamps(test_data_dir: Path):
    print("\n--- Test 11: Out-of-Bounds and Invalid Candidate Timestamps ---")
    bounds_job_id = "job_bounds_test"
    b_dir = test_data_dir / "jobs" / bounds_job_id
    b_src = b_dir / "source"
    b_src.mkdir(parents=True, exist_ok=True)
    video = b_src / "source.mp4"
    create_synthetic_video(video, duration=3, with_audio=True)

    create_job(
        job_id=bounds_job_id,
        original_filename="source.mp4",
        safe_filename="source.mp4",
        source_path=video,
        file_size_bytes=video.stat().st_size,
        durations=[2],
        aspect_ratio="9:16",
        caption_style="clean",
        status="completed",
        stage="Completed",
    )
    update_job_status(
        job_id=bounds_job_id,
        status="completed",
        stage="Completed",
        metadata={"duration_seconds": 3.0, "width": 640, "height": 360, "fps": 25.0, "video_codec": "h264", "has_audio": True, "audio_codec": "aac"},
    )
    cand_data = {
        "job_id": bounds_job_id,
        "source_duration": 3.0,
        "aspect_ratio": "9:16",
        "candidates": [
            {
                "candidate_id": "cand_oob",
                "start_seconds": 15.0,  # Exceeds source duration of 3.0s
                "end_seconds": 25.0,
                "duration_seconds": 10.0,
                "target_duration": 10,
                "score": 0.5,
                "score_reasons": ["Out of bounds"],
                "transcript_excerpt": "Test",
                "aspect_ratio": "9:16",
            }
        ],
    }
    (b_dir / "candidates.json").write_text(json.dumps(cand_data), encoding="utf-8")

    try:
        render_candidate_clip(bounds_job_id, "cand_oob")
        assert False, "Should have rejected out-of-bounds timestamps"
    except RenderError as err:
        assert err.code == "TIMESTAMP_OUT_OF_BOUNDS"
        print("  -> PASS: Out-of-bounds start timestamp rejected with TIMESTAMP_OUT_OF_BOUNDS")


def test_caching_and_atomic_publication(test_job_id: str):
    print("\n--- Test 14: Atomic Publication & Cache Reuse ---")
    # First render
    res1 = render_candidate_clip(test_job_id, "cand_test_1", aspect_ratio="9:16", caption_style="clean")
    mtime1 = res1["file_path"].stat().st_mtime

    # Second render with same settings -> should return cached
    res2 = render_candidate_clip(test_job_id, "cand_test_1", aspect_ratio="9:16", caption_style="clean")
    assert res2["cached"] is True
    assert res2["file_path"] == res1["file_path"]
    assert res2["file_path"].stat().st_mtime == mtime1
    print("  -> PASS: Completed render atomically stored and successfully reused from cache")


def test_concurrent_render_protection(test_job_id: str):
    print("\n--- Test 15: Concurrent Requests Protection ---")
    # Trigger 4 parallel renders for the exact same clip
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = [
            executor.submit(
                render_candidate_clip,
                test_job_id,
                "cand_test_1",
                "1:1",
                "clean",
            )
            for _ in range(4)
        ]
        results = [f.result() for f in futures]

    for r in results:
        assert r["file_path"].exists()
        assert r["file_path"].stat().st_size > 0

    print("  -> PASS: Concurrent requests executed safely under mutex without clobbering output")


def test_api_stream_download_and_range(test_job_id: str):
    print("\n--- Test 16 & 17: Stream, Download & Byte-Range Seeking Endpoints ---")
    client = TestClient(app)

    # 1. Clips listing endpoint
    resp_list = client.get(f"/api/jobs/{test_job_id}/clips")
    assert resp_list.status_code == 200
    list_data = resp_list.json()
    assert list_data["job_id"] == test_job_id
    assert len(list_data["clips"]) >= 1
    assert "preview_url" in list_data["clips"][0]
    assert "download_url" in list_data["clips"][0]
    print("  -> PASS: GET /api/jobs/{job_id}/clips returns clip list with preview and download links")

    # 2. Download endpoint
    resp_dl = client.get(f"/api/jobs/{test_job_id}/clips/cand_test_1/download")
    assert resp_dl.status_code == 200
    assert "attachment" in resp_dl.headers.get("content-disposition", "")
    assert resp_dl.headers.get("content-type") == "video/mp4"
    assert len(resp_dl.content) > 0
    print("  -> PASS: GET /api/jobs/{job_id}/clips/{clip_id}/download returns downloadable MP4 attachment")

    # 3. Stream endpoint without range -> 200 OK
    resp_stream = client.get(f"/api/jobs/{test_job_id}/clips/cand_test_1/stream")
    assert resp_stream.status_code == 200
    assert resp_stream.headers.get("content-type") == "video/mp4"
    assert resp_stream.headers.get("accept-ranges") == "bytes"
    total_len = int(resp_stream.headers.get("content-length", 0))
    assert total_len > 0
    print("  -> PASS: Full stream request returns 200 OK with Accept-Ranges: bytes")

    # 4. Stream endpoint with byte range -> 206 Partial Content
    range_headers = {"Range": "bytes=0-499"}
    resp_range = client.get(f"/api/jobs/{test_job_id}/clips/cand_test_1/stream", headers=range_headers)
    assert resp_range.status_code == 206
    assert resp_range.headers.get("content-range") == f"bytes 0-499/{total_len}"
    assert resp_range.headers.get("content-length") == "500"
    assert len(resp_range.content) == 500
    print("  -> PASS: Byte-range request returns 206 Partial Content with correct Content-Range and chunk size")

    # 5. Out of bounds range -> 416 Range Not Satisfiable
    oob_headers = {"Range": f"bytes={total_len + 1000}-{total_len + 2000}"}
    resp_oob = client.get(f"/api/jobs/{test_job_id}/clips/cand_test_1/stream", headers=oob_headers)
    assert resp_oob.status_code == 416
    print("  -> PASS: Out-of-bounds byte range returns 416 Range Not Satisfiable")


def main():
    print("=== STARTING PHASE 5 COMPREHENSIVE TEST SUITE ===")
    test_dir = Path(tempfile.mkdtemp(prefix="clipper_p5_test_"))
    original_data_dir = settings.DATA_DIR
    original_jobs_dir = settings.JOBS_DIR
    original_db_path = settings.DB_PATH

    try:
        # Isolate database and jobs directory for test run
        settings.DATA_DIR = test_dir
        settings.JOBS_DIR = test_dir / "jobs"
        settings.DB_PATH = test_dir / "clipper.db"
        settings.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        init_db()

        # Run caption unit tests
        test_srt_timestamp_formatting()
        test_ass_timestamp_and_escaping()
        test_relative_timestamps_mid_clip()
        test_subtitle_clipping_boundaries()
        test_empty_transcript_handling(test_dir)

        # Setup standard test fixture job with video and transcript
        fixture_job_id = "job_phase5_fixture"
        f_dir = settings.JOBS_DIR / fixture_job_id
        f_src = f_dir / "source"
        f_src.mkdir(parents=True, exist_ok=True)
        source_file = f_src / "test_clip.mp4"
        create_synthetic_video(source_file, duration=4, with_audio=True)

        create_job(
            job_id=fixture_job_id,
            original_filename="test_clip.mp4",
            safe_filename="test_clip.mp4",
            source_path=source_file,
            file_size_bytes=source_file.stat().st_size,
            durations=[2],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Completed",
        )
        update_job_status(
            job_id=fixture_job_id,
            status="completed",
            stage="Completed",
            metadata={
                "duration_seconds": 4.0,
                "width": 640,
                "height": 360,
                "fps": 25.0,
                "video_codec": "h264",
                "has_audio": True,
                "audio_codec": "aac",
            },
        )

        # Write transcript fixture
        transcript_data = {
            "job_id": fixture_job_id,
            "language": "en",
            "language_probability": 0.99,
            "duration": 4.0,
            "model_name": "small",
            "segments": [
                {"id": 1, "start": 0.5, "end": 2.2, "text": "This is Clipper AI rendering Phase 5."},
                {"id": 2, "start": 2.2, "end": 3.8, "text": "Burned captions and precise aspect ratio."},
            ],
            "created_at": "2026-10-09T23:00:00Z",
        }
        (f_dir / "transcript.json").write_text(json.dumps(transcript_data), encoding="utf-8")

        # Write candidate fixture
        cand_fixture = {
            "job_id": fixture_job_id,
            "source_duration": 4.0,
            "aspect_ratio": "9:16",
            "candidates": [
                {
                    "candidate_id": "cand_test_1",
                    "start_seconds": 0.5,
                    "end_seconds": 2.5,
                    "duration_seconds": 2.0,
                    "target_duration": 2,
                    "score": 0.92,
                    "score_reasons": ["High engagement hook", "Complete sentence"],
                    "transcript_excerpt": "This is Clipper AI rendering Phase 5.",
                    "aspect_ratio": "9:16",
                }
            ],
        }
        (f_dir / "candidates.json").write_text(json.dumps(cand_fixture), encoding="utf-8")

        # Execute render & API tests
        test_aspect_ratios_and_metadata(fixture_job_id, f_dir)
        test_audio_and_silent_renders(test_dir)
        test_invalid_parameters_and_errors(fixture_job_id)
        test_out_of_bounds_timestamps(test_dir)
        test_failed_ffmpeg_and_cleanup(test_dir)
        test_caching_and_atomic_publication(fixture_job_id)
        test_concurrent_render_protection(fixture_job_id)
        test_api_stream_download_and_range(fixture_job_id)

        print("\n=== ALL PHASE 5 TEST CASES PASSED SUCCESSFULLY! ===")

    finally:
        # Restore configuration paths and clean up
        settings.DATA_DIR = original_data_dir
        settings.JOBS_DIR = original_jobs_dir
        settings.DB_PATH = original_db_path
        shutil.rmtree(test_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
