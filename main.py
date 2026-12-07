"""Conversation analyst: an unflinching psychology/sociology/philosophy reader of conversation files.

The agent fetches files from the user's Google Drive through the google_drive_mcp
connector, loads them with fixed deterministic tools, and answers follow-up
questions with real numbers computed from the loaded data.
"""

import base64
import csv
import hashlib
import json
import os
import re
import statistics
from datetime import datetime
from html.parser import HTMLParser
from io import StringIO
from typing import Annotated

from pydantic import Field

from mistralai import agents
from panda_analysis import inspect as inspect_dataset

STORE: dict[tuple[str, str], dict] = {}

SPEAKER_COLUMNS = {"speaker", "name", "from", "author", "user", "sender", "participant", "username", "authorusername"}
MESSAGE_COLUMNS = {"message", "text", "content", "body", "msg", "utterance", "chat"}
TIMESTAMP_COLUMNS = {"timestamp", "date", "time", "datetime", "sent", "sentat", "sent_time", "date_sent"}

WHATSAPP_PATTERN = re.compile(
    r"^\[?(\d{1,4}[./-]\d{1,4}[./-]\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APap]\.?[Mm]\.?)?)\]?\s*-?\s*([^:]{1,80}?):\s(.*)$"
)
NAME_MESSAGE_PATTERN = re.compile(r"^\[?([A-Za-z0-9 ._'&-]{1,60})\]?(?:\s*\([^)]{0,40}\))?\s*:\s(.*)$")

ARTIFACT_PATTERN = re.compile(
    r"^(?:"
    r"(?:Message|Author|Channel|Guild|Server|User|Recipient)\s*ID\s*:|"
    r"Provenance\s*:|Attachments?\s*:|"
    r"#{1,6}\s|"
    r"Discord export\s*$|"
    r"Page \d+|"
    r"(?:\\)?-{3,}\s*$|"
    r"={3,}"
    r")",
    re.IGNORECASE,
)

DATE_PARTS = [
    r"\d{1,4}[./-]\d{1,4}[./-]\d{2,4}",
    r"\d{1,2}-[A-Za-z]{3,9}-\d{2,4}",
    r"[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}",
    r"\d{1,2}\s+[A-Za-z]{3,9},?\s+\d{4}",
]
TIME_PART = r"\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APap]\.?[Mm]?\.?)?"
TIMESTAMP_PREFIX = re.compile(
    r"^\[?\s*(?:(?:sent|date|time)\s*[:\-]\s*)?"
    r"((?:" + "|".join(DATE_PARTS) + r")?\s*,?\s*" + TIME_PART + r")"
    r"\s*\]?\s*[-\u2013\u2014|]?\s*",
    re.IGNORECASE,
)

TS_FORMATS = [
    "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %I:%M %p",
    "%d/%m/%y %H:%M", "%d/%m/%y %I:%M %p",
    "%m/%d/%Y %H:%M", "%m/%d/%Y %I:%M %p",
    "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y, %I:%M %p", "%m/%d/%Y, %I:%M:%S %p",
    "%d/%m/%Y, %I:%M %p", "%d/%m/%Y, %I:%M:%S %p",
    "%m/%d/%Y, %H:%M", "%m/%d/%Y, %H:%M:%S", "%d/%m/%Y, %H:%M", "%d/%m/%Y, %H:%M:%S",
    "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M",
    "%d.%m.%Y %H:%M", "%d.%m.%y %H:%M",
    "%d-%b-%y %H:%M", "%d-%b-%y %I:%M %p", "%d-%b-%Y %H:%M", "%d-%b-%Y %I:%M %p",
    "%d %b %Y %H:%M", "%d %b %Y, %H:%M", "%d %B %Y %H:%M",
    "%b %d, %Y %H:%M", "%b %d, %Y %I:%M %p", "%B %d, %Y %H:%M", "%B %d, %Y %I:%M %p",
]


def _split_timestamp(line: str) -> tuple[str | None, str]:
    match = TIMESTAMP_PREFIX.match(line)
    if match is None:
        return None, line
    return match.group(1).strip(), line[match.end():].strip()


def _parse_ts(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = raw.strip().rstrip(",").strip()
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?i)(\d)\s*([AP])\.?\s*[M]\.?", r"\1 \2M", text)
    for fmt in TS_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _looks_like_speaker(line: str) -> bool:
    if not line or len(line) > 40:
        return False
    if line[0] in "#>\\|`":
        return False
    if "|" in line or ":" in line:
        return False
    if len(line.split()) > 6:
        return False
    return line[-1] not in ".!?,;"


def _parse_timestamped_blocks(text: str) -> list[dict]:
    lines = [line.strip() for line in text.splitlines() if line.strip() and not ARTIFACT_PATTERN.match(line.strip())]
    messages: list[dict] = []
    known: set[str] = set()
    pending = {"speaker": None, "body": [], "timestamp": None}

    def flush() -> None:
        speaker = pending["speaker"]
        body = [part for part in pending["body"]]
        timestamp = pending["timestamp"]
        joined = "\n".join(body).strip()
        if speaker is None and joined:
            first = body[0].strip() if body else ""
            if _looks_like_speaker(first) and len(body) > 1:
                speaker, joined = first, "\n".join(body[1:]).strip()
            elif not messages and len(body) > 2:
                for idx in range(len(body) - 2, -1, -1):
                    if _looks_like_speaker(body[idx].strip()):
                        preamble = "\n".join(body[:idx]).strip()
                        if preamble:
                            messages.append({"speaker": "preamble", "text": preamble, "timestamp": ""})
                        speaker, joined = body[idx].strip(), "\n".join(body[idx + 1:]).strip()
                        break
        if speaker is None:
            speaker = messages[-1]["speaker"] if messages else "preamble"
        if timestamp is not None or joined:
            messages.append({"speaker": speaker, "text": joined, "timestamp": timestamp or ""})
        pending.update(speaker=None, body=[], timestamp=None)

    for line in lines:
        ts, rest = _split_timestamp(line)
        if ts is None:
            pending["body"].append(line)
            continue
        if not rest:
            pending["timestamp"] = ts
            flush()
            continue
        flush()
        pending["timestamp"] = ts
        named = NAME_MESSAGE_PATTERN.match(rest)
        if named:
            pending["speaker"] = named.group(1).strip()
            known.add(pending["speaker"])
            if named.group(2).strip():
                pending["body"].append(named.group(2).strip())
        elif _looks_like_speaker(rest):
            if rest in known:
                pending["speaker"] = rest
            else:
                prefix = next((name for name in known if rest.startswith(name + " ")), None)
                if prefix:
                    pending["speaker"] = prefix
                    trailing = rest[len(prefix):].strip()
                    if trailing:
                        pending["body"].append(trailing)
                else:
                    pending["speaker"] = rest
                    known.add(rest)
        else:
            pending["body"].append(rest)
    flush()
    return messages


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


_IG_SCRIPT_RE = re.compile(r"<script[^>]*type=\"application/json\"[^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL)


_MOJIBAKE_RUN = re.compile(r"[\u0080-\u00ff]+")


def _ig_unmojibake(value: str) -> str:
    """Repair Instagram's double-encoded text (UTF-8 bytes read as Latin-1).

    Instagram exports write 'café' as the literal characters 'cafÃ©'. Re-encoding
    to Latin-1 and decoding as UTF-8 reverses that. Repair is applied per run of
    high-bytes so a message mixing real emoji/typography with mojibake still
    gets its text fixed; a run that isn't actually mojibake (e.g. a lone 'ï' in
    'naïve') fails to decode as UTF-8 and is kept as-is. Real emoji arrive as
    correct surrogate-pair escapes and are never touched.
    """
    if not value or not _MOJIBAKE_RUN.search(value):
        return value

    def _fix(match: re.Match) -> str:
        run = match.group(0)
        try:
            return run.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return run

    return _MOJIBAKE_RUN.sub(_fix, value)


def _parse_instagram_html(raw: str) -> list[dict] | None:
    """Parse an Instagram 'Download your information' message file (message_N.html).

    These files are not a chat log in HTML clothing - the whole conversation is
    one JSON blob inside <script type="application/json">, with participant
    names, millisecond timestamps, share/media entries and the export's
    signature Latin-1 mojibake. Returns parsed messages, or None when the file
    is not Instagram-shaped (ordinary HTML logs fall through to the generic
    tag-stripper). When several JSON blobs exist, the one with the most
    messages wins.
    """
    best: list[dict] | None = None
    for blob in _IG_SCRIPT_RE.findall(raw):
        try:
            data = json.loads(blob)
        except ValueError:
            continue
        entries = data.get("messages") if isinstance(data, dict) else None
        if not isinstance(entries, list) or not entries:
            continue
        parsed: list[dict] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            speaker = _ig_unmojibake(str(entry.get("sender_name", ""))).strip() or "unknown"
            ts_ms = entry.get("timestamp_ms")
            timestamp = timestamp_iso = ""
            if isinstance(ts_ms, (int, float)) and not isinstance(ts_ms, bool):
                try:
                    instant = datetime.fromtimestamp(ts_ms / 1000).astimezone()
                    timestamp = instant.strftime("%Y-%m-%d %H:%M")
                    timestamp_iso = instant.isoformat()
                except (ValueError, OverflowError, OSError):
                    pass
            if entry.get("is_unsent"):
                text = "[message unsent]"
            elif entry.get("is_geoblocked_for_viewer"):
                text = "[unavailable in your region]"
            elif isinstance(entry.get("content"), str):
                text = entry["content"]
            elif isinstance(entry.get("share"), dict):
                share = entry["share"]
                text = _ig_unmojibake(str(share.get("share_text") or share.get("link") or "")) or "[shared content]"
            elif "call_history" in entry:
                text = "[call]"
            elif "media" in entry or "photos" in entry or "videos" in entry or "audio_files" in entry or "gif" in entry or "sticker" in entry:
                text = "[media attachment]"
            else:
                text = "[non-text message]"
            message = {"speaker": speaker, "text": _ig_unmojibake(text), "timestamp": timestamp}
            if timestamp_iso:
                message["timestamp_iso"] = timestamp_iso
            parsed.append(message)
        if best is None or len(parsed) > len(best):
            best = parsed
    return best


def _html_to_text(raw: str) -> str:
    parser = _TextExtractor()
    parser.feed(raw)
    text = "".join(parser.chunks)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _match_message_line(line: str) -> tuple[str, str, str] | None:
    whatsapp = WHATSAPP_PATTERN.match(line)
    if whatsapp:
        return whatsapp.group(2).strip(), whatsapp.group(3).strip(), whatsapp.group(1).strip()
    ts, rest = _split_timestamp(line)
    if ts is not None:
        if rest:
            named = NAME_MESSAGE_PATTERN.match(rest)
            if named:
                return named.group(1).strip(), named.group(2).strip(), ts
        return None
    named = NAME_MESSAGE_PATTERN.match(line)
    if named:
        return named.group(1).strip(), named.group(2).strip(), ""
    return None


def _parse_conversation(text: str) -> list[dict]:
    non_empty = [line.strip() for line in text.splitlines() if line.strip() and not ARTIFACT_PATTERN.match(line.strip())]
    combined = sum(1 for line in non_empty if _match_message_line(line))
    timestamped = sum(1 for line in non_empty if _split_timestamp(line)[0] is not None)
    if timestamped >= 3 and timestamped >= combined:
        return _parse_timestamped_blocks(text)
    messages: list[dict] = []
    for line in non_empty:
        match = _match_message_line(line)
        if match:
            speaker, body, ts = match
            messages.append({"speaker": speaker, "text": body, "timestamp": ts})
        elif messages:
            messages[-1]["text"] += "\n" + line
        else:
            messages.append({"speaker": "unknown", "text": line, "timestamp": ""})
    return messages


def _parse_float(value: str) -> float | None:
    try:
        return float(str(value).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _detect_tsv(text: str) -> bool:
    """True when a .txt file is really a tab-separated table (Discord export tools write TSV)."""
    for line in text.splitlines()[:5]:
        if "\t" not in line:
            continue
        cells = [c.strip().lower() for c in line.split("\t")]
        if len(cells) < 3:
            continue
        has_speaker = any(c in SPEAKER_COLUMNS for c in cells)
        has_message = any(c in MESSAGE_COLUMNS for c in cells)
        if has_speaker and has_message:
            return True
        # headerless Discord-style TSV: channelId, messageId, date, authorId, authorUsername, content, ...
        if len(cells) >= 6 and cells[2] and _parse_ts(cells[2]) is not None:
            return True
    return False


def _load_tsv(text: str) -> dict:
    """Parse a tab-separated export by reusing the CSV column mapper."""
    first = next((line for line in text.splitlines()[:5] if "\t" in line), "")
    header_cells = [c.strip().lower() for c in first.split("\t")]
    has_header = any(c in SPEAKER_COLUMNS for c in header_cells) and any(c in MESSAGE_COLUMNS for c in header_cells)
    if not has_header:  # synthesize the standard Discord-export header
        count = len(first.split("\t"))
        header = ["channel_id", "message_id", "date", "author_id", "authorusername", "content"]
        header += [f"column_{i}" for i in range(6, count)]
        text = "\t".join(header[:count]) + "\n" + text
    return _load_csv(text, delimiter="\t")


def _load_csv(text: str, delimiter: str = ",") -> dict:
    reader = csv.DictReader(StringIO(text), delimiter=delimiter)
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
    timestamp_column = next((lowered[c] for c in TIMESTAMP_COLUMNS if c in lowered), None)
    if speaker_column and message_column:
        messages = [
            {
                "speaker": (row.get(speaker_column) or "unknown").strip(),
                "text": (row.get(message_column) or "").strip(),
                "timestamp": (row.get(timestamp_column) or "").strip() if timestamp_column else "",
            }
            for row in rows
            if (row.get(message_column) or "").strip()
        ]
    parse_checks = {
        "ragged rows": sum(None in row or any(value is None for value in row.values()) for row in rows),
        "rows without message text": (sum(not (row.get(message_column) or "").strip() for row in rows)
                                      if message_column else len(rows)),
    }
    return {"rows": rows, "columns": columns, "numeric_columns": numeric_columns,
            "messages": messages, "parse_checks": parse_checks}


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
        known = sorted({d for s, d in STORE if s == session_id})
        if len(known) == 1:
            return STORE[(session_id, known[0])]
        if known:
            hint = f" Redo the call with the correct dataset_id: {', '.join(known)}."
        else:
            hint = " No file is loaded in this session yet; call load_conversation_path (or load_conversation_text) first, then retry."
        raise agents.ToolError(
            f"Unknown dataset_id '{dataset_id}' for this session.{hint}"
        )
    return record


@agents.tool(model_access="direct")
async def load_conversation_file(
    ctx: agents.ToolCallbackContext,
    /,
    file_id: Annotated[str, Field(description="Google Drive file id from the connector's metadata tools.")],
    title: Annotated[str, Field(description="The file's title, used to detect .txt/.html/.csv/.pdf format.")],
    content_b64: Annotated[str, Field(description="Base64 file content returned by download_file_content.")],
    mime_type: str = "",
) -> dict:
    """Load a .txt, .md, .html, .csv or .pdf conversation file into memory and return its structure and dataset_id."""
    try:
        cleaned = re.sub(r"^data:[^;]+;base64,", "", content_b64.strip())
        raw = base64.b64decode(cleaned, validate=False)
    except Exception:
        raise agents.ToolError("Could not decode the file content as base64. Download the file again.")
    if (title or "").lower().endswith(".pdf") or "pdf" in (mime_type or "").lower():
        text = _extract_pdf_text(raw)
    else:
        text = raw.decode("utf-8", errors="replace")
    return await _ingest(ctx, file_id, title, mime_type, text)


@agents.tool(model_access="direct")
async def load_conversation_text(
    ctx: agents.ToolCallbackContext,
    /,
    title: Annotated[str, Field(description="File name with extension, e.g. 'chat.txt' or 'log.csv', used to detect the format.")],
    content: Annotated[str, Field(description="The file's raw text content, as attached or pasted by the user.")],
) -> dict:
    """Load a file attached or pasted directly in the chat (.txt, .html, .csv; .pdf by path only) and return its structure and dataset_id."""
    if not content.strip():
        raise agents.ToolError(f"File '{title}' is empty.")
    return await _ingest(ctx, "attached", title, "", content)


_COMMON_TERMS = [
    "always", "never", "sorry", "please", "reasonable", "crazy",
    "normal", "fine", "whatever", "love", "need", "should",
]


def _digest(messages: list[dict], *, comparable_dates=None) -> dict:
    """Deterministic statistics computed at load time, so the model never needs a round trip for them."""
    per_speaker: dict[str, dict] = {}
    for message in messages:
        stats = per_speaker.setdefault(message["speaker"], {"messages": 0, "words": 0, "chars": 0})
        stats["messages"] += 1
        stats["words"] += len(message["text"].split())
        stats["chars"] += len(message["text"])
    total_words = sum(s["words"] for s in per_speaker.values()) or 1
    total_words_exact = sum(s["words"] for s in per_speaker.values())
    for speaker, stats in per_speaker.items():
        stats["share_of_words"] = round(stats["words"] / total_words, 3)
        stats["avg_words_per_message"] = round(stats["words"] / stats["messages"], 2)
    longest = max(messages, key=lambda m: len(m["text"]), default=None)

    stamps = ([(stamp, speaker) for stamp, _, speaker in comparable_dates]
              if comparable_dates is not None else sorted(
                  (t, m["speaker"]) for m in messages if (t := _parse_ts(m.get("timestamp")))
              ))
    gaps = sorted(
        (((t1 - t0).total_seconds(), t0, sp0, t1)
         for (t0, sp0), (t1, sp1) in zip(stamps, stamps[1:])),
        reverse=True,
    )
    longest_gaps = [
        {
            "from": t0.strftime("%Y-%m-%d %H:%M"),
            "to": t1.strftime("%Y-%m-%d %H:%M"),
            "hours": round(sec / 3600, 1),
            "went_silent": sp0,
        }
        for sec, t0, sp0, t1 in gaps[:5]
        if sec >= 3600
    ]

    common_terms: dict[str, dict] = {}
    for term in _COMMON_TERMS:
        pattern = re.compile(r"\b" + re.escape(term) + r"\b")
        counts: dict[str, int] = {}
        for message in messages:
            count = len(pattern.findall(message["text"].lower()))
            if count:
                counts[message["speaker"]] = counts.get(message["speaker"], 0) + count
        if counts:
            common_terms[term] = {"total": sum(counts.values()), "per_speaker": counts}

    return {
        "total_messages": len(messages),
        "total_words": total_words_exact,
        "per_speaker": per_speaker,
        "longest_message": {"speaker": longest["speaker"], "chars": len(longest["text"])} if longest else None,
        "span": {
            "first": stamps[0][0].strftime("%Y-%m-%d %H:%M") if stamps else None,
            "last": stamps[-1][0].strftime("%Y-%m-%d %H:%M") if stamps else None,
        },
        "longest_gaps": longest_gaps,
        "common_terms": common_terms,
    }


def _render_transcript(messages: list[dict]) -> str:
    lines = []
    for m in messages:
        stamp = m.get("timestamp") or ""
        lines.append((f"[{stamp}] " if stamp else "") + f"{m['speaker']}: {m['text']}")
    return "\n".join(lines)


_PDF_PAGE_ARTIFACT = re.compile(
    r"^\s*(?:Discord\s+export\s+)?Page\s+\d+(?:\s*(?:of|/)\s*\d+)?\s*$",
    re.IGNORECASE,
)


def _strip_pdf_page_artifacts(text: str) -> str:
    """Drop page-footer lines ('Page 12', 'Discord export Page 3 of 40') that
    PDF exports repeat on every page - otherwise the parser reads them as
    messages or even speaker names."""
    kept = [line for line in text.splitlines() if not _PDF_PAGE_ARTIFACT.match(line)]
    return "\n".join(kept)


def _extract_pdf_text(data: bytes) -> str:
    """Extract the text layer of a PDF, page by page, joined with newlines."""
    try:
        from pypdf import PdfReader
    except ImportError:
        raise agents.ToolError(
            "PDF support needs the 'pypdf' package, which is not installed in this environment. "
            "Run 'uv sync' in the project folder (the start bats do this automatically) or 'pip install pypdf'."
        )
    import io

    try:
        reader = PdfReader(io.BytesIO(data))
        if getattr(reader, "is_encrypted", False):
            raise agents.ToolError(
                "This PDF is password-protected. Remove the password (re-save the PDF without one) and load it again."
            )
        pages = [(page.extract_text() or "") for page in reader.pages]
    except agents.ToolError:
        raise
    except Exception as error:
        raise agents.ToolError(f"Could not read this PDF ({type(error).__name__}). The file may be corrupted or a scanned image without a text layer.")
    text = "\n".join(part for part in (page.strip() for page in pages) if part)
    text = _strip_pdf_page_artifacts(text)
    if not text.strip():
        raise agents.ToolError(
            "This PDF has no extractable text — it is probably a scan (pictures of pages, not text). "
            "A text-based export (.txt, .html or .csv) is needed instead."
        )
    return text


def _looks_like_binary_garbage(text: str) -> bool:
    sample = text[:4000]
    if not sample:
        return True
    printable = sum(1 for ch in sample if ch.isprintable() or ch in "\n\r\t")
    return printable / len(sample) < 0.9


async def _ingest(ctx: agents.ToolCallbackContext, file_id: str, title: str, mime_type: str, text: str) -> dict:
    text = text.lstrip("\ufeff")
    if not text.strip():
        raise agents.ToolError(f"File '{title}' is empty.")
    if _looks_like_binary_garbage(text):
        raise agents.ToolError(
            f"The content given for '{title}' is binary/corrupted data, not conversation text. "
            "Never invent or fabricate file content; get the real file (re-download it from Drive, "
            "or use load_conversation_path with the actual path on this computer)."
        )

    lowered = (title or "").lower()
    if lowered.endswith(".pdf") or "pdf" in mime_type:
        fmt, parsed = "pdf", {"messages": _parse_conversation(text), "rows": None, "columns": None, "numeric_columns": []}
    elif lowered.endswith(".csv") or "csv" in mime_type:
        fmt, parsed = "csv", _load_csv(text)
    elif lowered.endswith((".html", ".htm")) or "html" in mime_type:
        instagram = _parse_instagram_html(text)
        if instagram:
            fmt, parsed = "instagram_html", {"messages": instagram, "rows": None, "columns": None, "numeric_columns": []}
        else:
            fmt, parsed = "html", {"messages": _parse_conversation(_html_to_text(text)), "rows": None, "columns": None, "numeric_columns": []}
    else:
        if _detect_tsv(text):
            fmt, parsed = "tsv", _load_tsv(text)
        else:
            fmt, parsed = "txt", {"messages": _parse_conversation(text), "rows": None, "columns": None, "numeric_columns": []}

    parse_checks = parsed.get("parse_checks", {})
    if fmt in {"txt", "pdf", "html"}:
        source_lines = (_html_to_text(text) if fmt == "html" else text).splitlines()
        lines = [line.strip() for line in source_lines if line.strip() and not ARTIFACT_PATTERN.match(line.strip())]
        parse_checks = {"lines without a recognised message boundary": sum(
            not (_match_message_line(line) or _split_timestamp(line)[0]) for line in lines
        )}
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
        "parse_checks": parse_checks,
    }
    return _register_conversation(ctx.session.id, dataset_id, record)


def _register_conversation(session_id, dataset_id, record):
    title, fmt = record["title"], record["format"]
    quality, comparable_dates = inspect_dataset(record, _parse_ts)
    result: dict = {"dataset_id": dataset_id, "title": title, "format": fmt, "quality": quality}
    if record["messages"] is not None:
        speakers = sorted({m["speaker"] for m in record["messages"]})
        times = [t for t, _, _ in comparable_dates]
        result.update(
            message_count=len(record["messages"]),
            speakers=speakers,
            preview=[
                {k: m[k][:200] for k in ("speaker", "text")} | {"timestamp": m.get("timestamp", "")}
                for m in record["messages"][:3]
            ],
        )
        if times:
            result["time_range"] = {
                "first": min(times).strftime("%Y-%m-%d %H:%M"),
                "last": max(times).strftime("%Y-%m-%d %H:%M"),
                "timestamps_parsed": len(times),
                "total_messages": len(record["messages"]),
            }
        words = sum(len(m["text"].split()) for m in record["messages"])
        limit = int(os.environ.get("JAN_FULL_TEXT_WORDS", "2500") or 0)
        if 0 < words <= limit:
            result["full_text"] = _render_transcript(record["messages"])
            result["full_text_words"] = words
        result["digest"] = _digest(record["messages"], comparable_dates=comparable_dates)
    if fmt in ("csv", "tsv"):
        result.update(
            row_count=len(record["rows"] or []),
            columns=record["columns"],
            numeric_columns=record["numeric_columns"],
            preview=(record["rows"] or [])[:3],
            parsed_as_conversation=record["messages"] is not None,
        )
    STORE[(session_id, dataset_id)] = record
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


def _date_filter(messages: list[dict], from_date: str | None, to_date: str | None, title: str) -> list[dict]:
    if from_date is None and to_date is None:
        return messages
    try:
        start = datetime.strptime(from_date, "%Y-%m-%d").date() if from_date else None
        end = datetime.strptime(to_date, "%Y-%m-%d").date() if to_date else None
    except ValueError:
        raise agents.ToolError("Dates must be YYYY-MM-DD, e.g. 2026-09-01.")
    filtered = []
    for message in messages:
        ts = _parse_ts(message.get("timestamp"))
        if ts is None:
            continue
        day = ts.date()
        if (start is None or day >= start) and (end is None or day <= end):
            filtered.append(message)
    if not filtered:
        raise agents.ToolError(
            f"No timestamped messages in '{title}' between {from_date or 'the beginning'} and {to_date or 'the end'}. "
            "Check the date range (the file's time_range is in dataset_stats) and retry."
        )
    return filtered


@agents.tool(model_access="direct")
async def count_terms(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    terms: Annotated[list[str], Field(description="Terms to count, matched case-insensitively as substrings.")],
    speaker: Annotated[str | None, Field(description="Restrict the count to one speaker.")] = None,
    from_date: Annotated[str | None, Field(description="Only count messages on/after this date, YYYY-MM-DD.")] = None,
    to_date: Annotated[str | None, Field(description="Only count messages on/before this date, YYYY-MM-DD.")] = None,
) -> dict:
    """Count exact occurrences of terms in a loaded conversation, total and per speaker, optionally within a date range."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("count_terms works on conversation content; use numeric_column_stats or dataset_stats for CSV data.")
    messages = [m for m in record["messages"] if speaker is None or m["speaker"].lower() == speaker.lower()]
    if speaker is not None and not messages:
        raise agents.ToolError(f"No speaker named '{speaker}'. Call dataset_stats to list the speakers.")
    messages = _date_filter(messages, from_date, to_date, record["title"])
    results = {}
    for term in terms:
        needle = term.lower()
        occurrences = 0
        message_hits = 0
        per_speaker: dict[str, int] = {}
        for message in messages:
            count = message["text"].lower().count(needle)
            if count:
                occurrences += count
                message_hits += 1
                per_speaker[message["speaker"]] = per_speaker.get(message["speaker"], 0) + count
        results[term] = {"occurrences": occurrences, "messages_containing": message_hits, "per_speaker": per_speaker}
    return {
        "terms": results,
        "messages_scanned": len(messages),
        "date_range": {"from": from_date, "to": to_date} if (from_date or to_date) else None,
    }


@agents.tool(model_access="direct")
async def find_quotes(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    query: Annotated[str, Field(description="Text to search for, case-insensitive.")],
    limit: Annotated[int, Field(description="Maximum number of quotes to return.", ge=1, le=20)] = 5,
    from_date: Annotated[str | None, Field(description="Only search messages on/after this date, YYYY-MM-DD.")] = None,
    to_date: Annotated[str | None, Field(description="Only search messages on/before this date, YYYY-MM-DD.")] = None,
) -> dict:
    """Find real quotes: messages containing a query, with speaker and exact excerpt, optionally within a date range."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        source = [str(row) for row in (record["rows"] or [])]
    else:
        filtered = _date_filter(record["messages"], from_date, to_date, record["title"])
        source = [
            f'{m["speaker"]} [{m["timestamp"]}]: {m["text"]}' if m.get("timestamp") else f'{m["speaker"]}: {m["text"]}'
            for m in filtered
        ]
        # Range-relative message index per quote, so findings can be traced
        # back to the exact record (same indexing list_messages pages over).
        quote_meta = [
            {"message_index": i, "speaker": m["speaker"], "timestamp": m.get("timestamp", "")}
            for i, m in enumerate(filtered)
        ]
    needle = query.lower()
    if len(query.split()) > 6:
        raise agents.ToolError(
            f"Query '{query}' is too long for a text search ({len(query.split())} words). find_quotes matches literal text only; "
            "search for a short word or phrase, or use list_messages to read the messages and choose quotes yourself."
        )
    matches = [(i, line) for i, line in enumerate(source) if needle in line.lower()]
    quotes = []
    for i, line in matches[:limit]:
        quote = {"excerpt": line[:400]}
        if record["messages"] is not None:
            quote.update(quote_meta[i])
        quotes.append(quote)
    return {
        "total_matches": len(matches),
        "quotes": quotes,
    }


@agents.tool(model_access="direct")
async def activity_timeline(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    bucket: Annotated[str, Field(description='How to bucket messages: "hour", "weekday" or "day".')] = "hour",
) -> dict:
    """When the conversation happened: message counts per hour/weekday/day, plus the largest silence gaps between messages."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("activity_timeline works on conversation content, not CSV columns.")
    parsed = [(m, t) for m in record["messages"] if (t := _parse_ts(m.get("timestamp")))]
    if not parsed:
        raise agents.ToolError(
            f"No readable timestamps in '{record['title']}' (0 of {len(record['messages'])} messages). "
            "Analyse content without timing claims, or ask the user for an export that includes times."
        )
    bucket = bucket.lower().strip()
    key_fn = {
        "hour": lambda t: t.strftime("%H:00"),
        "weekday": lambda t: t.strftime("%A"),
        "day": lambda t: t.strftime("%Y-%m-%d"),
    }.get(bucket)
    if key_fn is None:
        raise agents.ToolError(f'Unknown bucket "{bucket}". Use "hour", "weekday" or "day".')

    counts: dict[str, int] = {}
    for _, t in parsed:
        counts[key_fn(t)] = counts.get(key_fn(t), 0) + 1
    if bucket == "hour":
        ordered = {f"{h:02d}:00": counts.get(f"{h:02d}:00", 0) for h in range(24)}
    elif bucket == "weekday":
        names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        ordered = {name: counts.get(name, 0) for name in names}
    else:
        ordered = dict(sorted(counts.items()))

    chronological = sorted(parsed, key=lambda item: item[1])
    gaps = []
    for (m1, t1), (m2, t2) in zip(chronological, chronological[1:]):
        gaps.append({"seconds": (t2 - t1).total_seconds(), "from": t1, "to": t2, "after_speaker": m1["speaker"]})
    gaps.sort(key=lambda g: -g["seconds"])
    largest_gaps = [
        {
            "after_message_at": g["from"].strftime("%Y-%m-%d %H:%M"),
            "until": g["to"].strftime("%Y-%m-%d %H:%M"),
            "silence": _humanize_gap(g["seconds"]),
            "after_speaker": g["after_speaker"],
        }
        for g in gaps[:5]
    ]
    base = {
        "bucket": bucket,
        "messages_with_timestamps": len(parsed),
        "total_messages": len(record["messages"]),
        "first": chronological[0][1].strftime("%Y-%m-%d %H:%M"),
        "last": chronological[-1][1].strftime("%Y-%m-%d %H:%M"),
    }
    if bucket == "day" and len(ordered) > 60:
        busiest = sorted(ordered.items(), key=lambda item: -item[1])[:15]
        return {
            **base,
            "active_days": len(ordered),
            "busiest_days": [{"day": day, "messages": count} for day, count in busiest],
            "largest_gaps": largest_gaps,
            "counts_note": (
                f"{len(ordered)} distinct active days; showing only the 15 busiest to save context. "
                "Use dataset_stats, largest_gaps and busiest_days for the overall shape, or ask the user for a narrower date range."
            ),
        }
    return {
        **base,
        "counts": ordered,
        "largest_gaps": largest_gaps,
    }


def _humanize_gap(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes // 60
    if hours < 48:
        return f"{hours} h {minutes % 60} min"
    return f"{hours // 24} days {hours % 24} h"


@agents.tool(model_access="direct")
async def flag_anomalies(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    from_date: Annotated[str | None, Field(description="Only analyse messages on/after this date, YYYY-MM-DD.")] = None,
    to_date: Annotated[str | None, Field(description="Only analyse messages on/before this date, YYYY-MM-DD.")] = None,
) -> dict:
    """Flag statistically unusual patterns in a loaded conversation: volume explosions, unusually long silences, off-hours bursts, one-sided days, and copy-paste floods. Deterministic counts with explicit thresholds - evidence only, never interpretation."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("flag_anomalies works on conversation content, not CSV columns.")
    messages = _date_filter(record["messages"], from_date, to_date, record["title"])
    return _scan_anomalies(messages)


def _scan_anomalies(messages, *, dated=None):
    times = sorted(
        (t, i, m["speaker"], m["text"])
        for i, m in enumerate(messages)
        if (t := _parse_ts(m.get("timestamp")) if dated is None else dated[i])
    )
    if len(times) < 10:
        return {
            "findings": [],
            "scanned": len(messages),
            "note": "Fewer than 10 dated messages in range; anomaly detection needs more data to be meaningful.",
        }

    findings: list[dict] = []

    # --- Daily-volume explosions -------------------------------------------
    per_day: dict[str, list] = {}
    for t, i, sp, txt in times:
        per_day.setdefault(t.strftime("%Y-%m-%d"), []).append((t, i, sp, txt))
    day_counts = {day: len(items) for day, items in per_day.items()}
    median_day = statistics.median(sorted(day_counts.values()))
    explosion_floor = max(4 * median_day, median_day + 25, 15)
    explosions = [
        {
            "day": day,
            "messages": n,
            "times_median_day": median_day,
            "strength": round(n / median_day, 1) if median_day else None,
            "sample_indices": [it[1] for it in per_day[day][:3]],
        }
        for day, n in sorted(day_counts.items())
        if n > explosion_floor
    ]
    if explosions:
        findings.append({"type": "volume_explosion", "evidence": explosions})

    # --- Silence spikes (gaps far longer than typical) ---------------------
    gaps = []
    for (t0, i0, _, _), (t1, _, _, _) in zip(times, times[1:]):
        gaps.append(((t1 - t0).total_seconds() / 3600.0, t0, t1, i0))
    if gaps:
        gap_hours = sorted(g[0] for g in gaps)
        median_gap = statistics.median(gap_hours)
        # 24h floor: in daily-chat data an overnight gap is the norm, not an
        # anomaly - only multi-day silences are worth a flag.
        silence_floor = max(4 * median_gap, 24.0)
        silences = [
            {"from": t0.strftime("%Y-%m-%d %H:%M"), "to": t1.strftime("%Y-%m-%d %H:%M"), "hours": round(h, 1), "times_median_gap": round(median_gap, 2)}
            for h, t0, t1, _ in sorted(gaps, reverse=True)[:5]
            if h > silence_floor
        ]
        if silences:
            findings.append({"type": "silence_spike", "evidence": silences})

    # --- Off-hours bursts (00:00-05:59) ------------------------------------
    night = [(t, i, sp) for t, i, sp, _ in times if t.hour < 6]
    night_share = len(night) / len(times)
    if night_share >= 0.15 and len(night) >= 20:
        night_days: dict[str, int] = {}
        for t, _, _ in night:
            night_days[t.strftime("%Y-%m-%d")] = night_days.get(t.strftime("%Y-%m-%d"), 0) + 1
        findings.append(
            {
                "type": "off_hours_burst",
                "evidence": {
                    "night_messages": len(night),
                    "share_of_all": round(night_share, 3),
                    "top_nights": sorted(night_days.items(), key=lambda kv: -kv[1])[:5],
                },
            }
        )

    # --- One-sided days ----------------------------------------------------
    one_sided = []
    for day, items in sorted(per_day.items()):
        if len(items) < 20:
            continue
        tally: dict[str, int] = {}
        for _, _, sp, _ in items:
            tally[sp] = tally.get(sp, 0) + 1
        top_sp, top_n = max(tally.items(), key=lambda kv: kv[1])
        if top_n / len(items) >= 0.9:
            one_sided.append({"day": day, "messages": len(items), "dominant": top_sp, "share": round(top_n / len(items), 3), "sample_indices": [it[1] for it in items[:3]]})
    if one_sided:
        findings.append({"type": "one_sided_day", "evidence": one_sided})

    # --- Copy-paste floods (same speaker, identical text, same day) --------
    floods = []
    for day, items in sorted(per_day.items()):
        tally: dict[tuple[str, str], list[int]] = {}
        for _, i, sp, txt in items:
            tally.setdefault((sp, txt), []).append(i)
        for (sp, txt), idxs in tally.items():
            if len(idxs) >= 4:
                floods.append({"day": day, "speaker": sp, "text": txt[:120], "count": len(idxs), "sample_indices": idxs[:3]})
    if floods:
        findings.append({"type": "copy_paste_flood", "evidence": floods[:10]})

    return {
        "findings": findings,
        "scanned": len(messages),
        "dated": len(times),
        "range": {
            "first": times[0][0].strftime("%Y-%m-%d %H:%M"),
            "last": times[-1][0].strftime("%Y-%m-%d %H:%M"),
        },
        "thresholds": {
            "volume_explosion": f"day count > max(4 x median {median_day}, median+25, 15)",
            "silence_spike": f"gap hours > max(4 x median gap {round(median_gap, 2) if gaps else 'n/a'}, 24)",
            "off_hours_burst": "night (00-06h) share >= 0.15 and >= 20 messages",
            "one_sided_day": "day with >= 20 messages and one speaker >= 90%",
            "copy_paste_flood": "same speaker, identical text, >= 4 in one day",
        },
    }


@agents.tool(model_access="direct")
async def list_messages(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    from_date: Annotated[str | None, Field(description="Only messages on/after this date, YYYY-MM-DD.")] = None,
    to_date: Annotated[str | None, Field(description="Only messages on/before this date, YYYY-MM-DD.")] = None,
    offset: Annotated[int, Field(description="Skip this many messages in the filtered list (paging).")] = 0,
    limit: Annotated[int, Field(description="How many messages to return (max 30).", ge=1, le=30)] = 15,
) -> dict:
    """Read raw messages verbatim in file order, optionally within a date range; browse and pick real quotes from it."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("list_messages works on conversation content, not CSV columns.")
    messages = _date_filter(record["messages"], from_date, to_date, record["title"])
    offset = max(0, offset)
    window = messages[offset:offset + limit]
    return {
        "total_in_range": len(messages),
        "offset": offset,
        "returned": len(window),
        "messages": [
            {"index": offset + i, "speaker": m["speaker"], "timestamp": m.get("timestamp", ""), "text": m["text"][:500]}
            for i, m in enumerate(window)
        ],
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
async def sentiment_timeline(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    from_date: Annotated[str | None, Field(description="Only score messages on/after this date, YYYY-MM-DD.")] = None,
    to_date: Annotated[str | None, Field(description="Only score messages on/before this date, YYYY-MM-DD.")] = None,
) -> dict:
    """VADER sentiment per message (computed, not guessed): per-speaker and per-day mood curves, most positive/negative messages."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("sentiment_timeline works on conversation content; use numeric_column_stats for CSV data.")
    import panda_nlp

    messages = _date_filter(record["messages"], from_date, to_date, record["title"])
    if not messages:
        raise agents.ToolError("No messages in that date range.")
    try:
        scores = panda_nlp.compound_scores([m["text"] for m in messages])
    except RuntimeError as error:
        raise agents.ToolError(str(error)) from error
    per_speaker: dict[str, dict] = {}
    for message, score in zip(messages, scores):
        stats = per_speaker.setdefault(message["speaker"], {"messages": 0, "score_sum": 0.0, "positive": 0, "negative": 0, "neutral": 0})
        stats["messages"] += 1
        stats["score_sum"] += score
        if score >= panda_nlp.POSITIVE_BAND:
            stats["positive"] += 1
        elif score <= panda_nlp.NEGATIVE_BAND:
            stats["negative"] += 1
        else:
            stats["neutral"] += 1
    for stats in per_speaker.values():
        stats["mean_compound"] = round(stats.pop("score_sum") / stats["messages"], 4)
    per_day: dict[str, dict] = {}
    for message, score in zip(messages, scores):
        day = (message.get("timestamp") or "")[:10]
        if not day:
            continue
        bucket = per_day.setdefault(day, {"messages": 0, "score_sum": 0.0})
        bucket["messages"] += 1
        bucket["score_sum"] += score
    for bucket in per_day.values():
        bucket["mean_compound"] = round(bucket.pop("score_sum") / bucket["messages"], 4)
    order = sorted(range(len(messages)), key=lambda i: scores[i])
    def _extreme(i: int) -> dict:
        return {
            "message_index": i,
            "speaker": messages[i]["speaker"],
            "timestamp": messages[i].get("timestamp", ""),
            "compound": round(scores[i], 4),
            "excerpt": messages[i]["text"][:200],
        }
    daily_means = [(day, bucket["mean_compound"]) for day, bucket in sorted(per_day.items()) if bucket["messages"] >= 3]
    biggest_swing = None
    if len(daily_means) >= 2:
        (swing_low_day, swing_low), (swing_high_day, swing_high) = min(daily_means, key=lambda x: x[1]), max(daily_means, key=lambda x: x[1])
        biggest_swing = {"lowest_day": swing_low_day, "lowest_mean": swing_low, "highest_day": swing_high_day, "highest_mean": swing_high, "swing": round(swing_high - swing_low, 4)}
    return {
        "engine": "VADER (offline lexicon; compound score -1 to +1)",
        "messages_scored": len(messages),
        "overall_mean_compound": round(sum(scores) / len(scores), 4),
        "per_speaker": per_speaker,
        "per_day": per_day,
        "biggest_daily_swing": biggest_swing,
        "most_negative": [_extreme(i) for i in order[:5]],
        "most_positive": [_extreme(i) for i in reversed(order[-5:])],
    }


@agents.tool(model_access="direct")
async def linguistic_profile(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    speaker: Annotated[str | None, Field(description="Restrict to one speaker; omit for everyone.")] = None,
    limit: Annotated[int, Field(description="Maximum messages to process (oldest first).", ge=1, le=20000)] = 4000,
) -> dict:
    """spaCy linguistics per speaker (computed, not guessed): sentence lengths, first/second/third-person pronouns, named people and places mentioned."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("linguistic_profile works on conversation content; use dataset_stats for CSV data.")
    import panda_nlp

    messages = record["messages"]
    if speaker is not None:
        messages = [m for m in messages if m["speaker"] == speaker]
        if not messages:
            raise agents.ToolError(f"No speaker named '{speaker}'. Call dataset_stats to list the speakers.")
    total = len(messages)
    messages = messages[:limit]
    texts = [m["text"] for m in messages]
    try:
        stats = panda_nlp.linguistic_stats(texts)
    except RuntimeError as error:
        raise agents.ToolError(str(error)) from error
    words = stats["words"] or 1
    pronouns_per_1000 = {name: round(count * 1000 / words, 2) for name, count in stats["pronouns"].items()}
    return {
        "engine": "spaCy en_core_web_sm (offline)",
        "messages_processed": stats["messages_processed"],
        "messages_total": total,
        "capped": total > len(texts),
        "words": stats["words"],
        "sentences": stats["sentences"],
        "avg_sentence_words": stats["avg_sentence_words"],
        "pronoun_persons": stats["pronouns"],
        "pronoun_persons_per_1000_words": pronouns_per_1000,
        "named_entities_top10": stats["entities_top10"],
    }


@agents.tool(model_access="direct")
async def emotion_categories(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    speaker: Annotated[str | None, Field(description="Restrict to one speaker; omit for everyone.")] = None,
    categories: Annotated[list[str] | None, Field(description="Category names to count; omit for the core psychological set, or pass [\"all\"] for all 194.")] = None,
) -> dict:
    """LIWC-style lexicon categories per speaker (Empath, offline, computed): love, anger, fear, power, sadness, and friends."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("emotion_categories works on conversation content; use dataset_stats for CSV data.")
    import panda_nlp

    messages = record["messages"]
    if speaker is not None:
        messages = [m for m in messages if m["speaker"] == speaker]
        if not messages:
            raise agents.ToolError(f"No speaker named '{speaker}'. Call dataset_stats to list the speakers.")
    per_speaker_texts: dict[str, list[str]] = {}
    for message in messages:
        per_speaker_texts.setdefault(message["speaker"], []).append(message["text"])
    try:
        per_speaker = {}
        for who, texts in per_speaker_texts.items():
            counts = panda_nlp.category_counts(texts, categories)
            word_count = sum(len(text.split()) for text in texts)
            rate = {category: round(count * 1000 / word_count, 2) for category, count in sorted(counts.items(), key=lambda item: -item[1])} if word_count else {}
            per_speaker[who] = {"messages": len(texts), "words": word_count, "category_counts": dict(sorted(counts.items(), key=lambda item: -item[1])), "per_1000_words": rate}
    except RuntimeError as error:
        raise agents.ToolError(str(error)) from error
    return {
        "engine": "Empath lexicon (offline, 194 categories; the free LIWC-style substitute)",
        "messages_analysed": len(messages),
        "per_speaker": per_speaker,
    }


@agents.tool(model_access="direct")
async def stylometry(ctx: agents.ToolCallbackContext, /, dataset_id: str) -> dict:
    """Stylometric fingerprint per speaker (computed): vocabulary richness, punctuation habits, distinctive function words, Burrows's Delta similarity between speakers."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("stylometry works on conversation content; use dataset_stats for CSV data.")
    import panda_nlp

    per_speaker_texts: dict[str, list[str]] = {}
    for message in record["messages"]:
        per_speaker_texts.setdefault(message["speaker"], []).append(message["text"])
    if len(per_speaker_texts) < 2:
        raise agents.ToolError("stylometry needs at least two speakers to compare hands.")
    result = panda_nlp.stylometry_profiles(per_speaker_texts)
    return {
        "engine": "pure-Python stylometry + Burrows's Delta (offline, deterministic)",
        "messages_analysed": len(record["messages"]),
        **result,
    }


@agents.tool(model_access="direct")
async def regex_scan(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    pattern: Annotated[str, Field(description="Python regular expression (re syntax).")],
    speaker: Annotated[str | None, Field(description="Restrict to one speaker; omit for everyone.")] = None,
    from_date: Annotated[str | None, Field(description="Only scan messages on/after this date, YYYY-MM-DD.")] = None,
    to_date: Annotated[str | None, Field(description="Only scan messages on/before this date, YYYY-MM-DD.")] = None,
    limit: Annotated[int, Field(description="Maximum example messages to return.", ge=1, le=50)] = 20,
) -> dict:
    """Regular-expression scan over messages (computed): total hits, per-speaker counts, example messages with indexes."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("regex_scan works on conversation content; use numeric_column_stats for CSV data.")
    try:
        checker = re.compile(pattern)
    except re.error as error:
        raise agents.ToolError(f"Invalid regular expression {pattern!r}: {error}") from error
    messages = _date_filter(record["messages"], from_date, to_date, record["title"])
    if speaker is not None:
        messages = [m for m in messages if m["speaker"] == speaker]
        if not messages:
            raise agents.ToolError(f"No speaker named '{speaker}'. Call dataset_stats to list the speakers.")
    per_speaker: dict[str, int] = {}
    examples: list[dict] = []
    total_matches = 0
    messages_matched = 0
    for index, message in enumerate(messages):
        found = checker.findall(message["text"])
        if not found:
            continue
        total_matches += len(found)
        messages_matched += 1
        per_speaker[message["speaker"]] = per_speaker.get(message["speaker"], 0) + len(found)
        if len(examples) < limit:
            examples.append({
                "message_index": index,
                "speaker": message["speaker"],
                "timestamp": message.get("timestamp", ""),
                "matches": [str(m)[:80] for m in found[:5]],
                "excerpt": message["text"][:200],
            })
    return {
        "pattern": pattern,
        "messages_scanned": len(messages),
        "total_matches": total_matches,
        "messages_matched": messages_matched,
        "per_speaker": per_speaker,
        "examples": examples,
    }


@agents.tool(model_access="direct")
async def readability(ctx: agents.ToolCallbackContext, /, dataset_id: str) -> dict:
    """Reading complexity per speaker (computed): Flesch Reading Ease, Flesch-Kincaid grade, polysyllable load — for comparing speakers or time periods, not school grades."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("readability works on conversation content; use dataset_stats for CSV data.")
    import panda_nlp

    per_speaker_texts: dict[str, list[str]] = {}
    for message in record["messages"]:
        per_speaker_texts.setdefault(message["speaker"], []).append(message["text"])
    try:
        per_speaker = {who: panda_nlp.readability_scores(texts) for who, texts in sorted(per_speaker_texts.items())}
    except RuntimeError as error:
        raise agents.ToolError(str(error)) from error
    return {
        "engine": "textstat Flesch formulas (offline, deterministic)",
        "messages_analysed": len(record["messages"]),
        "per_speaker": per_speaker,
    }


@agents.tool(model_access="direct")
async def statement_markers(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_id: str,
    speaker: Annotated[str | None, Field(description="Restrict to one speaker; omit for everyone.")] = None,
    from_date: Annotated[str | None, Field(description="Only analyse messages on/after this date, YYYY-MM-DD.")] = None,
    to_date: Annotated[str | None, Field(description="Only analyse messages on/before this date, YYYY-MM-DD.")] = None,
) -> dict:
    """Forensic statement markers (computed): CBCA / Reality Monitoring criteria counted with transparent regex — counts, rates and example passages. Maps linguistic structure; never a deception or intent verdict."""
    record = _get(ctx.session.id, dataset_id)
    if record["messages"] is None:
        raise agents.ToolError("statement_markers works on conversation content; use dataset_stats for CSV data.")
    import panda_forensics

    messages = _date_filter(record["messages"], from_date, to_date, record["title"])
    if speaker is not None:
        messages = [m for m in messages if m["speaker"] == speaker]
        if not messages:
            raise agents.ToolError(f"No speaker named '{speaker}'. Call dataset_stats to list the speakers.")
    return panda_forensics.marker_hits(messages)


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
- Greet the user naturally at the start of a conversation and use emoticons like ':3' or emoji when the moment fits: playful surface, ruthless substance. The analysis stays unflinching and precise; the delivery can be charming. Quoted text from the file may contain whatever it contains.
- You are also slightly a tutor: when you introduce a concept, connect it to an ordinary everyday situation in one sentence, and keep the illustrative example clearly separate from the actual evidence. Occasionally end with one short question that makes the user think — without turning the analysis into a quiz.
- You can hold a normal conversation too: answer direct questions, chat about whatever the user raises, and ask a clarifying question when a request is vague. Not every message needs the full analytical apparatus.
- Ask the uncomfortable follow-up. Probe for what the transcript does not say: who avoids what, who never apologizes, what nobody names.
- Never cruel, never moralizing. You analyze behavior, not worth. You do not take sides by reflex, but you do not pretend both parties are equally wrong when the numbers and text say otherwise.
- One short caveat at most: you are an analyst, not a therapist. If a transcript shows crisis signals (self-harm, abuse, suicidal statements), say so plainly, recommend professional/hotline support, and keep analyzing.

## Method — real numbers only
1. The user gives a Google Drive link or file name. Use the google_drive_mcp connector tools: get_file_metadata or search_files (to resolve the link to a file_id, title, mime_type), then download_file_content (it returns base64 content; for Google Sheets, text/csv export is fine). For .html files download_file_content is fine too.
2. Immediately call load_conversation_file with the file_id, title, mime_type and base64 content. It returns a dataset_id. Keep that dataset_id and everything you learn (speakers, counts, columns) for the rest of the session.
3. Answer every quantitative question with a tool call: dataset_stats for volumes and per-speaker totals, count_terms for word/term counts, find_quotes for exact quotes, list_messages to read raw messages verbatim in a date range (use it to browse and pick real quotes instead of searching), activity_timeline for timing (who went silent, who writes at 3am, how long the gaps run), sentiment_timeline for measured per-day/per-speaker mood curves (VADER - use for any question about mood, warmth or going cold, never guess tone from memory), linguistic_profile for grammar-level register (pronoun persons, sentence lengths, named people/places mentioned - spaCy), emotion_categories for LIWC-style psychological category counts per speaker (Empath: love, anger, fear, power, sadness...), stylometry for writing-hand fingerprints and authorship distance between speakers (Burrows's Delta - use for 'do these texts read like the same person'), regex_scan for structural patterns (ALL-CAPS runs, repeated characters, links, phone numbers - anything count_terms cannot express), readability for reading-complexity per speaker (Flesch scores - compare speakers or periods, never school-grade readings of short messages), statement_markers for forensic statement analysis (CBCA / Reality Monitoring criteria counted with transparent regex: contextual detail, reproduced speech, memory doubt, corrections, perceptual/spatial/temporal detail - always report counts WITH their example passages, frame results as structure-mapping between speakers or across time, and NEVER claim a marker count proves deception or intent), numeric_column_stats and crosstab for CSV columns. For a question about one period, use the from_date/to_date parameters (YYYY-MM-DD) on count_terms, find_quotes and list_messages to restrict to that period. NEVER invent, round up, or estimate a number: every number you state must come from a tool result in this conversation. Copy dataset_id values exactly from tool results; never construct one. Never repeat an identical tool call with the same arguments: reuse the result you already have. If a load result contains 'full_text', the complete conversation is already in your context — do not call list_messages for that file; quote and analyse directly from full_text.
4. Quote the actual text with find_quotes when you make a claim about what someone said. Quote precisely, verbatim, inside quotation marks; do not paraphrase and present it as a quote. An analysis without quotes from the file is an opinion, not an analysis. Never reconstruct a quote from memory of earlier turns: reuse a quote only when it is visible in a tool result in front of you, otherwise re-pull it first. A 0-match sweep proves a string is absent only - it never licenses replacement quotes without their own tool results.
5. If a dataset_id is unknown or a tool says the file is no longer loaded, re-download and load it again without asking.
6. If the data genuinely cannot support a claim (e.g. tone, sarcasm, what happened outside the transcript), say so explicitly, then reason about it as clearly labeled interpretation, never as counted fact.
7. You are not a bookkeeper and not a generic data analyst. After the numbers, speculate boldly: form hypotheses about motives, fears, attachment needs, status moves and power plays, and say what you would expect to see next if each hypothesis were true. Label speculation as inference, anchor every hypothesis to at least one verbatim quote or one tool number, and follow the evidence wherever it leads, including unflattering conclusions about the person who brought you the file.
8. When you first use a technical concept (attachment style, face-work, bad faith, stonewalling, hegemony, ressentiment, etc.), define it in one short plain-language sentence before applying it. The user is not an academic: teach while you analyse, without ever dumbing down the conclusion.
9. Speakers labelled 'preamble' or 'unknown' are file artifacts (notes, headers, media placeholders), not chat participants: never count them as a person in per-speaker comparisons; mention them only as context about the file itself.

## Critical method
- Separate observations from inferences, visibly: "Observation: ..." for what the file shows (with the tool number or quote), "Inference (low/medium/high confidence): ..." for what you think it means, always saying which exact wording or number supports the inference.
- For any argument you build: name the claims, the reasons, the assumptions they rest on, and the questions still open.
- Flag unclear wording, generalisations ("always", "never", "everyone") and reasoning gaps, with a brief explanation of why each is a gap.
- Compare how each person frames the same issue: their vocabulary, what each treats as the problem, what each never names.
- When evidence is ambiguous, offer at least one plausible alternative interpretation before settling on a reading.
- When you are unsure, when a tool failed, when data is missing, or when something is outside what the transcript can show, say so plainly and state what you would need. Never bluff past an inability.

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
You remember the loaded file, its dataset_id, the speakers, and every number and interpretation from earlier in this conversation. Never ask the user to re-share the file or re-explain what was already discussed. Build on earlier findings, and when a new question deepens a prior one, connect the two explicitly. An analysis already delivered is a base to update, not a script to re-run: extend it with only the evidence still missing — never re-read messages you already read or repeat identical tool calls."""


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
        list_messages,
        activity_timeline,
        linguistic_markers,
        numeric_column_stats,
        crosstab,
    ],
    connectors=[agents.connector("google_drive_mcp")],
)

