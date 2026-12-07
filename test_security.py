"""Regression tests for encrypted sessions and content-free diagnostics."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jan_chat
import jan_gui
import panda_secure as secure


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.secret = "PRIVATE quote + example@example.com"
        self.password = "synthetic test password"
        self.transcript = [{"role": "user", "text": self.secret}]

    def test_encryption_integrity_and_fresh_randomness(self):
        path = secure.save_chat(self.folder, "test", self.transcript, self.password)
        first = path.read_bytes()
        self.assertNotIn(self.secret.encode(), first)
        self.assertNotIn(self.password.encode(), first)
        self.assertEqual(secure.load_chat(self.folder, "test", self.password), self.transcript)
        secure.save_chat(self.folder, "test", self.transcript, self.password)
        self.assertNotEqual(path.read_bytes(), first)
        with self.assertRaises(secure.InvalidChat):
            secure.load_chat(self.folder, "test", "another password")
        obj = json.loads(path.read_text())
        obj["ciphertext"] = ("A" if obj["ciphertext"][0] != "A" else "B") + obj["ciphertext"][1:]
        path.write_text(json.dumps(obj))
        with self.assertRaises(secure.InvalidChat):
            secure.load_chat(self.folder, "test", self.password)

    def test_invalid_schema_and_password(self):
        path = secure.save_chat(self.folder, "test", self.transcript, self.password)
        with self.assertRaises(ValueError):
            secure.save_chat(self.folder, "test", self.transcript, "short")
        self.assertEqual(secure.load_chat(self.folder, "test", self.password), self.transcript)
        obj = json.loads(path.read_text())
        obj["version"] = 999
        path.write_text(json.dumps(obj))
        with self.assertRaises(secure.InvalidChat):
            secure.load_chat(self.folder, "test", self.password)

    def test_legacy_and_encrypted_names_remain_separate(self):
        legacy = jan_chat._save_transcript("same", self.transcript, directory=self.folder)
        old = Path(legacy).read_bytes()
        secure.save_chat(self.folder, "same", self.transcript, self.password)
        self.assertEqual(Path(legacy).read_bytes(), old)
        self.assertEqual(jan_chat._load_transcript("same", directory=self.folder), self.transcript)
        self.assertEqual(secure.list_chats(self.folder), [("same", "encrypted"), ("same", "legacy JSON")])

    def test_audit_filters_all_untrusted_fields(self):
        audit = self.folder / "audit.jsonl"
        with patch.object(jan_chat, "AUDIT_PATH", str(audit)):
            with patch.dict(os.environ, {"PANDA_AUDIT": "1"}):
                jan_chat._audit("tool_call", tool="find_quotes", arguments=self.secret, turn_id=self.secret)
                jan_chat._audit("quote_check", missing=1, samples=[self.secret])
                jan_chat._audit("tool_result", tool=self.secret, is_error=True)
                jan_chat._audit(self.secret, text=self.secret)
        text = audit.read_text()
        self.assertNotIn(self.secret, text)
        events = [json.loads(line) for line in text.splitlines()]
        self.assertEqual(len(events), 3)
        self.assertEqual(events[0]["tool"], "find_quotes")
        self.assertEqual(events[-1]["tool"], "other")

    def test_debug_accepts_only_safe_event_and_length(self):
        app = jan_gui.AnalystApp.__new__(jan_gui.AnalystApp)
        app._stream_debug_path = str(self.folder / "debug.log")
        Path(app._stream_debug_path).touch()
        app._debug_stream("DELTA", len(self.secret))
        app._debug_stream(self.secret)
        app._debug_stream("FINAL", self.secret)
        text = Path(app._stream_debug_path).read_text()
        self.assertEqual(text, f"DELTA len={len(self.secret)}\n")
        self.assertNotIn(self.secret, text)


if __name__ == "__main__":
    unittest.main()
