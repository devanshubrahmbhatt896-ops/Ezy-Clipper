import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import json
import os
import shutil
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import status
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import settings
from app.editor import (
    EditorError,
    CAMPAIGN_PRESETS,
    export_text_elements_to_srt,
    format_srt_timestamp,
    generate_captions_from_job_transcript,
    get_campaign_presets,
    merge_text_elements,
    parse_srt_timestamp,
    parse_srt_to_text_elements,
    split_text_element,
)
from app.main import app
from app.schemas import (
    EditorProjectCreateRequest,
    EditorProjectModel,
    EditorProjectUpdateRequest,
    EditorSRTImportRequest,
    EditorTextElement,
)
from app.storage import (
    create_editor_project,
    create_job,
    delete_editor_project,
    get_db,
    get_editor_project,
    init_db,
    update_editor_project,
)


class TestEditorCaptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.client = TestClient(app)

    def setUp(self):
        self.test_projects = []

    def tearDown(self):
        for pid in self.test_projects:
            try:
                delete_editor_project(pid)
            except Exception:
                pass

    # -----------------------------------------------------------------------
    # 1. Schema Validation & Value Boundaries
    # -----------------------------------------------------------------------
    def test_01_text_element_schema_validation(self):
        """Ensure valid text element constructs and invalid values raise ValidationError."""
        elem = EditorTextElement(
            element_id="txt_valid_1",
            element_type="caption",
            text="Clean caption test",
            timeline_start=1.5,
            duration=3.0,
            font_size=36,
            opacity=0.9,
            background_opacity=0.5,
            color="#FFFFFF",
        )
        self.assertEqual(elem.element_id, "txt_valid_1")
        self.assertEqual(elem.text, "Clean caption test")
        self.assertEqual(elem.font_size, 36)

        # Invalid opacity > 1.0
        with self.assertRaises(ValidationError):
            EditorTextElement(
                element_id="txt_inv_1",
                text="Bad opacity",
                timeline_start=0.0,
                duration=2.0,
                opacity=1.5,
            )

        # Negative timeline_start
        with self.assertRaises(ValidationError):
            EditorTextElement(
                element_id="txt_inv_2",
                text="Negative start",
                timeline_start=-2.0,
                duration=2.0,
            )

        # Zero or negative duration
        with self.assertRaises(ValidationError):
            EditorTextElement(
                element_id="txt_inv_3",
                text="Zero duration",
                timeline_start=0.0,
                duration=0.0,
            )

        # Out-of-bounds font size
        with self.assertRaises(ValidationError):
            EditorTextElement(
                element_id="txt_inv_4",
                text="Huge font",
                timeline_start=0.0,
                duration=2.0,
                font_size=500,
            )

    # -----------------------------------------------------------------------
    # 2. SRT Parsing & Export Boundaries
    # -----------------------------------------------------------------------
    def test_02_srt_timestamp_parsing(self):
        """Test parsing valid and malformed SRT timestamp strings."""
        self.assertAlmostEqual(parse_srt_timestamp("00:00:01,500"), 1.5, places=3)
        self.assertAlmostEqual(parse_srt_timestamp("00:01:23,456"), 83.456, places=3)
        self.assertAlmostEqual(parse_srt_timestamp("01:23.456"), 83.456, places=3)
        self.assertAlmostEqual(parse_srt_timestamp("01:05:00,000"), 3900.0, places=3)

        # Malformed
        self.assertIsNone(parse_srt_timestamp(""))
        self.assertIsNone(parse_srt_timestamp("not_a_time"))
        self.assertIsNone(parse_srt_timestamp("00:99:99,abc"))

    def test_03_srt_import_resilience(self):
        """Ensure SRT parsing handles multi-line entries, skips empty blocks, strips HTML, and caps length."""
        srt_raw = """1
00:00:01,000 --> 00:00:04,500
<b>Welcome</b> to <i>Clipper AI</i>!
This is a multiline caption.

2
invalid timestamp line
This block should be gracefully ignored

3
00:00:06,000 --> 00:00:08,200
Second valid caption block.
"""
        elements = parse_srt_to_text_elements(
            srt_content=srt_raw,
            track_id="track_txt_1",
            offset_seconds=2.0,
            style_preset="gaming_highlight",
        )
        self.assertEqual(len(elements), 2)

        # First entry: 1.0s + 2.0s offset = 3.0s start
        self.assertAlmostEqual(elements[0]["timeline_start"], 3.0, places=3)
        self.assertAlmostEqual(elements[0]["duration"], 3.5, places=3)
        self.assertEqual(elements[0]["text"], "Welcome to Clipper AI!\nThis is a multiline caption.")
        self.assertEqual(elements[0]["style_preset"], "gaming_highlight")
        self.assertEqual(elements[0]["color"], "#FFE600")

        # Second entry: 6.0s + 2.0s offset = 8.0s start
        self.assertAlmostEqual(elements[1]["timeline_start"], 8.0, places=3)
        self.assertAlmostEqual(elements[1]["duration"], 2.2, places=3)
        self.assertEqual(elements[1]["text"], "Second valid caption block.")

    def test_04_srt_export_chronological_ordering(self):
        """Export text elements to valid sequential SRT content."""
        elems = [
            {"timeline_start": 5.0, "duration": 2.0, "text": "Second event"},
            {"timeline_start": 1.0, "duration": 3.0, "text": "First event"},
        ]
        srt_out = export_text_elements_to_srt(elems)
        expected_start = "1\n00:00:01,000 --> 00:00:04,000\nFirst event\n\n2\n00:00:05,000 --> 00:00:07,000\nSecond event"
        self.assertIn("1\n00:00:01,000 --> 00:00:04,000\nFirst event", srt_out)
        self.assertIn("2\n00:00:05,000 --> 00:00:07,000\nSecond event", srt_out)

    # -----------------------------------------------------------------------
    # 3. Caption Split & Merge Operations
    # -----------------------------------------------------------------------
    def test_05_split_text_element_proportional_text(self):
        """Splitting a caption distributes words proportionally and preserves interval bounds."""
        elem = {
            "element_id": "txt_orig",
            "element_type": "caption",
            "text": "The quick brown fox jumps over",
            "timeline_start": 10.0,
            "duration": 4.0,
            "color": "#FFFFFF",
        }
        # Split at 12.0 (middle)
        elem_a, elem_b = split_text_element(elem, 12.0)
        self.assertAlmostEqual(elem_a["duration"], 2.0)
        self.assertEqual(elem_a["text"], "The quick brown")

        self.assertAlmostEqual(elem_b["timeline_start"], 12.0)
        self.assertAlmostEqual(elem_b["duration"], 2.0)
        self.assertEqual(elem_b["text"], "fox jumps over")
        self.assertNotEqual(elem_a["element_id"], elem_b["element_id"])

    def test_06_split_text_element_boundary_guard(self):
        """Splitting too close to element boundary raises EditorError."""
        elem = {
            "element_id": "txt_orig",
            "timeline_start": 10.0,
            "duration": 4.0,
            "text": "Testing boundaries",
        }
        with self.assertRaises(EditorError) as ctx:
            split_text_element(elem, 10.02)
        self.assertEqual(ctx.exception.code, "SPLIT_BOUNDARY_TOO_CLOSE")

    def test_07_merge_text_elements(self):
        """Merging two elements combines their text and interval bounds."""
        elem_a = {
            "element_id": "txt_1",
            "timeline_start": 2.0,
            "duration": 2.0,  # 2.0 -> 4.0
            "text": "First part",
            "color": "#00F0FF",
        }
        elem_b = {
            "element_id": "txt_2",
            "timeline_start": 4.5,
            "duration": 1.5,  # 4.5 -> 6.0
            "text": "second part",
            "color": "#00F0FF",
        }
        merged = merge_text_elements(elem_a, elem_b)
        self.assertAlmostEqual(merged["timeline_start"], 2.0)
        self.assertAlmostEqual(merged["duration"], 4.0)  # 6.0 - 2.0
        self.assertEqual(merged["text"], "First part second part")

    # -----------------------------------------------------------------------
    # 4. Campaign Styling Profiles
    # -----------------------------------------------------------------------
    def test_08_campaign_presets_definitions(self):
        """Verify all required Phase 12 presets are defined with specific attributes."""
        presets = get_campaign_presets()
        required_keys = ["gaming_highlight", "podcast_clips", "social_bold", "minimal_cinematic", "custom"]
        for k in required_keys:
            self.assertIn(k, presets)
            p = presets[k]
            self.assertIn("font_family", p)
            self.assertIn("font_size", p)
            self.assertIn("color", p)
            self.assertIn("outline_width", p)
            self.assertIn("background_opacity", p)

        # Check high-energy social has cyan color and outline
        self.assertEqual(presets["social_bold"]["color"], "#00F0FF")
        self.assertGreaterEqual(presets["social_bold"]["outline_width"], 3)

        # Check gaming highlight has dark pill background
        self.assertGreater(presets["gaming_highlight"]["background_opacity"], 0.5)

    # -----------------------------------------------------------------------
    # 5. Database Persistence & Save/Reopen Round Trips
    # -----------------------------------------------------------------------
    def test_09_project_text_elements_persistence_roundtrip(self):
        """Create project with text elements, update, reload from DB, and verify invariants."""
        initial_text = [
            {
                "element_id": "txt_test_101",
                "element_type": "caption",
                "text": "Persistent caption test",
                "timeline_start": 2.5,
                "duration": 3.0,
                "color": "#FFE600",
                "font_size": 38,
            }
        ]
        proj = create_editor_project(
            name="Captions Roundtrip Test",
            aspect_ratio="9:16",
            text_elements=initial_text,
        )
        pid = proj["project_id"]
        self.test_projects.append(pid)

        self.assertEqual(len(proj["text_elements"]), 1)
        self.assertEqual(proj["text_elements"][0]["text"], "Persistent caption test")

        # Update text element via update_editor_project
        updated_text = [
            {
                "element_id": "txt_test_101",
                "element_type": "caption",
                "text": "Updated persistent caption",
                "timeline_start": 3.0,
                "duration": 4.0,
                "color": "#00F0FF",
                "font_size": 42,
            },
            {
                "element_id": "txt_test_102",
                "element_type": "title",
                "text": "Opening Title Card",
                "timeline_start": 0.0,
                "duration": 2.5,
                "color": "#FFFFFF",
                "font_size": 50,
            },
        ]
        upd = update_editor_project(pid, {"text_elements": updated_text}, expected_version=1)
        self.assertEqual(upd["version"], 2)
        self.assertEqual(len(upd["text_elements"]), 2)

        # Reload independently
        reloaded = get_editor_project(pid)
        self.assertEqual(len(reloaded["text_elements"]), 2)
        self.assertEqual(reloaded["text_elements"][0]["text"], "Updated persistent caption")
        self.assertEqual(reloaded["text_elements"][1]["element_type"], "title")

    # -----------------------------------------------------------------------
    # 6. Optimistic Concurrency Protection on Text Updates
    # -----------------------------------------------------------------------
    def test_10_optimistic_concurrency_conflict_on_text(self):
        """Updating project with stale version throws conflict error."""
        proj = create_editor_project(name="Concurrency Test", text_elements=[])
        pid = proj["project_id"]
        self.test_projects.append(pid)

        # Legitimate update (advances version to 2)
        update_editor_project(pid, {"name": "Version 2"}, expected_version=1)

        # Stale update with version 1
        with self.assertRaises(ValueError) as ctx:
            update_editor_project(pid, {"text_elements": []}, expected_version=1)
        self.assertIn("CONCURRENCY_CONFLICT", str(ctx.exception))

    # -----------------------------------------------------------------------
    # 7. AI Whisper Transcript Generation without Re-transcribing
    # -----------------------------------------------------------------------
    def test_11_generate_captions_from_transcript(self):
        """Generate captions directly from job transcript.json without repeating Whisper."""
        test_job_id = f"job_test_caps_{uuid.uuid4().hex[:8]}"
        job_dir = settings.JOBS_DIR / test_job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        transcript_data = {
            "segments": [
                {"start": 1.0, "end": 4.0, "text": "Welcome back to the podcast."},
                {"start": 4.5, "end": 7.8, "text": "Today we are discussing AI video clipping."},
            ]
        }
        with open(job_dir / "transcript.json", "w", encoding="utf-8") as f:
            json.dump(transcript_data, f)

        # Create dummy job record
        dummy_file = job_dir / "test.mp4"
        dummy_file.write_bytes(b"\x00" * 100)
        create_job(
            job_id=test_job_id,
            original_filename="podcast.mp4",
            safe_filename="podcast.mp4",
            source_path=dummy_file,
            file_size_bytes=100,
            durations=[30],
            aspect_ratio="9:16",
            caption_style="clean",
            status="completed",
            stage="Completed",
        )

        elements = generate_captions_from_job_transcript(
            job_id=test_job_id,
            track_id="track_txt_1",
            style_preset="podcast_clips",
        )
        self.assertEqual(len(elements), 2)
        self.assertEqual(elements[0]["text"], "Welcome back to the podcast.")
        self.assertAlmostEqual(elements[0]["timeline_start"], 1.0)
        self.assertAlmostEqual(elements[0]["duration"], 3.0)
        self.assertEqual(elements[0]["style_preset"], "podcast_clips")
        self.assertEqual(elements[1]["text"], "Today we are discussing AI video clipping.")

        # Cleanup dummy job
        shutil.rmtree(job_dir, ignore_errors=True)

    # -----------------------------------------------------------------------
    # 8. API Endpoints Integration Tests
    # -----------------------------------------------------------------------
    def test_12_api_campaign_presets_endpoint(self):
        """GET /api/editor/campaign-presets returns presets dictionary."""
        res = self.client.get("/api/editor/campaign-presets")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("gaming_highlight", data)
        self.assertIn("social_bold", data)

    def test_13_api_import_and_export_srt_endpoints(self):
        """Test POST /captions/import-srt and GET /captions/export-srt endpoints."""
        proj = create_editor_project(name="SRT Endpoint Test")
        pid = proj["project_id"]
        self.test_projects.append(pid)

        srt_content = "1\n00:00:02,000 --> 00:00:05,000\nAPI Imported Subtitle\n"
        req_payload = {
            "srt_content": srt_content,
            "track_id": "track_txt_1",
            "offset_seconds": 1.0,
            "style_preset": "social_bold",
        }
        res_import = self.client.post(f"/api/editor/projects/{pid}/captions/import-srt", json=req_payload)
        self.assertEqual(res_import.status_code, 200)
        import_data = res_import.json()
        self.assertEqual(import_data["imported_count"], 1)
        self.assertEqual(import_data["elements"][0]["text"], "API Imported Subtitle")
        self.assertAlmostEqual(import_data["elements"][0]["timeline_start"], 3.0)

        # Export SRT
        res_export = self.client.get(f"/api/editor/projects/{pid}/captions/export-srt")
        self.assertEqual(res_export.status_code, 200)
        self.assertIn("API Imported Subtitle", res_export.text)
        self.assertIn("00:00:03,000 --> 00:00:06,000", res_export.text)


if __name__ == "__main__":
    unittest.main()
