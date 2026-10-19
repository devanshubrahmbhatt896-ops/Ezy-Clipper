import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from starlette.testclient import TestClient

from app.captions import (
    filter_and_rebase_segments,
    generate_ass_content,
    generate_clip_captions,
    generate_srt_content,
    get_ass_style_config,
    to_ass_color,
)
from app.config import settings
from app.main import app
from app.render import invalidate_job_clips_cache
from app.storage import create_job, init_db
from app.transcription import (
    save_transcript_atomic,
    transcribe_video_job,
    validate_and_normalize_segments,
)


class TestPhase2WordCaptionsAndTranscriptEditor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_dir = Path(tempfile.mkdtemp(prefix="clipper_phase2_word_test_"))
        cls.orig_data_dir = settings.DATA_DIR
        cls.orig_jobs_dir = settings.JOBS_DIR
        cls.orig_db_path = settings.DB_PATH

        settings.DATA_DIR = cls.test_dir
        settings.JOBS_DIR = cls.test_dir / "jobs"
        settings.DB_PATH = cls.test_dir / "clipper.db"
        settings.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        init_db()

        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        settings.DATA_DIR = cls.orig_data_dir
        settings.JOBS_DIR = cls.orig_jobs_dir
        settings.DB_PATH = cls.orig_db_path
        shutil.rmtree(cls.test_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # 1. Word Timestamp Extraction & Validation
    # -------------------------------------------------------------------------
    def test_word_timestamp_extraction_and_normalization(self):
        """Verify extraction, boundary ordering, and duration clamping of words."""
        raw_segments = [
            {
                "id": 0,
                "start": 1.0,
                "end": 4.0,
                "text": "Hello world from Whisper",
                "words": [
                    {"word": "Hello", "start": 1.0, "end": 1.5, "probability": 0.98},
                    {"word": "world", "start": 1.5, "end": 2.2, "probability": 0.95},
                    {"word": "from", "start": 2.2, "end": 2.8, "probability": 0.99},
                    {"word": "Whisper", "start": 2.8, "end": 3.8, "probability": 0.97},
                ],
            },
            # Segment with inverted word times and empty word text
            {
                "id": 1,
                "start": 5.0,
                "end": 8.0,
                "text": "Second segment",
                "words": [
                    {"word": "  ", "start": 5.0, "end": 5.5},
                    {"word": "Second", "start": 5.5, "end": 5.2},  # inverted
                    {"word": "segment", "start": -2.0, "end": 7.5},  # negative start
                ],
            },
        ]

        normalized = validate_and_normalize_segments(raw_segments, video_duration=10.0)
        self.assertEqual(len(normalized), 2)

        seg0 = normalized[0]
        self.assertIn("words", seg0)
        self.assertEqual(len(seg0["words"]), 4)
        self.assertEqual(seg0["words"][0]["word"], "Hello")
        self.assertEqual(seg0["words"][0]["start"], 1.0)
        self.assertEqual(seg0["words"][0]["end"], 1.5)
        self.assertEqual(seg0["words"][0]["probability"], 0.98)

        seg1 = normalized[1]
        self.assertEqual(len(seg1["words"]), 2)  # empty word skipped
        # Inverted end should be adjusted >= start
        w_second = seg1["words"][0]
        self.assertEqual(w_second["word"], "Second")
        self.assertGreaterEqual(w_second["end"], w_second["start"])
        # Negative start clamped to >= 0
        w_seg = seg1["words"][1]
        self.assertEqual(w_seg["word"], "segment")
        self.assertGreaterEqual(w_seg["start"], 0.0)

    # -------------------------------------------------------------------------
    # 2. Backward Compatibility with Existing Segment-Level Transcripts
    # -------------------------------------------------------------------------
    def test_backward_compatibility_segment_level_transcripts(self):
        """Transcripts lacking word timestamps must normalize and render smoothly."""
        raw_segments = [
            {"id": 0, "start": 0.0, "end": 3.0, "text": "Segment without words 1"},
            {"id": 1, "start": 3.5, "end": 7.0, "text": "Segment without words 2"},
        ]
        normalized = validate_and_normalize_segments(raw_segments)
        self.assertEqual(len(normalized), 2)
        self.assertNotIn("words", normalized[0])

        rebased = filter_and_rebase_segments(normalized, clip_start=0.0, clip_end=5.0)
        self.assertEqual(len(rebased), 2)

        # Generate ASS and SRT without errors
        ass_str = generate_ass_content(rebased, style="clean")
        self.assertIn("Segment without words 1", ass_str)
        srt_str = generate_srt_content(rebased)
        self.assertIn("Segment without words 1", srt_str)

    # -------------------------------------------------------------------------
    # 3. Caption Synchronization & Non-Zero Clip Start Offsets
    # -------------------------------------------------------------------------
    def test_caption_rebasing_with_nonzero_offset_and_word_highlighting(self):
        """Words must rebase correctly when clip starts at non-zero offset."""
        segments = [
            {
                "id": 0,
                "start": 10.0,
                "end": 20.0,
                "text": "Start early before clip",
                "words": [
                    {"word": "Start", "start": 10.0, "end": 12.0},
                    {"word": "early", "start": 12.0, "end": 14.0},
                    {"word": "before", "start": 14.0, "end": 16.0},
                    {"word": "clip", "start": 16.0, "end": 18.0},
                ],
            },
            {
                "id": 1,
                "start": 20.0,
                "end": 30.0,
                "text": "Inside the clip window",
                "words": [
                    {"word": "Inside", "start": 20.0, "end": 22.0},
                    {"word": "the", "start": 22.0, "end": 23.0},
                    {"word": "clip", "start": 23.0, "end": 25.0},
                    {"word": "window", "start": 25.0, "end": 28.0},
                ],
            },
        ]

        # Clip window: [15.0, 26.0] -> clip duration 11.0s
        clip_start = 15.0
        clip_end = 26.0
        rebased = filter_and_rebase_segments(segments, clip_start, clip_end)

        self.assertEqual(len(rebased), 2)

        # In seg 0: words before 15.0 (Start, early) are omitted
        seg0_words = rebased[0]["words"]
        word_texts_0 = [w["word"] for w in seg0_words]
        self.assertNotIn("Start", word_texts_0)
        self.assertNotIn("early", word_texts_0)
        self.assertIn("before", word_texts_0)
        self.assertIn("clip", word_texts_0)

        # Rebased timestamps start relative to 0
        w_before = next(w for w in seg0_words if w["word"] == "before")
        self.assertEqual(w_before["start"], 0.0)  # max(0, 14.0 - 15.0)
        self.assertEqual(w_before["end"], 1.0)    # 16.0 - 15.0

        w_clip = next(w for w in seg0_words if w["word"] == "clip")
        self.assertEqual(w_clip["start"], 1.0)
        self.assertEqual(w_clip["end"], 3.0)

        # In seg 1: words rebased relative to 15.0
        seg1_words = rebased[1]["words"]
        w_inside = next(w for w in seg1_words if w["word"] == "Inside")
        self.assertEqual(w_inside["start"], 5.0)  # 20.0 - 15.0

        # Generate ASS content and verify ASS override tag syntax
        ass_content = generate_ass_content(rebased, style="clean", aspect_ratio="9:16")
        self.assertIn(r"{\c", ass_content)
        self.assertIn("Dialogue: 0,", ass_content)

    # -------------------------------------------------------------------------
    # 4. Configurable Caption Presets & Custom Overrides
    # -------------------------------------------------------------------------
    def test_configurable_caption_presets_and_custom_options(self):
        """Verify style presets (clean, bold creator, cinematic, gaming) and option overrides."""
        presets = ["clean", "bold creator", "cinematic", "gaming", "minimal"]
        for p in presets:
            cfg = get_ass_style_config(p, aspect_ratio="9:16")
            self.assertIn("font_name", cfg)
            self.assertIn("font_size", cfg)
            self.assertIn("highlight_color", cfg)
            self.assertTrue(cfg["highlight_color"].startswith("&H"))

        # Test custom options override
        custom_opts = {
            "font_size": 42,
            "highlight_color": "#FF00FF",  # magenta
            "text_position": "top",
            "background": "box",
        }
        custom_cfg = get_ass_style_config("clean", aspect_ratio="9:16", options=custom_opts)
        self.assertEqual(custom_cfg["font_size"], 42)
        self.assertEqual(custom_cfg["alignment"], 8)  # top center
        # #FF00FF (RGB) -> &H00FF00FF& (BGR)
        self.assertEqual(custom_cfg["highlight_color"], "&H00FF00FF&")

        # Color helper edge cases
        self.assertEqual(to_ass_color(None, default="&H00FFFFFF&"), "&H00FFFFFF&")
        self.assertEqual(to_ass_color("&H0000FFFF", default=""), "&H0000FFFF&")

    # -------------------------------------------------------------------------
    # 5. Transcript Cache Reuse Check
    # -------------------------------------------------------------------------
    def test_transcript_cache_reuse_avoids_rerun(self):
        """transcribe_video_job reuses existing transcript with word timestamps without re-transcribing."""
        job_id = "job_cache_test_001"
        job_dir = settings.JOBS_DIR / job_id
        from app.media import compute_source_identity

        job_dir.mkdir(parents=True, exist_ok=True)
        dummy_video = job_dir / "dummy.mp4"
        dummy_video.write_bytes(b"dummy video")
        src_id = compute_source_identity(dummy_video)

        existing_transcript = {
            "job_id": job_id,
            "source_identity": src_id,
            "language": "en",
            "language_probability": 0.99,
            "duration": 5.0,
            "model": "faster-whisper",
            "version": 1,
            "segments": [
                {
                    "id": 0,
                    "start": 0.0,
                    "end": 2.5,
                    "text": "Cached spoken words",
                    "words": [
                        {"word": "Cached", "start": 0.0, "end": 0.8},
                        {"word": "spoken", "start": 0.8, "end": 1.6},
                        {"word": "words", "start": 1.6, "end": 2.5},
                    ],
                }
            ],
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        transcript_file = job_dir / "transcript.json"
        save_transcript_atomic(existing_transcript, transcript_file)

        # Call transcribe_video_job with dummy video path
        res = transcribe_video_job(
            job_id=job_id,
            video_path=dummy_video,
            job_dir=job_dir,
            has_audio=True,
            video_duration=5.0,
        )

        self.assertEqual(res["job_id"], job_id)
        self.assertEqual(res["segments"][0]["text"], "Cached spoken words")

    # -------------------------------------------------------------------------
    # 6. API: GET and PUT /api/jobs/{job_id}/transcript
    # -------------------------------------------------------------------------
    def test_api_transcript_get_and_put_endpoints(self):
        """Test retrieving, editing, concurrency conflict, and persistence via API."""
        job_id = "job_api_transcript_002"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        dummy_source = job_dir / "source.mp4"
        dummy_source.write_bytes(b"dummy")

        create_job(
            job_id=job_id,
            original_filename="test_lecture.mp4",
            safe_filename="source.mp4",
            source_path=dummy_source,
            file_size_bytes=len(b"dummy"),
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Completed",
        )

        initial_transcript = {
            "job_id": job_id,
            "language": "en",
            "language_probability": 0.99,
            "duration": 10.0,
            "model": "faster-whisper",
            "version": 1,
            "segments": [
                {
                    "id": 0,
                    "start": 0.0,
                    "end": 3.0,
                    "text": "Original transcript line",
                    "words": [
                        {"word": "Original", "start": 0.0, "end": 0.8},
                        {"word": "transcript", "start": 0.8, "end": 1.8},
                        {"word": "line", "start": 1.8, "end": 3.0},
                    ],
                }
            ],
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        transcript_file = job_dir / "transcript.json"
        save_transcript_atomic(initial_transcript, transcript_file)

        # 1. GET transcript
        res = self.client.get(f"/api/jobs/{job_id}/transcript")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["version"], 1)
        self.assertEqual(len(data["segments"]), 1)
        self.assertEqual(data["segments"][0]["text"], "Original transcript line")

        # 2. PUT transcript update (Version 1 -> 2)
        updated_segments = [
            {
                "id": 0,
                "start": 0.0,
                "end": 3.0,
                "text": "Edited transcript text",
                "words": [
                    {"word": "Edited", "start": 0.0, "end": 0.8},
                    {"word": "transcript", "start": 0.8, "end": 1.8},
                    {"word": "text", "start": 1.8, "end": 3.0},
                ],
            }
        ]
        put_res = self.client.put(
            f"/api/jobs/{job_id}/transcript",
            json={"segments": updated_segments, "version": 1},
        )
        self.assertEqual(put_res.status_code, 200)
        put_data = put_res.json()
        self.assertEqual(put_data["version"], 2)
        self.assertEqual(put_data["segments"][0]["text"], "Edited transcript text")

        # 3. Optimistic concurrency conflict: retry PUT with old version 1 -> should return 409
        conflict_res = self.client.put(
            f"/api/jobs/{job_id}/transcript",
            json={"segments": updated_segments, "version": 1},
        )
        self.assertEqual(conflict_res.status_code, 409)
        self.assertEqual(conflict_res.json()["error"]["code"], "VERSION_CONFLICT")

        # 4. Unknown job -> 404
        bad_res = self.client.put(
            "/api/jobs/job_nonexistent/transcript",
            json={"segments": updated_segments},
        )
        self.assertEqual(bad_res.status_code, 404)

        # 5. Empty segments -> 400
        empty_res = self.client.put(
            f"/api/jobs/{job_id}/transcript",
            json={"segments": [], "version": 2},
        )
        self.assertEqual(empty_res.status_code, 400)
        self.assertEqual(empty_res.json()["error"]["code"], "EMPTY_TRANSCRIPT")

    # -------------------------------------------------------------------------
    # 7. Cache Invalidation upon Transcript Edits
    # -------------------------------------------------------------------------
    def test_invalidate_job_clips_cache(self):
        """invalidate_job_clips_cache cleans rendered artifacts while keeping thumbnails."""
        job_id = "job_invalidation_test_003"
        job_dir = settings.JOBS_DIR / job_id
        clip_dir = job_dir / "clips" / "clip_1"
        clip_dir.mkdir(parents=True, exist_ok=True)

        # Create dummy artifacts
        (clip_dir / "clip.mp4").write_bytes(b"video mp4")
        (clip_dir / "captions.ass").write_text("Dialogue line", encoding="utf-8")
        (clip_dir / "captions.srt").write_text("1\n00:00 --> 00:01\ntest", encoding="utf-8")
        (clip_dir / "clip.json").write_text("{}", encoding="utf-8")
        (clip_dir / "thumbnail.jpg").write_bytes(b"thumbnail image")

        invalidated_count = invalidate_job_clips_cache(job_id)
        self.assertEqual(invalidated_count, 1)

        # Verify clip.mp4 and captions were unlinked
        self.assertFalse((clip_dir / "clip.mp4").exists())
        self.assertFalse((clip_dir / "captions.ass").exists())
        self.assertFalse((clip_dir / "captions.srt").exists())
        self.assertFalse((clip_dir / "clip.json").exists())
        # Thumbnail must be preserved
        self.assertTrue((clip_dir / "thumbnail.jpg").exists())

    # -------------------------------------------------------------------------
    # 8. Re-render Endpoint Tests
    # -------------------------------------------------------------------------
    def test_rerender_clip_endpoint(self):
        """Test POST /api/jobs/{job_id}/clips/{clip_id}/render error handling and validation."""
        # 1. Non-existent job
        res_404 = self.client.post("/api/jobs/job_missing_404/clips/cand_1/render", json={"force": True})
        self.assertEqual(res_404.status_code, 404)
        self.assertEqual(res_404.json()["error"]["code"], "JOB_NOT_FOUND")

        # 2. Existing job without candidates
        job_id = "job_render_test_004"
        job_dir = settings.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        dummy_source = job_dir / "source.mp4"
        dummy_source.write_bytes(b"dummy")

        create_job(
            job_id=job_id,
            original_filename="render_test.mp4",
            safe_filename="source.mp4",
            source_path=dummy_source,
            file_size_bytes=len(b"dummy"),
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Completed",
        )

        res_no_cand = self.client.post(f"/api/jobs/{job_id}/clips/cand_missing/render", json={"force": True})
        self.assertEqual(res_no_cand.status_code, 404)
        self.assertEqual(res_no_cand.json()["error"]["code"], "CANDIDATES_NOT_FOUND")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
