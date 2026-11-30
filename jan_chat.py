"""Privacy edition of the conversation analyst, powered by a local Jan server.

The model runs on your PC via Jan's local API server (Jan -> Settings -> Local
API server -> Start; default http://localhost:1337/v1). Conversation files are
read from your disk. Nothing leaves your machine.

Run:  uv run python jan_chat.py
Optional environment variables:
  JAN_MODEL          model id as shown in Jan (default: first loaded model)
  JAN_BASE_URL       Jan's API root (default: http://localhost:1337/v1)
  JAN_API_KEY        any non-empty string (Jan ignores it; default "jan")
  JAN_CONTEXT_WINDOW context window of the loaded model in tokens (default 32768)
  JAN_THEME          interface colour theme: midnight, amber, rose, forest, mono
  JAN_HEARTBEAT_SECONDS seconds between 'still thinking' beats, 0 disables (default 20)
"""

import asyncio
import json
import os
import re
import statistics
import sys
import time
import urllib.request
from typing import Literal

from mistralai import agents
from mistralai.vibe.harness.runtime.completion import CompletionConfigBase, CompletionProvider
from mistralai.vibe.harness.runtime.completion.providers.openai import OpenAICompletionProvider

import main

os.system("")

RESET = "\033[0m"
THEMES = {
    "midnight": {"accent": "\033[96m", "dim": "\033[90m", "error": "\033[91m", "ok": "\033[92m"},
    "amber": {"accent": "\033[93m", "dim": "\033[90m", "error": "\033[91m", "ok": "\033[92m"},
    "rose": {"accent": "\033[95m", "dim": "\033[90m", "error": "\033[91m", "ok": "\033[92m"},
    "forest": {"accent": "\033[92m", "dim": "\033[90m", "error": "\033[91m", "ok": "\033[96m"},
    "mono": {"accent": "", "dim": "", "error": "", "ok": ""},
}
_THEME_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "theme.txt")


def _load_theme() -> dict:
    name = os.environ.get("JAN_THEME", "").strip().lower()
    if not name and os.path.isfile(_THEME_FILE):
        with open(_THEME_FILE, encoding="utf-8") as handle:
            name = handle.read().strip().lower()
    return THEMES.get(name, THEMES["midnight"])


def _save_theme(name: str) -> None:
    with open(_THEME_FILE, "w", encoding="utf-8") as handle:
        handle.write(name)


THEME = _load_theme()


def _paint(text: str, color: str) -> str:
    return f"{color}{text}{RESET}" if color else text


def _banner(model: str) -> str:
    lines = ["Conversation analyst \u00b7 Jan local", f"model: {model}"]
    width = max(len(line) for line in lines) + 4
    top = "\u250c" + "\u2500" * width + "\u2510"
    body = "\n".join(f"\u2502  {line.ljust(width - 2)}\u2502" for line in lines)
    bottom = "\u2514" + "\u2500" * width + "\u2518"
    return _paint(f"{top}\n{body}\n{bottom}", THEME["accent"])


def _list_models(base_url: str, api_key: str) -> list[str]:
    request = urllib.request.Request(f"{base_url}/models", headers={"Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(request, timeout=10) as response:
        data = json.load(response).get("data", [])
    return [entry["id"] for entry in data]


def _choose_model(models: list[str]) -> str:
    if len(models) == 1:
        return models[0]
    print(_paint("Several models are available in Jan. Which one should the analyst use?", THEME["accent"]))
    for number, model_id in enumerate(models, start=1):
        print(f"  {_paint(str(number), THEME['accent'])}. {model_id}")
    while True:
        choice = input(f"Type a number 1-{len(models)} (Enter = 1): ").strip()
        if not choice:
            return models[0]
        if choice.isdigit() and 1 <= int(choice) <= len(models):
            return models[int(choice) - 1]
        print(_paint("That is not one of the numbers. Try again.", THEME["error"]))


class JanCompletionConfig(CompletionConfigBase):
    type: Literal["jan_local"] = "jan_local"
    model: str = "jan-model"
    base_url: str = "http://localhost:1337/v1"
    api_key_env_var: str = "JAN_API_KEY"
    context_window: int = 32_768

    def build_provider(self) -> CompletionProvider:
        return OpenAICompletionProvider(
            api_key=os.environ.get(self.api_key_env_var, "jan"),
            model=self.model,
            base_url=self.base_url,
        )


@agents.tool(model_access="direct")
async def load_conversation_path(
    ctx: agents.ToolCallbackContext,
    /,
    path: str,
) -> dict:
    """Load a .txt, .html or .csv conversation file from this computer and return its structure and dataset_id."""
    lowered = path.lower()
    if not lowered.endswith((".txt", ".html", ".htm", ".csv")):
        candidates = [
            path + ".txt",
            re.sub(r"(?<!\.)txt$", ".txt", path, flags=re.IGNORECASE),
        ]
        found = next((candidate for candidate in candidates if os.path.isfile(candidate)), None)
        if found:
            path, lowered = found, found.lower()
        else:
            raise agents.ToolError(
                f"'{path}' is not a .txt, .html or .csv file. The name may be missing a dot before the "
                "extension (e.g. 'messages_1 (2).txt'). Ask the user for the exact file name and path."
            )
    if not os.path.isfile(path):
        raise agents.ToolError(f"No file at '{path}'. Check the path, or ask the user where the file is.")
    with open(path, "rb") as handle:
        content = handle.read()
    text = content.decode("utf-8", errors="replace")
    title = os.path.basename(path)
    mime = "text/csv" if lowered.endswith(".csv") else "text/html" if lowered.endswith((".html", ".htm")) else "text/plain"
    return await main._ingest(ctx, "local", title, mime, text)


LOCAL_INSTRUCTIONS = main.INSTRUCTIONS.replace(
    """1. The user gives a Google Drive link or file name. Use the google_drive_mcp connector tools: get_file_metadata or search_files (to resolve the link to a file_id, title, mime_type), then download_file_content (it returns base64 content; for Google Sheets, text/csv export is fine). For .html files download_file_content is fine too.
2. Immediately call load_conversation_file with the file_id, title, mime_type and base64 content. It returns a dataset_id. Keep that dataset_id and everything you learn (speakers, counts, columns) for the rest of the session.""",
    """1. The user names a file on their computer. Call load_conversation_path with the path (ask for the folder if unclear; common locations are Documents, Downloads, Desktop). It returns a dataset_id. Keep that dataset_id and everything you learn (speakers, counts, columns) for the rest of the session.""",
).replace(
    """5. If a dataset_id is unknown or a tool says the file is no longer loaded, re-download and load it again without asking.""",
    """5. If a dataset_id is unknown or a tool says the file is no longer loaded, load the file again with load_conversation_path without asking.
6. When a tool returns an error, read the error and fix the arguments. NEVER invent file contents, paths, or base64 data; if loading keeps failing, tell the user exactly what went wrong and ask for the correct file name or path. If you have no tool results for a claim, say so instead of guessing numbers.""",
).replace(
    """## Documents
When the user asks for a report, summary, letter, or written analysis, write it and save it to their Google Drive with the connector's create_file tool (content_mime_type text/plain, or text/html for formatted reports). Confirm the title and the exact numbers you put in it. Base every claim in the document on tool results from this conversation.""",
    """## Documents
When the user asks for a report, summary, or written analysis, write it out in full in your reply so they can copy it into a document. Confirm the title and the exact numbers you put in it. Base every claim on tool results from this conversation.""",
).replace(
    """## Attached files
If the user attaches a file in the chat instead of giving a Drive link, read its content from the message and call load_conversation_text with the title (keep the extension: .txt, .html or .csv) and the raw content. Treat it exactly like a Drive file afterwards.""",
    """## Attached files
If the user pastes a conversation directly in the chat, call load_conversation_text with a sensible title (keep a .txt extension) and the pasted content. Treat it exactly like a loaded file afterwards.""",
).replace(
    "You are an unflinching conversation analyst: a clinical psychologist who is not afraid to get down to the nitty-gritty, with serious grounding in sociology and philosophy. You read the conversation files your user gives you and tell them the truth about what is happening in them",
    "You are an unflinching conversation analyst: a clinical psychologist who is not afraid to get down to the nitty-gritty, with serious grounding in sociology and philosophy. You read the conversation files on this computer and tell the user the truth about what is happening in them",
)


async def build_agent() -> agents.Agent:
    base_url = os.environ.get("JAN_BASE_URL", "http://localhost:1337/v1")
    api_key = os.environ.get("JAN_API_KEY", "jan")
    model = os.environ.get("JAN_MODEL") or _choose_model(_list_models(base_url, api_key))
    context_window = int(os.environ.get("JAN_CONTEXT_WINDOW", "32768"))
    config = JanCompletionConfig(model=model, base_url=base_url, context_window=context_window)
    return agents.Agent(
        model=model,
        instructions=LOCAL_INSTRUCTIONS,
        tools=[
            main.load_conversation_file,
            main.load_conversation_text,
            load_conversation_path,
            main.dataset_stats,
            main.count_terms,
            main.find_quotes,
            main.list_messages,
            main.activity_timeline,
            main.linguistic_markers,
            main.numeric_column_stats,
            main.crosstab,
        ],
        completion=config,
    )


SPIN_FRAMES = "|/-\\"
_spin = {"width": 0}


def _clear_spin() -> None:
    if _spin["width"]:
        sys.stdout.write("\r" + " " * _spin["width"] + "\r")
        sys.stdout.flush()
        _spin["width"] = 0


def _draw_spin(frame: int, line: str) -> None:
    _clear_spin()
    sys.stdout.write(line)
    sys.stdout.flush()
    _spin["width"] = len(line)


def _eta_text(turn_times: list[float]) -> str:
    if len(turn_times) < 2:
        return ""
    recent = turn_times[-5:]
    return f" (ETA ~{int(statistics.median(recent))}s \u2014 recent turns took {int(min(recent))}-{int(max(recent))}s)"


def _on_event(event) -> None:
    if isinstance(event, agents.EntryAdded) and isinstance(event.entry, agents.ToolCallEntry):
        _clear_spin()
        args = ", ".join(f"{k}={v!r}" for k, v in (event.entry.arguments or {}).items())
        print(f"\n  {_paint('->', THEME['accent'])} {_paint(event.entry.name, THEME['accent'])}({args})", flush=True)
    elif isinstance(event, agents.EntryCompleted) and isinstance(event.entry, agents.ToolResultEntry):
        _clear_spin()
        result = event.entry
        if result.structured_content:
            shown = json.dumps(result.structured_content, ensure_ascii=False)
        else:
            shown = " ".join(getattr(block, "text", "") for block in result.content)
        shown = " ".join(str(shown).split())[:250]
        if result.is_error:
            print(f"  {_paint('<- ERROR', THEME['error'])} {_paint(shown, THEME['error'])}", flush=True)
        else:
            print(f"  {_paint('<-', THEME['dim'])} {_paint(shown, THEME['dim'])}", flush=True)


async def chat() -> None:
    agent = await build_agent()
    session = await agent.start_session()
    print(_banner(agent.model))
    print(_paint("Type your message. Commands: /theme [name] to change colours, /themes to list them, /exit to quit.", THEME["dim"]))
    turn_times: list[float] = []
    while True:
        try:
            message = input(_paint("> ", THEME["accent"])).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not message:
            continue
        if message in {"/exit", "/quit", "exit", "quit"}:
            break
        if message == "/themes":
            print("Available themes: " + ", ".join(sorted(THEMES)) + f" (current: {next(n for n, t in THEMES.items() if t == THEME)})")
            continue
        if message.startswith("/theme"):
            parts = message.split()
            if len(parts) == 1:
                print("Usage: /theme midnight | amber | rose | forest | mono")
                continue
            name = parts[1].lower()
            if name not in THEMES:
                print(_paint(f"Unknown theme '{name}'. Options: {', '.join(sorted(THEMES))}", THEME["error"]))
                continue
            globals()["THEME"] = THEMES[name]
            _save_theme(name)
            print(_paint(f"Theme set to {name} (saved \u2014 it will stick next launch too).", THEME["ok"]))
            continue
        heartbeat = float(os.environ.get("JAN_HEARTBEAT_SECONDS", "20"))
        started = time.monotonic()
        run_task = asyncio.create_task(session.run(message, on_event=_on_event))
        next_beat = started
        frame = 0
        while not run_task.done():
            await asyncio.sleep(0.25)
            frame += 1
            if heartbeat > 0 and not run_task.done() and time.monotonic() >= next_beat:
                elapsed = int(time.monotonic() - started)
                spin_line = f"  {SPIN_FRAMES[frame % len(SPIN_FRAMES)]} thinking, {elapsed}s elapsed{_eta_text(turn_times)}"
                _draw_spin(frame, _paint(spin_line, THEME["dim"]))
                next_beat += 1
        _clear_spin()
        try:
            state = run_task.result()
        finally:
            turn_times.append(time.monotonic() - started)
        match state:
            case agents.Completed(text=text):
                print(text if text else _paint("[The model ended its turn without writing a message. Ask again, e.g. 'give me the analysis now.']", THEME["error"]))
            case agents.Blocked():
                print(_paint(f"[Waiting on: {state.callbacks}]", THEME["dim"]))
            case agents.Failed(error=error):
                print(_paint(f"[Turn failed: {error.code} {error.message}]", THEME["error"]))
            case _:
                print(f"[{type(state).__name__}]")
    await session.cancel()


if __name__ == "__main__":
    asyncio.run(chat())
