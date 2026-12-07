import asyncio
import json
import tempfile
import unittest
from pathlib import Path

import main
from panda_batch import anomaly_report, load_pages


class BatchTests(unittest.TestCase):
    def test_instagram_parts_and_local_range(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for page in (10, 12, 11):
                path = Path(folder) / f"message_{page}.html"
                rows = [{"sender_name":"Kai" if i % 2 else "Amber",
                         "timestamp_ms": 1767225600000 + (12-page)*86400000 + i*60000,
                         "content":"Repeated text" if i % 2 == 0 else f"Reply {i}"} for i in range(15)]
                path.write_text('<script type="application/json">'+json.dumps({"messages": list(reversed(rows))})+'</script>')
                paths.append(path)
            data = asyncio.run(load_pages("batch-test", paths))
        self.assertEqual(data["speakers"], ["Amber", "Kai"])
        self.assertEqual(data["message_count"], 45)
        record = main.STORE.pop(("batch-test", data["dataset_id"]))
        self.assertEqual(record["messages"][0]["source_file"], "message_12.html")
        self.assertIsNotNone(record["messages"][0].get("timestamp_iso"))
        report = anomaly_report("Find anomalies in message_11 to message_10", record)
        self.assertIn("2 file(s) · 30 messages", report)
        self.assertIn("Copy paste flood", report)
        self.assertIn("Off hours burst", report)
        self.assertNotIn("message_12", report)
        self.assertIn("does not contain", anomaly_report("Find anomalies in message_14 to message_10", record))

    def test_ordinary_text_pages(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder)/name for name in ("message_1.txt","message_2.txt")]
            for i,path in enumerate(paths):
                path.write_text(f"[2026-01-01 10:0{i}] Kai: Hi!\n[2026-01-01 10:1{i}] Amber: Hi.")
            data = asyncio.run(load_pages("batch-test", paths))
        self.assertEqual(data["message_count"], 4)
        record = main.STORE.pop(("batch-test", data["dataset_id"]))
        self.assertIn("Fewer than 10", anomaly_report("Find anomalies", record))
