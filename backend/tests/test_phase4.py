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

from app.candidate_selection import (
    calculate_temporal_iou,
    generate_candidate_clips,
    parse_instructions,
    save_candidates_atomic,
    score_candidate_window,
    select_and_persist_candidates,
)
from app.config import settings
from app.storage import create_job, get_job, init_db, recover_interrupted_jobs, update_job_status


def test_instruction_parser():
    print("\n--- Test: Instruction Parser ---")
    inst1 = "Focus on Python tips. Exclude pricing and billing. Ensure first sentence is a hook."
    parsed1 = parse_instructions(inst1)
    assert "python" in parsed1.topics
    assert "pricing" in parsed1.exclude_terms or "billing" in parsed1.exclude_terms
    assert parsed1.prefer_hooks is True
    print("  -> PASS: Intent extraction for keywords, exclusions, and hook preference verified")

    inst2 = 'Find moments mentioning "machine learning". No silence please. Make it go viral.'
    parsed2 = parse_instructions(inst2)
    assert "machine learning" in parsed2.include_terms
    assert parsed2.prefer_fast_pace is True
    assert len(parsed2.unsupported_notes) > 0  # notes viral prediction limitation
    print("  -> PASS: Quoted phrases, pace preference, and unsupported virality note verified")


def test_temporal_iou():
    print("\n--- Test: Temporal IoU & Duplicate Suppression Math ---")
    # Disjoint intervals
    assert calculate_temporal_iou(0.0, 10.0, 15.0, 25.0) == 0.0

    # Identical intervals
    assert calculate_temporal_iou(5.0, 15.0, 5.0, 15.0) == 1.0

    # 50% overlap: [0, 10] and [5, 15] -> intersection = 5, union = 15 -> 0.333
    iou1 = calculate_temporal_iou(0.0, 10.0, 5.0, 15.0)
    assert abs(iou1 - (5.0 / 15.0)) < 0.01

    # Heavy overlap: [0, 10] and [2, 10] -> intersection = 8, union = 10 -> 0.8
    iou2 = calculate_temporal_iou(0.0, 10.0, 2.0, 10.0)
    assert abs(iou2 - 0.8) < 0.01
    print("  -> PASS: IoU boundary conditions and overlap calculations verified")


def test_supported_durations_and_limits():
    print("\n--- Test: Supported Durations & Bounds ---")
    # Synthetic transcript: 70 seconds of speech
    segments = [
        {"id": 0, "start": 0.0, "end": 4.5, "text": "Why do most developers struggle with async code?"},
        {"id": 1, "start": 5.0, "end": 9.8, "text": "The reason why is that the event loop is misunderstood."},
        {"id": 2, "start": 10.0, "end": 19.5, "text": "In this video, I will show you how to structure background tasks cleanly."},
        {"id": 3, "start": 20.0, "end": 29.8, "text": "First of all, always separate CPU-bound work from IO-bound work."},
        {"id": 4, "start": 30.5, "end": 44.5, "text": "Secondly, use thread pools or subprocesses for blocking media encoders."},
        {"id": 5, "start": 45.0, "end": 59.8, "text": "Finally, monitor job status with lightweight polling and avoid busy loops."},
        {"id": 6, "start": 60.0, "end": 69.5, "text": "If you follow these three rules, your FastAPI applications will never crash."},
    ]

    all_durations = [10, 20, 30, 45, 60]
    source_duration = 72.0

    candidates = generate_candidate_clips(
        job_id="test_job_1",
        segments=segments,
        source_duration=source_duration,
        target_durations=all_durations,
        max_per_duration=3,
    )

    durations_found = set(c.target_duration for c in candidates)
    for d in all_durations:
        assert d in durations_found, f"Expected candidates for duration {d}s"

    for c in candidates:
        assert 0.0 <= c.start_seconds < c.end_seconds <= source_duration
        assert c.duration_seconds > 0.0
        assert 0.0 <= c.score <= 1.0
        assert len(c.score_reasons) > 0
        assert len(c.transcript_excerpt) > 0

    print("  -> PASS: All supported durations (10, 20, 30, 45, 60s) generated valid bounded candidates")


def test_duration_longer_than_source():
    print("\n--- Test: Requested Duration Exceeds Source Duration ---")
    segments = [
        {"id": 0, "start": 0.0, "end": 8.0, "text": "This is a very short 12 second video clip."},
        {"id": 1, "start": 8.5, "end": 11.5, "text": "It ends right here."},
    ]
    source_dur = 12.0

    # 10s should work, 20s, 30s, 60s should be rejected/skipped without padding
    candidates = generate_candidate_clips(
        job_id="test_short",
        segments=segments,
        source_duration=source_dur,
        target_durations=[10, 20, 30, 60],
    )

    durations_present = set(c.target_duration for c in candidates)
    assert 10 in durations_present
    assert 20 not in durations_present
    assert 30 not in durations_present
    assert 60 not in durations_present
    print("  -> PASS: Target durations exceeding source duration were not padded or generated")


def test_empty_and_sparse_transcript():
    print("\n--- Test: Empty and Sparse Transcripts ---")
    # Empty segments
    empty_cands = generate_candidate_clips("job_empty", [], 50.0, [10, 20, 30])
    assert len(empty_cands) == 0

    # Single tiny segment
    sparse_segments = [{"id": 0, "start": 2.0, "end": 3.0, "text": "Hello."}]
    sparse_cands = generate_candidate_clips("job_sparse", sparse_segments, 30.0, [20, 30])
    assert len(sparse_cands) == 0  # 1 sec segment cannot form 20s/30s candidate
    print("  -> PASS: Empty and sparse transcripts handled safely with 0 fabricated candidates")


def test_scoring_features_and_explanations():
    print("\n--- Test: Scoring Features (Hooks, Keywords, Pauses, Exclusions) ---")
    seg_hook = [{"id": 0, "start": 0.0, "end": 10.0, "text": "Why is local AI so powerful? It keeps your data private."}]
    seg_normal = [{"id": 0, "start": 0.0, "end": 10.0, "text": "In the following section we discuss some technical details."}]
    seg_pause = [
        {"id": 0, "start": 0.0, "end": 3.0, "text": "Here is the first point."},
        {"id": 1, "start": 7.0, "end": 10.0, "text": "And here is the second point after four seconds."},
    ]

    cands_hook = generate_candidate_clips("j1", seg_hook, 12.0, [10], instructions="Focus on privacy")
    cands_normal = generate_candidate_clips("j2", seg_normal, 12.0, [10])
    cands_pause = generate_candidate_clips("j3", seg_pause, 12.0, [10])

    assert len(cands_hook) > 0 and len(cands_normal) > 0
    # Hook + keyword match should score higher than generic intro
    assert cands_hook[0].score > cands_normal[0].score
    assert any("question" in r.lower() or "hook" in r.lower() for r in cands_hook[0].score_reasons)
    assert any("privacy" in r.lower() for r in cands_hook[0].score_reasons)

    # Pause penalty
    assert any("pause" in r.lower() for r in cands_pause[0].score_reasons)

    # Exclude terms penalty
    seg_excluded = [{"id": 0, "start": 0.0, "end": 10.0, "text": "Let us talk about pricing and monthly subscriptions."}]
    cands_exc = generate_candidate_clips("j4", seg_excluded, 12.0, [10], instructions="exclude pricing")
    assert cands_exc[0].score <= 0.20
    assert any("excluded phrase" in r.lower() for r in cands_exc[0].score_reasons)

    print("  -> PASS: Hook bonus, keyword match, pause penalty, and exclusion suppression verified")


def test_duplicate_suppression_and_limits():
    print("\n--- Test: Duplicate Suppression (NMS) & Max Limits ---")
    # Multiple overlapping segments close to each other
    segments = [
        {"id": 0, "start": 0.0, "end": 10.0, "text": "Step one is setting up your project properly."},
        {"id": 1, "start": 1.0, "end": 11.0, "text": "Step one is setting up your project properly right now."},
        {"id": 2, "start": 2.0, "end": 12.0, "text": "Setting up your project properly right now today."},
        {"id": 3, "start": 25.0, "end": 35.0, "text": "Step two is configuring the local database."},
    ]

    cands = generate_candidate_clips("j_dup", segments, 40.0, [10], max_per_duration=2, iou_threshold=0.4)
    # The first three segments heavily overlap (IoU > 0.4), so only 1 from [0, 1, 2] should be kept, plus segment 3
    assert len(cands) == 2
    assert cands[0].start_seconds != cands[1].start_seconds
    assert abs(cands[0].start_seconds - cands[1].start_seconds) >= 15.0
    print("  -> PASS: Overlapping candidates suppressed and max_per_duration enforced")


def test_atomic_persistence(tmp_path: Path):
    print("\n--- Test: Atomic JSON Persistence ---")
    data = {
        "job_id": "job_atom",
        "candidate_count": 1,
        "candidates": [
            {
                "candidate_id": "cand_1",
                "start_seconds": 0.0,
                "end_seconds": 10.0,
                "duration_seconds": 10.0,
                "target_duration": 10,
                "score": 0.85,
                "score_reasons": ["Complete thought"],
                "transcript_excerpt": "Test persistence.",
                "aspect_ratio": "9:16",
            }
        ],
    }
    cand_file = tmp_path / "candidates.json"
    save_candidates_atomic(data, cand_file)
    assert cand_file.exists()
    loaded = json.loads(cand_file.read_text(encoding="utf-8"))
    assert loaded["job_id"] == "job_atom"
    assert loaded["candidates"][0]["candidate_id"] == "cand_1"
    print("  -> PASS: Atomic candidate JSON persistence verified")


def test_api_and_pipeline():
    print("\n--- Test: Candidate REST API & Server State ---")
    test_dir = Path(tempfile.mkdtemp(prefix="clipper_phase4_test_"))
    server_proc = None

    try:
        orig_data_dir = settings.DATA_DIR
        orig_jobs_dir = settings.JOBS_DIR
        orig_db_path = settings.DB_PATH
        test_data_dir = test_dir / "test_data"
        test_data_dir.mkdir(parents=True, exist_ok=True)
        settings.DATA_DIR = test_data_dir
        settings.JOBS_DIR = test_data_dir / "jobs"
        settings.DB_PATH = test_data_dir / "clipper.db"
        init_db()

        # Start isolated FastAPI test server
        python_bin = sys.executable
        env = dict(os.environ)
        env["DATA_DIR"] = str(test_data_dir)
        env["MOCK_TRANSCRIPTION"] = "1"

        server_proc = subprocess.Popen(
            [python_bin, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8010"],
            cwd=str(backend_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        time.sleep(2.5)
        base_url = "http://127.0.0.1:8010"

        import urllib.request
        import urllib.error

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

        # 1. Unknown job ID
        code, data = http_get(f"{base_url}/api/jobs/job_unknown_xyz/candidates")
        assert code == 404
        assert data["error"]["code"] == "JOB_NOT_FOUND"
        print("  -> PASS: Unknown job candidates request returns 404 JOB_NOT_FOUND")

        # 2. Candidate request while selecting / transcribing (Simulated 409)
        sel_job_id = "job_selecting_test"
        create_job(
            job_id=sel_job_id,
            original_filename="sample.mp4",
            safe_filename="sample.mp4",
            source_path=Path("sample.mp4"),
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="selecting",
            stage="Selecting candidate clips",
        )
        code, data = http_get(f"{base_url}/api/jobs/{sel_job_id}/candidates")
        assert code == 409
        assert data["error"]["code"] == "SELECTION_NOT_READY"
        print("  -> PASS: In-progress job returns 409 SELECTION_NOT_READY")

        # 3. Candidate request for failed job (Simulated 400)
        fail_job_id = "job_failed_test"
        create_job(
            job_id=fail_job_id,
            original_filename="fail.mp4",
            safe_filename="fail.mp4",
            source_path=Path("fail.mp4"),
            file_size_bytes=1000,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="failed",
            stage="Transcription failed",
        )
        update_job_status(
            job_id=fail_job_id,
            status="failed",
            stage="Transcription failed",
            error_code="NO_AUDIO_TRACK",
            error_message="No audio in video",
        )
        code, data = http_get(f"{base_url}/api/jobs/{fail_job_id}/candidates")
        assert code == 400
        assert data["error"]["code"] == "NO_AUDIO_TRACK"
        print("  -> PASS: Failed job returns HTTP 400 with failure explanation")

        # 4. Completed job candidates request
        comp_job_id = "job_completed_p4"
        comp_dir = test_data_dir / "jobs" / comp_job_id
        comp_dir.mkdir(parents=True, exist_ok=True)

        create_job(
            job_id=comp_job_id,
            original_filename="voice.mp4",
            safe_filename="voice.mp4",
            source_path=Path("voice.mp4"),
            file_size_bytes=5000,
            durations=[10, 20],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Candidate selection complete",
        )

        cand_data = {
            "job_id": comp_job_id,
            "source_duration": 30.0,
            "aspect_ratio": "9:16",
            "candidate_count": 2,
            "candidates": [
                {
                    "candidate_id": "cand_1",
                    "start_seconds": 0.0,
                    "end_seconds": 10.0,
                    "duration_seconds": 10.0,
                    "target_duration": 10,
                    "score": 0.88,
                    "score_reasons": ["Begins with an engaging question", "High speech density"],
                    "transcript_excerpt": "Why is Clipper AI so efficient?",
                    "aspect_ratio": "9:16",
                },
                {
                    "candidate_id": "cand_2",
                    "start_seconds": 10.0,
                    "end_seconds": 30.0,
                    "duration_seconds": 20.0,
                    "target_duration": 20,
                    "score": 0.79,
                    "score_reasons": ["Complete thought", "Good duration fit"],
                    "transcript_excerpt": "It processes all videos locally with zero cloud dependencies.",
                    "aspect_ratio": "9:16",
                },
            ],
            "created_at": "2026-10-09T22:30:00Z",
        }
        (comp_dir / "candidates.json").write_text(json.dumps(cand_data), encoding="utf-8")

        # Update candidate summary in SQLite
        update_job_status(
            job_id=comp_job_id,
            status="completed",
            stage="Candidate selection complete",
            candidate_summary={"has_candidates": True, "candidate_count": 2, "durations": [10, 20], "top_score": 0.88},
        )

        # Query job status endpoint
        code, jdata = http_get(f"{base_url}/api/jobs/{comp_job_id}")
        assert code == 200
        assert jdata["candidates"]["candidate_count"] == 2
        assert jdata["candidates"]["top_score"] == 0.88
        print("  -> PASS: Job status endpoint exposes candidate summary metadata")

        # Query candidates endpoint
        code, cdata = http_get(f"{base_url}/api/jobs/{comp_job_id}/candidates")
        assert code == 200
        assert cdata["job_id"] == comp_job_id
        assert len(cdata["candidates"]) == 2
        assert cdata["candidates"][0]["candidate_id"] == "cand_1"
        assert cdata["candidates"][0]["score"] == 0.88
        assert "Why is Clipper AI so efficient?" in cdata["candidates"][0]["transcript_excerpt"]
        print("  -> PASS: GET /api/jobs/{job_id}/candidates returns structured ranked candidate clips")

    finally:
        if server_proc:
            server_proc.terminate()
            server_proc.wait()
        settings.DATA_DIR = orig_data_dir
        settings.JOBS_DIR = orig_jobs_dir
        settings.DB_PATH = orig_db_path
        shutil.rmtree(test_dir, ignore_errors=True)


def main():
    print("=== STARTING PHASE 4 COMPREHENSIVE TEST SUITE ===")
    test_instruction_parser()
    test_temporal_iou()
    test_supported_durations_and_limits()
    test_duration_longer_than_source()
    test_empty_and_sparse_transcript()
    test_scoring_features_and_explanations()
    test_duplicate_suppression_and_limits()

    temp_atom = Path(tempfile.mkdtemp(prefix="clipper_atom_"))
    try:
        test_atomic_persistence(temp_atom)
    finally:
        shutil.rmtree(temp_atom, ignore_errors=True)

    test_api_and_pipeline()
    print("\n=== ALL PHASE 4 TEST CASES PASSED SUCCESSFULLY! ===")


if __name__ == "__main__":
    main()
