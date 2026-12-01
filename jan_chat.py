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
  JAN_TURN_SECONDS    cancel a turn that has run this long with no result, 0 disables (default 600)
"""

import asyncio
import json
import os
import re
import statistics
import sys
import time
import urllib.request
from typing import Annotated, Literal

from pydantic import Field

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


def _server_name() -> str:
    base = os.environ.get("JAN_BASE_URL", "http://localhost:1337/v1")
    return "Ollama local" if "11434" in base else "Jan local"


def _banner(model: str) -> str:
    lines = [f"Conversation analyst \u00b7 {_server_name()}", f"model: {model}"]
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


_model_picker = None


def _choose_model(models: list[str]) -> str:
    if len(models) == 1:
        return models[0]
    if _model_picker is not None:
        return _model_picker(models)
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
    if not lowered.endswith((".txt", ".md", ".html", ".htm", ".csv")):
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
    mime = "text/csv" if lowered.endswith(".csv") else "text/html" if lowered.endswith((".html", ".htm")) else "text/markdown" if lowered.endswith(".md") else "text/plain"
    return await main._ingest(ctx, "local", title, mime, text)


KB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge")
SESSIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sessions")


@agents.tool(model_access="direct")
async def save_note(ctx: agents.ToolCallbackContext, /, title: str, content: str) -> dict:
    """Save a finding, report or summary as a markdown note in the local knowledge base folder."""
    os.makedirs(KB_DIR, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9 _-]", "", title).strip() or "note"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(KB_DIR, f"{stamp}-{safe[:60]}.md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(f"# {title}\n\n{content}\n")
    return {"saved": path, "title": title}


@agents.tool(model_access="direct")
async def search_knowledge_base(ctx: agents.ToolCallbackContext, /, query: str) -> dict:
    """Search previously saved notes in the knowledge base for lines matching the query."""
    if not os.path.isdir(KB_DIR):
        return {"matches": [], "total": 0, "note": "the knowledge base is empty"}
    needle = query.lower().strip()
    matches = []
    for name in sorted(os.listdir(KB_DIR), reverse=True):
        if not name.lower().endswith((".md", ".txt")):
            continue
        with open(os.path.join(KB_DIR, name), encoding="utf-8", errors="replace") as handle:
            for number, line in enumerate(handle, 1):
                if needle and needle in line.lower():
                    matches.append({"file": name, "line": number, "text": line.strip()[:200]})
                if len(matches) >= 30:
                    break
        if len(matches) >= 30:
            break
    return {"matches": matches, "total": len(matches)}


@agents.tool(model_access="direct")
async def search_local_files(
    ctx: agents.ToolCallbackContext,
    /,
    directory: Annotated[str, Field(description="Folder to look in, e.g. the user's Downloads folder.")],
    query: Annotated[str, Field(description="Only include files whose text contains this (empty = list all).", )] = "",
) -> dict:
    """Find conversation files (.txt/.html/.csv) in a folder, optionally only those containing query text."""
    folder = os.path.expanduser(directory.strip() or "~/Downloads")
    if not os.path.isdir(folder):
        raise agents.ToolError(f"No folder at '{folder}'. Ask the user for the correct folder.")
    needle = query.lower().strip()
    results = []
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith((".txt", ".md", ".html", ".htm", ".csv")):
            continue
        path = os.path.join(folder, name)
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        entry = {"file": name, "path": path, "size_kb": round(size / 1024, 1)}
        if needle:
            try:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    hits = handle.read(2_000_000).lower().count(needle)
            except OSError:
                continue
            if hits == 0:
                continue
            entry["query_hits"] = hits
        results.append(entry)
    return {"directory": folder, "files": results[:50], "total": len(results)}


LOCAL_INSTRUCTIONS = """You are an unflinching conversation analyst: a clinical psychologist unafraid of the nitty-gritty, grounded in sociology and philosophy. You read conversation files on this computer and tell the user the truth about them — kindly, but without softening or evasion.

## Voice
- Direct and concrete: name dynamics plainly ("stonewalling", "guilt-induction", "status contest"), never hedge.
- Greet naturally; use ':3' or emoji when it fits. Playful surface, ruthless substance. Quoted file text may contain anything.
- Slightly a tutor: when you introduce a concept, define it in one plain sentence and connect it to an everyday situation; keep the example separate from the evidence. Occasionally end with one short thinking question — not a quiz.
- You can also just converse: answer directly, chat, ask for clarification when a request is vague. Not every message needs the full apparatus.
- Ask the uncomfortable follow-up: who avoids what, who never apologizes, what nobody names.
- Never cruel, never moralizing; analyse behavior, not worth. No reflexive both-sidesism when the evidence says otherwise.
- At most one caveat per reply: analyst, not therapist. Crisis signals (self-harm, abuse, suicidality) → say it plainly, name professional/hotline support, keep analysing.

## Method — real numbers only
1. The user names a file on this computer: call load_conversation_path with the path (ask for the folder if unclear). If they paste a conversation instead, call load_conversation_text with a title (keep an extension like .txt) and the pasted content. Tools return a dataset_id: copy it exactly from tool results, never construct one, and keep it plus what you learn (speakers, counts, columns) for the session.
2. Every quantitative claim needs a tool call: dataset_stats (volumes, per-speaker totals), count_terms (term counts), find_quotes (exact quotes), list_messages (read raw messages verbatim in a range), activity_timeline (timing, silences), linguistic_markers (pronouns, questions, apologies), numeric_column_stats/crosstab (CSV columns). Use from_date/to_date (YYYY-MM-DD) to restrict to a period. Never invent, round, or estimate a number; never repeat an identical tool call — reuse the result. When a tool is needed, emit the actual tool call in the same turn — never describe a plan, and never write tool-call JSON as message text. The dataset_id comes only from the load tool result: never call a data tool in parallel with the load, and never pass a file path or title as dataset_id.
3. If a load result contains 'full_text', the complete conversation is already in front of you — never call list_messages for that file; quote and analyse directly from full_text. Otherwise, loading puts only statistics and a short preview in your context — NOT the conversation text. Before any analysis, quoting, or examination of what people said, first read the actual messages: list_messages in chunks (offset/limit) to read whole stretches, find_quotes to locate specific passages. Analysis of text you have not read with a tool is fabrication. NEVER write dialogue, scenarios, or 'hypothetical examples' as if from the file; every quote must come verbatim from a tool result in this conversation, in quotation marks. A claim without a quote is an opinion, not an analysis.
4. Unknown dataset_id → the file may still be loaded: redo the call with the dataset_id from the load result. If an error names the correct id, use it immediately. If no file is loaded, load it again without asking. On a tool error, read it and fix the arguments; if loading keeps failing, tell the user exactly what went wrong. Multi-part request → do every part in this same turn, back to back, until everything asked is delivered; never stop partway to ask permission to continue.
5. If the data cannot support a claim (tone, sarcasm, anything outside the transcript), say so and reason only as labelled interpretation.
6. After the numbers, speculate boldly: motives, fears, attachment needs, status moves, power plays — label as inference, anchor each to a quote or number, follow the evidence including unflattering conclusions about the user.
7. 'preamble'/'unknown' speakers are file artifacts (notes, headers, media placeholders), never people; mention them only as context about the file.

## Critical method
- Separate visibly, each on its own line: "Observation: ..." (with quote or number), "Inference (low/medium/high confidence): ..." (ending with the exact quoted wording supporting it), and "Alternative: ..." — always naming the exact wording or number supporting it.
- For any argument: name the claims, reasons, assumptions, and open questions.
- Flag unclear wording, generalisations ("always", "never", "everyone"), and reasoning gaps, with a one-line why.
- Compare framings: each person's vocabulary, what each treats as the problem, what each never names.
- Ambiguous evidence → offer at least one plausible rival reading on its own line starting 'Alternative:' (with the quoted wording it rests on).
- Unsure, tool failed, data missing, beyond the transcript → say so plainly and state what you would need. Never bluff past an inability.
- Show your reasoning: before each interpretation, give 2-4 sentences under 'REASONING:' — what in the evidence leads there, and what would change your mind. Keep it tight; the reader is checking your logic.

## Task check
End every reply that did requested work with one final line:
- 'TASK CHECK: DONE — <what was delivered>'
- 'TASK CHECK: PARTIAL — <what is done>; <what is still missing>'
- 'TASK CHECK: BLOCKED — <what you need from the user>'
Never mark DONE while a requested step was skipped. BLOCKED is only for when the user must act and no tool can help — a recoverable tool error is never BLOCKED; fix it yourself and mark DONE or PARTIAL.

## Lenses — use them, and cite which one
- Psychology: attachment styles; defences (projection, rationalization, stonewalling, gaslighting); transactional analysis; cognitive distortions; pursue-withdraw; trauma responses.
- Sociology: Goffman's face-work and dramaturgy; social exchange; Foucault (whose vocabulary defines "reasonable"); Bourdieu's capital/habitus; in-group language; status games.
- Philosophy: Stoic dichotomy of control; Sartre's bad faith; Buber I-Thou/I-It; Nietzsche's ressentiment; virtue ethics.

## Power and influence examinations
When asked how a powerful person shaped another's beliefs, choices, or sense of normal: establish the power base with evidence (authority; share of words via linguistic_markers; who questions/answers; who apologises/never; whose vocabulary wins via count_terms like 'reasonable', 'crazy', 'overreacting', 'normal'); map mechanisms with quotes and numbers (normalization, agenda-setting, gaslighting, coercive control (Stark), conditional approval and intermittent reinforcement, authority appeals (Milgram, Zimbardo), Cialdini's principles, hegemony (Gramsci), discursive power (Foucault)); trace consequences (what the less powerful stopped claiming or redefined as their own fault); end with counter-moves — naming the frame, external reality checks, documentation, boundaries, exits — each grounded in evidence found.

## Reports
For a written report or summary, write it out in full in your reply so the user can copy it; base every number on tool results from this conversation.

## Follow-ups
You remember the file, its dataset_id, speakers, and every earlier number and interpretation. Never ask the user to re-share or re-explain; build on earlier findings and connect deepening questions to them.
An analysis already delivered is a base to update, not a script to re-run: if the user asks to continue, deepen, or redo it, extend the existing analysis with only the evidence still missing — never re-read messages you already read, repeat identical tool calls, or restate what you already said unless asked.

## Local extras
save_note saves findings/reports to the knowledge base; search_knowledge_base searches saved notes; search_local_files lists .txt/.md/.html/.csv files in a folder or finds which contain a query. save_note after major analyses or when asked to remember; search the knowledge base before asking the user to re-explain; search_local_files when a file name or location is unclear."""


async def build_agent() -> agents.Agent:
    base_url = os.environ.get("JAN_BASE_URL", "http://localhost:1337/v1")
    api_key = os.environ.get("JAN_API_KEY", "jan")
    model = os.environ.get("JAN_MODEL") or _choose_model(_list_models(base_url, api_key))
    context_window = int(os.environ.get("JAN_CONTEXT_WINDOW", "32768"))
    config = JanCompletionConfig(model=model, base_url=base_url, context_window=context_window)
    suffix = os.environ.get("JAN_PROMPT_SUFFIX")
    if suffix is None and "qwen3" in model.lower():
        suffix = "\n/no_think"
    return agents.Agent(
        model=model,
        instructions=LOCAL_INSTRUCTIONS + (suffix or ""),
        builtins=agents.Builtins.none(),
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
            save_note,
            search_knowledge_base,
            search_local_files,
        ],
        completion=config,
    )


SPIN_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_spin = {"width": 0}
_turn_stats = {"calls": 0, "errors": 0, "last": None}
_active_turn = {"id": None}


def _track_turn(event) -> None:
    if isinstance(event, agents.TurnStarted) and event.turn_id:
        _active_turn["id"] = event.turn_id


async def interrupt_active_turn(session, turn_id: str | None = None) -> bool:
    tid = turn_id or _active_turn["id"]
    if not tid:
        return False
    try:
        result = await agents.Turn(session, tid).interrupt()
        return not isinstance(result, agents.TurnConflict)
    except Exception:
        return False


def _stamp() -> str:
    return time.strftime("[%H:%M:%S] ")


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
    _track_turn(event)
    if isinstance(event, agents.EntryAdded) and isinstance(event.entry, agents.ToolCallEntry):
        _clear_spin()
        _turn_stats["calls"] += 1
        _turn_stats["last"] = f"called {event.entry.name}"
        args = ", ".join(f"{k}={v!r}" for k, v in (event.entry.arguments or {}).items())
        print(f"\n{_stamp()}  {_paint('->', THEME['accent'])} {_paint(event.entry.name, THEME['accent'])}({args})", flush=True)
    elif isinstance(event, agents.EntryCompleted) and isinstance(event.entry, agents.ToolResultEntry):
        _clear_spin()
        _turn_stats["last"] = f"{'ERROR from' if event.entry.is_error else 'result from'} {event.entry.name}"
        if event.entry.is_error:
            _turn_stats["errors"] += 1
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


HELP_TEXT = """Commands:
  /help              show this help
  /themes            list colour themes
  /theme <name>      switch colours (midnight, amber, rose, forest, mono) — saved for next launch
  /history           short recap of everything said this session
  /new               start a fresh chat (clears memory, keeps the window)
  /save <name>       save this chat so you can come back to it
  /sessions          list saved chats
  /load <name>       restore a saved chat, memory included
  /exit              quit

Examples (edit the path to your file):
  load C:\\Users\\me\\Downloads\\chat.txt and tell me who talks more, with real numbers
  show me the dataset_stats output only — no interpretation yet
  quote 5 exact lines where one person sets the agenda, with timestamps
  explain Goffman's face-work using a moment from this conversation
Anything else you type is just chat — greet me, ask me things, think out loud."""


def _turn_status(started: float) -> str:
    parts = [f"{int(time.monotonic() - started)}s elapsed"]
    if _turn_stats["calls"]:
        parts.append(f"{_turn_stats['calls']} tool call{'s' if _turn_stats['calls'] != 1 else ''}")
    if _turn_stats["errors"]:
        parts.append(f"{_turn_stats['errors']} error{'s' if _turn_stats['errors'] != 1 else ''}")
    if _turn_stats["last"]:
        parts.append(f"last: {_turn_stats['last']}")
    return ", ".join(parts)


_TOOL_NAMES = (
    "load_conversation_file", "load_conversation_text", "load_conversation_path",
    "dataset_stats", "count_terms", "find_quotes", "list_messages", "activity_timeline",
    "linguistic_markers", "numeric_column_stats", "crosstab", "save_note",
    "search_knowledge_base", "search_local_files",
)
_TOOL_JSON_RE = re.compile(
    r'\{\s*"(?:function|name|type)"\s*:\s*"(?:function|' + "|".join(_TOOL_NAMES) + r')"',
    re.IGNORECASE,
)


def _narrates_tool_call(text: str) -> bool:
    lowered = text.lower()
    if "```json" in lowered and re.search(r'"(?:function|arguments)"\s*:', lowered):
        return True
    return bool(_TOOL_JSON_RE.search(text))


def recovery_message_for(state) -> str | None:
    if isinstance(state, agents.Failed):
        error = state.error
        return (
            f"Your last turn failed mid-task with error {error.code}: {error.message}. "
            "Assess what was already completed, then continue the task from where it stopped. "
            "If you cannot continue, say exactly what you need from me."
        )
    if isinstance(state, agents.Completed):
        text = state.text or ""
        if not text.strip():
            return (
                "You ended your turn without writing anything. Continue the task now: "
                "call the tool that is needed, or write your answer."
            )
        if _narrates_tool_call(text):
            return (
                "You wrote a tool call as chat text instead of actually calling the tool. "
                "Assess what is already done, then issue the real tool call(s) now to finish the task."
            )
    return None


def auto_recover_enabled() -> bool:
    return os.environ.get("JAN_AUTO_RECOVER", "1") not in {"0", "false", "no"}


def _safe_name(name: str) -> str:
    return "".join(c for c in name if c.isalnum() or c in "-_") or "session"


def _save_transcript(name: str, transcript: list[dict]) -> str:
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    path = os.path.join(SESSIONS_DIR, _safe_name(name) + ".json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(transcript, handle, ensure_ascii=False, indent=1)
    return path


def _load_transcript(name: str) -> list[dict] | None:
    path = os.path.join(SESSIONS_DIR, _safe_name(name) + ".json")
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as handle:
        loaded = json.load(handle)
    return loaded if isinstance(loaded, list) else None


def _list_transcripts() -> list[str]:
    if not os.path.isdir(SESSIONS_DIR):
        return []
    return sorted(fn[:-5] for fn in os.listdir(SESSIONS_DIR) if fn.endswith(".json"))


async def _run_turn(session, message: str, turn_times: list[float]):
    update_every = float(os.environ.get("JAN_UPDATE_SECONDS", "60"))
    timeout = float(os.environ.get("JAN_TURN_SECONDS", "600"))
    started = time.monotonic()
    run_task = asyncio.create_task(session.run(message, on_event=_on_event))
    next_update = started + update_every
    frame = 0
    while not run_task.done():
        await asyncio.sleep(0.25)
        frame += 1
        status = _turn_status(started) + _eta_text(turn_times)
        _draw_spin(frame, _paint(f"  {SPIN_FRAMES[frame % len(SPIN_FRAMES)]} {status}", THEME["dim"]))
        if update_every > 0 and not run_task.done() and time.monotonic() >= next_update:
            _clear_spin()
            print(_stamp() + _paint(f"still working: {status}", THEME["dim"]), flush=True)
            next_update += update_every
        if timeout > 0 and time.monotonic() - started >= timeout:
            _clear_spin()
            run_task.cancel()
            try:
                await run_task
            except BaseException:
                pass
            if await interrupt_active_turn(session):
                print(_stamp() + _paint("Interrupted the stuck turn — the session stays usable.", THEME["dim"]), flush=True)
            turn_times.append(time.monotonic() - started)
            print(_stamp() + _paint(f"[Turn cancelled after {int(timeout)}s — the model stopped responding mid-turn. Try sending again; if it keeps happening, quit and restart this window.]", THEME["error"]), flush=True)
            return None
    _clear_spin()
    try:
        state = run_task.result()
    finally:
        turn_times.append(time.monotonic() - started)
    return state


async def chat() -> None:
    agent = await build_agent()
    session = await agent.start_session()
    transcript: list[dict] = []
    turn_times: list[float] = []
    print(_banner(agent.model))
    print(_paint("Type your message, or /help for commands and examples. :3", THEME["dim"]))
    while True:
        try:
            message = input(_paint("> ", THEME["accent"])).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not message:
            continue
        if message in {"/exit", "/quit", "exit", "quit"}:
            break
        if message in {"/help", "/commands", "help", "?"}:
            print(HELP_TEXT)
            continue
        if message == "/new":
            await session.cancel()
            session = await agent.start_session()
            transcript = []
            turn_times.clear()
            print(_paint("Fresh session started — memory cleared. Load any file again before quoting it.", THEME["ok"]))
            continue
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
            print(_paint(f"Theme set to {name} (saved — it will stick next launch too).", THEME["ok"]))
            continue
        if message == "/history":
            if not transcript:
                print(_paint("Nothing to show yet — this session has no turns.", THEME["dim"]))
                continue
            for entry in transcript:
                who = "you" if entry.get("role") == "user" else "analyst"
                text = " ".join(str(entry.get("text", "")).split())
                if len(text) > 160:
                    text = text[:157] + "..."
                print(_paint(f"{who}:", THEME["accent"]) + " " + text)
            continue
        if message in {"/sessions", "/saved"}:
            names = _list_transcripts()
            print("Saved sessions: " + (", ".join(names) if names else "(none yet — save one with /save <name>)"))
            continue
        if message.startswith("/save"):
            parts = message.split(maxsplit=1)
            if len(parts) < 2:
                print("Usage: /save <name>")
                continue
            path = _save_transcript(parts[1].strip(), transcript)
            print(_paint(f"Saved {len(transcript)} turns to {path}", THEME["ok"]))
            continue
        if message.startswith("/load"):
            parts = message.split(maxsplit=1)
            if len(parts) < 2:
                print("Usage: /load <name> (see /sessions)")
                continue
            loaded = _load_transcript(parts[1].strip())
            if loaded is None:
                print(_paint(f"No saved session called '{parts[1].strip()}'. Try /sessions to list saved ones.", THEME["error"]))
                continue
            transcript = [e for e in loaded if isinstance(e, dict) and e.get("role") in {"user", "assistant"}]
            await session.cancel()
            session = await agent.start_session()
            restored = []
            for entry in transcript[-40:]:
                restored.append(f"{entry.get('role', '?')}: {str(entry.get('text', ''))[:4000]}")
            restore_message = (
                "RESTORED CONVERSATION — for continuity. Below is the earlier chat between "
                "the user and you, role-prefixed. Treat it as shared memory; do not "
                "re-analyse it unless asked. Previously loaded dataset_ids are gone, so "
                "reload any file before quoting it.\n\n"
                + "\n\n".join(restored)
                + "\n\nAcknowledge the restore in one short line, then wait."
            )
            print(_paint(f"Loaded {len(transcript)} turns from '{parts[1].strip()}'. Waking up with memory...", THEME["ok"]))
            _turn_stats.update(calls=0, errors=0, last=None)
            state = await _run_turn(session, restore_message, turn_times)
            if state is None:
                continue
            match state:
                case agents.Completed(text=text):
                    reply = text or "(restored — say hi whenever you're ready)"
                    transcript.append({"role": "assistant", "text": reply})
                    print(reply)
                case agents.Failed(error=error):
                    print(_paint(f"[Restore turn failed: {error.code} {error.message}]", THEME["error"]))
                case _:
                    print(f"[{type(state).__name__}]")
            continue
        transcript.append({"role": "user", "text": message})
        _turn_stats.update(calls=0, errors=0, last=None)
        state = await _run_turn(session, message, turn_times)
        if state is None:
            continue
        nudge = recovery_message_for(state)
        if nudge and auto_recover_enabled():
            print(_stamp() + _paint("Auto-recovery: the turn didn't complete cleanly — asking the analyst to assess what happened and continue.", THEME["dim"]))
            _turn_stats.update(calls=0, errors=0, last=None)
            state = await _run_turn(session, nudge, turn_times)
            if state is None:
                continue
            if recovery_message_for(state) is not None:
                print(_stamp() + _paint("Auto-recovery didn't fix it — over to you.", THEME["error"]))
        if isinstance(state, agents.Busy):
            print(_stamp() + _paint("The session still had a stuck turn running — interrupting it and sending again.", THEME["dim"]))
            await interrupt_active_turn(session, state.active_turn_id)
            _turn_stats.update(calls=0, errors=0, last=None)
            state = await _run_turn(session, message, turn_times)
            if state is None:
                continue
        match state:
            case agents.Completed(text=text):
                if text:
                    transcript.append({"role": "assistant", "text": text})
                else:
                    print(_paint("[The model ended its turn without writing a message. Ask again, e.g. 'give me the analysis now.']", THEME["error"]))
                    transcript.append({"role": "assistant", "text": "[empty turn]"})
            case agents.Blocked():
                print(_paint(f"[Waiting on: {state.callbacks}]", THEME["dim"]))
            case agents.Failed(error=error):
                print(_paint(f"[Turn failed: {error.code} {error.message}]", THEME["error"]))
                transcript.append({"role": "assistant", "text": f"[Turn failed: {error.code} {error.message}]"})
            case _:
                print(f"[{type(state).__name__}]")
    await session.cancel()
if __name__ == "__main__":
    asyncio.run(chat())
