import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import unittest
from unittest import mock
import json
import tempfile
import shutil
from pathlib import Path
from fastapi.testclient import TestClient

from app.candidate_selection import (
    score_candidate_window,
    calculate_transcript_similarity,
    generate_suggested_metadata,
    generate_candidate_clips,
    parse_instructions,
    CandidateWindowScore,
)
from app.main import app


class TestPhase5HighlightIntelligence(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.client = TestClient(app)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_tuple_backward_compatibility_in_scoring(self):
        """score_candidate_window returns a CandidateWindowScore which unpacks as a 3-tuple."""
        words = [
            {"word": "What", "start": 0.0, "end": 0.4},
            {"word": "if", "start": 0.4, "end": 0.6},
            {"word": "everything", "start": 0.6, "end": 1.0},
            {"word": "changed?", "start": 1.0, "end": 1.5},
        ]
        seg = {"id": 1, "start": 0.0, "end": 1.5, "text": "What if everything changed?", "words": words}
        parsed = parse_instructions("technology")
        res = score_candidate_window(
            start=0.0,
            end=1.5,
            target_duration=30,
            overlapping_segments=[seg],
            parsed_instructions=parsed,
            source_duration=60.0,
        )
        self.assertIsInstance(res, CandidateWindowScore)
        # Unpack as 3-tuple (score, reasons, excerpt)
        score, reasons, excerpt = res
        self.assertIsInstance(score, float)
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 1.0)
        self.assertIsInstance(reasons, list)
        self.assertIsInstance(excerpt, str)
        # Check breakdown and warnings properties
        self.assertIsNotNone(res.breakdown)
        self.assertIn("hook", res.breakdown)
        self.assertIn("context", res.breakdown)
        self.assertIn("conclusion", res.breakdown)
        self.assertIn("cadence", res.breakdown)
        self.assertIn("insight", res.breakdown)
        self.assertIsInstance(res.warnings, list)

    def test_scoring_hook_and_insight_boost(self):
        """Questions and insight phrases score significantly higher on hook and insight."""
        words_hook = [
            {"word": "Why", "start": 0.0, "end": 0.4},
            {"word": "does", "start": 0.4, "end": 0.7},
            {"word": "quantum", "start": 0.7, "end": 1.2},
            {"word": "computing", "start": 1.2, "end": 1.8},
            {"word": "represent", "start": 1.8, "end": 2.2},
            {"word": "a", "start": 2.2, "end": 2.4},
            {"word": "fundamental", "start": 2.4, "end": 2.9},
            {"word": "breakthrough?", "start": 2.9, "end": 3.5},
        ]
        seg_hook = {"id": 1, "start": 0.0, "end": 3.5, "text": "Why does quantum computing represent a fundamental breakthrough?", "words": words_hook}

        words_plain = [
            {"word": "We", "start": 0.0, "end": 0.4},
            {"word": "went", "start": 0.4, "end": 0.8},
            {"word": "to", "start": 0.8, "end": 1.0},
            {"word": "the", "start": 1.0, "end": 1.2},
            {"word": "store", "start": 1.2, "end": 1.6},
            {"word": "and", "start": 1.6, "end": 1.9},
            {"word": "bought", "start": 1.9, "end": 2.4},
            {"word": "milk.", "start": 2.4, "end": 2.9},
        ]
        seg_plain = {"id": 2, "start": 0.0, "end": 2.9, "text": "We went to the store and bought milk.", "words": words_plain}

        parsed = parse_instructions(None)
        score_hook = score_candidate_window(
            start=0.0,
            end=3.5,
            target_duration=30,
            overlapping_segments=[seg_hook],
            parsed_instructions=parsed,
            source_duration=60.0,
        )
        score_plain = score_candidate_window(
            start=0.0,
            end=2.9,
            target_duration=30,
            overlapping_segments=[seg_plain],
            parsed_instructions=parsed,
            source_duration=60.0,
        )

        self.assertGreater(score_hook.breakdown["hook"], score_plain.breakdown["hook"])
        self.assertGreater(score_hook.breakdown["insight"], score_plain.breakdown["insight"])
        self.assertGreater(score_hook[0], score_plain[0])

    def test_context_dangling_pronoun_warning(self):
        """Opening with a dangling third-person pronoun triggers a context warning and lower context score."""
        words_dangling = [
            {"word": "He", "start": 0.0, "end": 0.3},
            {"word": "told", "start": 0.3, "end": 0.7},
            {"word": "me", "start": 0.7, "end": 1.0},
            {"word": "that", "start": 1.0, "end": 1.3},
            {"word": "the", "start": 1.3, "end": 1.5},
            {"word": "machine", "start": 1.5, "end": 2.0},
            {"word": "failed.", "start": 2.0, "end": 2.5},
        ]
        seg = {"id": 1, "start": 0.0, "end": 2.5, "text": "He told me that the machine failed.", "words": words_dangling}
        parsed = parse_instructions(None)
        res = score_candidate_window(
            start=0.0,
            end=2.5,
            target_duration=30,
            overlapping_segments=[seg],
            parsed_instructions=parsed,
            source_duration=60.0,
        )
        self.assertTrue(any("pronoun" in w.lower() for w in res.warnings))
        self.assertLess(res.breakdown["context"], 0.70)

    def test_conclusion_hanging_conjunction_warning(self):
        """Ending with an incomplete conjunction (and, because, so) triggers warning."""
        words_hanging = [
            {"word": "The", "start": 0.0, "end": 0.3},
            {"word": "experiment", "start": 0.3, "end": 0.9},
            {"word": "was", "start": 0.9, "end": 1.2},
            {"word": "completely", "start": 1.2, "end": 1.7},
            {"word": "successful", "start": 1.7, "end": 2.3},
            {"word": "because", "start": 2.3, "end": 2.8},
        ]
        seg = {"id": 1, "start": 0.0, "end": 2.8, "text": "The experiment was completely successful because", "words": words_hanging}
        parsed = parse_instructions(None)
        res = score_candidate_window(
            start=0.0,
            end=2.8,
            target_duration=30,
            overlapping_segments=[seg],
            parsed_instructions=parsed,
            source_duration=60.0,
        )
        self.assertTrue(any("because" in w.lower() or "abruptly" in w.lower() for w in res.warnings))
        self.assertLess(res.breakdown["conclusion"], 0.65)

    def test_transcript_similarity_jaccard(self):
        """Token Jaccard calculation accurately measures lexical overlap ignoring stopwords."""
        text1 = "Machine learning algorithms require enormous computational power and training data."
        text2 = "Machine learning algorithms require huge computational power and training data."
        text3 = "The chef prepared a wonderful pasta dinner with garlic and olive oil."

        sim_high = calculate_transcript_similarity(text1, text2)
        sim_low = calculate_transcript_similarity(text1, text3)

        self.assertGreaterEqual(sim_high, 0.60)
        self.assertLess(sim_low, 0.15)

    def test_candidate_generation_suppresses_transcript_near_duplicates(self):
        """Candidate generator does not select near-duplicate text even if timestamps differ."""
        # Create segments repeating the same sentence at two different time points
        words_seg1 = [
            {"word": "This", "start": 0.0, "end": 0.5},
            {"word": "is", "start": 0.5, "end": 0.8},
            {"word": "a", "start": 0.8, "end": 1.0},
            {"word": "vital", "start": 1.0, "end": 1.5},
            {"word": "breakthrough", "start": 1.5, "end": 2.2},
            {"word": "in", "start": 2.2, "end": 2.5},
            {"word": "artificial", "start": 2.5, "end": 3.1},
            {"word": "intelligence.", "start": 3.1, "end": 3.8},
        ]
        words_seg2 = [
            {"word": "Later", "start": 35.0, "end": 35.5},
            {"word": "we", "start": 35.5, "end": 35.8},
            {"word": "explored", "start": 35.8, "end": 36.4},
            {"word": "database", "start": 36.4, "end": 37.0},
            {"word": "indexing", "start": 37.0, "end": 37.6},
            {"word": "optimizations.", "start": 37.6, "end": 38.4},
        ]
        words_seg3 = [
            {"word": "This", "start": 70.0, "end": 70.5},
            {"word": "is", "start": 70.5, "end": 70.8},
            {"word": "a", "start": 70.8, "end": 71.0},
            {"word": "vital", "start": 71.0, "end": 71.5},
            {"word": "breakthrough", "start": 71.5, "end": 72.2},
            {"word": "in", "start": 72.2, "end": 72.5},
            {"word": "artificial", "start": 72.5, "end": 73.1},
            {"word": "intelligence.", "start": 73.1, "end": 73.8},
        ]

        segments = [
            {"id": 1, "start": 0.0, "end": 15.0, "text": "This is a vital breakthrough in artificial intelligence.", "words": words_seg1},
            {"id": 2, "start": 35.0, "end": 50.0, "text": "Later we explored database indexing optimizations.", "words": words_seg2},
            {"id": 3, "start": 70.0, "end": 85.0, "text": "This is a vital breakthrough in artificial intelligence.", "words": words_seg3},
        ]

        candidates = generate_candidate_clips(
            job_id="job_test_dup",
            segments=segments,
            source_duration=100.0,
            target_durations=[30],
        )
        # The duplicate at 70s should be suppressed
        texts = [c.transcript_excerpt for c in candidates]
        self.assertEqual(len(candidates), 2)
        self.assertTrue(any("breakthrough" in t for t in texts))
        self.assertTrue(any("database" in t for t in texts))

    def test_suggested_metadata_generation(self):
        """generate_suggested_metadata creates clean, title-cased titles and relevant hashtags."""
        excerpt = "Why neural network transformers revolutionized modern natural language understanding."
        meta = generate_suggested_metadata(
            candidate_id="cand_01",
            start_t=10.0,
            end_t=42.0,
            transcript_excerpt=excerpt,
            aspect_ratio="9:16",
        )

        self.assertIn("suggested_title", meta)
        self.assertIn("suggested_description", meta)
        self.assertIn("suggested_hashtags", meta)
        self.assertIn("target_platform", meta)

        self.assertIsInstance(meta["suggested_title"], str)
        self.assertGreater(len(meta["suggested_title"]), 5)
        self.assertIsInstance(meta["suggested_hashtags"], list)
        self.assertGreaterEqual(len(meta["suggested_hashtags"]), 2)
        self.assertTrue(any(t.startswith("#") for t in meta["suggested_hashtags"]))
        self.assertIn("Shorts", meta["target_platform"])

    def test_patch_clip_metadata_endpoint(self):
        """PATCH /api/jobs/{job_id}/clips/{candidate_id}/metadata updates custom creator fields."""
        job_id = "job_test_meta_1"
        job_dir = self.workspace / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        candidates = [
            {
                "candidate_id": "cand_01",
                "start_seconds": 10.0,
                "end_seconds": 40.0,
                "duration_seconds": 30.0,
                "target_duration": 30,
                "score": 0.85,
                "score_reasons": ["Retention Hook: Strong opener"],
                "transcript_excerpt": "Here is an amazing demonstration of speed.",
                "suggested_title": "Demonstration Of Speed",
                "suggested_description": "Amazing demonstration of speed.",
                "suggested_hashtags": ["#speed", "#tech"],
                "target_platform": "youtube_shorts",
                "aspect_ratio": "9:16",
            }
        ]
        with open(job_dir / "candidates.json", "w", encoding="utf-8") as f:
            json.dump(candidates, f)

        clip_dir = job_dir / "cand_01"
        clip_dir.mkdir(parents=True, exist_ok=True)
        with open(clip_dir / "clip.json", "w", encoding="utf-8") as f:
            json.dump({"job_id": job_id, "clip_id": "cand_01"}, f)

        with mock.patch("app.main.get_job_dir", return_value=job_dir), \
             mock.patch("app.main.get_job", return_value={"job_id": job_id, "source_duration": 60.0, "status": "completed"}):
            response = self.client.patch(
                f"/api/jobs/{job_id}/clips/cand_01/metadata",
                json={
                    "title": "Custom Title For Reels",
                    "description": "My custom video description for viral reach.",
                    "hashtags": ["#viral", "#techreels"],
                    "target_platform": "instagram_reels",
                    "aspect_ratio": "9:16",
                },
            )
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertEqual(data["candidate_id"], "cand_01")
            self.assertEqual(data["custom_title"], "Custom Title For Reels")
            self.assertEqual(data["custom_target_platform"], "instagram_reels")
            self.assertEqual(data["custom_hashtags"], ["#viral", "#techreels"])

            # Check candidates.json
            with open(job_dir / "candidates.json", "r", encoding="utf-8") as f:
                saved_candidates = json.load(f)
            cand = saved_candidates[0]
            self.assertEqual(cand["custom_title"], "Custom Title For Reels")
            self.assertEqual(cand["custom_target_platform"], "instagram_reels")
            self.assertEqual(cand["custom_hashtags"], ["#viral", "#techreels"])

            # Check clip.json
            with open(clip_dir / "clip.json", "r", encoding="utf-8") as f:
                saved_clip_meta = json.load(f)
            self.assertEqual(saved_clip_meta["custom_title"], "Custom Title For Reels")

    def test_reselect_candidates_endpoint_without_retranscription(self):
        """POST /api/jobs/{job_id}/candidates/reselect re-runs candidate selection on existing transcript."""
        job_id = "job_test_reselect_1"
        job_dir = self.workspace / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        transcript_data = {
            "segments": [
                {
                    "id": 1,
                    "start": 0.0,
                    "end": 15.0,
                    "text": "What if quantum computing transformed encryption?",
                    "words": [
                        {"word": "What", "start": 0.0, "end": 0.5},
                        {"word": "if", "start": 0.5, "end": 0.8},
                        {"word": "quantum", "start": 0.8, "end": 1.4},
                        {"word": "computing", "start": 1.4, "end": 2.0},
                        {"word": "transformed", "start": 2.0, "end": 2.8},
                        {"word": "encryption?", "start": 2.8, "end": 3.6},
                    ],
                },
                {
                    "id": 2,
                    "start": 16.0,
                    "end": 35.0,
                    "text": "The key takeaway is that algorithms must evolve rapidly.",
                    "words": [
                        {"word": "The", "start": 16.0, "end": 16.3},
                        {"word": "key", "start": 16.3, "end": 16.7},
                        {"word": "takeaway", "start": 16.7, "end": 17.3},
                        {"word": "is", "start": 17.3, "end": 17.6},
                        {"word": "that", "start": 17.6, "end": 18.0},
                        {"word": "algorithms", "start": 18.0, "end": 18.7},
                        {"word": "must", "start": 18.7, "end": 19.1},
                        {"word": "evolve", "start": 19.1, "end": 19.7},
                        {"word": "rapidly.", "start": 19.7, "end": 20.4},
                    ],
                },
            ]
        }
        with open(job_dir / "transcript.json", "w", encoding="utf-8") as f:
            json.dump(transcript_data, f)

        metadata = {"duration": 45.0, "width": 1920, "height": 1080}
        with open(job_dir / "metadata.json", "w", encoding="utf-8") as f:
            json.dump(metadata, f)

        with mock.patch("app.main.get_job_dir", return_value=job_dir), \
             mock.patch("app.main.get_job", return_value={"job_id": job_id, "source_duration": 45.0, "status": "completed"}):
            response = self.client.post(
                f"/api/jobs/{job_id}/candidates/reselect",
                json={
                    "target_clip_count": 3,
                    "durations": [30],
                    "instructions": "quantum encryption",
                },
            )
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertEqual(data["job_id"], job_id)
            self.assertGreaterEqual(data["candidate_count"], 1)
            first_cand = data["candidates"][0]
            self.assertIn("score_breakdown", first_cand)
            self.assertIn("suggested_title", first_cand)
            self.assertIn("suggested_hashtags", first_cand)
            self.assertIn("target_platform", first_cand)

    def test_export_package_includes_creator_metadata(self):
        """create_export_package includes Phase 5 creator metadata in manifest.json."""
        from app.export_package import create_export_package
        import zipfile

        job_id = "job_test_export_p5"
        job_dir = self.workspace / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        candidates_payload = {
            "job_id": job_id,
            "candidates": [
                {
                    "candidate_id": "cand_01",
                    "start_seconds": 10.0,
                    "end_seconds": 40.0,
                    "duration_seconds": 30.0,
                    "score": 0.88,
                    "score_reasons": ["Retention Hook: Great opener"],
                    "transcript_excerpt": "Why quantum leaps happen in high pressure.",
                    "aspect_ratio": "9:16",
                    "suggested_title": "Quantum Leaps In Pressure",
                    "suggested_description": "Why quantum leaps happen under intense pressure.",
                    "suggested_hashtags": ["#quantum", "#mindset"],
                    "target_platform": "YouTube Shorts",
                    "custom_title": "My Custom Quantum Clip",
                    "custom_hashtags": ["#custom", "#viral"],
                    "score_breakdown": {"hook": 0.9, "context": 0.85, "cadence": 0.8},
                    "context_warnings": ["Minor pause near boundary"],
                }
            ],
        }
        with open(job_dir / "candidates.json", "w", encoding="utf-8") as f:
            json.dump(candidates_payload, f)

        clip_dir = job_dir / "clips" / "cand_01"
        clip_dir.mkdir(parents=True, exist_ok=True)
        # Create dummy mp4
        dummy_mp4 = clip_dir / "clip.mp4"
        dummy_mp4.write_bytes(b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2mp41")

        with mock.patch("app.export_package.settings.JOBS_DIR", self.workspace), \
             mock.patch("app.export_package.get_job", return_value={"job_id": job_id, "aspect_ratio": "9:16", "status": "completed"}):
            zip_path, manifest = create_export_package(job_id=job_id)

            self.assertTrue(zip_path.exists())
            self.assertEqual(manifest["job_id"], job_id)
            self.assertEqual(len(manifest["clips"]), 1)
            manifest_clip = manifest["clips"][0]
            self.assertEqual(manifest_clip["title"], "My Custom Quantum Clip")
            self.assertEqual(manifest_clip["hashtags"], ["#custom", "#viral"])
            self.assertIn("score_breakdown", manifest_clip)
            self.assertEqual(manifest_clip["score_breakdown"]["hook"], 0.9)

            # Inspect zip content directly
            with zipfile.ZipFile(zip_path, "r") as zf:
                self.assertIn("manifest.json", zf.namelist())
                manifest_raw = json.loads(zf.read("manifest.json").decode("utf-8"))
                self.assertEqual(manifest_raw["clips"][0]["title"], "My Custom Quantum Clip")


if __name__ == "__main__":
    unittest.main()
