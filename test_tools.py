"""Tests for the fixed loading/analysis tools. Run: uv run python test_tools.py"""

import asyncio
import json
import base64
import os
import sys
from datetime import datetime, timedelta

import main
import panda_nlp

# NLP_TXT: fully fictional, strong unambiguous sentiment/category signal so
# the lexicon engines have something deterministic to find.
NLP_TXT = """[2026-03-01 10:00] Rowan: I love this so much, best day ever!! :)
[2026-03-01 10:05] Sage: I am furious with you. I hate being ignored, it makes me sad and afraid.
[2026-03-01 10:10] Rowan: Dont be angry. I was thinking about you all day.
[2026-03-02 09:00] Sage: Fine. Im still hurt but I forgive you.
"""

TXT = """[2026-01-05 09:12] Ana: You never listen to me anymore.
[2026-01-05 09:20] Ben: I literally answered you this morning. Whatever.
[2026-01-05 09:21] Ana: Whatever? That's your whole answer? You always do this, you always shut down.
[2026-01-05 09:35] Ben: Fine. Sorry. Can we not do this now, I'm at work.
[2026-01-05 09:36] Ana: Fine.
"""

HTML = """<html><head><style>body{color:red}</style></head><body>
<p>Ana: I feel like I am the only one trying.</p>
<div>Ben: That is not fair. I fixed the thing you asked about.</div>
<p>Ana: Only after I asked four times.</p>
</body></html>"""

CSV = """speaker,message,sentiment_score,day
Ana,"You never listen",0.2,1
Ben,"I answered you",0.4,1
Ana,"You always shut down",0.1,2
Ben,"Sorry. I am tired.",0.6,2
Ana,"Fine.",0.5,3
"""

IG_HTML = """<html><body>
<div>Jane Doe</div><div>hey, are you ok? you went quiet</div><div>Sent: 25 Jun 2023, 14:32</div>
<div>Jane Doe</div><div>hello?</div><div>Sent: 25 Jun 2023, 18:10</div>
<div>John Smith</div><div>sorry, been swamped. I'm fine</div><div>Sent: 26 Jun 2023, 09:02</div>
</body></html>"""

# Real Instagram export shape (message_N.html): the whole conversation is one
# JSON blob inside <script type="application/json">, with millisecond
# timestamps, share/media entries and Instagram's Latin-1 mojibake. Fully
# fictional: Rowan and Marlow plan a ceramic-studio visit.
def _ig_json_html() -> str:
    import json as _json
    data = {
        "participants": [{"name": "spomgebop1926"}, {"name": "mudflaps1.0"}],
        "messages": [
            {"sender_name": "mudflaps1.0", "timestamp_ms": 1735000000000, "content": "caf\u00c3\u00a9 at the studio? (mojibake for caf\u00e9)"},
            {"sender_name": "spomgebop1926", "timestamp_ms": 1735000060000, "content": "yes!! booking for saturday"},
            {"sender_name": "mudflaps1.0", "timestamp_ms": 1735000120000, "share": {"link": "https://example.com/studio", "share_text": "Ceramic Studio \u2013 \u00c3\u00a9toile"}},
            {"sender_name": "spomgebop1926", "timestamp_ms": 1735000180000, "is_unsent": True},
            {"sender_name": "mudflaps1.0", "timestamp_ms": 1735000240000, "media": {"uri": "media/others/123.jpg", "creation_timestamp": 1735000000}},
        ],
    }
    blob = _json.dumps(data).replace("</", "<\\/")
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8' /></head><body>"
        f"<script type=\"application/json\">{blob}</script>"
        "</body></html>"
    )

DCE_TXT = """[31-Dec-25 11:59 PM] Jane: merry christmas eve!
[01-Jan-26 12:01 AM] John: happy new year
[01-Jan-26 12:03 AM] Jane: you stayed up too
"""

# Discord-export-style TSV (tab-separated table with a header row). Fully fictional:
# Rowan and Sage run a community garden and argue about the watering rota.
TSV_HEADER = "channelId\tmessageId\tdate\tauthorId\tauthorUsername\tcontent\tattachments\treferenceMessageId\tapplication_id\tsticker_id"


def _tsv_row(date: str, author: str, content: str, index: int) -> str:
    return f"1234567890\t{900000000 + index}\t{date}\t{100 if author == 'Rowan' else 200}\t{author}\t{content}\t\t\t\t"


TSV = "\n".join(
    [
        TSV_HEADER,
        _tsv_row("3/14/2021, 9:01:29 AM", "Rowan", "did you water the beds yesterday", 1),
        _tsv_row("3/14/2021, 9:02:02 AM", "Sage", "I did!! all six", 2),
        _tsv_row("3/14/2021, 9:02:40 AM", "Rowan", "the tomato bed was dry this morning", 3),
        _tsv_row("3/14/2021, 9:03:15 AM", "Sage", "thats the drainage, not the watering", 4),
        _tsv_row("3/14/2021, 9:04:00 AM", "Rowan", "fine. sorry. I will fix the drainage then", 5),
        _tsv_row("3/15/2021, 8:15:10 PM", "Sage", "drainage is fixed btw, you were right", 6),
        _tsv_row("3/15/2021, 8:16:44 PM", "Rowan", "told you :P", 7),
    ]
) + "\n"

# Same data with no header row (some export tools omit it).
TSV_NO_HEADER = "\n".join(line for line in TSV.strip().splitlines()[1:]) + "\n"

DCE_AUTHOR_LINE = """[31-Dec-25 11:59 PM] Jane
merry christmas eve!
[01-Jan-26 12:01 AM] John
happy new year
[01-Jan-26 12:03 AM] Jane
you stayed up too
"""

CSV_TS = """author,message,timestamp
Ana,hey there,2026-01-05 08:00
Ben,morning,2026-01-05 08:05
Ana,did you sleep,2026-01-05 08:06
"""

NOTE_FILE = """Note for AI: Conversation is earliest message first. read it backwards, taking note of the timestamps.

Amber
Alrighty seeya
Nov 29, 2026 1:38 am
B
Anyways i will try to construct a recollection of the past
Nov 29, 2026 1:37 am
Amber
Mayhaps
Nov 29, 2026 1:31 am
B
Reacted \U0001f9a6 to your message 
Nov 29, 2026 1:24 am
"""

DISCORD_MD = r"""## A. Prompts for the GUI

> You are a conversation analyst. Analyse the excerpt below for power imbalance.

\---

Provenance: Discord message export, channel 804690953428271135, covering June 25, 2021. Author key: 794555351290478622 = Amber (psychicanomaly), 456226577798135808 = B (Deleted User).

=== BLOCK 1: June 25, 2021, ~2:25-2:31 PM ===

6/25/2021, 2:25:44 PM | Deleted User

I usually do

Message ID: 857838953342959628

Author ID: 456226577798135808

6/25/2021, 2:26:57 PM | psychicanomaly

fucc you

Message ID: 857839260807200788

Author ID: 794555351290478622

Discord export

Page 54--- Page 132 ---

6/25/2021, 2:27:06 PM | Deleted User

okie

Message ID: 857839299826942002

Author ID: 456226577798135808

6/25/2021, 2:27:09 PM | Deleted User marriage included

Message ID: 857839309405945916

Author ID: 456226577798135808

6/25/2021, 2:27:20 PM | psychicanomaly

Hmph

Message ID: 857839355522580490

Author ID: 794555351290478622
"""

MIXED_FILE = """Macaulay Culkin Breaks His Silence: the star opens up about fame
Directly: he said he never wanted this life
Update: the interview aired last night
Amber
Alrighty seeya
Nov 29, 2026 1:38 am
B
Anyways i will try to construct a recollection
Nov 29, 2026 1:37 am
Amber
Mayhaps
Nov 29, 2026 1:31 am
"""


async def run() -> None:
    txt = await main.load_conversation_file(
        file_id="f1", title="chat.txt", content_b64=base64.b64encode(TXT.encode()).decode()
    )
    assert txt["format"] == "txt" and txt["message_count"] == 5, txt
    assert txt["speakers"] == ["Ana", "Ben"], txt["speakers"]
    assert "full_text" in txt and txt["full_text_words"] > 0, txt.keys()
    assert "Ana:" in txt["full_text"] and "[" in txt["full_text"], txt["full_text"]
    digest = txt["digest"]
    assert digest["per_speaker"]["Ana"]["messages"] == 3, digest
    assert digest["per_speaker"]["Ana"]["share_of_words"] > 0
    assert digest["longest_gaps"] == [], digest["longest_gaps"]
    assert digest["common_terms"]["whatever"]["total"] == 2, digest["common_terms"]
    assert digest["common_terms"]["whatever"]["per_speaker"] == {"Ben": 1, "Ana": 1}
    assert digest["total_messages"] == 5, digest
    expected_words = sum(
        len(line.split(": ", 1)[1].split()) for line in TXT.strip().splitlines()
    )
    assert digest["total_words"] == expected_words, digest
    assert digest["span"]["first"] and digest["span"]["last"], digest
    assert digest["per_speaker"]["Ana"]["avg_words_per_message"] > 0, digest
    assert digest["longest_message"]["speaker"] in {"Ana", "Ben"}, digest

    stats = await main.dataset_stats(dataset_id=txt["dataset_id"])
    assert stats["total_messages"] == 5 and stats["total_words"] > 0
    assert stats["per_speaker"]["Ana"]["messages"] == 3 and stats["per_speaker"]["Ben"]["messages"] == 2, stats

    counts = await main.count_terms(dataset_id=txt["dataset_id"], terms=["whatever", "always", "sorry"])
    assert counts["terms"]["whatever"]["occurrences"] == 2, counts
    assert counts["terms"]["always"]["occurrences"] == 2
    assert counts["terms"]["sorry"]["occurrences"] == 1
    only_ben = await main.count_terms(dataset_id=txt["dataset_id"], terms=["sorry"], speaker="Ben")
    assert only_ben["terms"]["sorry"]["per_speaker"] == {"Ben": 1}

    quotes = await main.find_quotes(dataset_id=txt["dataset_id"], query="shut down", limit=2)
    assert quotes["total_matches"] == 1 and "shut down" in quotes["quotes"][0]["excerpt"], quotes
    # Evidence traceability: every quote carries its record index, speaker and timestamp.
    q = quotes["quotes"][0]
    assert q["message_index"] == 2 and q["speaker"] == "Ana" and q["timestamp"] == "2026-01-05 09:21", q

    listed = await main.list_messages(dataset_id=txt["dataset_id"], limit=3)
    assert [m["index"] for m in listed["messages"]] == [0, 1, 2], listed
    assert listed["messages"][2]["text"].startswith("Whatever?"), listed

    html = await main.load_conversation_file(
        file_id="f2", title="export.html", content_b64=base64.b64encode(HTML.encode()).decode(), mime_type="text/html"
    )
    assert html["format"] == "html" and html["message_count"] == 3, html
    assert html["speakers"] == ["Ana", "Ben"], html

    csv_load = await main.load_conversation_file(
        file_id="f3", title="log.csv", content_b64=base64.b64encode(CSV.encode()).decode()
    )
    assert csv_load["format"] == "csv" and csv_load["row_count"] == 5, csv_load
    assert csv_load["parsed_as_conversation"] is True, csv_load
    assert csv_load["numeric_columns"] == ["sentiment_score", "day"], csv_load

    col = await main.numeric_column_stats(dataset_id=csv_load["dataset_id"], column="sentiment_score")
    assert col["stats"]["count"] == 5
    assert abs(col["stats"]["mean"] - 0.36) < 1e-6, col
    assert col["stats"]["min"] == 0.1 and col["stats"]["max"] == 0.6

    cross = await main.crosstab(dataset_id=csv_load["dataset_id"], column_a="speaker", column_b="day")
    assert cross["table"]["Ana"]["1"] == 1 and cross["table"]["Ben"]["2"] == 1, cross
    assert cross["total_pairs"] == 5

    ig = await main.load_conversation_file(
        file_id="f4", title="messages.html", content_b64=base64.b64encode(IG_HTML.encode()).decode(), mime_type="text/html"
    )
    assert ig["message_count"] == 3, ig
    assert ig["speakers"] == ["Jane Doe", "John Smith"], ig
    assert ig["time_range"]["first"] == "2023-06-25 14:32" and ig["time_range"]["last"] == "2023-06-26 09:02", ig

    # Real Instagram export (message_N.html): JSON blob in a script tag.
    # Millisecond timestamps become datetimes, mojibake is repaired
    # ('caf\u00c3\u00a9' -> 'caf\u00e9'), and share/unsent/media entries keep their
    # place in the timeline instead of vanishing.
    ig_real = await main.load_conversation_file(
        file_id="f7", title="message_1.html", content_b64=base64.b64encode(_ig_json_html().encode()).decode(), mime_type="text/html"
    )
    assert ig_real["format"] == "instagram_html", ig_real
    assert ig_real["message_count"] == 5, ig_real
    assert sorted(ig_real["speakers"]) == ["mudflaps1.0", "spomgebop1926"], ig_real
    from datetime import datetime as _dt
    expected_first = _dt.fromtimestamp(1735000000000 / 1000).strftime("%Y-%m-%d %H:%M")
    assert ig_real["time_range"]["first"] == expected_first, ig_real["time_range"]
    real_messages = (await main.list_messages(dataset_id=ig_real["dataset_id"], limit=5))["messages"]
    assert "caf\u00e9 at the studio" in real_messages[0]["text"], real_messages[0]
    assert "Ceramic Studio \u2013 \u00e9toile" in real_messages[2]["text"], real_messages[2]
    assert real_messages[3]["text"] == "[message unsent]", real_messages[3]
    assert real_messages[4]["text"] == "[media attachment]", real_messages[4]

    dce = await main.load_conversation_file(
        file_id="f5", title="channel.txt", content_b64=base64.b64encode(DCE_TXT.encode()).decode()
    )
    assert dce["message_count"] == 3 and dce["speakers"] == ["Jane", "John"], dce
    assert dce["time_range"]["first"] == "2025-12-31 23:59", dce

    dce2 = await main.load_conversation_file(
        file_id="f6", title="channel2.txt", content_b64=base64.b64encode(DCE_AUTHOR_LINE.encode()).decode()
    )
    assert dce2["message_count"] == 3 and dce2["speakers"] == ["Jane", "John"], dce2

    csv_ts = await main.load_conversation_file(
        file_id="f7", title="log_ts.csv", content_b64=base64.b64encode(CSV_TS.encode()).decode()
    )
    assert csv_ts["parsed_as_conversation"] is True and csv_ts["time_range"]["first"] == "2026-01-05 08:00", csv_ts

    timeline = await main.activity_timeline(dataset_id=txt["dataset_id"], bucket="hour")
    assert timeline["counts"]["09:00"] == 5, timeline
    assert timeline["largest_gaps"][0]["silence"] == "14 min", timeline
    by_day = await main.activity_timeline(dataset_id=txt["dataset_id"], bucket="day")
    assert by_day["counts"] == {"2026-01-05": 5}, by_day

    note = main._parse_conversation(NOTE_FILE)
    assert [m["speaker"] for m in note] == ["preamble", "Amber", "B", "Amber", "B"], note
    assert note[0]["text"].startswith("Note for AI:") and note[1]["text"] == "Alrighty seeya", note
    assert note[1]["timestamp"] == "Nov 29, 2026 1:38 am", note
    assert "Reacted" in note[-1]["text"], note

    mixed = main._parse_conversation(MIXED_FILE)
    assert len(mixed) == 4 and {m["speaker"] for m in mixed} == {"preamble", "Amber", "B"}, mixed
    assert mixed[0]["text"].startswith("Macaulay"), mixed

    discord_md = main._parse_conversation(DISCORD_MD)
    assert [m["speaker"] for m in discord_md] == ["preamble", "Deleted User", "psychicanomaly", "Deleted User", "Deleted User", "psychicanomaly"], discord_md
    assert discord_md[1]["text"] == "I usually do" and discord_md[1]["timestamp"] == "6/25/2021, 2:25:44 PM", discord_md
    assert discord_md[2]["text"] == "fucc you", discord_md
    assert discord_md[4]["text"] == "marriage included", discord_md
    assert main._parse_ts(discord_md[1]["timestamp"]) is not None, discord_md

    start = datetime(2026, 1, 1, 10, 0)
    long_file = "\n".join(
        f"[{(start + timedelta(days=i)).strftime('%Y-%m-%d %H:%M')}] Ana: day {i} note" for i in range(70)
    ) + "\n"
    os.environ["JAN_FULL_TEXT_WORDS"] = "1"
    long_load = await main.load_conversation_file(
        file_id="f8", title="long.txt", content_b64=base64.b64encode(long_file.encode()).decode()
    )
    os.environ.pop("JAN_FULL_TEXT_WORDS", None)
    assert "full_text" not in long_load
    assert "digest" in long_load and long_load["digest"]["per_speaker"]["Ana"]["messages"] == 70
    long_timeline = await main.activity_timeline(dataset_id=long_load["dataset_id"], bucket="day")
    assert "counts" not in long_timeline and long_timeline["active_days"] == 70, long_timeline
    assert len(long_timeline["busiest_days"]) == 15 and long_timeline["busiest_days"][0]["messages"] == 1
    assert "full_text" not in long_load, long_load.keys()

    bom_load = await main.load_conversation_file(
        file_id="f9", title="bom.txt", content_b64=base64.b64encode(("\ufeff" + TXT).encode("utf-8")).decode()
    )
    assert not bom_load["preview"][0]["text"].startswith("\ufeff"), bom_load["preview"][0]

    # PDF loading: a real (tiny, two-page) PDF fixture with the same fictional
    # Rowan/Sage garden chat. Text is extracted with pypdf, then parsed like a .txt.
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "discord-sample.pdf"), "rb") as handle:
        pdf_bytes = handle.read()
    pdf_load = await main.load_conversation_file(
        file_id="f10", title="discord-sample.pdf", content_b64=base64.b64encode(pdf_bytes).decode(), mime_type="application/pdf"
    )
    assert pdf_load["format"] == "pdf", pdf_load
    assert pdf_load["message_count"] == 7, pdf_load
    assert pdf_load["speakers"] == ["Rowan", "Sage"], pdf_load["speakers"]
    assert pdf_load["time_range"]["first"] == "2021-03-14 09:01", pdf_load["time_range"]
    assert pdf_load["time_range"]["last"] == "2021-03-15 20:16", pdf_load["time_range"]
    assert pdf_load["digest"]["per_speaker"]["Sage"]["messages"] == 3, pdf_load["digest"]
    pdf_counts = await main.count_terms(dataset_id=pdf_load["dataset_id"], terms=["drainage"])
    assert pdf_counts["terms"]["drainage"]["occurrences"] == 3, pdf_counts
    assert pdf_counts["terms"]["drainage"]["per_speaker"] == {"Sage": 2, "Rowan": 1}, pdf_counts

    # --- flag_anomalies: deterministic outlier detection on a crafted month --
    # Jan 1-14 quiet (4/day), Jan 15 explosion (40), Jan 17-18 silence,
    # Jan 19 night burst (30 msgs 02:00-03:29), Jan 20 one-sided day (25x Ana),
    # Jan 21 copy-paste flood (5x identical).
    lines: list[str] = []

    def _add(day: str, start_h: int, start_m: int, n: int, step_min: int, speakers: list[str], text_fn) -> None:
        base = datetime(2026, int(day.split("-")[0]), int(day.split("-")[1]), start_h, start_m)
        for k in range(n):
            t = base + timedelta(minutes=step_min * k)
            lines.append(f"[{t.strftime('%Y-%m-%d %H:%M')}] {speakers[k % len(speakers)]}: {text_fn(k)}")

    quiet_speakers = ["Ana", "Ben"]
    for d in range(1, 15):
        _add(f"01-{d:02d}", 10, 0, 4, 5, quiet_speakers, lambda k: f"quiet day note {k}")
    _add("01-15", 10, 0, 40, 1, ["Ana", "Ben"], lambda k: f"explosion message {k}")
    _add("01-16", 10, 0, 4, 5, quiet_speakers, lambda k: f"aftermath {k}")
    _add("01-19", 2, 0, 30, 3, ["Ana"], lambda k: f"night thought {k}")
    _add("01-20", 10, 0, 25, 2, ["Ana"], lambda k: f"one sided point {k}")
    _add("01-21", 9, 0, 5, 1, ["Ana"], lambda k: "i take it back")
    anomaly_text = "\n".join(lines) + "\n"

    anomalies = await main.load_conversation_file(
        file_id="f11", title="anomalies.txt", content_b64=base64.b64encode(anomaly_text.encode()).decode()
    )
    flagged = await main.flag_anomalies(dataset_id=anomalies["dataset_id"])
    types = {f["type"] for f in flagged["findings"]}
    assert {"volume_explosion", "silence_spike", "off_hours_burst", "one_sided_day", "copy_paste_flood"} <= types, types
    by_type = {f["type"]: f["evidence"] for f in flagged["findings"]}
    assert by_type["volume_explosion"][0]["day"] == "2026-01-15", by_type["volume_explosion"]
    assert by_type["volume_explosion"][0]["strength"] == 10.0, by_type["volume_explosion"]
    assert by_type["silence_spike"][0]["from"].startswith("2026-01-16"), by_type["silence_spike"]
    assert by_type["off_hours_burst"]["night_messages"] == 30, by_type["off_hours_burst"]
    assert by_type["one_sided_day"][0]["dominant"] == "Ana" and by_type["one_sided_day"][0]["share"] == 1.0, by_type["one_sided_day"]
    assert by_type["copy_paste_flood"][0]["count"] == 5 and by_type["copy_paste_flood"][0]["text"] == "i take it back", by_type["copy_paste_flood"]
    assert flagged["scanned"] == 160, flagged["scanned"]
    # Ranged run: restrict to the quiet fortnight and the anomalies disappear.
    quiet = await main.flag_anomalies(dataset_id=anomalies["dataset_id"], from_date="2026-01-01", to_date="2026-01-14")
    assert quiet["findings"] == [], quiet["findings"]

    ranged = await main.count_terms(
        dataset_id=long_load["dataset_id"], terms=["note"], from_date="2026-02-01", to_date="2026-02-10"
    )
    assert ranged["messages_scanned"] == 10 and ranged["terms"]["note"]["occurrences"] == 10, ranged
    ranged_quotes = await main.find_quotes(
        dataset_id=long_load["dataset_id"], query="day 31 note", from_date="2026-02-01", to_date="2026-02-10"
    )
    assert ranged_quotes["total_matches"] == 1 and "2026-02-01" in ranged_quotes["quotes"][0]["excerpt"], ranged_quotes

    listed = await main.list_messages(
        dataset_id=long_load["dataset_id"], from_date="2026-02-01", to_date="2026-02-10", offset=2, limit=3
    )
    assert listed["total_in_range"] == 10 and listed["returned"] == 3, listed
    assert listed["messages"][0]["text"] == "day 33 note", listed
    try:
        await main.find_quotes(dataset_id=long_load["dataset_id"], query="one two three four five six seven")
        raise AssertionError("expected ToolError")
    except main.agents.ToolError:
        pass

    try:
        await main.count_terms(dataset_id=long_load["dataset_id"], terms=["note"], from_date="2026-13-01")
        raise AssertionError("expected ToolError")
    except main.agents.ToolError:
        pass
    try:
        await main.find_quotes(dataset_id=long_load["dataset_id"], query="day", from_date="2027-01-01")
        raise AssertionError("expected ToolError")
    except main.agents.ToolError:
        pass

    try:
        await main.activity_timeline(dataset_id=html["dataset_id"])
        raise AssertionError("expected ToolError")
    except main.agents.ToolError:
        pass

    try:
        await main.dataset_stats(dataset_id="nope")
        raise AssertionError("expected ToolError")
    except main.agents.ToolError as error:
        assert "correct dataset_id" in str(error), error

    markers = await main.linguistic_markers(dataset_id=txt["dataset_id"])
    ana = markers["per_speaker"]["Ana"]
    ben = markers["per_speaker"]["Ben"]
    assert ana["i_pronouns"] >= 1 and ben["questions"] == 0, markers
    assert ben["apologies"] == 1 and ana["apologies"] == 0, markers
    assert ana["you_pronouns"] >= 2, markers
    assert abs(sum(s["share_of_words"] for s in markers["per_speaker"].values()) - 1.0) < 1e-6

    tsv_load = await main.load_conversation_file(
        file_id="f9", title="discord-export-2021-part-01.txt", content_b64=base64.b64encode(TSV.encode()).decode(), mime_type="text/plain"
    )
    assert tsv_load["format"] == "tsv" and tsv_load["message_count"] == 7, tsv_load
    assert tsv_load["speakers"] == ["Rowan", "Sage"], tsv_load
    assert tsv_load["time_range"]["first"] == "2021-03-14 09:01" and tsv_load["time_range"]["last"] == "2021-03-15 20:16", tsv_load
    assert tsv_load["parsed_as_conversation"] is True, tsv_load
    assert tsv_load["digest"]["per_speaker"]["Rowan"]["messages"] == 4, tsv_load["digest"]
    tsv_counts = await main.count_terms(dataset_id=tsv_load["dataset_id"], terms=["drainage"])
    assert tsv_counts["terms"]["drainage"]["occurrences"] == 3, tsv_counts
    assert tsv_counts["terms"]["drainage"]["per_speaker"] == {"Rowan": 1, "Sage": 2}, tsv_counts

    tsv2_load = await main.load_conversation_file(
        file_id="f10", title="discord-export-2021-part-02.txt", content_b64=base64.b64encode(TSV_NO_HEADER.encode()).decode(), mime_type="text/plain"
    )
    assert tsv2_load["format"] == "tsv" and tsv2_load["message_count"] == 7, tsv2_load
    assert tsv2_load["speakers"] == ["Rowan", "Sage"], tsv2_load

    # ---- NLP engines (VADER sentiment, spaCy linguistics, Empath categories) ----
    # All three are optional dependencies: missing engine -> precise ToolError
    # with the install hint, never a crash of the agent.
    nlp_load = await main.load_conversation_file(
        file_id="f11", title="nlp-chat.txt", content_b64=base64.b64encode(NLP_TXT.encode()).decode(), mime_type="text/plain"
    )
    assert nlp_load["message_count"] == 4, nlp_load

    if panda_nlp.sentiment_available():
        mood = await main.sentiment_timeline(dataset_id=nlp_load["dataset_id"])
        assert mood["messages_scored"] == 4, mood
        assert mood["per_speaker"]["Sage"]["mean_compound"] < 0, mood["per_speaker"]
        assert mood["per_speaker"]["Rowan"]["mean_compound"] > 0, mood["per_speaker"]
        assert mood["most_negative"][0]["speaker"] == "Sage", mood["most_negative"]
        assert mood["most_negative"][0]["message_index"] >= 0 and mood["most_negative"][0]["excerpt"], mood["most_negative"][0]
        assert "2026-03-01" in mood["per_day"] and "2026-03-02" in mood["per_day"], mood["per_day"]
        filtered = await main.sentiment_timeline(dataset_id=nlp_load["dataset_id"], from_date="2026-03-02")
        assert filtered["messages_scored"] == 1, filtered
        # Sentiment is computed, not model-guessed: same input, same score.
        again = await main.sentiment_timeline(dataset_id=nlp_load["dataset_id"])
        assert again["overall_mean_compound"] == mood["overall_mean_compound"]
    else:
        try:
            await main.sentiment_timeline(dataset_id=nlp_load["dataset_id"])
            raise AssertionError("expected ToolError when VADER is missing")
        except Exception as error:
            assert "uv sync" in str(error), error

    if panda_nlp.empath_available():
        cats = await main.emotion_categories(dataset_id=nlp_load["dataset_id"])
        sage = cats["per_speaker"]["Sage"]
        assert sage["messages"] == 2 and sage["words"] > 0, sage
        # "furious", "hate", "sad", "afraid" must land in emotional categories.
        hits = set(sage["category_counts"])
        assert hits & {"anger", "rage", "hate", "sadness", "fear", "negative_emotion", "suffering"}, hits
        assert sage["per_1000_words"]["love"] if "love" in sage["per_1000_words"] else True, sage
        chosen = await main.emotion_categories(dataset_id=nlp_load["dataset_id"], speaker="Rowan", categories=["love", "joy"])
        rowan = chosen["per_speaker"]["Rowan"]
        assert set(rowan["category_counts"]) <= {"love", "joy"}, rowan
        assert rowan["category_counts"].get("love", 0) >= 1, rowan
    else:
        try:
            await main.emotion_categories(dataset_id=nlp_load["dataset_id"])
            raise AssertionError("expected ToolError when Empath is missing")
        except Exception as error:
            assert "uv sync" in str(error), error

    if panda_nlp.spacy_available():
        profile = await main.linguistic_profile(dataset_id=nlp_load["dataset_id"])
        assert profile["messages_processed"] == 4 and not profile["capped"], profile
        assert profile["pronoun_persons"]["first_person"] >= 3, profile["pronoun_persons"]
        assert profile["sentences"] >= 4 and profile["avg_sentence_words"] > 0, profile
        solo = await main.linguistic_profile(dataset_id=nlp_load["dataset_id"], speaker="Sage")
        assert solo["messages_processed"] == 2, solo
        capped = await main.linguistic_profile(dataset_id=nlp_load["dataset_id"], limit=2)
        assert capped["capped"] and capped["messages_processed"] == 2, capped
    else:
        # No model downloaded yet: the tool must fail with the exact fix,
        # not a traceback.
        try:
            await main.linguistic_profile(dataset_id=nlp_load["dataset_id"])
            raise AssertionError("expected ToolError when the spaCy model is missing")
        except Exception as error:
            assert "spacy download" in str(error), error

    # Missing-engine conversion, proven directly: a broken engine raises
    # RuntimeError inside panda_nlp; the tool must turn it into ToolError
    # carrying the hint.
    original = panda_nlp.spacy_model
    def _broken():
        raise RuntimeError(panda_nlp.SPACY_MODEL_HINT)
    panda_nlp.spacy_model = _broken
    try:
        await main.linguistic_profile(dataset_id=nlp_load["dataset_id"])
        raise AssertionError("expected ToolError from broken engine")
    except Exception as error:
        assert "spacy download" in str(error), error
    finally:
        panda_nlp.spacy_model = original

    # ---- Stylometry, regex_scan ----
    # STYLE_TXT: two fictional speakers with deliberately different hands —
    # Winslow types calm full sentences with ellipses; Marchall types short,
    # loud, ALL-CAPS bursts with emojis and chat-slang function words.
    STYLE_TXT = """[2026-04-01 10:00] Winslow: I suppose we could talk about it tomorrow... if you want.
[2026-04-01 10:01] Marchall: NO WAY!! we talk NOW
[2026-04-01 10:02] Winslow: There is no hurry, really... it keeps, I think.
[2026-04-01 10:03] Marchall: LOL whatever... im so bored 🙄🙄
[2026-04-01 10:05] Winslow: You always say that, and yet here we are again.
[2026-04-01 10:06] Marchall: YEAH YEAH 😂 classic you
[2026-04-02 09:00] Winslow: I would rather not argue about the same thing again...
[2026-04-02 09:02] Marchall: HAHA you cant help yourself!!
"""
    style_load = await main.load_conversation_file(
        file_id="f12", title="style-chat.txt", content_b64=base64.b64encode(STYLE_TXT.encode()).decode(), mime_type="text/plain"
    )
    style = await main.stylometry(dataset_id=style_load["dataset_id"])
    assert style["fingerprint_size"] > 0 and style["messages_analysed"] == 8, style
    winslow, marchall = style["profiles"]["Winslow"], style["profiles"]["Marchall"]
    assert marchall["emojis_per_1000"] > winslow["emojis_per_1000"], (marchall, winslow)
    assert marchall["allcaps_per_1000"] > winslow["allcaps_per_1000"], (marchall, winslow)
    assert winslow["ellipsis_per_1000"] > marchall["ellipsis_per_1000"], (winslow, marchall)
    assert winslow["avg_sentence_words"] > marchall["avg_sentence_words"], (winslow, marchall)
    assert winslow["distinctive_function_words"], winslow
    delta = style["burrows_delta"]
    assert delta["Marchall"]["Winslow"] == delta["Winslow"]["Marchall"] > 0, delta
    # Determinism: same corpus, same fingerprint, same distance.
    again_style = await main.stylometry(dataset_id=style_load["dataset_id"])
    assert again_style["burrows_delta"]["Marchall"]["Winslow"] == delta["Marchall"]["Winslow"]

    scanned = await main.regex_scan(dataset_id=style_load["dataset_id"], pattern=r"\b[A-Z]{2,}\b")
    assert scanned["total_matches"] >= 5 and scanned["per_speaker"]["Marchall"] > scanned["per_speaker"].get("Winslow", 0), scanned
    assert scanned["examples"] and scanned["examples"][0]["message_index"] >= 0, scanned["examples"]
    emoji_scan = await main.regex_scan(dataset_id=style_load["dataset_id"], pattern="\U0001F600-\U0001F64F", speaker="Marchall")
    assert emoji_scan["messages_scanned"] == 4, emoji_scan
    filtered = await main.regex_scan(dataset_id=style_load["dataset_id"], pattern=r"\bwe\b", from_date="2026-04-02")
    assert filtered["messages_scanned"] == 2, filtered
    try:
        await main.regex_scan(dataset_id=style_load["dataset_id"], pattern="[unclosed")
        raise AssertionError("expected ToolError for invalid regex")
    except Exception as error:
        assert "Invalid regular expression" in str(error), error

    # ---- readability (textstat) ----
    scores = await main.readability(dataset_id=style_load["dataset_id"])
    assert scores["messages_analysed"] == 8 and set(scores["per_speaker"]) == {"Marchall", "Winslow"}, scores
    for who, block in scores["per_speaker"].items():
        assert block["words"] > 0 and isinstance(block["flesch_reading_ease"], float), (who, block)
        assert isinstance(block["flesch_kincaid_grade"], float) and block["polysyllables_per_1000_words"] >= 0, (who, block)
        assert "prose" in block["caveat"], block
    # Determinism: same corpus, same scores.
    again_scores = await main.readability(dataset_id=style_load["dataset_id"])
    assert again_scores["per_speaker"] == scores["per_speaker"], again_scores
    # Missing package -> ToolError carrying the install hint, never a traceback.
    saved_textstat = sys.modules.get("textstat")
    saved_engine = panda_nlp._TEXTSTAT
    try:
        sys.modules["textstat"] = None  # "import of textstat halted" -> ImportError
        panda_nlp._TEXTSTAT = None
        try:
            await main.readability(dataset_id=style_load["dataset_id"])
            raise AssertionError("expected ToolError for missing textstat")
        except Exception as error:
            assert "uv sync" in str(error), error
    finally:
        if saved_textstat is None:
            sys.modules.pop("textstat", None)
        else:
            sys.modules["textstat"] = saved_textstat
        panda_nlp._TEXTSTAT = saved_engine

    # ---- statement_markers (forensics: CBCA / Reality Monitoring) ----
    # FORENSIC_TXT: Rook narrates an embedded, quoted, self-correcting,
    # checkable account; Vale answers in vague absolutes with pardoning and
    # claimed amnesia. The assertions pin STRUCTURE differences only — the
    # tool maps markers, it never decides who is telling the truth.
    FORENSIC_TXT = """[2026-05-01 20:00] Rook: It happened last Tuesday around 9 pm at the old car park, I already told you this.
[2026-05-01 20:01] Vale: whatever. you always say that.
[2026-05-01 20:02] Rook: He was like "just wait here," and then he walked to the blue door and I heard him shouting inside.
[2026-05-01 20:03] Vale: I DONT REMEMBER ANY OF THAT. it wasn't my fault anyway, he didn't mean it.
[2026-05-01 20:04] Rook: I don't remember the exact time, maybe it was closer to ten... I felt sick, I should have left. Wait, no - it was the blue car, not the grey one.
[2026-05-01 20:05] Vale: stop exaggerating. there is no proof.
"""
    forensic_load = await main.load_conversation_file(
        file_id="f13", title="forensic-chat.txt", content_b64=base64.b64encode(FORENSIC_TXT.encode()).decode(), mime_type="text/plain"
    )
    markers = await main.statement_markers(dataset_id=forensic_load["dataset_id"])
    assert markers["messages_analysed"] == 6 and markers["total_words"] > 0, markers
    rook, vale = markers["per_speaker_per_1000_words"]["Rook"], markers["per_speaker_per_1000_words"]["Vale"]
    assert rook["contextual_embeddings"] > vale["contextual_embeddings"], (rook, vale)
    assert rook["reproduction_of_speech"] > vale["reproduction_of_speech"], (rook, vale)
    assert rook["verifiable_details"] > vale["verifiable_details"], (rook, vale)
    assert rook["perceptual_details"] > vale["perceptual_details"], (rook, vale)
    assert vale["pardoning_language"] > rook["pardoning_language"] == 0, (rook, vale)
    assert markers["markers"]["pardoning_language"]["hits"] == 1, markers["markers"]["pardoning_language"]
    pardon_example = markers["markers"]["pardoning_language"]["examples"][0]
    assert pardon_example["speaker"] == "Vale" and pardon_example["message_index"] == 3, pardon_example
    assert markers["markers"]["memory_doubt"]["hits"] == 3, markers["markers"]["memory_doubt"]
    assert markers["markers"]["spontaneous_corrections"]["hits"] >= 2, markers["markers"]["spontaneous_corrections"]
    assert "PANDA does not guess intent" in markers["reading_frame"], markers["reading_frame"]
    assert "70%" in markers["reading_frame"] and "SCAN" in markers["reading_frame"]
    # Determinism + speaker filter + unknown-speaker error.
    again_markers = await main.statement_markers(dataset_id=forensic_load["dataset_id"])
    assert again_markers["markers"] == markers["markers"], again_markers
    vale_only = await main.statement_markers(dataset_id=forensic_load["dataset_id"], speaker="Vale")
    assert vale_only["messages_analysed"] == 3, vale_only
    try:
        await main.statement_markers(dataset_id=forensic_load["dataset_id"], speaker="Nobody")
        raise AssertionError("expected ToolError for unknown speaker")
    except Exception as error:
        assert "No speaker named" in str(error), error

    # ---- evidence packet NLP enrichment (long-file support) ----
    # The verified-analysis packet cannot ship a multi-megabyte export to the
    # model; instead it must carry whole-corpus computed statistics so the
    # packet can answer mood/affect/register questions it previously had to
    # refuse ("the packet contains no sentiment scores").
    import panda_evidence as evidence

    EVIDENCE_TXT = """[2021-01-05 09:12] Ana: I am so incredibly happy today, this is wonderful news and I feel fantastic and delighted.
[2021-01-05 09:20] Ben: whatever. this is terrible and everything is ruined, honestly awful.
[2021-02-05 09:12] Ana: today was awful, I feel sad and hopeless about everything.
[2021-02-05 09:20] Ben: things are looking up, great news at work, I am delighted and excited.
[2021-03-05 09:12] Ana: best day ever, amazing wonderful brilliant fantastic!
[2021-03-05 09:20] Ben: I don't remember what happened, not sure, maybe it was fine.
"""
    record = {"title": "evidence-chat.txt", "format": "txt",
              "messages": main._parse_conversation(EVIDENCE_TXT), "parse_checks": {}}
    assert len(record["messages"]) == 6
    packet = evidence.build_packet("pkt1", record, main._parse_ts,
                                   "sentiment timeline per speaker per week", sentence_level=True)
    stats = {e["id"]: e["text"] for e in packet["entries"].values() if e["kind"] == "statistic"}
    vader = [i for i, t in stats.items() if "VADER sentiment over all messages" in t]
    assert len(vader) == 2 and any("Ana" in stats[i] for i in vader), stats
    assert any("monthly mean compound" in t for t in stats.values()), stats
    assert any("mood swing" in t for t in stats.values()), stats
    # Per-speaker cross-tabulated curves: "per speaker per week/month" must be
    # answerable from the packet, not refused (the combined monthly mean and
    # whole-dataset per-speaker means cannot express that breakdown).
    monthly = [t for t in stats.values() if "monthly mean compound per speaker" in t]
    assert len(monthly) == 2 and any(t.startswith("VADER monthly mean compound per speaker (computed): Ana: 2021-01") for t in monthly), monthly
    assert any("Largest month-over-month swing for Ana" in t for t in stats.values()), stats
    weekly = [t for t in stats.values() if "weekly mean compound per speaker" in t]
    assert len(weekly) == 2 and all("week starting" in t for t in weekly), weekly
    assert any("Largest week-over-week swing for" in t for t in stats.values()), stats
    extremes = [t for t in stats.values() if "most negative messages" in t]
    assert extremes and "source row 3" in extremes[0] and "compound -" in extremes[0], extremes
    assert any("Readability (textstat" in t for t in stats.values()), stats
    assert any("Statement markers per 1000 words" in t for t in stats.values()), stats
    assert any("not a deception test" in t for t in stats.values()), stats
    # The verifier must accept an observable finding anchored on a computed stat.
    draft = json.dumps({"status": "ok", "reason": "", "findings": [{
        "classification": "observable", "support": [vader[0]], "challenges": [], "background": [],
        "interpretation": "", "alternative": "", "missing": "", "distinguish": "",
        "confidence": "tentative", "category": "", "earlier": "", "later": ""}]})
    assert len(evidence.validate(draft, packet)["findings"]) == 1
    # Determinism: same conversation, same statistics, byte for byte.
    packet2 = evidence.build_packet("pkt1", record, main._parse_ts,
                                    "sentiment timeline per speaker per week", sentence_level=True)
    stats2 = {e["id"]: e["text"] for e in packet2["entries"].values() if e["kind"] == "statistic"}
    assert stats == stats2, "packet statistics are not deterministic"
    # A missing optional engine must never break the packet.
    saved_nlp = sys.modules.get("panda_nlp")
    try:
        sys.modules["panda_nlp"] = None
        bare = evidence.build_packet("pkt1", record, main._parse_ts, "sentiment", sentence_level=True)
        bare_stats = [e["text"] for e in bare["entries"].values() if e["kind"] == "statistic"]
        assert bare_stats and not any("VADER" in t or "Readability" in t for t in bare_stats), bare_stats
    finally:
        if saved_nlp is None:
            sys.modules.pop("panda_nlp", None)
        else:
            sys.modules["panda_nlp"] = saved_nlp

    # ---- validator hardening + three-draft repair loop ----
    # DaisyRose occasionally breaks the prose contract (stray digits, quotes,
    # 450-character essays, empty fields). The validator now sanitises prose
    # instead of rejecting the whole analysis, and the workflow requests a
    # corrected draft up to three times before it gives up, so a quirky model
    # cannot dead-end the pipeline; and if it still does, the GUI falls back
    # to tool-mode analysis instead of swallowing the question.
    import panda_analysis as metrics
    import panda_workflow as workflow

    assert evidence._words('He said "stop" 3 times, ok??') == "He said stop times, ok??"
    assert "[" not in evidence._words("see [this] <link> `code`")
    long_prose = evidence._words("word " * 200)
    assert len(long_prose) <= 450 and long_prose.endswith("…"), long_prose
    for bad in ("", "   ", "123", "he is definitely lying", "twenty messages"):
        try:
            evidence._words(bad)
            raise AssertionError("expected Rejected for %r" % bad)
        except evidence.Rejected:
            pass

    valid_draft = json.dumps({"status": "ok", "findings": [{
        "classification": "observable", "support": [vader[0]], "challenges": [], "background": [],
        "interpretation": "", "alternative": "", "missing": "", "distinguish": "",
        "confidence": "tentative", "category": "", "earlier": "", "later": ""}]})
    valid_review = json.dumps({"decisions": [{
        "finding": 1, "verdict": "accept", "support": [vader[0]], "challenges": [],
        "scope_ok": True, "alternatives_considered": True, "missing_context_acknowledged": True}]})
    calls = {"draft": 0, "review": 0}

    async def flaky_model(role, message):
        calls[role] += 1
        if role == "draft" and calls["draft"] <= 2:
            return "I analysed the conversation and here is what I think..."  # prose, not JSON
        return valid_draft if role == "draft" else valid_review

    plan = workflow.AnalysisPlan("pkt1", "sentiment timeline per speaker per week")
    result = await workflow.run_analysis(
        plan, record, main._parse_ts, events=lambda: (),
        measure=lambda rec, notes: metrics.analyse(rec, main._parse_ts, list(notes)),
        call_model=flaky_model, progress=lambda text: None, stopped=lambda: False)
    assert calls["draft"] == 3, calls  # two prose drafts, then the loop repairs
    assert calls["review"] == 1 and len(result["findings"]) == 1, (calls, result)

    async def stubborn_model(role, message):
        return "still not json"

    try:
        await workflow.run_analysis(
            plan, record, main._parse_ts, events=lambda: (),
            measure=lambda rec, notes: metrics.analyse(rec, main._parse_ts, list(notes)),
            call_model=stubborn_model, progress=lambda text: None, stopped=lambda: False)
        raise AssertionError("expected Rejected after three failed drafts")
    except evidence.Rejected:
        pass

    print("All tool tests passed.")


if __name__ == "__main__":
    asyncio.run(run())
