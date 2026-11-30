"""Smoke test of the agent turn loop with a scripted model (no API key needed).

The real agent uses the google_drive_mcp connector, which needs credentials even
for a local run, so the loop is exercised on a connector-free copy with the same
tools and instructions.
"""

import asyncio

from mistralai import agents

import main


async def run() -> None:
    loop_agent = agents.Agent(
        model="mistral-large-4",
        name="conversation-analyst-loop-check",
        instructions=main.INSTRUCTIONS,
        tools=[
            main.load_conversation_file,
            main.load_conversation_text,
            main.dataset_stats,
            main.count_terms,
            main.find_quotes,
            main.linguistic_markers,
            main.numeric_column_stats,
            main.crosstab,
        ],
    )
    test_agent = loop_agent.override(
        model=agents.testing.ScriptedModel(
            [
                agents.testing.call("load_conversation_text", title="chat.txt", content="Ana: You always do this.\nBen: Fine."),
                agents.testing.reply("2 messages from 2 speakers loaded."),
            ]
        )
    )
    state = await test_agent.run("I attached chat.txt, what's in it?")
    match state:
        case agents.Completed(text=text, tool_calls=calls):
            assert calls and calls[0].name == "client.load_conversation_text", calls
            print(f"OK: {text}")
        case other:
            raise AssertionError(f"unexpected outcome: {other}")


if __name__ == "__main__":
    asyncio.run(run())
