"""The desktop's fixed analysis workflow; the model only drafts and reviews."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal
import asyncio

import panda_batch
import panda_evidence as evidence

Role = Literal["draft", "review"]
ModelCall = Callable[[Role, str], Awaitable[str | None]]


class WorkflowStopped(Exception):
    """Cancellation or a changed source invalidated the result."""


class ModelUnavailable(ValueError):
    """A model stage did not produce a completed reply."""


@dataclass(frozen=True)
class AnalysisPlan:
    dataset_id: str
    question: str
    mode: str = "analysis"
    prior: Mapping[str, Any] | None = None
    research: tuple[Mapping[str, str], ...] = ()

    def __post_init__(self):
        if self.mode not in evidence.MODES or not self.dataset_id or not self.question.strip():
            raise ValueError("Choose a valid analysis mode, source and question.")
        if self.research and self.mode != "research":
            raise ValueError("Research background requires explicit selection.")


async def run_analysis(plan: AnalysisPlan, record, parse, *, events, measure, call_model: ModelCall,
                       progress: Callable[[str], None], stopped: Callable[[], bool]):
    """Retrieve → draft → validate/repair → retrieve alternatives → review.

    Every capability is selected by the application. Model text is parsed as a
    finding or a verdict; it cannot dispatch filesystem or network operations.
    """
    def checkpoint():
        if stopped():
            raise WorkflowStopped()

    async def ask(role, message):
        checkpoint()
        text = await call_model(role, message)
        checkpoint()
        if not isinstance(text, str) or not text.strip():
            raise ModelUnavailable(
                "The model did not finish the evidence review. No findings were published."
                if role == "review" else "The model did not finish drafting. No findings were published.")
        return text

    checkpoint()
    scope = panda_batch.resolve_file_scope(plan.question, record) if panda_batch.RANGE.search(plan.question) else None
    progress("Retrieving local passages and measurements…")
    notes = events() if scope is None else ()
    report = await asyncio.to_thread(measure, record, notes) if scope is None else None
    checkpoint()
    packet = await asyncio.to_thread(
        evidence.build_packet, plan.dataset_id, record, parse, plan.question, mode=plan.mode,
        prior=plan.prior, research=plan.research, events=notes, report=report,
        sentence_level=True, file_scope=scope,
    )
    checkpoint()
    if not packet["usable"]:
        return {"dataset_id": plan.dataset_id, "mode": plan.mode, "findings": [], "sources": {},
                "reason": "No usable source messages were found in this selection. See Analysis → Data quality.",
                "question": plan.question, "file_scope": scope, "sentence_level": True}
    progress("Drafting findings from the retrieved sources…")
    message = evidence.prompt(plan.question, packet)
    repair = ""
    attempts = 0
    while True:
        try:
            result = evidence.validate(await ask("draft", repair or message), packet)
            break
        except evidence.Rejected as error:
            attempts += 1
            if attempts >= 3:
                raise
            progress("The draft format was invalid. Asking the model to fix it…")
            repair = (message + "\n\nYour draft failed validation: " + str(error)
                      + "\nReturn a corrected JSON object. Keep file names, dates, numbers, quotes and citation IDs "
                        "out of prose fields. Use support and challenges arrays for evidence IDs. "
                        "Every interpretation, alternative, missing and distinguish field must be one or two "
                        "short sentences, never empty, with no digits or quotation marks. "
                        'If the sources do not support a finding, use status "insufficient".')
    if result["findings"]:
        checkpoint()
        progress("Retrieving competing passages for a separate review…")
        sources = await asyncio.to_thread(
            evidence.build_review_packet, plan.question, packet, result, record, parse,
            mode="review", report=report, events=notes,
        )
        checkpoint()
        progress("Reviewing the draft against its evidence…")
        review = await ask("review", evidence.review_prompt(plan.question, result, sources))
        result = evidence.verify_review(review, result, sources)
    checkpoint()
    return {**result, "question": plan.question, "file_scope": scope}
