import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from jarvis.rfid import api_server


class RfidApiTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.env = patch.dict(
            os.environ,
            {
                "JARVIS_RFID_API_KEY": "test-rfid-key",
                "JARVIS_RFID_TAGS_FILE": str(root / "tags.json"),
                "JARVIS_RFID_STATE_FILE": str(root / "state.json"),
            },
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tempdir.cleanup()

    def test_routes_are_limited_to_authenticated_rfid_operations(self):
        self.assertEqual(
            {route.path for route in api_server.app.routes},
            {"/api/rfid/scan", "/api/rfid/status"},
        )

    def test_invalid_key_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            api_server.get_rfid_status("wrong-key")
        self.assertEqual(caught.exception.status_code, 401)

    def test_scan_and_status_use_the_private_store(self):
        api_server.tag_store.register_tag("123", "Test User")
        result = api_server.post_rfid_scan(
            api_server.RfidScanRequest(tag_uid="123", event_id="event-1"),
            "test-rfid-key",
        )
        self.assertEqual(result["event"]["type"], "enter")
        status = api_server.get_rfid_status("test-rfid-key")
        self.assertEqual(status["checked_in_count"], 1)

    def test_missing_server_key_is_unavailable(self):
        with patch.dict(os.environ, {"JARVIS_RFID_API_KEY": ""}):
            with self.assertRaises(HTTPException) as caught:
                api_server.get_rfid_status("test-rfid-key")
        self.assertEqual(caught.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
