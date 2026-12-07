"""Local imports and anomaly reports for a set of conversation export pages."""
import hashlib
import json
import re
from collections import Counter
from datetime import timezone
from pathlib import Path
from uuid import uuid4

import jan_chat
import main
from panda_analysis import speaker_known, timestamp

PAGE = re.compile(r"message_(\d+)$", re.I)
RANGE = re.compile(r"\bmessage_(\d+)(?:\.(?:html?|txt|csv|pdf|md))?\s*(?:to|through|[-–—])\s*message_(\d+)\b", re.I)
ANOMALY_REQUEST = re.compile(r"^\s*(?:please\s+)?(?:(?:find|flag|scan for|show|check for|list|look for)\s+(?:(?:me|any|the)\s+)?(?:anomal(?:y|ies)|unusual patterns)|anomaly scan)\b", re.I)


async def load_pages(session_id, paths):
    paths = list(dict.fromkeys(Path(p).resolve() for p in paths))
    if len({p.parent for p in paths}) != 1 or len({p.name.casefold() for p in paths}) != len(paths):
        raise jan_chat.agents.ToolError("Choose files from one conversation folder with distinct filenames.")
    numbered = [int(match[1]) for p in paths if (match := PAGE.fullmatch(p.stem))]
    if len(set(numbered)) != len(numbered):
        raise jan_chat.agents.ToolError("Choose only one copy of each numbered conversation page.")
    if len(numbered) == len(paths):
        paths.sort(key=lambda p: -int(PAGE.fullmatch(p.stem)[1]))
    temporary = "local-import-" + uuid4().hex
    agents = jan_chat.agents
    ctx = agents.ToolCallbackContext(agents.CallbackSession(temporary, "batch"), tool_call_id="batch")
    rows, checks, identities = [], Counter(), []
    try:
        for path in paths:
            data = await jan_chat.load_conversation_path(ctx, str(path))
            parsed = main.STORE.pop((temporary, data["dataset_id"]))
            if not parsed["messages"] or not any(speaker_known(row) for row in parsed["messages"]):
                raise agents.ToolError(f"{path.name} did not contain recognisable conversation messages. No batch was imported.")
            identities.append((path.name, data["dataset_id"]))
            rows.extend(dict(row, source_file=path.name) for row in parsed["messages"])
            checks.update(parsed["parse_checks"])
    finally:
        for key in [key for key in main.STORE if key[0] == temporary]:
            main.STORE.pop(key, None)
    dates = [timestamp(row.get("timestamp_iso") or row.get("timestamp"), main._parse_ts) for row in rows]
    if rows and all(dates) and len({d.utcoffset() is None for d in dates}) == 1:
        rows = [row for _, row in sorted(zip(dates, rows), key=lambda item: item[0])]
    dataset_id = "batch-" + hashlib.sha256(json.dumps(identities).encode()).hexdigest()[:20]
    names = [path.name for path in paths]
    result = main._register_conversation(session_id, dataset_id, {
        "file_id": "local-batch", "format": "batch", "title": f"{len(names)} conversation files",
        "mime_type": "text/plain", "messages": rows, "parse_checks": dict(checks),
        "rows": None, "columns": None, "numeric_columns": [], "raw_text": None, "source_files": names,
    })
    result["source_files"] = names
    result["speakers"] = sorted({row["speaker"] for row in rows if speaker_known(row)})
    return result


class ScopeError(ValueError):
    """The requested range cannot be resolved against the active files."""


def resolve_file_scope(question, record):
    files = record.get("source_files", [record["title"]])
    if span := RANGE.search(question):
        lo, hi = sorted(map(int, span.groups()))
        numbers = {int(m[1]): file for file in files if (m := PAGE.fullmatch(Path(file).stem))}
        present = {n for n in numbers if lo <= n <= hi}
        if len(present) != hi - lo + 1:
            raise ScopeError(f"The active import does not contain all pages from message_{lo} through message_{hi}. "
                             "Select them together in Chat and try again.")
        return [numbers[n] for n in sorted(present, reverse=True)]
    return None


def anomaly_report(question, record):
    files = record.get("source_files", [record["title"]])
    try:
        selected = resolve_file_scope(question, record)
    except ScopeError as error:
        return str(error)
    if selected is None:
        if re.search(r"\bmessage_\d+\b", question, re.I):
            return "For a numbered file range, write it as message_14 to message_10. Select those files together in Chat."
        selected = files
    scope = set(selected)
    messages = [row for row in (record.get("messages") or []) if row.get("source_file", files[0]) in scope]
    dates = [timestamp(row.get("timestamp_iso") or row.get("timestamp"), main._parse_ts) for row in messages]
    clock = {date.utcoffset() is not None for date in dates if date is not None}
    lines = [f"Local anomaly scan · {len(selected)} file(s) · {len(messages):,} messages",
             "Files: " + ", ".join(selected[:20]) + (" …" if len(selected) > 20 else "")]
    if len(clock) > 1:
        return "\n\n".join(lines + ["Timing scan withheld: these files mix timezone-aware and local timestamps."])
    if clock == {True}:
        dates = [date.astimezone(timezone.utc) if date is not None else None for date in dates]
        lines.append("Dated patterns use UTC.")
    result = main._scan_anomalies(messages, dated=dates)
    if result.get("note"):
        lines.append(result["note"])
    elif not result["findings"]:
        lines.append("No patterns crossed the scan thresholds in this selection.")
    else:
        for finding in result["findings"]:
            label = finding["type"].replace("_", " ").capitalize()
            details = []
            items = finding["evidence"]
            if isinstance(items, dict):
                items = [items]
            for item in items[:6]:
                details.append(", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in item.items()
                                         if isinstance(v, (int, float)) or k in {"day", "speaker", "from", "to"}))
            lines.append(label + " · " + str(len(items)) + " occurrence(s)" +
                         ("\n" + "\n".join(detail for detail in details if detail) if any(details) else ""))
    return "\n\n".join(lines)
