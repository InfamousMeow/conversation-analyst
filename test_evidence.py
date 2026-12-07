"""Known-answer regression cases for dataset measurements and the evidence gate."""

import asyncio
import json
import unittest

import main
from mistralai import agents
from panda_analysis import analyse
from panda_evidence import Rejected, build_packet, render, validate
from panda_evaluate import CASES, score


def row(speaker, text, ts):
    return {"speaker": speaker, "text": text, "timestamp": ts}


ROWS = [
    row("Ada", "I was unaware of the meeting when it happened.", "2026-01-01 09:00"),
    row("Ben", "Did you receive the invitation?", "2026-01-01 09:05"),
    row("Ada", "I read the invitation before the meeting.", "2026-01-01 09:15"),
    row("Ben", "Yes, that clears up the schedule.", "2026-01-04 10:00"),
    row("Ben", "Yes, that clears up the schedule.", "2026-01-04 10:00"),
    row("Ada", "Sounds good to me.", "2026-01-05 10:00"),
    row("Ada", "I disagree with this plan.", "2026-01-08 10:00"),
    row("unknown", "[media attachment]", ""),
    row("Ben", "Look this up when you can.", "invalid"),
]
RECORD = {"format": "txt", "messages": ROWS, "parse_checks": {"unclear boundaries": 1}}


def answer(**changed):
    finding = {
        "support": ["M1", "M3"], "challenges": ["M2"], "background": [],
        "interpretation": "These statements may conflict about what Ada knew.",
        "alternative": "Ada may distinguish the invitation from details of the meeting.",
        "missing": "The meaning of being aware is not established.",
        "distinguish": "Check how Ada defined awareness in the surrounding messages.",
        "confidence": "tentative",
        **changed,
    }
    return json.dumps({"status": "ok", "reason": "", "findings": [finding]})


class Metrics(unittest.TestCase):
    def test_quality_and_speaker_metrics(self):
        report = analyse(RECORD, main._parse_ts)
        q = report["quality"]
        self.assertEqual(q["count"], 9)
        self.assertEqual(q["dated"], 7)
        self.assertEqual(q["possible_duplicates"], {"count": 1, "examples": [5]})
        self.assertEqual(q["missing_timestamps"]["examples"], [8])
        self.assertEqual(q["unparseable_timestamps"]["examples"], [9])
        self.assertEqual(q["unidentified_speakers"]["examples"], [8])
        self.assertEqual(q["incomplete_content"]["examples"], [8])
        self.assertEqual(q["parse_checks"]["unclear boundaries"], 1)
        self.assertEqual(report["profiles"]["Ada"]["messages"], 4)
        self.assertEqual(report["profiles"]["Ben"]["messages"], 4)
        self.assertEqual(report["profiles"]["Ada"]["response_minutes"]["median"], 10)
        self.assertEqual(report["profiles"]["Ben"]["response_minutes"]["median"], 5)
        self.assertEqual(report["profiles"]["Ada"]["initiations"], 2)
        self.assertEqual(report["profiles"]["Ben"]["initiations"], 1)
        self.assertAlmostEqual(report["profiles"]["Ben"]["initiation_share"], 1 / 3, places=4)

    def test_equal_periods_and_user_event_annotation(self):
        t = analyse(RECORD, main._parse_ts, [{"date": "2026-01-05", "label": "User annotation"}])["timeline"]
        self.assertEqual(t["windows"]["before"]["days"], 3)
        self.assertEqual(t["windows"]["after"]["days"], 3)
        self.assertEqual(t["windows"]["before"]["dated_messages"], 2)
        self.assertEqual(t["windows"]["after"]["dated_messages"], 1)
        event = t["events"][0]
        self.assertEqual(event["annotation"]["label"], "User annotation")
        self.assertEqual(event["comparison"]["before"]["to"], "2026-01-04")
        self.assertEqual(event["comparison"]["after"]["from"], "2026-01-06")
        self.assertEqual(event["comparison"]["before"]["days"], event["comparison"]["after"]["days"])
        self.assertEqual(t["day_type"]["weekends"]["days"], 2)

    def test_timezone_normalization_and_mixed_basis(self):
        rows = [row("A", "First.", "2026-01-01T09:00:00+02:00"),
                row("B", "Second.", "2026-01-01T07:10:00Z")]
        result = analyse({"messages": rows}, main._parse_ts)
        self.assertEqual(result["quality"]["coverage"], "UTC")
        self.assertEqual(result["profiles"]["B"]["response_minutes"]["median"], 10)
        rows[1]["timestamp"] = "2026-01-01 07:10"
        mixed = analyse({"messages": rows}, main._parse_ts)
        self.assertEqual(mixed["quality"]["coverage"], "mixed")
        self.assertIsNone(mixed["profiles"]["B"]["response_minutes"])
        self.assertIsNone(mixed["timeline"]["windows"])

    def test_loader_reports_rows_dropped_and_uses_existing_store(self):
        ctx = agents.ToolCallbackContext(agents.CallbackSession("quality-fixture", "turn"), tool_call_id="tool")
        result = asyncio.run(main.load_conversation_text(
            ctx, "chat.csv", "speaker,message,timestamp\nA,hello,2026-01-01 12:00\nB,,2026-01-01 12:01\n"))
        self.assertEqual(result["message_count"], 1)
        self.assertEqual(result["quality"]["parse_checks"]["rows without message text"], 1)
        self.assertEqual(main.STORE[(ctx.session.id, result["dataset_id"])]["messages"][0]["speaker"], "A")


class Gate(unittest.TestCase):
    def setUp(self):
        self.packet = build_packet("example", RECORD, main._parse_ts, "What did Ada know?")

    def test_app_renders_exact_quote_and_timestamp(self):
        text = render(validate(answer(), self.packet))
        self.assertIn("I was unaware of the meeting when it happened.", text)
        self.assertIn("Ada — 2026-01-01 09:00", text)
        self.assertIn("Challenges: [M2]", text)

    def test_fabricated_refs_and_model_written_measurements_rejected(self):
        for attempt in (
            answer(support=["M999"]), answer(support=["S999"]), answer(support=["M1", "R1"]),
            answer(interpretation="Ada sent 19 messages."),
            answer(interpretation="Ada sent nineteen messages."),
            answer(interpretation='Ada said "fabricated text".'),
            answer(interpretation="Ada is a liar."),
            answer(challenges=["M1"]), "An unsupported analysis.",
        ):
            with self.subTest(attempt=attempt), self.assertRaises(Rejected):
                validate(attempt, self.packet)

    def test_consistency_requires_same_speaker_and_chronology(self):
        packet = build_packet("example", RECORD, main._parse_ts, "What did Ada know?", mode="consistency")
        pair = {"earlier": "M1", "later": "M3", "category": "Direct contradiction"}
        finding = validate(answer(**pair), packet)["findings"][0]
        self.assertEqual(finding["category"], "Direct contradiction")
        for changes in ({"earlier": "M3", "later": "M1"},
                        {"later": "M2", "support": ["M1", "M2"], "challenges": []},
                        {"category": "Dishonesty"}):
            with self.assertRaises(Rejected):
                validate(answer(**(pair | changes)), packet)

    def test_insufficiency_and_research_separation(self):
        self.assertFalse(validate('{"status":"insufficient","reason":"Context is missing.","findings":[]}',
                                  self.packet)["findings"])
        source = {"title": "General source", "publisher": "MedlinePlus", "url": "https://medlineplus.gov/stress.html",
                  "excerpt": "General research excerpt."}
        packet = build_packet("example", RECORD, main._parse_ts, "What did Ada know?", mode="research", research=[source])
        self.assertIn("Research background only: [R1]", render(validate(answer(background=["R1"]), packet)))
        with self.assertRaises(Rejected):
            validate(answer(support=["R1"]), packet)

    def test_model_comparison_scores_wrong_category_and_missing_evidence(self):
        case = CASES[0]
        self.assertTrue(score(case, {"findings": [{"support": ["M1", "M3"], "category": "Direct contradiction"}]}))
        self.assertFalse(score(case, {"findings": [{"support": ["M1", "M3"], "category": "Ambiguous wording"}]}))
        self.assertFalse(score(case, {"findings": [{"support": ["M1"], "category": "Direct contradiction"}]}))
        self.assertFalse(score(case, {"findings": []}))
        self.assertTrue(score(CASES[2], {"findings": []}))

    def test_review_retrieves_fresh_packet_and_keeps_initial_hypothesis_separate(self):
        original = validate(answer(), self.packet)
        original["sources"]["M1"]["excerpt"] = "Edited cached source text"
        packet = build_packet("example", RECORD, main._parse_ts, "What did Ada know?", mode="review", prior=original)
        self.assertEqual(packet["entries"]["M1"]["excerpt"], RECORD["messages"][0]["text"])
        self.assertIn("Critical Review", render(validate(answer(), packet)))


if __name__ == "__main__":
    unittest.main()
