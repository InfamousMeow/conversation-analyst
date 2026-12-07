"""Sentence evidence, independent review and layered analysis regression tests."""

import asyncio
import json
from queue import Queue
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import jan_chat
import main
import panda_evidence as evidence
from panda_analysis_ui import EvidenceWorkspace
from panda_workspace import Workspace
from test_evidence import RECORD, answer


QUESTION = "What did Ada know?"
ASSESSMENT = {"finding": 1, "verdict": "accept", "support": ["M1.S1", "M3.S1"], "challenges": ["M2.S1"],
              "scope_ok": True, "alternatives_considered": True, "missing_context_acknowledged": True}


def draft_answer(**changes):
    return answer(**({"classification": "inferred", "support": ["M1.S1", "M3.S1"], "challenges": []} | changes))


class AnalysisTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.packet = evidence.build_packet("fixture", RECORD, main._parse_ts, QUESTION, sentence_level=True)
        self.draft = evidence.validate(draft_answer(), self.packet)
        self.sources = evidence.build_review_packet(QUESTION, self.packet, self.draft,
                                                    RECORD, main._parse_ts, mode="review")

    def test_exact_sentence_and_classifications_are_rendered(self):
        entry = self.packet["entries"]["M1.S1"]
        self.assertEqual(RECORD["messages"][0]["text"][entry["start"]:entry["end"]], entry["excerpt"])
        result = evidence.verify_review(json.dumps({"decisions": [ASSESSMENT]}), self.draft, self.sources)
        text = evidence.render(result)
        for required in ("Directly stated (source text)", "Inferred", "Alternative interpretation",
                         "Unknown (missing context)", "Challenges: [M2.S1]"):
            self.assertIn(required, text)
        measured = draft_answer(classification="observable", support=["S1"], interpretation="", alternative="",
                                missing="", distinguish="")
        self.assertIn("Observable:", evidence.render(evidence.validate(measured, self.packet)))

    def test_review_withholds_and_cannot_add_support(self):
        for changes in ({"verdict": "withhold"}, {"scope_ok": False}, {"alternatives_considered": False},
                        {"missing_context_acknowledged": False}, {"support": ["M3.S1"]}):
            decision = ASSESSMENT | changes
            result = evidence.verify_review(json.dumps({"decisions": [decision]}), self.draft, self.sources)
            self.assertFalse(result["findings"])
            self.assertIn("Insufficient evidence", evidence.render(result))
        for decision in (ASSESSMENT | {"support": ["M404.S1"]}, ASSESSMENT | {"scope_ok": "yes"}):
            with self.assertRaises(evidence.Rejected):
                evidence.verify_review(json.dumps({"decisions": [decision]}), self.draft, self.sources)
        with self.assertRaises(evidence.Rejected):
            evidence.verify_review('{"decisions":[]}', self.draft, self.sources)

    def test_no_inference_with_only_stats_or_message_level_citation(self):
        for refs in (["S1"], ["M1"], ["M1.S9"]):
            with self.assertRaises(evidence.Rejected):
                evidence.validate(draft_answer(support=refs), self.packet)

    def test_layers_are_complete_and_linked(self):
        packet = evidence.build_packet("fixture", RECORD, main._parse_ts, QUESTION,
                                       sentence_level=True, mode="intent")
        intent = {"focus": "M1.S1", "surface": "The wording denies awareness of the meeting.",
                  "possible_motive": "Ada may be distinguishing awareness from receipt.",
                  "conversational_function": "The statement could narrow the question.",
                  "misunderstanding": "Awareness may have different meanings for each speaker.",
                  "sender": "Ada may consider practical awareness different from an invitation.",
                  "recipient": "Ben may expect receipt of an invitation to be sufficient.",
                  "interaction": "Different meanings could prevent agreement.",
                  "material_context": "The speakers' definitions of awareness are missing."}
        valid = evidence.validate(draft_answer(intent=intent), packet)
        src = evidence.build_review_packet(QUESTION, packet, valid, RECORD, main._parse_ts, mode="review")
        final = evidence.verify_review(json.dumps({"decisions": [ASSESSMENT]}), valid, src)
        for label in ("Surface intent", "Possible underlying intent", "Conversational intent",
                      "Potential misunderstanding", "Plausible sender perspective", "Plausible recipient perspective",
                      "Interaction perspective", "Missing-context perspective", "Known context", "Contradictory context"):
            self.assertIn(label, evidence.render(final))
        for broken in (intent | {"focus": "M2.S1"}, {k: v for k, v in intent.items() if k != "material_context"}):
            with self.assertRaises(evidence.Rejected):
                evidence.validate(draft_answer(intent=broken), packet)

    async def test_no_unreviewed_publication_and_tool_free_sessions(self):
        harness = EvidenceWorkspace()
        harness._init_evidence()
        harness._active_record = lambda: RECORD
        harness._events = lambda: []
        harness.q = Queue()
        harness.dataset = {"dataset_id": "fixture"}
        harness.session = SimpleNamespace(id="primary")
        harness.agent = SimpleNamespace(model="fake", completion=None)
        harness._stop_requested = False
        sessions = [SimpleNamespace(cancel=AsyncMock()), SimpleNamespace(cancel=AsyncMock())]
        draft = SimpleNamespace(text=draft_answer())
        result = SimpleNamespace(text=json.dumps({"decisions": [ASSESSMENT | {"scope_ok": False}]}))

        async def attempt(message, session, **kwargs):
            self.assertFalse(any(event[0] == "evidence_reply" for event in harness.q.queue))
            return draft if session is sessions[0] else result

        harness._attempt = AsyncMock(side_effect=attempt)
        fake = SimpleNamespace(start_session=AsyncMock(side_effect=sessions))
        with (patch.object(jan_chat.agents, "Completed", SimpleNamespace),
              patch.object(jan_chat.agents, "Agent", return_value=fake) as agents):
            await harness._evidence_turn(QUESTION)
        self.assertEqual(harness._attempt.await_count, 2)
        self.assertEqual([call.kwargs["tools"] for call in agents.call_args_list], [[], []])
        replies = [event[1] for event in harness.q.queue if event[0] == "evidence_reply"]
        self.assertEqual(len(replies), 1)
        self.assertFalse(replies[0]["findings"])
        self.assertTrue(replies[0]["reviewed"])

    def test_remote_consent_decline_and_local_bypass(self):
        harness = Workspace()
        harness.root = object()
        harness._cloud_source_approved = False
        with (patch.object(jan_chat, "env", return_value="https://openrouter.ai/api/v1"),
              patch("panda_workspace.messagebox.askyesno", side_effect=[False, True]) as ask):
            self.assertFalse(harness._allow_model_analysis())
            self.assertTrue(harness._allow_model_analysis())
            self.assertTrue(harness._allow_model_analysis())
            self.assertEqual(ask.call_count, 2)
        harness._cloud_source_approved = False
        with (patch.object(jan_chat, "env", return_value="http://localhost:11434/v1"),
              patch("panda_workspace.messagebox.askyesno") as ask):
            self.assertTrue(harness._allow_model_analysis())
            ask.assert_not_called()

    async def test_range_is_enforced_on_draft_retry_and_review(self):
        record = {**RECORD, "title": "Export", "source_files": ["message_15.html", "message_14.html", "message_13.html"],
                  "messages": [
                      {"speaker": "Ada", "timestamp": "2026-01-01 08:59", "text": "EXCLUDED TEXT", "source_file": "message_15.html"},
                      *[dict(row, source_file="message_14.html" if i < 2 else "message_13.html")
                        for i,row in enumerate(RECORD["messages"][:3])]]}
        harness = EvidenceWorkspace()
        harness._init_evidence()
        harness._active_record = lambda: record
        harness._events = lambda: []
        harness.q = Queue()
        harness.dataset = {"dataset_id": "fixture"}
        harness.session = SimpleNamespace(id="primary")
        harness.agent = SimpleNamespace(model="fake", completion=None)
        harness._stop_requested = False
        sessions = [SimpleNamespace(cancel=AsyncMock()), SimpleNamespace(cancel=AsyncMock())]
        refs = ["M2.S1", "M4.S1"]
        harness._attempt = AsyncMock(side_effect=[
            SimpleNamespace(text=draft_answer(support=refs, interpretation="In message_14 they disagree.")),
            SimpleNamespace(text=draft_answer(support=refs)),
            SimpleNamespace(text=json.dumps({"decisions": [ASSESSMENT | {"support": refs, "challenges": ["M3.S1"]}]}))
        ])
        fake = SimpleNamespace(start_session=AsyncMock(side_effect=sessions))
        with (patch.object(jan_chat.agents, "Completed", SimpleNamespace),
              patch.object(jan_chat.agents, "Agent", return_value=fake)):
            await harness._evidence_turn("What did Ada know from message_14 - message_13?")
        self.assertEqual(harness._attempt.await_count, 3)
        for call in harness._attempt.await_args_list:
            self.assertNotIn("EXCLUDED TEXT", call.args[0])
        self.assertIn("Your draft failed validation", harness._attempt.await_args_list[1].args[0])
        self.assertEqual([call.args[1] for call in harness._attempt.await_args_list], [sessions[0], sessions[0], sessions[1]])
        result = next(item[1] for item in harness.q.queue if item[0] == "evidence_reply")
        self.assertTrue(result["reviewed"])
        self.assertEqual(result["findings"][0]["support"], refs)
        self.assertIn("Files in scope: message_14.html, message_13.html", evidence.render(result))

    def test_local_host_detection_does_not_trust_substrings(self):
        self.assertTrue(jan_chat.provider_is_local("http://[::1]:1337/v1"))
        self.assertFalse(jan_chat.provider_is_local("https://localhost.example.com/"))
        self.assertFalse(jan_chat.provider_is_local("https://localhost@example.com/"))


if __name__ == "__main__":
    import unittest
    unittest.main()
