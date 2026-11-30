"""Tests for the fixed loading/analysis tools. Run: uv run python test_tools.py"""

import asyncio
import base64

import main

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


async def run() -> None:
    txt = await main.load_conversation_file(
        file_id="f1", title="chat.txt", content_b64=base64.b64encode(TXT.encode()).decode()
    )
    assert txt["format"] == "txt" and txt["message_count"] == 5, txt
    assert txt["speakers"] == ["Ana", "Ben"], txt["speakers"]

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

    try:
        await main.dataset_stats(dataset_id="nope")
        raise AssertionError("expected ToolError")
    except main.agents.ToolError:
        pass

    markers = await main.linguistic_markers(dataset_id=txt["dataset_id"])
    ana = markers["per_speaker"]["Ana"]
    ben = markers["per_speaker"]["Ben"]
    assert ana["i_pronouns"] >= 1 and ben["questions"] == 0, markers
    assert ben["apologies"] == 1 and ana["apologies"] == 0, markers
    assert ana["you_pronouns"] >= 2, markers
    assert abs(sum(s["share_of_words"] for s in markers["per_speaker"].values()) - 1.0) < 1e-6

    print("All tool tests passed.")


if __name__ == "__main__":
    asyncio.run(run())
