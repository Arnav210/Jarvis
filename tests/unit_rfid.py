import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jarvis.rfid import tag_store


class RfidTagStoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.env = patch.dict(
            os.environ,
            {
                "JARVIS_RFID_TAGS_FILE": str(root / "rfid_tags.json"),
                "JARVIS_RFID_STATE_FILE": str(root / "rfid_state.json"),
            },
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tempdir.cleanup()

    def test_unregistered_tag_is_not_logged(self):
        result = tag_store.record_tap("999999999", event_id="evt-1")
        self.assertEqual(result["status"], "unregistered")
        status = tag_store.get_status()
        self.assertEqual(status["checked_in_count"], 0)
        self.assertIsNone(status["last_tap"])

    def test_register_and_toggle_enter_exit(self):
        tag_store.register_tag("123456789", "Arnav")
        first = tag_store.record_tap("123456789", occurred_at="2026-12-07T16:00:00.000Z", event_id="evt-1")
        self.assertEqual(first["status"], "accepted")
        self.assertFalse(first["duplicate"])
        self.assertEqual(first["event"]["type"], "enter")
        self.assertEqual(tag_store.get_status()["checked_in_count"], 1)

        second = tag_store.record_tap("123456789", occurred_at="2026-12-07T16:05:00.000Z", event_id="evt-2")
        self.assertEqual(second["status"], "accepted")
        self.assertEqual(second["event"]["type"], "exit")
        self.assertEqual(tag_store.get_status()["checked_in_count"], 0)

    def test_duplicate_event_id_does_not_double_toggle(self):
        tag_store.register_tag("123456789", "Arnav")
        tag_store.record_tap("123456789", event_id="evt-dup")
        retry = tag_store.record_tap("123456789", event_id="evt-dup")
        self.assertTrue(retry["duplicate"])
        self.assertEqual(retry["event"]["type"], "enter")
        self.assertEqual(tag_store.get_status()["checked_in_count"], 1)


if __name__ == "__main__":
    unittest.main()
