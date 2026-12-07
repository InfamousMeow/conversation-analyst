from datetime import datetime
import unittest
from unittest.mock import AsyncMock

from panda_evidence import retrieval_hits
from panda_retrieval import Document, rank
from panda_workflow import AnalysisPlan, WorkflowStopped, run_analysis


class RetrievalTests(unittest.TestCase):
    def test_concept_and_exact_phrase_are_ranked(self):
        docs = [(1, Document("I want to make it official this weekend.", "Kai")),
                (2, Document("This weekend I picked up the groceries.", "Amber")),
                (3, Document("Do you need some space right now?", "Kai"))]
        hits = rank(docs, "start of our relationship")
        self.assertEqual(hits[0].index, 1)
        self.assertIn("related concept", hits[0].reasons)
        self.assertEqual(rank(docs, 'Kai "picked up the groceries"')[0].index, 2)

    def test_excludes_other_pages_and_unusable_rows(self):
        rows = [{"speaker": "Kai", "text": "Can we reschedule?"},
                {"speaker": "Amber", "text": "[media omitted]"},
                {"speaker": "Amber", "text": "Let's postpone the trip."}]
        hits = retrieval_hits(rows, "reschedule", candidates=[1, 2])
        self.assertEqual([hit.index for hit in hits], [2])


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_after_draft_prevents_review_and_result(self):
        calls = []
        stopped = False

        async def model(role, question):
            nonlocal stopped
            calls.append(role)
            stopped = True
            return '{"status":"insufficient","findings":[],"reason":"No clear answer."}'

        rows = [{"speaker": "Kai", "text": "Can we talk?", "timestamp": "2026-01-01T10:00:00"}]
        record = {"title": "Sample", "format": "txt", "messages": rows}
        with self.assertRaises(WorkflowStopped):
            await run_analysis(AnalysisPlan("sample", "Talk"), record, datetime.fromisoformat,
                               events=lambda: (), measure=lambda *a: None, call_model=model,
                               progress=lambda msg: None, stopped=lambda: stopped)
        self.assertEqual(calls, ["draft"])

    async def test_missing_sources_never_call_model(self):
        model = AsyncMock()
        result = await run_analysis(AnalysisPlan("sample", "Talk"), {"title": "Empty", "messages": []},
                                    datetime.fromisoformat, events=lambda: (), measure=lambda *a: None,
                                    call_model=model, progress=lambda msg: None, stopped=lambda: False)
        self.assertFalse(result["findings"])
        model.assert_not_called()

    def test_research_requires_explicit_stage(self):
        with self.assertRaisesRegex(ValueError, "explicit"):
            AnalysisPlan("sample", "Talk", research=({"title": "Article"},))
