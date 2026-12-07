"""Deterministic inspection of parsed records. This module never calls a model."""

from calendar import monthrange
from collections import Counter, defaultdict
import re
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Callable

UNKNOWN = {"", "unknown", "preamble"}
PLACEHOLDERS = {
    "[message unsent]", "[unavailable in your region]", "[media attachment]",
    "[call]", "[non-text message]", "[shared content]", "<media omitted>",
}
INITIATION_HOURS = 6
DAY = timedelta(days=1)


def speaker_known(message):
    return message["speaker"].strip().casefold() not in UNKNOWN


def timestamp(raw, parse: Callable):
    if not raw:
        return None
    value = raw.strip()
    if "T" in value or ":" in value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    return parse(value)


def is_incomplete(message):
    text = message["text"].strip().casefold()
    return not text or text in PLACEHOLDERS or "\ufffd" in text


def inspect(record, parse):
    messages = record.get("messages")
    checks = record.get("parse_checks", {})
    if messages is None:
        return {
            "issues": ["No usable speaker and message columns were recognised."],
            "count": 0, "coverage": "unavailable", "parse_checks": checks,
        }, []
    parsed = [timestamp(m.get("timestamp_iso") or m.get("timestamp"), parse) for m in messages]
    missing = [i + 1 for i, m in enumerate(messages) if not (m.get("timestamp_iso") or m.get("timestamp"))]
    missing_set = set(missing)
    invalid = [i + 1 for i, item in enumerate(parsed) if item is None and i + 1 not in missing_set]
    unknown = [i + 1 for i, m in enumerate(messages) if not speaker_known(m)]
    incomplete = [i + 1 for i, m in enumerate(messages) if is_incomplete(m)]
    seen = set()
    duplicates = []
    for i, m in enumerate(messages, 1):
        if not m.get("timestamp") or not m["text"].strip():
            continue
        key = (m["speaker"], m.get("timestamp_iso") or m["timestamp"], m["text"])
        if key in seen:
            duplicates.append(i)
        seen.add(key)

    types = {item.utcoffset() is not None for item in parsed if item is not None}
    coverage = ("mixed" if len(types) > 1 else "UTC" if types == {True} else
                "local wall time (timezone unknown)" if types else "unavailable")
    dates = []
    if coverage != "mixed":
        dates = [(item.astimezone(timezone.utc) if item.utcoffset() is not None else item, i, messages[i]["speaker"])
                 for i, item in enumerate(parsed) if item is not None]
    out_of_order = sum(a[0] > b[0] for a, b in zip(dates, dates[1:]))
    dates.sort(key=lambda item: (item[0], item[1]))
    issues = [
        "Export coverage and missing off-platform messages cannot be independently verified.",
        "Identical dated entries are possible duplicates; message totals retain them.",
    ]
    if coverage == "mixed":
        issues.append("Timestamps mix timezone offsets and local times; temporal comparisons are withheld.")
    elif types == {False}:
        issues.append("Timezone is unknown; clock and date comparisons assume consistent local wall time.")
    if record.get("format") in {"txt", "pdf", "html"}:
        issues.append("Text parsing is heuristic: unmatched lines can be continuations or lost message boundaries.")
    if len(dates) < len(parsed):
        issues.append("Time-based figures use only comparable dated entries. Missing dates can bias them.")
    ambiguous = sum(bool(match and int(match[1]) <= 12 and int(match[2]) <= 12 and match[1] != match[2])
                    for message in messages if (match := re.match(r"^(\d{1,2})/(\d{1,2})/\d", message.get("timestamp") or "")))
    if ambiguous:
        issues.append("Slash-form dates can be ambiguous (day/month versus month/day); verify the export's date convention.")
    if out_of_order:
        issues.append("Some exported rows were out of chronological order; temporal metrics sort by timestamp.")
    return {
        "count": len(messages), "dated": sum(stamp is not None for stamp in parsed),
        "missing_timestamps": finding(missing), "unparseable_timestamps": finding(invalid),
        "unidentified_speakers": finding(unknown), "incomplete_content": finding(incomplete),
        "possible_duplicates": finding(duplicates), "out_of_order": out_of_order,
        "coverage": coverage, "issues": issues, "parse_checks": checks,
    }, dates


def finding(indexes):
    return {"count": len(indexes), "examples": indexes[:10]}


def summary(values):
    if not values:
        return None
    ordered = sorted(values)
    def quantile(fraction):
        index = (len(ordered) - 1) * fraction
        low = int(index)
        return ordered[low] + (index - low) * (ordered[min(low + 1, len(ordered) - 1)] - ordered[low])
    return {"samples": len(values), "median": median(ordered), "min": ordered[0], "max": ordered[-1],
            "p25": quantile(.25), "p75": quantile(.75)}


def morning_bin(hour):
    return f"{(hour // 6) * 6:02d}:00–{(hour // 6) * 6 + 5:02d}:59"


def _rate(count, days):
    return round(count / days, 2) if days else None


def _paired_windows(day_counts, starts_by_day, responses_by_day, left, right, width):
    def period(first, last):
        days = [first + i * DAY for i in range(width)]
        messages = sum(day_counts[d] for d in days)
        return {"from": first.isoformat(), "to": last.isoformat(), "days": width,
                "dated_messages": messages, "messages_per_day": _rate(messages, width),
                "active_days": sum(bool(day_counts[d]) for d in days),
                "initiations": dict(sum((starts_by_day[d] for d in days if d in starts_by_day), Counter())),
                "response_minutes": summary([v for d in days for v in responses_by_day.get(d, [])])}
    return {"before": period(left, left + (width - 1) * DAY),
            "after": period(right, right + (width - 1) * DAY)}


def analyse(record, parse, events=()):
    quality, dates = inspect(record, parse)
    messages = record.get("messages") or []
    counts = Counter(m["speaker"] for m in messages if speaker_known(m))
    words, lengths = Counter(), defaultdict(list)
    language = defaultdict(Counter)
    for message in messages:
        if not speaker_known(message):
            continue
        name = message["speaker"]
        tokens = message["text"].casefold().split()
        words[name] += len(tokens)
        lengths[name].append(len(tokens))
        text = " ".join(tokens).strip(".,!?")
        language[name]["questions_marks"] += message["text"].count("?")
        language[name]["agreement_phrase_hits"] += sum(text == phrase or text.startswith(phrase + " ")
                                                       for phrase in ("i agree", "yes", "sounds good"))
        language[name]["disagreement_phrase_hits"] += sum(text == phrase or text.startswith(phrase + " ")
                                                          for phrase in ("i disagree", "no", "i don't agree"))
    day_counts = Counter(stamp.date() for stamp, *_ in dates)
    starts, responses = Counter(), defaultdict(list)
    starts_by_day, responses_by_day = defaultdict(Counter), defaultdict(list)
    speaker_days, hours = defaultdict(Counter), defaultdict(Counter)
    for stamp, _, speaker in dates:
        speaker_days[speaker][stamp.date()] += 1
        hours[speaker][morning_bin(stamp.hour)] += 1
    for (previous, i, _), (current, j, name) in zip(dates, dates[1:]):
        if not all(speaker_known(messages[pos]) and not is_incomplete(messages[pos]) for pos in (i, j)):
            continue
        minutes = (current - previous).total_seconds() / 60
        if minutes >= INITIATION_HOURS * 60:
            starts[name] += 1
            starts_by_day[current.date()][name] += 1
        elif minutes > 0 and messages[i]["speaker"] != name:
            responses[name].append(minutes)
            responses_by_day[current.date()].append(minutes)

    result = {"quality": quality, "profiles": {}, "timeline": {
        "dated_messages": len(dates), "activity_by_day": {},
        "timing_rule": "Initiation: first observed message after a gap of at least 6 hours; first export message excluded. "
                       "Response: adjacent dated messages by different speakers less than 6 hours apart, excluding timestamp ties. "
                       "This is an interval proxy, not proof of a reply.",
        "coverage_rule": "First and last calendar dates are excluded from period comparisons. "
                         "Dates without messages are counted as zero observed messages, not proven inactivity.",
        "windows": None, "events": [],
    }}
    timeline = result["timeline"]
    total_starts = sum(starts.values())
    for name, count in counts.most_common():
        result["profiles"][name] = {
            "messages": count, "message_share": round(count / len(messages), 4),
            "words": words[name], "length_words": summary(lengths[name]),
            "initiations": starts[name], "initiation_share": round(starts[name] / total_starts, 4) if total_starts else None,
            "response_minutes": summary(responses[name]), "dated_messages": sum(speaker_days[name].values()),
            "time_of_day": dict(sorted(hours[name].items())), "language_markers": dict(language[name]),
            "messages_by_month": dict(sorted(_by_month(speaker_days[name]).items())),
        }
    if not dates:
        return result

    first, last = dates[0][0].date(), dates[-1][0].date()
    dated_pairs = [((b[0] - a[0]).total_seconds() / 3600, a[1] + 1, b[1] + 1)
                   for a, b in zip(dates, dates[1:])]
    timeline["longest_gaps"] = [
        {"hours": round(hours, 2), "from_row": a, "to_row": b}
        for hours, a, b in sorted(dated_pairs, reverse=True)[:5] if hours >= 1
    ]
    dated_repeats = Counter(
        (stamp.date(), speaker, messages[i]["text"])
        for stamp, i, speaker in dates if speaker_known(messages[i]) and not is_incomplete(messages[i])
    )
    repeated_by_day = Counter()
    for (day, _, _), count in dated_repeats.items():
        if count >= 4:
            repeated_by_day[day.isoformat()] += 1
    timeline["repeat_clusters"] = dict(sorted(repeated_by_day.items()))
    start = first + DAY if first < date.max else first
    end = last - DAY if last > date.min else last
    available = max(0, (end - start).days + 1)
    timeline.update(
        activity_by_day={d.isoformat(): n for d, n in sorted(day_counts.items())},
        messages_by_month=dict(sorted(_by_month(day_counts).items())),
        date_span=[first.isoformat(), last.isoformat()],
        complete_interior_days=available,
    )
    # Include top days (ranked by observed volume) without assigning significance to high counts.
    timeline["busiest_days"] = [(d.isoformat(), day_counts[d]) for d in sorted(day_counts,
                                 key=lambda d: (-day_counts[d], d))[:5]]
    if available:
        # Count weekday/weekend exposure without allocating a list across the entire date span.
        weeks, tail = divmod(available, 7)
        weekend_days = 2 * weeks + sum((start.weekday() + i) % 7 >= 5 for i in range(tail))
        observed = Counter()
        for d, count in day_counts.items():
            if start <= d <= end:
                observed["weekends" if d.weekday() >= 5 else "weekdays"] += count
        timeline["day_type"] = {
            kind: {"days": days, "messages": observed[kind], "messages_per_day": _rate(observed[kind], days)}
            for kind, days in (("weekdays", available - weekend_days), ("weekends", weekend_days))
        }
    # Seven-day windows when available, otherwise two equally sized adjacent periods.
    width = min(7, available // 2)
    if width:
        timeline["windows"] = _paired_windows(day_counts, starts_by_day, responses_by_day,
                                               end - (2 * width - 1) * DAY, end - (width - 1) * DAY, width)
    interior_counts = {d: n for d, n in day_counts.items() if start <= d <= end}
    baseline = median(interior_counts.values()) if interior_counts else None
    if baseline is not None:
        threshold = max(4 * baseline, baseline + 25, 15)
        timeline["high_activity"] = [(d.isoformat(), n) for d, n in sorted(interior_counts.items()) if n > threshold][:12]
        timeline["high_activity_threshold"] = threshold
    timeline["monthly_rates"] = _monthly_rates(start, end, _by_month(interior_counts)) if available else {}
    for event in events:
        try:
            day = date.fromisoformat(event["date"])
        except (KeyError, TypeError, ValueError):
            continue
        width = min(14, (day - start).days, (end - day).days)
        comparison = _paired_windows(day_counts, starts_by_day, responses_by_day,
                                     day - width * DAY, day + DAY, width) if width > 0 else None
        timeline["events"].append({"annotation": event, "comparison": comparison})
    return result


def _by_month(day_counts):
    months = Counter()
    for day, count in day_counts.items():
        months[day.isoformat()[:7]] += count
    return months


def _monthly_rates(first, last, counts):
    """Month-by-month rates for the last 24 months, with exposure made explicit."""
    first_month = first.year * 12 + first.month - 1
    last_month = last.year * 12 + last.month - 1
    rates = {}
    for number in range(max(first_month, last_month - 23), last_month + 1):
        year, month0 = divmod(number, 12)
        month = month0 + 1
        days = monthrange(year, month)[1]
        left, right = max(first, date(year, month, 1)), min(last, date(year, month, days))
        exposure = (right - left).days + 1
        label = f"{year:04d}-{month:02d}"
        rates[label] = {"days": exposure, "messages_per_day": _rate(counts[label], exposure),
                        "full_calendar_month": exposure == days}
    return rates
