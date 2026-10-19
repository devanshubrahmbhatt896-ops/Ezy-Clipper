import sys
from pathlib import Path
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

import unittest
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.config import settings
from app.hardware import get_hardware_info_dict


class TestPhase6PolishAndPackaging(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_health_endpoint_contract(self):
        """Verify health check returns version 0.2.0, model_cached, and tool statuses."""
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn(data["status"], ["ok", "degraded"])
        self.assertEqual(data["version"], "0.2.0")
        self.assertIn("model_cached", data)
        self.assertIsInstance(data["model_cached"], bool)
        self.assertIn("ffmpeg_available", data)
        self.assertIn("ffprobe_available", data)
        self.assertIn("storage_writable", data)

    def test_hardware_endpoint_contract(self):
        """Verify system hardware endpoint provides version 0.2.0, model cache, and CPU fallback details."""
        resp = self.client.get("/api/system/hardware")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["version"], "0.2.0")
        self.assertIn("model_cached", data)
        self.assertIsInstance(data["model_cached"], bool)
        self.assertIn("active_device", data)
        self.assertIn("details", data)
        self.assertIsInstance(data["details"], str)

    def test_hardware_info_dict_helper(self):
        """Verify internal hardware helper returns correct typed schema."""
        info = get_hardware_info_dict()
        self.assertEqual(info["version"], "0.2.0")
        self.assertIsInstance(info["model_cached"], bool)
        self.assertIn(info["active_device"], ["cpu", "cuda", "auto"])
        self.assertIn("details", info)

    def test_root_and_api_endpoints(self):
        """Verify root endpoint serves frontend HTML when dist is present, and /api serves JSON."""
        # /api always returns JSON info
        api_resp = self.client.get("/api")
        self.assertEqual(api_resp.status_code, 200)
        api_data = api_resp.json()
        self.assertEqual(api_data["name"], "Ezy-Clipper API")
        self.assertEqual(api_data["version"], "0.2.0")
        self.assertEqual(api_data["status"], "online")

        # / serves HTML if frontend/dist/index.html is built
        dist_index = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist" / "index.html"
        root_resp = self.client.get("/")
        self.assertEqual(root_resp.status_code, 200)
        if dist_index.is_file():
            self.assertIn("text/html", root_resp.headers.get("content-type", ""))
        else:
            self.assertEqual(root_resp.json()["name"], "Ezy-Clipper API")

    def test_powershell_scripts_exist_and_untainted(self):
        """Ensure start-ezy-clipper.ps1 and stop-ezy-clipper.ps1 exist in repo root with proper safety checks."""
        repo_root = Path(__file__).resolve().parent.parent.parent
        start_script = repo_root / "start-ezy-clipper.ps1"
        stop_script = repo_root / "stop-ezy-clipper.ps1"
        legacy_start = repo_root / "start-clipper.ps1"
        legacy_stop = repo_root / "stop-clipper.ps1"

        self.assertTrue(start_script.is_file(), "start-ezy-clipper.ps1 must exist")
        self.assertTrue(stop_script.is_file(), "stop-ezy-clipper.ps1 must exist")
        self.assertTrue(legacy_start.is_file(), "legacy start-clipper.ps1 must exist")
        self.assertTrue(legacy_stop.is_file(), "legacy stop-clipper.ps1 must exist")

        start_content = start_script.read_text(encoding="utf-8")
        stop_content = stop_script.read_text(encoding="utf-8")

        # Verify diagnostic checks in start-ezy-clipper.ps1
        self.assertIn("CheckOnly", start_content)
        self.assertIn("ffmpeg", start_content)
        self.assertIn("faster-whisper", start_content)
        self.assertIn("get_hardware_info_dict", start_content)

        # Verify process safety in stop-ezy-clipper.ps1
        self.assertIn("Get-CimInstance", stop_content)
        self.assertIn("CommandLine", stop_content)
        self.assertIn("Force", stop_content)


if __name__ == "__main__":
    unittest.main()
