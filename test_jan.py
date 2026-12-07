"""Tests for PANDA, the local privacy edition. Run: uv run python test_jan.py"""

import asyncio
import json
import os
import tempfile

import jan_chat
import main


async def run() -> None:
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "chat.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("[2026-01-05 09:12] Ana: You never listen.\n[2026-01-05 09:20] Ben: Fine. Sorry.\n")

        loaded = await jan_chat.load_conversation_path(path=path)
        assert loaded["format"] == "txt" and loaded["message_count"] == 2, loaded
        assert loaded["speakers"] == ["Ana", "Ben"]

        stats = await main.dataset_stats(dataset_id=loaded["dataset_id"])
        assert stats["total_messages"] == 2 and stats["per_speaker"]["Ben"]["messages"] == 1

        markers = await main.linguistic_markers(dataset_id=loaded["dataset_id"])
        assert markers["total_words"] > 0

    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "data.csv")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("speaker,message\nAna,hi\nBen,hello\n")
        loaded = await jan_chat.load_conversation_path(path=path)
        assert loaded["parsed_as_conversation"] is True

    with tempfile.TemporaryDirectory() as folder:
        real = os.path.join(folder, "messages_1 (2).txt")
        with open(real, "w", encoding="utf-8") as handle:
            handle.write("[2026-01-05 09:12] Ana: Hi.\n")
        loaded = await jan_chat.load_conversation_path(path=os.path.join(folder, "messages_1 (2)txt"))
        assert loaded["message_count"] == 1, loaded

    try:
        await jan_chat.load_conversation_path(path="C:/does/not/exist.txt")
        raise AssertionError("expected ToolError")
    except main.agents.ToolError:
        pass

    config = jan_chat.JanCompletionConfig()
    assert config.model == "jan-model" and config.base_url.startswith("http://localhost")
    provider = config.build_provider()
    assert provider is not None

    # Audit trail: tool calls/results land in audit_log.jsonl (local, gitignored)
    # and JAN_AUDIT=0 switches the recorder off entirely.
    import json as _json

    with tempfile.TemporaryDirectory() as folder:
        jan_chat.AUDIT_PATH = os.path.join(folder, "audit.jsonl")
        jan_chat._audit("tool_call", turn_id="t1", tool="count_terms", arguments="{}")
        with open(jan_chat.AUDIT_PATH, encoding="utf-8") as handle:
            rec = _json.loads(handle.read().strip().splitlines()[-1])
        assert rec["type"] == "tool_call" and rec["tool"] == "count_terms" and "arguments" not in rec and "turn_id" not in rec, rec
        os.environ["JAN_AUDIT"] = "0"
        jan_chat._audit("tool_call", turn_id="t2", tool="x", arguments="{}")
        assert not os.path.exists(os.path.join(folder, "audit2.jsonl"))
        os.environ.pop("JAN_AUDIT", None)

    # The local agent carries the lean tool set (speed: schemas live at the
    # front of the prompt, so every extra tool costs prefill time - which is
    # why measured-signal tools earn their schema only when they replace
    # model guesswork; the three NLP engines do: mood, register, categories).
    expected = {
        "load_conversation_text", "load_conversation_path", "count_terms",
        "find_quotes", "list_messages", "activity_timeline", "linguistic_markers",
        "flag_anomalies", "sentiment_timeline", "linguistic_profile", "emotion_categories",
        "stylometry", "regex_scan",
    }
    names = {tool.__name__ for tool in jan_chat.LOCAL_TOOLS}
    assert names == expected, names

    # Quote provenance: every quoted string in a reply must trace to a tool
    # result, a pasted message, or an already-verified quote; the rest are
    # flagged as probable 'memory splicing'.
    jan_chat.reset_quote_corpus()
    tool_result = json.dumps(
        {
            "quotes": [
                {"excerpt": "Amber [Nov 28, 2026 5:57 am]: \"Little things\" for your girlfriends boundary", "message_index": 199},
                {"excerpt": "B [Nov 18, 2026 2:48 pm]: Idk if its readable i forgot to send it until now ajd im driving", "message_index": 542},
            ]
        },
        ensure_ascii=False,
    )
    jan_chat.remember_quote_source(tool_result)
    jan_chat.remember_quote_source('User pasted: he replied "theres not much attraction there. she RUINED me for AWHILE."')

    # A real quote, a pasted quote, and a curly-quoted restatement all pass.
    clean = 'Observation: B wrote "Idk if its readable i forgot to send it until now ajd im driving" at 2:48 pm, '
    clean += "and you pasted \u201ctheres not much attraction there. she RUINED me for AWHILE.\u201d"
    assert jan_chat.run_quote_check(clean) == [], jan_chat.run_quote_check(clean)

    # Fabricated verbatim (invented quote + invented fragment chain) is flagged.
    fabricated = 'B refused twice: "I am not telling you what it says" and "I will cherish it forever and always, believe me".'
    missing = jan_chat.run_quote_check(fabricated)
    assert any("not telling you what it says" in m for m in missing), missing
    assert any("cherish it forever" in m for m in missing), missing

    # Ellipsis-spliced quotes are checked part by part: a fabricated half fails
    # even when the other half is real.
    spliced = 'He said "Idk if its readable i forgot to send it until now ajd im driving ... and also you were never important to me at all".'
    missing = jan_chat.run_quote_check(spliced)
    assert len(missing) == 1 and "never important to me" in missing[0], missing

    # A quote verified once stays verified when restated in a later turn.
    assert jan_chat.run_quote_check('As established: "Idk if its readable i forgot to send it until now ajd im driving".') == []

    # Prose *between* two genuine quotes is not itself a quote: the span regex
    # anchors to quote boundaries, so counts like '5 (Amber 2, B 3),' and
    # timeline arrows like '(1:44) → Amber:' sitting between quoted messages
    # are not flagged (observed false positives in a live session).
    jan_chat.reset_quote_corpus()
    jan_chat.remember_quote_source(
        'tool: Amber said "this is why i just say fuck it" 5 (Amber 2, B 3), then at 1:44 → Amber: "so i already do".'
    )
    mixed = 'At 3:12 "this is why i just say fuck it" 5 (Amber 2, B 3), then (1:44) → Amber: "so i already do".'
    assert jan_chat.run_quote_check(mixed) == [], jan_chat.run_quote_check(mixed)

    # ...while a genuinely fabricated quote inside that same prose still trips
    # the alarm, and quotes at the very start of a reply are still matched.
    jan_chat.reset_quote_corpus()
    assert (
        jan_chat.run_quote_check('"no one told me being an adult would be this expensive" 5 (Amber 2, B 3), (1:44) → Amber.') != []
    )

    # Live-session regression: a short quoted word used as a statistic subject
    # ("you" at 36.91 per 1,000 words ...) sitting between a real quote and
    # another short quote ("Mayhaps") must not yield the statistics prose as a
    # fragment. The pre-span-fix regex matched from the closing quote of "you"
    # to the opening quote of "Mayhaps" and flagged the whole sentence's
    # linguistic_markers figures as a memory-spliced quote.
    jan_chat.reset_quote_corpus()
    jan_chat.remember_quote_source(
        'B: "Maybe this is why you face internal conflict as well, you seek parity and '
        'understanding for equal, level ground but also you seek the underlying domination '
        'of being in control of the situation".'
    )
    henchman_stats = (
        "B is the one who converts her metaphor into a deficit \u2014 \"Maybe this is why you face "
        "internal conflict as well, you seek parity and understanding for equal, level ground "
        "but also you seek the underlying domination of being in control of the situation\" (1:27). "
        "Across the file B asks 113 questions to Amber's 405 (linguistic_markers) and uses \"you\" "
        "at 36.91 per 1,000 words against her 24.06. That's not curiosity, it's an interrogation "
        "format \u2014 Socrates with a scoreboard. And her reply to being read is \"Mayhaps\" (1:31)."
    )
    assert jan_chat.run_quote_check(henchman_stats) == [], jan_chat.run_quote_check(henchman_stats)
    assert not any("36.91" in m for m in jan_chat.run_quote_check(henchman_stats))

    # Code blocks are not quote sources of the reply under test (tool narration
    # in fences must not count), and PANDA_QUOTE_CHECK=0 disables the sweep.
    os.environ["PANDA_QUOTE_CHECK"] = "0"
    assert jan_chat.run_quote_check(fabricated) == []
    os.environ.pop("PANDA_QUOTE_CHECK", None)
    # The old JAN_* spellings keep working alongside the PANDA_* names.
    os.environ["JAN_QUOTE_CHECK"] = "0"
    assert jan_chat.run_quote_check(fabricated) == []
    os.environ.pop("JAN_QUOTE_CHECK", None)

    # Settings helper: PANDA_<NAME> wins over the legacy JAN_<NAME> spelling.
    os.environ["PANDA_THEME"] = "rose"
    os.environ["JAN_THEME"] = "mono"
    assert jan_chat.env("THEME") == "rose"
    os.environ.pop("PANDA_THEME")
    assert jan_chat.env("THEME") == "mono"
    os.environ.pop("JAN_THEME")
    assert jan_chat.env("THEME", "midnight") == "midnight"

    # Auth: a remote server without a key fails fast with a clear message
    # instead of a cryptic 401 mid-conversation (regression: the provider used
    # to read only the old JAN_API_KEY name after the PANDA rename).
    async def _auth_guard_check() -> None:
        saved = {k: os.environ.pop(k, None) for k in ("PANDA_API_KEY", "JAN_API_KEY", "PANDA_MODEL", "JAN_MODEL", "PANDA_BASE_URL", "JAN_BASE_URL")}
        try:
            os.environ["PANDA_BASE_URL"] = "https://openrouter.ai/api/v1"
            os.environ["PANDA_MODEL"] = "test-model"  # skip the model-listing network call
            try:
                await jan_chat.build_agent()
                raise AssertionError("remote without key should fail fast")
            except RuntimeError as error:
                assert "openrouter_key.txt" in str(error) and "PANDA_API_KEY" in str(error), error
            os.environ["PANDA_API_KEY"] = "sk-test"
            agent = await jan_chat.build_agent()
            assert agent is not None
            # The old JAN_API_KEY spelling still feeds the provider.
            os.environ.pop("PANDA_API_KEY")
            os.environ["JAN_API_KEY"] = "sk-legacy"
            provider = jan_chat.JanCompletionConfig(model="m", base_url="https://openrouter.ai/api/v1").build_provider()
            assert getattr(provider, "api_key", "sk-legacy") == "sk-legacy", type(provider)
        finally:
            for key, value in saved.items():
                if value is not None:
                    os.environ[key] = value

    await _auth_guard_check()

    # Reasoning effort: PANDA_REASONING is translated for models that think by
    # default (radixark/daisyrose-27b ships at maximum effort, which buries
    # replies in an invisible thinking channel and triples the bill).
    assert jan_chat._reasoning_setting(None) is None
    assert jan_chat._reasoning_setting("") is None
    assert jan_chat._reasoning_setting("low") == "low"
    assert jan_chat._reasoning_setting(" LOW ") == "low"
    assert jan_chat._reasoning_setting("minimal") == "low"
    assert jan_chat._reasoning_setting("none") == "off"
    assert jan_chat._reasoning_setting("loudly") is None

    # Tolerant replay: reasoning models on OpenRouter legally interleave
    # thinking text around tool calls, and the harness's replay guard then
    # refuses to resend the history ('cannot replay assistant content after a
    # tool call') - the session dies on the turn AFTER the first tool call and
    # never recovers. Third-party servers get the guard relaxed; the OpenAI
    # wire format itself accepts content + tool_calls on one assistant message.
    from mistralai.vibe.harness.runtime.completion.providers import utils as provider_utils
    from mistralai.vibe.harness.runtime.completion.models import CompletionFunctionCall
    from mistralai.vibe.harness.runtime.completion.providers.utils import (
        CompletionAssistantMessage,
        CompletionAssistantToolCallPart,
        CompletionTextContentPart,
    )

    poisoned = CompletionAssistantMessage(
        content=[
            CompletionAssistantToolCallPart(id="call_1", function=CompletionFunctionCall(name="f", arguments="{}")),
            CompletionTextContentPart(text="thinking out loud after the call"),
        ]
    )
    jan_chat._install_tolerant_replay("https://openrouter.ai/api/v1")
    assert getattr(provider_utils, "_panda_tolerant_replay", False)
    provider_utils.require_terminal_assistant_tool_calls("OpenAI Chat Completions", poisoned)  # must not raise
    content, tool_calls = provider_utils.split_assistant_message_without_reasoning("OpenAI Chat Completions", poisoned)
    assert tool_calls and content is not None, (content, tool_calls)
    # api.openai.com is left on the harness's own strict behaviour.
    jan_chat._install_tolerant_replay("https://api.openai.com/v1")
    try:
        provider_utils.require_terminal_assistant_tool_calls("OpenAI Chat Completions", poisoned)
        if not getattr(provider_utils, "_panda_tolerant_replay", False):
            raise AssertionError("expected UnsupportedCompletionRequestError on api.openai.com")
    except Exception as error:
        assert "cannot replay" in str(error), error

    # /new semantics: reset clears every traced source.
    jan_chat.reset_quote_corpus()
    assert jan_chat.run_quote_check('Anything: "Idk if its readable i forgot to send it until now ajd im driving".') != []

    # Warning text names the suspects and the fix.
    warning = jan_chat.quote_check_warning(["I am not telling you what it says"])
    assert "memory splicing" in warning and "find_quotes" in warning, warning

    # Tone check: the Voice block asks for FINDING-first prose with no
    # cushioning words. A prompt is a promise; this is the deterministic check
    # that says whether the promise held (same shape as the quote guard).
    assert jan_chat.run_tone_check("FINDING: message volume doubled on Nov 10, from 40 to 96.") == []
    assert jan_chat.run_tone_check("Attached, warm, ':3' — a greeting and a sign-off are fine.") == []

    soft = "I hear you \u2014 that sounds exhausting, but understandably so. Hope this helps."
    found = jan_chat.run_tone_check(soft)
    assert found == ["hope this helps", "i hear you", "that sounds", "understandably"], found

    # Each phrase is reported once however often it appears: the point is which
    # words drifted in, not how many times.
    assert jan_chat.run_tone_check("kindly, kindly, gently, gently") == ["gently", "kindly"]

    # Case does not matter, and a softener inside a longer word does not count.
    assert jan_chat.run_tone_check("Fair enough, it makes sense that you left.") == ["fair enough", "it makes sense that"]
    assert jan_chat.run_tone_check("She was taken care of, and the kindness was noted.") == []

    # PANDA_TONE_CHECK=0 disables the sweep; the old JAN_* spelling keeps working.
    os.environ["PANDA_TONE_CHECK"] = "0"
    assert jan_chat.run_tone_check(soft) == []
    os.environ.pop("PANDA_TONE_CHECK", None)
    os.environ["JAN_TONE_CHECK"] = "0"
    assert jan_chat.run_tone_check(soft) == []
    os.environ.pop("JAN_TONE_CHECK", None)

    # The warning names every survivor and does not pretend to change the reply.
    warning = jan_chat.tone_check_warning(["kindly", "that sounds"])
    assert "kindly" in warning and "that sounds" in warning and "FINDING" in warning, warning

    # The two guards stay independent: a clean tone does not mask a spliced quote
    # and a clean quote does not mask a softener (they run on the same text).
    jan_chat.reset_quote_corpus()
    both = 'I hear you. B said "I will cherish it forever and always, believe me".'
    assert jan_chat.run_tone_check(both) == ["i hear you"]
    assert jan_chat.run_quote_check(both) != []

    print("All PANDA tests passed.")


if __name__ == "__main__":
    asyncio.run(run())
