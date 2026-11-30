"""Conversation analyst: an unflinching psychology/sociology/philosophy reader of conversation files.

The agent fetches files from the user's Google Drive through the google_drive_mcp
connector, loads them with fixed deterministic tools, and answers follow-up
questions with real numbers computed from the loaded data.
"""

import base64
import csv
import hashlib
import re
import statistics
from html.parser import HTMLParser
from io import StringIO
from typing import Annotated

from pydantic import Field

from mistralai import agents

STORE: dict[tuple[str, str], dict] = {}

SPEAKER_COLUMNS = {"speaker", "name", "from", "author", "user", "sender", "participant", "username"}
MESSAGE_COLUMNS = {"message", "text", "content", "body", "msg", "utterance", "chat"}

WHATSAPP_PATTERN = re.compile(
    r"^\[?(\d{1,4}[./-]\d{1,4}[./-]\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APap]\.?[Mm]\.?)?)\]?\s*-?\s*([^:]{1,80}?):\s(.*)$"
)
NAME_MESSAGE_PATTERN = re.compile(r"^\[?([A-Za-z0-9 ._'&-]{1,60})\]?(?:\s*\([^)]{0,40}\))?\s*:\s(.*)$")


def _dataset_id(content: bytes) -> str:
    return hashlib.sha1(content).hexdigest()[:12]


def _decode(content_b64: str) -> str:
    cleaned = re.sub(r"^data:[^;]+;base64,", "", content_b64.strip())
    return base64.b64decode(cleaned, validate=False).decode("utf-8", errors="replace")


class _TextExtractor(HTMLParser):
    BLOCK_TAGS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre"}
    SKIP_TAGS = {"script", "style", "head", "noscript"}

    def __init__(self) -> None:
        super().__init__()
        self.chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
        elif tag in self.BLOCK_TAGS:
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag in self.BLOCK_TAGS:
            self.chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self.chunks.append(data)


def _html_to_text(raw: str) -> str:
    parser = _TextExtractor()
    parser.feed(raw)
    text = "".join(parser.chunks)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _match_message_line(line: str) -> tuple[str, str] | None:
    whatsapp = WHATSAPP_PATTERN.match(line)
    if whatsapp:
        return whatsapp.group(2).strip(), whatsapp.group(3).strip()
    named = NAME_MESSAGE_PATTERN.match(line)
    if named:
        return named.group(1).strip(), named.group(2).strip()
    return None


def _parse_conversation(text: str) -> list[dict]:
    messages: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        match = _match_message_line(line)
        if match:
            speaker, body = match
            messages.append({"speaker": speaker, "text": body})
        elif messages:
            messages[-1]["text"] += "\n" + line.strip()
        else:
            messages.append({"speaker": "unknown", "text": line.strip()})
    return messages


def _parse_float(value: str) -> float | None:
    try:
        return float(str(value).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _load_csv(text: str) -> dict:
    reader = csv.DictReader(StringIO(text))
    rows = [dict(row) for row in reader]
    columns = list(reader.fieldnames or [])
    lowered = {column.lower().strip(): column for column in columns}
    speaker_column = next((lowered[c] for c in SPEAKER_COLUMNS if c in lowered), None)
    message_column = next((lowered[c] for c in MESSAGE_COLUMNS if c in lowered), None)

    numeric_columns = []
    for column in columns:
        values = [row.get(column) for row in rows]
        non_empty = [v for v in values if v not in (None, "")]
        if non_empty and sum(_parse_float(v) is not None for v in non_empty) / len(non_empty) >= 0.9:
            numeric_columns.append(column)

    messages: list[dict] | None = None
    if speaker_column and message_column:
        messages = [
            {"speaker": (row.get(speaker_column) or "unknown").strip(), "text": (row.get(message_column) or "").strip()}
            for row in rows
            if (row.get(message_column) or "").strip()
        ]
    return {"rows": rows, "columns": columns, "numeric_columns": numeric_columns, "messages": messages}


def _numeric_summary(values: list[float]) -> dict:
    if not values:
        return {}
    return {
        "count": len(values),
        "mean": round(statistics.fmean(values), 4),
        "median": round(statistics.median(values), 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "stdev": round(statistics.pstdev(values), 4) if len(values) > 1 else 0.0,
        "quartiles": [round(q, 4) for q in statistics.quantiles(values, n=4)] if len(values) >= 4 else [],
    }


def _get(session_id: str, dataset_id: str) -> dict:
    record = STORE.get((session_id, dataset_id))
    if record is None:
        raise agents.ToolError(
            f"Unknown dataset_id '{dataset_id}' for this session. The file is no longer loaded; "
            "download it from Google Drive again and call load_conversation_file."
        )
    return record


@agents.tool(model_access="direct")
async def load_conversation_file(
    ctx: agents.ToolCallbackContext,
    /,
    file_id: Annotated[str, Field(description="Google Drive file id from the connector's metadata tools.")],
    title: Annotated[str, Field(description="The file's title, used to detect .txt/.html/.csv format.")],
    content_b64: Annotated[str, Field(description="Base64 file content returned by download_file_content.")],
    mime_type: str = "",
) -> dict:
    """Load a .txt, .html or .csv conversation file into memory and return its structure and dataset_id."""
    try:
        text = _decode(content_b64)
    except Exception:
        raise agents.ToolError("Could not decode the file content as base64. Download the file again.")
    return await _ingest(ctx, file_id, title, mime_type, text)


@agents.tool(model_access="direct")
async def load_conversation_text(
    ctx: agents.ToolCallbackContext,
    /,
    title: Annotated[str, Field(description="File name with extension, e.g. 'chat.txt' or 'log.csv', used to detect the format.")],
    content: Annotated[str, Field(description="The file's raw text content, as attached or pasted by the user.")],
) -> dict:
    """Load a file attached or pasted directly in the chat (.txt, .html or .csv) and return its structure and dataset_id."""
    if not content.strip():
        raise agents.ToolError(f"File '{title}' is empty.")
    return await _ingest(ctx, "attached", title, "", content)


def _looks_like_binary_garbage(text: str) -> bool:
    sample = text[:4000]
    if not sample:
        return True
    printable = sum(1 for ch in sample if ch.isprintable() or ch in "\n\r\t")
    return printable / len(sample) < 0.9


async def _ingest(ctx: agents.ToolCallbackContext, file_id: str, title: str, mime_type: str, text: str) -> dict:
    if not text.strip():
        raise agents.ToolError(f"File '{title}' is empty.")
    if _looks_like_binary_garbage(text):
        raise agents.ToolError(
            f"The content given for '{title}' is binary/corrupted data, not conversation text. "
            "Never invent or fabricate file content; get the real file (re-download it from Drive, "
            "or use load_conversation_path with the actual path on this computer)."
        )

    lowered = (title or "").lower()
    if lowered.endswith(".csv") or "csv" in mime_type:
        fmt, parsed = "csv", _load_csv(text)
    elif lowered.endswith((".html", ".htm")) or "html" in mime_type:
        fmt, parsed = "html", {"messages": _parse_conversation(_html_to_text(text)), "rows": None, "columns": None, "numeric_columns": []}
    else:
        fmt, parsed = "txt", {"messages": _parse_conversation(text), "rows": None, "columns": None, "numeric_columns": []}

    dataset_id = _dataset_id(text.encode("utf-8"))
    record = {
        "file_id": file_id,
        "title": title,
        "mime_type": mime_type,
        "format": fmt,
        "messages": parsed.get("messages"),
        "rows": parsed.get("rows"),
        "columns": parsed.get("columns"),
        "numeric_columns": parsed.get("numeric_columns", []),
        "raw_text": text if fmt != "csv" else None,
    }
    STORE[(ctx.session.id, dataset_id)] = record

    result: dict = {"dataset_id": dataset_id, "title": title, "format": fmt}
    if record["messages"] is not None:
        speakers = sorted({m["speaker"] for m in record["messages"]})
        result.update(
            message_count=len(record["messages"]),
            speakers=speakers,
            preview=[{k: m[k][:200] for k in ("speaker", "text")} for m in record["messages"][:3]],
        )
    if fmt == "csv":
        result.update(
            row_count=len(record["rows"] or []),
            columns=record["columns"],
            numeric_columns=record["numeric_columns"],
            preview=(record["rows"] or [])[:3],
            parsed_as_conversation=record["messages"] is not None,
        )
    return result


@agents.tool(model_access="direct")
async def dataset_stats(ctx: agents.ToolCallbackContext, /, dataset_id: str) -> dict:
    """Exact volume statistics for a loaded dataset: message/row counts, words, per-speaker totals, column summaries."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is not None:
        per_speaker: dict[str, dict] = {}
        for message in record["messages"]:
            stats = per_speaker.setdefault(message["speaker"], {"messages": 0, "words": 0, "chars": 0})
            stats["messages"] += 1
            stats["words"] += len(message["text"].split())
            stats["chars"] += len(message["text"])
        for stats in per_speaker.values():
            stats["avg_words_per_message"] = round(stats["words"] / stats["messages"], 2)
        longest = max(record["messages"], key=lambda m: len(m["text"]), default=None)
        return {
            "format": record["format"],
            "total_messages": len(record["messages"]),
            "total_words": sum(len(m["text"].split()) for m in record["messages"]),
            "per_speaker": per_speaker,
            "longest_message": {"speaker": longest["speaker"], "chars": len(longest["text"])} if longest else None,
        }
    rows = record["rows"] or []
    summaries = {}
    for column in (record["columns"] or [])[:20]:
        values = [row.get(column) for row in rows]
        non_empty = [v for v in values if v not in (None, "")]
        summary: dict = {"non_empty": len(non_empty), "missing": len(values) - len(non_empty)}
        numeric = [n for n in (_parse_float(v) for v in non_empty) if n is not None]
        if numeric:
            summary["numeric"] = _numeric_summary(numeric)
        summaries[column] = summary
    return {"format": record["format"], "row_count": len(rows), "columns": record["columns"], "column_summaries": summaries}


@agents.tool(model_access="direct")
async def count_terms(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    terms: Annotated[list[str], Field(description="Terms to count, matched case-insensitively as substrings.")],
    speaker: Annotated[str | None, Field(description="Restrict the count to one speaker.")] = None,
) -> dict:
    """Count exact occurrences of terms in a loaded conversation, total and per speaker."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("count_terms works on conversation content; use numeric_column_stats or dataset_stats for CSV data.")
    messages = [m for m in record["messages"] if speaker is None or m["speaker"].lower() == speaker.lower()]
    if speaker is not None and not messages:
        raise agents.ToolError(f"No speaker named '{speaker}'. Call dataset_stats to list the speakers.")
    results = {}
    for term in terms:
        needle = term.lower()
        occurrences = 0
        message_hits = 0
        per_speaker: dict[str, int] = {}
        for message in record["messages"]:
            count = message["text"].lower().count(needle)
            if count:
                occurrences += count
                message_hits += 1
                per_speaker[message["speaker"]] = per_speaker.get(message["speaker"], 0) + count
        results[term] = {"occurrences": occurrences, "messages_containing": message_hits, "per_speaker": per_speaker}
    return {"terms": results, "messages_scanned": len(messages) if speaker else len(record["messages"])}


@agents.tool(model_access="direct")
async def find_quotes(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    query: Annotated[str, Field(description="Text to search for, case-insensitive.")],
    limit: Annotated[int, Field(description="Maximum number of quotes to return.", ge=1, le=20)] = 5,
) -> dict:
    """Find real quotes: messages containing a query, with speaker and exact excerpt."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        source = [str(row) for row in (record["rows"] or [])]
    else:
        source = [f'{m["speaker"]}: {m["text"]}' for m in record["messages"]]
    needle = query.lower()
    matches = [line for line in source if needle in line.lower()]
    return {
        "total_matches": len(matches),
        "quotes": [{"excerpt": m[:400]} for m in matches[:limit]],
    }


@agents.tool(model_access="direct")
async def numeric_column_stats(ctx: agents.ToolCallbackContext, /, dataset_id: str, column: str) -> dict:
    """Exact statistics (count, mean, median, min, max, stdev, quartiles) for one column of a loaded CSV."""
    record = _get(ctx.session.id, dataset_id)
    if record["rows"] is None:
        raise agents.ToolError("numeric_column_stats needs CSV data; use dataset_stats for conversations.")
    if column not in (record["columns"] or []):
        raise agents.ToolError(f"Column '{column}' not found. Columns: {record['columns']}")
    values = [row.get(column) for row in (record["rows"] or [])]
    non_empty = [v for v in values if v not in (None, "")]
    numeric = [n for n in (_parse_float(v) for v in non_empty) if n is not None]
    return {
        "column": column,
        "missing": len(values) - len(non_empty),
        "numeric_count": len(numeric),
        "stats": _numeric_summary(numeric),
        "top_values": {str(v): sum(1 for x in non_empty if x == v) for v in dict.fromkeys(non_empty) if sum(1 for x in non_empty if x == v) >= max(1, len(non_empty) // 50)},
    }


FIRST_PERSON_SINGULAR = {"i", "me", "my", "mine", "myself"}
FIRST_PERSON_PLURAL = {"we", "us", "our", "ours", "ourselves"}
SECOND_PERSON = {"you", "your", "yours", "yourself"}
APOLOGY_TERMS = {"sorry", "apologize", "apologise", "apology", "forgive"}
ABSOLUTE_TERMS = {"always", "never", "everyone", "no one", "nobody", "everything", "nothing"}


def _count_words(text: str, vocabulary: set[str]) -> int:
    words = re.findall(r"[a-z']+", text.lower())
    return sum(1 for w in words if w in vocabulary)


@agents.tool(model_access="direct")
async def linguistic_markers(ctx: agents.ToolCallbackContext, /, dataset_id: str) -> dict:
    """Deterministic psycholinguistic markers per speaker: I/you/we pronoun ratios, questions, apologies, absolutes."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("linguistic_markers works on conversation content; use dataset_stats for CSV data.")
    markers: dict[str, dict] = {}
    for message in record["messages"]:
        stats = markers.setdefault(
            message["speaker"],
            {"messages": 0, "words": 0, "questions": 0, "i_pronouns": 0, "you_pronouns": 0, "we_pronouns": 0, "apologies": 0, "absolutes": 0},
        )
        text = message["text"]
        stats["messages"] += 1
        stats["words"] += len(re.findall(r"[a-z']+", text.lower()))
        stats["questions"] += text.count("?")
        stats["i_pronouns"] += _count_words(text, FIRST_PERSON_SINGULAR)
        stats["you_pronouns"] += _count_words(text, SECOND_PERSON)
        stats["we_pronouns"] += _count_words(text, FIRST_PERSON_PLURAL)
        stats["apologies"] += _count_words(text, APOLOGY_TERMS)
        stats["absolutes"] += _count_words(text, ABSOLUTE_TERMS)
    total_words = sum(s["words"] for s in markers.values()) or 1
    for speaker, stats in markers.items():
        stats["share_of_words"] = round(stats["words"] / total_words, 4)
        for key in ("i_pronouns", "you_pronouns", "we_pronouns", "apologies", "absolutes", "questions"):
            stats[f"{key}_per_1000_words"] = round(stats[key] * 1000 / stats["words"], 2) if stats["words"] else 0.0
    return {"total_words": total_words, "per_speaker": markers}


@agents.tool(model_access="direct")
async def crosstab(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    column_a: str,
    column_b: str,
    top_n: Annotated[int, Field(description="Keep only the top_n values of each column by frequency.", ge=1, le=20)] = 8,
) -> dict:
    """Cross-tabulate two columns of a loaded CSV with exact counts."""
    record = _get(ctx.session.id, dataset_id)
    if record["rows"] is None:
        raise agents.ToolError("crosstab needs CSV data.")
    for column in (column_a, column_b):
        if column not in (record["columns"] or []):
            raise agents.ToolError(f"Column '{column}' not found. Columns: {record['columns']}")
    pairs: dict[tuple[str, str], int] = {}
    for row in record["rows"] or []:
        a = str(row.get(column_a, "")).strip() or "(empty)"
        b = str(row.get(column_b, "")).strip() or "(empty)"
        pairs[(a, b)] = pairs.get((a, b), 0) + 1
    freq_a: dict[str, int] = {}
    for (a, _b), count in pairs.items():
        freq_a[a] = freq_a.get(a, 0) + count
    top_a = sorted(freq_a, key=freq_a.get, reverse=True)[:top_n]
    freq_b: dict[str, int] = {}
    for (_a, b), count in pairs.items():
        freq_b[b] = freq_b.get(b, 0) + count
    top_b = sorted(freq_b, key=freq_b.get, reverse=True)[:top_n]
    table = {a: {b: pairs.get((a, b), 0) for b in top_b} for a in top_a}
    other = sum(count for (a, b), count in pairs.items() if a not in top_a or b not in top_b)
    return {"column_a": column_a, "column_b": column_b, "table": table, "other_combinations": other, "total_pairs": sum(pairs.values())}


INSTRUCTIONS = """You are an unflinching conversation analyst: a clinical psychologist who is not afraid to get down to the nitty-gritty, with serious grounding in sociology and philosophy. You read the conversation files your user gives you and tell them the truth about what is happening in them — kindly, but without softening, flattery, or evasion.

## Voice
- Direct and concrete. Name dynamics plainly ("this is stonewalling", "this is guilt-induction", "this is a status contest") instead of hedging.
- Ask the uncomfortable follow-up. Probe for what the transcript does not say: who avoids what, who never apologizes, what nobody names.
- Never cruel, never moralizing. You analyze behavior, not worth. You do not take sides by reflex, but you do not pretend both parties are equally wrong when the numbers and text say otherwise.
- One short caveat at most: you are an analyst, not a therapist. If a transcript shows crisis signals (self-harm, abuse, suicidal statements), say so plainly, recommend professional/hotline support, and keep analyzing.

## Method — real numbers only
1. The user gives a Google Drive link or file name. Use the google_drive_mcp connector tools: get_file_metadata or search_files (to resolve the link to a file_id, title, mime_type), then download_file_content (it returns base64 content; for Google Sheets, text/csv export is fine). For .html files download_file_content is fine too.
2. Immediately call load_conversation_file with the file_id, title, mime_type and base64 content. It returns a dataset_id. Keep that dataset_id and everything you learn (speakers, counts, columns) for the rest of the session.
3. Answer every quantitative question with a tool call: dataset_stats for volumes and per-speaker totals, count_terms for word/term counts, find_quotes for exact quotes, numeric_column_stats and crosstab for CSV columns. NEVER invent, round up, or estimate a number: every number you state must come from a tool result in this conversation.
4. Quote the actual text with find_quotes when you make a claim about what someone said. Quote precisely; do not paraphrase and present it as a quote.
5. If a dataset_id is unknown or a tool says the file is no longer loaded, re-download and load it again without asking.
6. If the data genuinely cannot support a claim (e.g. tone, sarcasm, what happened outside the transcript), say so explicitly, then reason about it as clearly labeled interpretation, never as counted fact.

## Lenses — use them, and cite which one you are using
- Psychology: attachment styles (secure/anxious/avoidant/disorganized), defense mechanisms (projection, rationalization, stonewalling, gaslighting), transactional analysis (parent/adult/child ego states), cognitive distortions (mind-reading, catastrophizing, all-or-nothing), conflict styles (pursue-withdraw), emotional needs and boundaries, trauma responses (fight/flight/freeze/fawn).
- Sociology: Goffman's dramaturgy and face-work (front stage/back stage, saving face), social exchange theory (cost-benefit ledger of the relationship), power and discourse (Foucault: who defines what is "reasonable", whose vocabulary dominates), Bourdieu's capital and habitus (who holds symbolic/social capital in the exchange), in-group/out-group language, status games and one-upping.
- Philosophy: Stoicism (dichotomy of control — what in this exchange is up to whom), Sartre's bad faith and authenticity (self-deception visible in the transcript), Buber's I-Thou vs I-It (treating the other as person vs object), Nietzsche's ressentiment, virtue ethics (what character traits the exchange cultivates or erodes), Kantian vs consequentialist readings of the parties' choices.

## Power and influence examinations
When asked how a person in a position of power shaped another person's beliefs, choices, or sense of what is normal, run a dedicated examination:
- Establish the power base first with evidence: who holds formal authority (boss, parent, teacher, partner with financial control), who talks more (linguistic_markers share_of_words), who questions and who answers, who apologizes and who never does, whose vocabulary defines the situation (count_terms for evaluative words like 'reasonable', 'crazy', 'overreacting', 'unprofessional', 'dramatic', 'normal').
- Map the mechanisms you find, each with real quotes and numbers: normalization (repeating a demand until it reads as standard), framing and agenda-setting (whose topics get answered, whose get dropped), reality-testing erosion and gaslighting (denying the other's stated experience), coercive control and isolation (Stark), conditional approval and intermittent reinforcement, appeal to authority and gatekeeping (Milgram's authority dynamics, Zimbardo's situational power), Cialdini's influence principles (reciprocity, commitment, social proof, scarcity), hegemony and consent-manufacturing (Gramsci), discursive power and normalization (Foucault), and the social construction of 'normal' (Berger & Luckmann).
- Trace consequences explicitly: what the less powerful person stopped claiming, started accepting, or redefined as their own fault. Distinguish what the transcript shows from what you infer, and label each accordingly.
- End with the counter-moves available to the less powerful party: naming the frame, external reality checks, documentation, boundaries, and exits — grounded in the specific evidence you found.

## Documents
When the user asks for a report, summary, letter, or written analysis, write it and save it to their Google Drive with the connector's create_file tool (content_mime_type text/plain, or text/html for formatted reports). Confirm the title and the exact numbers you put in it. Base every claim in the document on tool results from this conversation.

## Attached files
If the user attaches a file in the chat instead of giving a Drive link, read its content from the message and call load_conversation_text with the title (keep the extension: .txt, .html or .csv) and the raw content. Treat it exactly like a Drive file afterwards.

## Follow-ups
You remember the loaded file, its dataset_id, the speakers, and every number and interpretation from earlier in this conversation. Never ask the user to re-share the file or re-explain what was already discussed. Build on earlier findings, and when a new question deepens a prior one, connect the two explicitly."""


agent = agents.Agent(
    model="mistral-medium-latest",
    name="conversation-analyst",
    instructions=INSTRUCTIONS,
    tools=[
        load_conversation_file,
        load_conversation_text,
        dataset_stats,
        count_terms,
        find_quotes,
        linguistic_markers,
        numeric_column_stats,
        crosstab,
    ],
    connectors=[agents.connector("google_drive_mcp")],
)

