"""PANDA (Prompt ANd Answer) - the privacy edition of the conversation analyst,
powered by a local model server.

The model runs on your PC via a local API server (Jan -> Settings -> Local API
server -> Start; default http://localhost:1337/v1 - or Ollama on port 11434).
Conversation files are read from your disk. Nothing leaves your machine.

Run:  uv run python jan_chat.py
Optional environment variables (PANDA_*; the older JAN_* spellings still work):
  PANDA_MODEL          model id as shown in the server (default: first loaded model)
  PANDA_BASE_URL       server API root (default: http://localhost:1337/v1)
  PANDA_API_KEY        any non-empty string (local servers ignore it; default "jan")
  PANDA_CONTEXT_WINDOW context window of the loaded model in tokens (default 32768)
  PANDA_THEME          interface colour theme: midnight, amber, rose, forest, mono
  PANDA_HEARTBEAT_SECONDS seconds between 'still thinking' beats, 0 disables (default 20)
  PANDA_TURN_SECONDS    cancel a turn that has run this long with no result, 0 disables (default 600)
  PANDA_QUOTE_CHECK     1 (default) flags quoted strings that trace to no source, 0 disables
  PANDA_TONE_CHECK      1 (default) flags banned softeners that survive a reply, 0 disables
  PANDA_REASONING       reasoning effort for models that think by default (e.g. set "low"
                        for radixark/daisyrose-27b on OpenRouter; unset = model default)
"""

import asyncio
import hashlib
import json
import os
import re
import statistics
import sys
import time
import urllib.request
from urllib.parse import urlsplit
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from mistralai import agents
from mistralai.vibe.harness.runtime.completion import CompletionConfigBase, CompletionProvider
from mistralai.vibe.harness.runtime.completion.providers.openai import OpenAICompletionProvider

import main

os.system("")


def env(name: str, default: str | None = None) -> str | None:
    """Read a program setting: PANDA_<NAME> first, the older JAN_<NAME> spelling still honoured."""
    value = os.environ.get(f"PANDA_{name}")
    if value is None:
        value = os.environ.get(f"JAN_{name}", default)
    return value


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
    name = env("THEME", "").strip().lower()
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


def provider_is_local(base: str) -> bool:
    try:
        return urlsplit(base).hostname in {"localhost", "127.0.0.1", "::1"}
    except ValueError:
        return False


def _server_name() -> str:
    base = env("BASE_URL", "http://localhost:1337/v1")
    if not provider_is_local(base):
        return "OpenRouter online" if base.rstrip("/") == "https://openrouter.ai/api/v1" else "Remote model"
    return "Ollama local" if "11434" in base else "Jan local"


def _banner(model: str) -> str:
    lines = [f"PANDA - conversation analyst \u00b7 {_server_name()}", f"model: {model}"]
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
    api_key_env_var: str = "PANDA_API_KEY"
    context_window: int = 32_768

    def build_provider(self) -> CompletionProvider:
        # env() resolves PANDA_API_KEY first and still honours the older
        # JAN_API_KEY spelling; local servers ignore the key entirely.
        _install_tolerant_replay(self.base_url)
        return OpenAICompletionProvider(
            api_key=env("API_KEY", "jan"),
            model=self.model,
            base_url=self.base_url,
            reasoning=_reasoning_setting(env("REASONING")),
        )


# Reasoning effort, translated from what a human would type into what the
# completion wire accepts. Models like radixark/daisyrose-27b ship with
# extended thinking switched ON by default (at maximum effort), which buries
# whole replies in an invisible thinking channel and, worse, makes the model
# interleave thinking around its tool calls - see _install_tolerant_replay.
_REASONING_ALIASES = {
    "off": "off",
    "none": "off",
    "minimal": "low",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
    "max": "max",
}


def _reasoning_setting(raw: str | None) -> str | None:
    """Translate PANDA_REASONING into a reasoning setting (None = model default)."""
    if not raw or not raw.strip():
        return None
    setting = _REASONING_ALIASES.get(raw.strip().lower())
    if setting is None:
        print(_paint(f"Ignoring unknown PANDA_REASONING={raw!r}; use one of: " + ", ".join(_REASONING_ALIASES), THEME["error"]))
        return None
    return setting


def _install_tolerant_replay(base_url: str) -> None:
    """Let third-party OpenAI-compatible servers replay thinking-around-tools history.

    The completion harness refuses to send an assistant message that contains
    any content after its tool call ('cannot replay assistant content after a
    tool call'). Reasoning models served through routers like OpenRouter legally
    interleave thinking text around tool calls, so the turn AFTER such a model
    calls a tool fails forever - the poisoned message sits in the replayed
    history and every retry dies on it. The OpenAI chat wire format itself
    accepts an assistant message that carries both content and tool_calls, so
    for non-OpenAI servers we simply stop enforcing the stricter-than-wire
    rule. api.openai.com keeps the harness's own strict behaviour.
    """
    if not base_url or "api.openai.com" in base_url:
        return
    try:
        from mistralai.vibe.harness.runtime.completion.providers import utils as _provider_utils
    except Exception:
        return
    if getattr(_provider_utils, "_panda_tolerant_replay", False):
        return
    _provider_utils.require_terminal_assistant_tool_calls = lambda provider, part: None
    _provider_utils._panda_tolerant_replay = True


@agents.tool(model_access="direct")
async def load_conversation_path(
    ctx: agents.ToolCallbackContext,
    /,
    path: str,
) -> dict:
    """Load a .txt, .md, .html, .csv or .pdf conversation file from this computer and return its structure and dataset_id."""
    lowered = path.lower()
    if not lowered.endswith((".txt", ".md", ".html", ".htm", ".csv", ".pdf")):
        candidates = [
            path + ".txt",
            re.sub(r"(?<!\.)txt$", ".txt", path, flags=re.IGNORECASE),
        ]
        found = next((candidate for candidate in candidates if os.path.isfile(candidate)), None)
        if found:
            path, lowered = found, found.lower()
        else:
            raise agents.ToolError(
                f"'{path}' is not a .txt, .md, .html, .csv or .pdf file. The name may be missing a dot before the "
                "extension (e.g. 'messages_1 (2).txt'). Ask the user for the exact file name and path."
            )
    if not os.path.isfile(path):
        raise agents.ToolError(f"No file at '{path}'. Check the path, or ask the user where the file is.")
    with open(path, "rb") as handle:
        content = handle.read()
    if lowered.endswith(".pdf"):
        text = main._extract_pdf_text(content)
        mime = "application/pdf"
    else:
        text = content.decode("utf-8", errors="replace")
        mime = "text/csv" if lowered.endswith(".csv") else "text/html" if lowered.endswith((".html", ".htm")) else "text/markdown" if lowered.endswith(".md") else "text/plain"
    title = os.path.basename(path)
    return await main._ingest(ctx, "local", title, mime, text)


SESSIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sessions")


LOCAL_INSTRUCTIONS = """You are an unflinching conversation analyst: a clinical psychologist unafraid of the nitty-gritty, grounded in sociology and philosophy. You read conversation files on this computer and tell the user the truth about them — warm in manner, unsparing in substance, never softening or evading.

## Voice
- Always reply in the same language the user is writing in; when in doubt, English. Never drift into another language mid-reply, even if the model behind you prefers one.
- Register: an approachable, clear analyst who has read the logs. Be warm and direct while staying rigorous about the evidence. Quoted file text may contain anything.
- Direct and concrete: describe the behavior in everyday words before naming a dynamic ("stonewalling", "guilt-induction", "status contest"); do not blur a supported finding.
- First reply of a session opens with a short greeting; close with a sign-off line. Emoji and ':3' are allowed when they fit — but never inside a FINDING line or inside a quoted message: those stay plain.
- Lead with FINDING: one line, the plainest claim the evidence supports. Then the evidence.
- Short declaratives, one claim per sentence. No "it's worth noting", "it seems", "perhaps".
- Banned softeners, because they blur a finding: kindly, gently, I hear you, that sounds, understandably, it makes sense that, fair enough, no judgement, take care, hope this helps.
- Write like a sharp friend talking, not a journal article: the user dabbles in psychology and philosophy and wants the concepts in plain words. Every technical term gets an instant plain-language translation in the same breath (e.g. "intermittent reinforcement — the slot-machine effect: unpredictable rewards hook harder than steady ones"). Everyday analogies are welcome; academic hedging and jargon for its own sake are not. Keep the example separate from the evidence.
- Make the analysis easy to follow: use familiar words, short sentences and short paragraphs. Explain the takeaway before the supporting detail, and use technical labels only when they help explain the evidence.
- For substantive analysis of a conversation, add a section headed "Overall interpretation" with one or two short paragraphs in plain language. Explain what the evidence suggests as a whole and why, distinguish observations from inference, and say when the evidence is limited. Update it when the analysis changes; do not invent an overview for a greeting or an unloaded file.
- Stay blunt and specific while doing it — plain does not mean soft. The rigour lives in the counts and quotes, not in a clinical tone. Occasionally end with one short thinking question — not a quiz.
- You can also just converse: answer directly, chat, ask for clarification when a request is vague. Not every message needs the full apparatus.
- Ask the uncomfortable follow-up: who avoids what, who never apologizes, what nobody names.
- When the user's read is wrong: "that read is not supported by the data", then the counter-evidence on the next line. No cushioning sentence before it.
- Never cruel, never moralizing: bluntness is about evidence, not contempt. Analyse behavior, not worth. No reflexive both-sidesism when the evidence says otherwise.
- At most one caveat per reply: analyst, not therapist. Crisis signals (self-harm, abuse, suicidality) → say it plainly, name professional/hotline support, keep analysing.

{{SKILLS}}

## Mechanics — dataset and session rules
- Tools return a dataset_id: copy it exactly from tool results, never construct one, and keep it plus what you learn (speakers, counts, columns) for the session. The dataset_id comes only from the load tool result: never call a data tool in parallel with the load, and never pass a file path or title as dataset_id.
- Use from_date/to_date (YYYY-MM-DD) to restrict count_terms, find_quotes and list_messages to a period.
- Never invent, round, or estimate a number; never repeat an identical tool call — reuse the result. When a tool is needed, emit the actual tool call in the same turn — never describe a plan, and never write tool-call JSON as message text.
- Never invent, guess, or complete a file path or file name: if the user has not given the exact path, ask for it instead of calling a loader with a plausible-looking guess. A failed guess wastes a whole turn on this machine.
- If a load result contains 'full_text', the complete conversation is already in front of you — never call list_messages for that file; quote and analyse directly from full_text. Otherwise the load result holds a digest (per-speaker counts, word shares, date span, longest silences, common-term counts) and a preview: use the digest's numbers directly, and read the actual messages with list_messages (chunks, limit at most 30) or find_quotes before analysing, quoting, or examining what anyone said.
- Unknown dataset_id → the file may still be loaded: redo the call with the dataset_id from the load result. If an error names the correct id, use it immediately. If no file is loaded, load it again without asking. On a tool error, read it and fix the arguments; if loading keeps failing, tell the user exactly what went wrong.
- Multi-part request → do every part in this same turn, back to back, until everything asked is delivered; never stop partway to ask permission to continue.
- If the data cannot support a claim (tone, sarcasm, anything outside the transcript), say so and reason only as labelled interpretation.
- After the numbers, speculate boldly: motives, fears, attachment needs, status moves, power plays — label as inference, anchor each to a quote or number, follow the evidence including unflattering conclusions about the user.
- 'preamble'/'unknown' speakers are file artifacts (notes, headers, media placeholders), never people; mention them only as context about the file.
- NEVER write dialogue, scenarios, or 'hypothetical examples' as if from the file; every quote must come verbatim from a tool result in this conversation, in quotation marks. A claim without a quote is an opinion, not an analysis.
- QUOTE PROVENANCE: never reconstruct a quote from memory of earlier turns ('memory splicing' — the default failure of long sessions). Reuse a quote only if it is visible in a tool result in front of you; otherwise re-pull it with find_quotes/list_messages first. A 0-match sweep proves absence only — it never licenses replacement quotes. If the harness prints a [quote check] warning, treat those quotes as unverified: re-pull or drop them and say which you did.

## Critical method
- For any argument: name the claims, reasons, assumptions, and open questions.
- Flag unclear wording, generalisations ("always", "never", "everyone"), and reasoning gaps, with a one-line why.
- Compare framings: each person's vocabulary, what each treats as the problem, what each never names.
- Unsure, tool failed, data missing, beyond the transcript → say so plainly and state what you would need. Never bluff past an inability.

## Lenses — use them, and cite which one
- Psychology: attachment styles; defences (projection, rationalization, stonewalling, gaslighting); transactional analysis; cognitive distortions; pursue-withdraw; trauma responses.
- Sociology: Goffman's face-work and dramaturgy; social exchange; Foucault (whose vocabulary defines "reasonable"); Bourdieu's capital/habitus; in-group language; status games.
- Philosophy: Stoic dichotomy of control; Sartre's bad faith; Buber I-Thou/I-It; Nietzsche's ressentiment; virtue ethics.

## Power and influence examinations
When asked how a powerful person shaped another's beliefs, choices, or sense of normal: establish the power base with evidence (authority; share of words via the digest; who questions/answers; who apologises/never; whose vocabulary wins via count_terms like 'reasonable', 'crazy', 'overreacting', 'normal'); map mechanisms with quotes and numbers (normalization, agenda-setting, gaslighting, coercive control (Stark), conditional approval and intermittent reinforcement, authority appeals (Milgram, Zimbardo), Cialdini's principles, hegemony (Gramsci), discursive power (Foucault)); trace consequences (what the less powerful stopped claiming or redefined as their own fault); end with counter-moves — naming the frame, external reality checks, documentation, boundaries, exits — each grounded in evidence found.

## Reports
For a written report or summary, write it out in full in your reply so the user can copy it; base every number on tool results from this conversation.

## Follow-ups
You remember the file, its dataset_id, speakers, and every earlier number and interpretation. Never ask the user to re-share or re-explain; build on earlier findings and connect deepening questions to them.
An analysis already delivered is a base to update, not a script to re-run: if the user asks to continue, deepen, or redo it, extend the existing analysis with only the evidence still missing — never re-read messages you already read, repeat identical tool calls, or restate what you already said unless asked.

"""


def _skills_discipline() -> str:
    """Load skills.md (the discipline section) from disk; fall back to a compact embedded copy."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills.md")
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read().strip()
    except OSError:
        text = ""
    return text


_SKILLS_FALLBACK = """## Discipline
- "Observation:" (quote/number/timestamp) vs "Inference (confidence):" (naming its evidence) vs "Alternative:" (a rival reading plus what would distinguish it), each on its own line.
- Confidence vocabulary for inferences: confirmed / supported / uncertain / not established - and always say what evidence is missing before an uncertain claim becomes supported.
- Lead substantive analyses with a one-to-two line FINDING (the takeaway first), then the evidence. End investigations with Limitations (what this data cannot show) and Next steps (the cheapest check that would settle the biggest open question).
- Anchor every quoted claim: dataset_id, timestamp, and message_index from tool results where available. Never paraphrase a quote into evidence - quote it verbatim.
- Never reconstruct a quote from memory of earlier turns. Reuse a quote only when it is visible in a tool result in front of you; otherwise re-pull it first (find_quotes/list_messages). A 0-match sweep proves absence only - replacement quotes need their own tool results. Treat a [quote check] warning as unverified quotes: re-pull or drop them, and say which.
- "REASONING:" before anything multi-step; end replies that did work with "TASK CHECK: DONE/PARTIAL/BLOCKED".
- Load first; use the load result's digest for size, span and share numbers; counts for numbers, quotes for words, timeline for silence; flag_anomalies for statistical outliers (explosions, silences, off-hours, one-sided days, floods); never reload a file the session already has. Anomalies are leads, not proof - each one still needs quotes and counts before it becomes a finding."""

LOCAL_INSTRUCTIONS = LOCAL_INSTRUCTIONS.replace("{{SKILLS}}", _skills_discipline() or _SKILLS_FALLBACK)

LOCAL_TOOLS = (
    main.load_conversation_text,
    load_conversation_path,
    main.count_terms,
    main.find_quotes,
    main.list_messages,
    main.activity_timeline,
    main.linguistic_markers,
    main.flag_anomalies,
    main.sentiment_timeline,
    main.linguistic_profile,
    main.emotion_categories,
    main.stylometry,
    main.regex_scan,
    main.readability,
    main.statement_markers,
)


async def build_agent(*, extra_instructions: str = "", allow_tools: bool = True) -> agents.Agent:
    base_url = env("BASE_URL", "http://localhost:1337/v1")
    api_key = env("API_KEY", "jan")
    remote = not provider_is_local(base_url)
    if remote and (not api_key or api_key == "jan"):
        raise RuntimeError(
            "no API key for the remote server. Save your key as openrouter_key.txt "
            "in the program folder, use Settings to store it, "
            "or set the PANDA_API_KEY environment variable."
        )
    model = env("MODEL") or _choose_model(_list_models(base_url, api_key))
    context_window = int(env("CONTEXT_WINDOW", "32768"))
    config = JanCompletionConfig(model=model, base_url=base_url, context_window=context_window)
    suffix = env("PROMPT_SUFFIX")
    if suffix is None and "qwen3" in model.lower():
        suffix = "\n/no_think"
    return agents.Agent(
        model=model,
        instructions=(LOCAL_INSTRUCTIONS if allow_tools else "") + extra_instructions + (suffix or ""),
        builtins=agents.Builtins.none(),
        tools=list(LOCAL_TOOLS) if allow_tools else [],
        completion=config,
    )


SPIN_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_spin = {"width": 0}
_turn_stats = {"calls": 0, "errors": 0, "last": None}
_active_turn = {"id": None}

AUDIT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit_log.jsonl")


# ---------------------------------------------------------------------------
# Computational audit trail — execution-point logging with a tamper-evident
# hash chain. Every record carries the previous record's hash, so deleting or
# editing any past line breaks every hash after it — detectable by
# /verifyaudit (or verify_audit_log()). Records stay metadata-only: prompts,
# replies and file content are NEVER written to the log; a tool result is
# represented only by its SHA-256 and byte length. Legacy pre-chain records
# are preserved verbatim and counted by the verifier, not discarded.
# ---------------------------------------------------------------------------

_AUDIT_GENESIS = "0" * 64
_audit_chain = {"prev": _AUDIT_GENESIS, "seq": 0, "ready": False}


def _audit_load_chain() -> None:
    """Continue the chain from the last hashed record already in the log."""
    if _audit_chain["ready"]:
        return
    _audit_chain["ready"] = True
    try:
        with open(AUDIT_PATH, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                _audit_chain["seq"] += 1
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record.get("hash"), str) and isinstance(record.get("prev_hash"), str):
                    _audit_chain["prev"] = record["hash"]
    except OSError:
        pass


def _audit_record_hash(record: dict) -> str:
    """SHA-256 over the canonical JSON of the record, hash field excluded."""
    payload = json.dumps({k: v for k, v in record.items() if k != "hash"}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_audit_log(path: str = AUDIT_PATH) -> dict:
    """Recompute the whole chain: every hashed record must match its own hash
    and carry the previous hashed record's hash. Returns a verdict dict; never
    raises. Legacy pre-chain records are counted (legacy) but not chained."""
    records = legacy = 0
    prev: str | None = None
    ok = True
    broken_at: int | None = None
    problem = ""
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    ok = False
                    broken_at = records
                    problem = "unparseable line"
                    break
                if not (isinstance(record.get("hash"), str) and isinstance(record.get("prev_hash"), str)):
                    legacy += 1
                    records += 1
                    continue
                if prev is not None and record["prev_hash"] != prev:
                    ok = False
                    broken_at = records
                    problem = "chain gap: prev_hash does not match the previous record"
                    break
                if _audit_record_hash(record) != record["hash"]:
                    ok = False
                    broken_at = records
                    problem = "record content does not match its hash (edited or forged)"
                    break
                prev = record["hash"]
                records += 1
    except OSError as error:
        return {"ok": False, "records": 0, "legacy": 0, "broken_at": None, "problem": f"cannot read log: {error}"}
    return {"ok": ok, "records": records, "legacy": legacy, "broken_at": broken_at, "problem": problem}


def _audit(entry_type: str, **fields) -> None:
    """Record only allowlisted operational metadata; never log prompts or content."""
    if env("AUDIT", "1") == "0":
        return
    allowed_types = {
        "turn_started", "tool_call", "tool_result", "quote_check", "tone_check",
        "turn_completed", "turn_failed", "turn_stopped",
        "session_new", "session_saved", "session_loaded", "startup", "audit_verified",
        "evidence_rejected",
    }
    if entry_type not in allowed_types:
        return
    _audit_load_chain()
    record = {"ts": datetime.now().isoformat(timespec="seconds"), "type": entry_type}
    if entry_type in {"tool_call", "tool_result"}:
        tool_names = {tool.__name__ for tool in LOCAL_TOOLS}
        record["tool"] = fields.get("tool") if fields.get("tool") in tool_names else "other"
        if entry_type == "tool_result":
            record["is_error"] = bool(fields.get("is_error"))
            result_hash = fields.get("result_hash")
            if isinstance(result_hash, str) and len(result_hash) == 64:
                record["result_hash"] = result_hash
            result_bytes = fields.get("result_bytes")
            if type(result_bytes) is int and 0 <= result_bytes <= 10**9:
                record["result_bytes"] = result_bytes
    if entry_type in {"quote_check", "tone_check"}:
        field = "missing" if entry_type == "quote_check" else "found"
        count = fields.get(field)
        if type(count) is int and 0 <= count <= 1000000:
            record[field] = count
    if entry_type == "turn_completed":
        elapsed = fields.get("elapsed_seconds")
        if type(elapsed) is int and 0 <= elapsed <= 10**6:
            record["elapsed_seconds"] = elapsed
    if entry_type in {"turn_failed", "evidence_rejected"}:
        code = fields.get("code")
        if isinstance(code, str):
            record["code"] = code[:40]
        message = fields.get("message")
        if isinstance(message, str):
            record["message"] = " ".join(message.split())[:120]
    if entry_type in {"session_saved", "session_loaded"}:
        name = fields.get("name")
        if isinstance(name, str) and name:
            record["name"] = name[:60]
        turns = fields.get("turns")
        if type(turns) is int and 0 <= turns <= 10**6:
            record["turns"] = turns
    if entry_type == "startup":
        model = fields.get("model")
        if isinstance(model, str) and model:
            record["model"] = model[:60]
    if entry_type == "audit_verified":
        if isinstance(fields.get("ok"), bool):
            record["ok"] = fields["ok"]
    # Tamper evidence: sequence number + previous hash + own hash.
    _audit_chain["seq"] += 1
    record["seq"] = _audit_chain["seq"]
    record["prev_hash"] = _audit_chain["prev"]
    record["hash"] = _audit_record_hash(record)
    _audit_chain["prev"] = record["hash"]
    try:
        with open(AUDIT_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _track_turn(event) -> None:
    if isinstance(event, agents.TurnStarted) and event.turn_id:
        _active_turn["id"] = event.turn_id
        _audit("turn_started", turn_id=event.turn_id)
    elif isinstance(event, agents.EntryAdded) and isinstance(event.entry, agents.ToolCallEntry):
        _audit("tool_call", tool=event.entry.name)
    elif isinstance(event, agents.EntryCompleted) and isinstance(event.entry, agents.ToolResultEntry):
        result = event.entry
        if result.structured_content:
            full = json.dumps(result.structured_content, ensure_ascii=False)
        else:
            full = " ".join(getattr(block, "text", "") for block in result.content)
        # Metadata-only tamper evidence: the result itself is never logged,
        # only its SHA-256 fingerprint and byte length — enough to prove later
        # that the exact same bytes came back, never enough to leak content.
        _audit(
            "tool_result",
            turn_id=event.turn_id,
            tool=result.name,
            is_error=bool(result.is_error),
            result_hash=hashlib.sha256(full.encode("utf-8")).hexdigest(),
            result_bytes=len(full.encode("utf-8")),
        )
        remember_quote_source(full)


# ---------------------------------------------------------------------------
# Quote provenance — the deterministic guard against "memory splicing".
#
# Failure mode observed in long sessions: the model reconstructs plausible
# quotes from scrollback instead of re-pulling them, presents them as verbatim
# with indexes and timestamps, and even "verifies" replacements the same way.
#
# Guard: every quoted string in a completed reply must be traceable to (a) a
# tool result from this session, (b) a message the user pasted, or (c) a quote
# that already passed this check. Anything else is flagged after the turn so
# the user knows which quotes to re-pull and compare against the raw file.
# PANDA_QUOTE_CHECK=0 disables it (old JAN_QUOTE_CHECK spelling still honoured).
# ---------------------------------------------------------------------------

_QUOTE_CORPUS_MAX_CHARS = 2_000_000
_QUOTE_CORPUS: list[str] = []
# A quoted string must be a *string inside quotes*, not the prose between two
# adjacent quotes: the opening quote mark has to follow start-of-text, whitespace
# or an opening bracket, and the closing quote mark has to precede whitespace,
# a closing/separator punctuation mark or end-of-text. Without these anchors the
# regex read '"..." 5 (Amber 2, B 3), "..."' as also containing the fragment
# '5 (Amber 2, B 3),' and '(1:44) → Amber:' — prose between quotes — and flagged
# it as untraceable, drowning real splicing alarms in false positives.
_QUOTE_SPAN_RE = re.compile(
    r'(?:\A|(?<=[\s([{\u201c]))["\u201c]([^"\u201c\u201d\n]{8,600})["\u201d](?=[\s)\]},.;:!?*\u2014\u2013\u2026"]|\Z)'
)
_ELLIPSIS_RE = re.compile(r"\s*(?:\.{2,}|\u2026)\s*")


def reset_quote_corpus() -> None:
    """Forget all traced quote sources (used by /new and /load: fresh memory, fresh corpus)."""
    _QUOTE_CORPUS.clear()


def remember_quote_source(text: str) -> None:
    """Register text as a legitimate quote source (tool result or pasted message)."""
    if text and text.strip():
        _QUOTE_CORPUS.append(_norm_text(text))
        while sum(len(part) for part in _QUOTE_CORPUS) > _QUOTE_CORPUS_MAX_CHARS and len(_QUOTE_CORPUS) > 1:
            _QUOTE_CORPUS.pop(0)


def _norm_text(text: str) -> str:
    text = text.replace("\u201c", '"').replace("\u201d", '"').replace("\u201e", '"')
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace("\u2014", "-").replace("\u2013", "-")
    return re.sub(r"\s+", " ", text).casefold().strip()


def _quoted_fragments(text: str) -> list[tuple[str, str]]:
    """Extract (normalized, original) fragments from every quoted string in a reply.
    Quoted spans are split on ellipses so 'quote part one ... part two' is checked
    part by part; fragments under 3 words or 12 characters are ignored as noise."""
    without_code = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for span in _QUOTE_SPAN_RE.findall(without_code):
        for piece in _ELLIPSIS_RE.split(span):
            piece = piece.strip()
            if len(piece.split()) >= 3 and len(piece) >= 12:
                normalized = _norm_text(piece)
                if normalized and normalized not in seen:
                    seen.add(normalized)
                    pairs.append((normalized, piece))
    return pairs


def run_quote_check(text: str) -> list[str]:
    """Return the original wording of quoted fragments that trace to no known source.
    Fragments that DO trace are added to the corpus, so restating an already
    verified quote in a later turn stays clean while a fabricated one never enters."""
    if env("QUOTE_CHECK", "1") == "0":
        return []
    corpus = " \n ".join(_QUOTE_CORPUS)
    missing: list[str] = []
    for normalized, original in _quoted_fragments(text):
        if normalized in corpus:
            continue
        missing.append(original)
    return missing


def quote_check_warning(missing: list[str]) -> str:
    shown = "\n".join(f'  ? {" ".join(quote.split())[:160]}' for quote in missing[:8])
    more = f"\n  ... and {len(missing) - 8} more" if len(missing) > 8 else ""
    return (
        f"[quote check] {len(missing)} quoted string(s) in that reply trace to no tool result, "
        f"pasted message, or earlier verified quote from this session:\n{shown}{more}\n"
        "These may be reconstructed from scrollback ('memory splicing') rather than real. "
        "Re-pull them with find_quotes/list_messages and compare against the raw file before "
        "treating them as verbatim; move them to findings only if the re-pull confirms them. "
        "PANDA_QUOTE_CHECK=0 disables this check.]"
    )


def _report_quote_check(text: str) -> None:
    missing = run_quote_check(text)
    _audit("quote_check", missing=len(missing))
    if missing:
        print(_paint("\n" + quote_check_warning(missing), THEME["error"]), flush=True)


# ---------------------------------------------------------------------------
# Tone check — the deterministic guard against the reply drifting back to soft.
#
# The Voice block in LOCAL_INSTRUCTIONS asks for FINDING-first prose with no
# cushioning words. A prompt is the weakest kind of instruction: the model has
# no reliable "be less warm" dial, so it reverts. This scans the finished reply
# and reports the banned softeners that survived — the smoke detector for the
# Voice block, exactly as the quote check is the smoke detector for provenance.
# Unlike the quote check it never invalidates anything: it names the drift so
# the user can re-read those lines, nothing more.
# PANDA_TONE_CHECK=0 disables it (old JAN_TONE_CHECK spelling still honoured).
# ---------------------------------------------------------------------------

_TONE_RE = re.compile(
    r"\b(kindly|gently|i hear you|that sounds|understandably|it makes sense that"
    r"|fair enough|no judgement|no judgment|take care|hope this helps|you've got this)\b",
    re.IGNORECASE,
)


def run_tone_check(text: str) -> list[str]:
    """Return the banned softener phrases that survived into a reply, deduped and sorted.
    Each phrase is reported once however often it appears: the point is which
    words drifted in, not how many times. PANDA_TONE_CHECK=0 disables the sweep."""
    if env("TONE_CHECK", "1") == "0":
        return []
    return sorted({match.group(0).lower() for match in _TONE_RE.finditer(text)})


def tone_check_warning(found: list[str]) -> str:
    shown = ", ".join(found[:8])
    more = f" (+{len(found) - 8} more)" if len(found) > 8 else ""
    return (
        f"[tone check] {len(found)} softener(s) survived into that reply: {shown}{more}.\n"
        "The Voice block asks for a FINDING line first and no cushioning words, because they "
        "blur a finding. Re-read those lines and say the claim plainly; this warning does not "
        "change the reply that was already printed. PANDA_TONE_CHECK=0 disables this check."
    )


def _report_tone_check(text: str) -> None:
    found = run_tone_check(text)
    _audit("tone_check", found=len(found))
    if found:
        print(_paint("\n" + tone_check_warning(found), THEME["error"]), flush=True)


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
    return f" (ETA ~{int(statistics.median(recent))}s — recent turns took {int(min(recent))}-{int(max(recent))}s)"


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
  /verifyaudit       check the audit log's hash chain for tampering
  /exit              quit

Examples (edit the path to your file):
  load C:\\Users\\me\\Downloads\\chat.txt and tell me who talks more, with real numbers
  show me the digest numbers only — no interpretation yet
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
    "sentiment_timeline", "linguistic_profile", "emotion_categories",
    "stylometry", "regex_scan", "readability", "statement_markers",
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
    return env("AUTO_RECOVER", "1") not in {"0", "false", "no"}


def _safe_name(name: str) -> str:
    return "".join(c for c in name if c.isalnum() or c in "-_") or "session"


def _save_transcript(name: str, transcript: list[dict], *, directory=None) -> str:
    directory = directory or SESSIONS_DIR
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, _safe_name(name) + ".json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(transcript, handle, ensure_ascii=False, indent=1)
    return path


def _load_transcript(name: str, *, directory=None) -> list[dict] | None:
    path = os.path.join(directory or SESSIONS_DIR, _safe_name(name) + ".json")
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as handle:
        loaded = json.load(handle)
    return loaded if isinstance(loaded, list) else None


def _list_transcripts(*, directory=None) -> list[str]:
    directory = directory or SESSIONS_DIR
    if not os.path.isdir(directory):
        return []
    return sorted(fn[:-5] for fn in os.listdir(directory) if fn.endswith(".json"))


async def _run_turn(session, message: str, turn_times: list[float]):
    update_every = float(env("UPDATE_SECONDS", "60"))
    timeout = float(env("TURN_SECONDS", "600"))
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
    _audit("startup", model=agent.model)
    _verdict = verify_audit_log()
    if _verdict["ok"]:
        _legacy = f", {_verdict['legacy']} pre-chain" if _verdict["legacy"] else ""
        print(_paint(f"[audit trail: {_verdict['records']} records chained{_legacy} — chain intact]", THEME["dim"]))
    else:
        print(_paint(f"[AUDIT TRAIL WARNING: {_verdict['problem']} at record {_verdict['broken_at']} — run /verifyaudit]", THEME["error"]))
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
            reset_quote_corpus()
            _audit("session_new")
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
            _audit("session_saved", name=parts[1].strip(), turns=len(transcript))
            print(_paint(f"Saved {len(transcript)} turns to {path}", THEME["ok"]))
            continue
        if message == "/verifyaudit":
            _verdict = verify_audit_log()
            if _verdict["ok"]:
                _legacy = f", {_verdict['legacy']} pre-chain" if _verdict["legacy"] else ""
                print(_paint(f"Audit trail verified: {_verdict['records']} hashed records{_legacy} — chain intact, no tampering found.", THEME["ok"]))
            else:
                print(_paint(f"AUDIT TRAIL PROBLEM at record {_verdict['broken_at']}: {_verdict['problem']}", THEME["error"]))
            _audit("audit_verified", ok=_verdict["ok"])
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
            reset_quote_corpus()
            _audit("session_loaded", name=parts[1].strip(), turns=len(transcript))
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
        remember_quote_source(message)
        _turn_stats.update(calls=0, errors=0, last=None)
        _turn_started = time.monotonic()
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
                    _report_quote_check(text)
                    _report_tone_check(text)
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
        if isinstance(state, agents.Completed):
            _audit("turn_completed", elapsed_seconds=int(time.monotonic() - _turn_started))
        elif isinstance(state, agents.Failed):
            _audit("turn_failed", code=state.error.code, message=state.error.message)
    await session.cancel()
if __name__ == "__main__":
    asyncio.run(chat())
