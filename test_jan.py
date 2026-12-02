"""Tests for the Jan privacy edition. Run: uv run python test_jan.py"""

import asyncio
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
        assert rec["type"] == "tool_call" and rec["tool"] == "count_terms" and rec["turn_id"] == "t1", rec
        os.environ["JAN_AUDIT"] = "0"
        jan_chat._audit("tool_call", turn_id="t2", tool="x", arguments="{}")
        assert not os.path.exists(os.path.join(folder, "audit2.jsonl"))
        os.environ.pop("JAN_AUDIT", None)

    # The local agent carries only the lean 8-tool set (speed: schemas live at
    # the front of the prompt, so every extra tool costs prefill time).
    expected = {
        "load_conversation_text", "load_conversation_path", "count_terms",
        "find_quotes", "list_messages", "activity_timeline", "linguistic_markers",
        "flag_anomalies",
    }
    names = {tool.__name__ for tool in jan_chat.LOCAL_TOOLS}
    assert names == expected, names

    print("All Jan-edition tests passed.")


if __name__ == "__main__":
    asyncio.run(run())
