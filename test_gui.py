"""Headless GUI smoke test: runs the real AnalystApp init and key methods against tkinter stubs.

Catches runtime crashes (missing helpers, attribute-order bugs) that py_compile cannot.
Run: uv run python test_gui.py
"""

import asyncio
import os
from pathlib import Path
import sys
import types
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch


class _StubObj:
    def __getattr__(self, name):
        return _StubObj()

    def __call__(self, *a, **k):
        return _StubObj()

    def __iter__(self):
        return iter([])

    def __len__(self):
        return 0

    def __bool__(self):
        return False

    def __getitem__(self, k):
        return _StubObj()


class _RootStub(_StubObj):
    """Stub root that answers the screen-size probes used to fit the window."""

    def winfo_screenwidth(self):
        return 1920

    def winfo_screenheight(self):
        return 1080

    def winfo_width(self):
        return 1200

    def winfo_height(self):
        return 800


class _StubMeta(type):
    def __call__(cls, *a, **k):
        return _StubObj()


_generated = {}


def _stub_type(name):
    if name not in _generated:
        _generated[name] = _StubMeta(name, (), {
            "__call__": lambda self, *a, **k: _StubObj(),
            "__getattr__": lambda self, name: _StubObj(),
        })
    return _generated[name]


class _StubModule(types.ModuleType):
    def __getattr__(self, name):
        value = _stub_type(name)
        setattr(self, name, value)
        return value


for _name in ("tkinter", "tkinter.scrolledtext", "tkinter.simpledialog"):
    sys.modules[_name] = _StubModule(_name)

sys.modules["tkinter"].ttk = _StubModule("tkinter.ttk")
sys.modules["tkinter"].font = types.SimpleNamespace(families=lambda _root: ())

import jan_gui


def run() -> None:
    app = jan_gui.AnalystApp.__new__(jan_gui.AnalystApp)
    jan_gui.AnalystApp.__init__(app, _RootStub())

    required = [
        "theme", "chat", "entry", "send_button", "save_button", "panel",
        "panda_canvas", "panda_label", "cards_holder", "card_frames",
        "card_notice", "card_interp", "card_alt", "panda_state", "state",
        "font_body", "font_bold", "font_small", "font_title", "font_quote",
        "dot", "status_label", "model_label", "hint", "panda_images",
        "stop_button", "progress_label", "_panda_compact", "_stop_requested",
    ]
    missing = [a for a in required if not hasattr(app, a)]
    assert not missing, f"missing after init: {missing}"
    assert app.panda_state == "connecting", app.panda_state
    assert len(app.card_frames) == 4, app.card_frames
    assert app.stop_button is not None and app.progress_label is not None

    # Save the latest completed reply, with the same masking as the GUI.
    app.transcript = [
        {"role": "assistant", "text": "Old document."},
        {"role": "assistant", "text": "Résumé for Alice"},
        {"role": "user", "text": "Follow-up question"},
    ]
    app.redact_rules = app._load_redact_rules(["Alice"])
    with TemporaryDirectory() as folder, patch("panda_projects.PROJECTS", Path(folder) / "data"):
        target = Path(folder) / "document.txt"
        with patch.object(jan_gui.filedialog, "asksaveasfilename", return_value=str(target), create=True):
            app._on_save_text()
        assert target.read_text(encoding="utf-8") == "Résumé for A\n"
        with patch.object(jan_gui.filedialog, "asksaveasfilename", return_value="", create=True):
            app._on_save_text()
        assert list(Path(folder).glob("*.txt")) == [target]
    app.redact_rules = []
    app.transcript = []

    # Research excerpts are explained in a separate session that has no file tools.
    research_session = types.SimpleNamespace(cancel=AsyncMock())
    primary_session = app.session
    app.agent = types.SimpleNamespace(model="test-model", completion=None)
    source = {
        "title": "Stress", "kind": "Educational summary", "publisher": "MedlinePlus",
        "url": "https://medlineplus.gov/stress.html", "excerpt": "Sample stress information.",
    }
    with (
        patch.object(jan_gui.panda_research, "search_concept", return_value=([source], [])) as search,
        patch.object(jan_gui.jan_chat.agents, "Agent") as create_agent,
        patch.object(app, "_turn", new_callable=AsyncMock) as turn,
    ):
        create_agent.return_value.start_session = AsyncMock(return_value=research_session)
        asyncio.run(app._research_turn("stress"))
    search.assert_called_once_with("stress")
    assert create_agent.call_args.kwargs["tools"] == []
    assert turn.await_args.kwargs["session"] is research_session
    assert "Sample stress information." in turn.await_args.args[0]
    assert "https://medlineplus.gov/stress.html" in turn.await_args.kwargs["references"]
    research_session.cancel.assert_awaited_once()
    assert app.session is primary_session and app._research_session is None
    while not app.q.empty():
        app.q.get_nowait()

    # Save-and-restore app state this block touches.
    saved_dataset, saved_records, saved_session = app.dataset, app._analysis_records, app.session

    # Chat is chat: with a loaded record, a normal chat message goes to the
    # tool loop and NEVER into the verified evidence pipeline. The pipeline
    # runs only from the Analysis panel's Analyze button, on explicit request.
    import panda_analysis_ui
    import panda_evidence
    record = {"title": "chat.txt", "messages": [], "parse_checks": {}}
    app.dataset = {"dataset_id": "d1"}
    app._analysis_records = {}
    app.session = types.SimpleNamespace(id="session-1")
    with (
        patch.object(app, "_active_record", return_value=record),
        patch.object(app, "_evidence_turn", new_callable=AsyncMock) as evidence_turn,
        patch.object(app, "_attempt", new_callable=AsyncMock, return_value=None) as attempt,
    ):
        asyncio.run(app._turn("how did the tone shift after March?"))
    evidence_turn.assert_not_awaited()
    attempt.assert_awaited_once()
    while not app.q.empty():
        app.q.get_nowait()

    # With a loaded record AND a tools session, the turn runs on the
    # tools-enabled session and the desk-loaded dataset is mirrored into tool
    # state under that session's id (tool state is keyed by session id).
    import main
    tools_session = types.SimpleNamespace(id="tools-session-1")
    app._tools_session = tools_session
    main.STORE[(app.session.id, "d1")] = record  # what the desk-load registered
    try:
        with (
            patch.object(app, "_active_record", return_value=record),
            patch.object(app, "_attempt", new_callable=AsyncMock, return_value=None) as attempt,
        ):
            asyncio.run(app._turn("stats for the loaded conversation?"))
        assert attempt.await_args.args[1] is tools_session, attempt.await_args
        assert main.STORE[(tools_session.id, "d1")] is record
    finally:
        main.STORE.pop((app.session.id, "d1"), None)
        main.STORE.pop((tools_session.id, "d1"), None)
        app._tools_session = None
    while not app.q.empty():
        app.q.get_nowait()

    # The verified pipeline is still available from the panel, and when it
    # cannot publish (every draft rejected, or compaction killed the turn) the
    # question falls back to a normal chat turn instead of dead-ending.
    with TemporaryDirectory() as folder:
        with (
            patch.object(jan_gui.jan_chat, "AUDIT_PATH", str(Path(folder) / "audit.jsonl")),
            patch.object(app, "_active_record", return_value=record),
            patch.object(app, "_turn", new_callable=AsyncMock) as turn,
            patch.object(panda_analysis_ui.workflow, "run_analysis",
                         side_effect=panda_evidence.Rejected("no valid findings")) as run_analysis,
        ):
            asyncio.run(app._evidence_turn("What happened in March?"))
        run_analysis.assert_awaited_once()
        turn.assert_awaited_once_with("What happened in March?", record_user=False)
        assert app._evidence_busy is False
        system_notes = [event[2] for event in app.q.queue if event[0] == "chat" and event[1] == "system"]
        assert any("Answering in normal chat instead" in note for note in system_notes), system_notes
        # The debug log records failures too, so "View debug log" explains a
        # dead pass instead of showing only successful streaming lengths.
        debug_lines = Path(app._stream_debug_path).read_text(encoding="utf-8").splitlines()
        assert "EVIDENCE_REJECTED len=0" in debug_lines and "EVIDENCE_FALLBACK len=0" in debug_lines, debug_lines
        app._debug_stream("NOT_A_REAL_EVENT")
        assert not any(line.startswith("NOT_A_REAL_EVENT") for line in
                       Path(app._stream_debug_path).read_text(encoding="utf-8").splitlines())
    app.dataset, app._analysis_records, app.session = saved_dataset, saved_records, saved_session
    while not app.q.empty():
        app.q.get_nowait()

    app._apply_theme()
    for pose in ("thinking", "idle", "error", "connecting"):
        app._set_panda_pose(pose)
        app._draw_panda()

    # Panda: every drawn pose renders without crashing, an overridden PNG
    # replaces the drawing, and a flashed pose reverts to the state's pose.
    assert set(jan_gui.PANDA_POSE_DRAWERS) == set(jan_gui.PANDA_POSES), jan_gui.PANDA_POSE_DRAWERS
    for drawer in jan_gui.PANDA_POSE_DRAWERS.values():
        app.panda_state = "idle"
        getattr(app, drawer)()
    app.panda_images["idle"] = object()
    app.panda_state = "idle"
    app._draw_panda()
    del app.panda_images["idle"]
    app.state = "thinking"
    app.panda_state = "happy"
    app._flash_pose("happy", 10)
    assert app.panda_state == "happy"
    app._set_panda_pose("happy")
    assert app.panda_label is not None
    # unknown states fall back to the sitting pose
    app.panda_state = "mystery"
    app._draw_panda()
    app.panda_state = "idle"
    app._set_theme("paper")
    app._set_theme("plum")

    # Panda status design rule: the label always names the situation, so status
    # is never carried by the drawing alone. Every pose has a label.
    assert set(jan_gui.PANDA_POSES) <= set(jan_gui.STATUS_PANDA), jan_gui.STATUS_PANDA

    # Stop control: pressing Stop while idle is a no-op; while thinking it sets
    # the flag and posts the system note (loop is None here, so nothing async runs).
    app.state = "idle"
    app._stop_requested = False
    app._stop_turn()
    assert app._stop_requested is False
    app.state = "thinking"
    app._stop_turn()
    assert app._stop_requested is True

    # Queue plumbing: progress line, direct pose set, and the working-restore
    # rule (a tool result while Working returns the panda to the state's pose).
    class _FakeWidget:
        def __init__(self):
            self.text = ""
            self.state = ""

        def configure(self, **kw):
            if "text" in kw:
                self.text = kw["text"]
            if "state" in kw:
                self.state = kw["state"]

    progress = _FakeWidget()
    stopper = _FakeWidget()
    app.progress_label = progress
    app.stop_button = stopper
    app.q.put(("state", "thinking"))
    app.q.put(("progress", "step 3 · running find_quotes…"))
    app.q.put(("panda_set", "working"))
    app._drain()
    assert progress.text == "step 3 · running find_quotes…", progress.text
    assert stopper.state == "normal", stopper.state
    assert app.panda_state == "working", app.panda_state
    app.q.put(("panda_restore",))
    app._drain()
    assert app.panda_state == "thinking", app.panda_state
    app.q.put(("state", "idle"))
    app._drain()
    assert stopper.state == "disabled", stopper.state
    assert progress.text == "", progress.text
    app.q.put(("panda", "happy"))
    app._drain()
    assert app.panda_state == "happy", app.panda_state

    # A flashed pose reverts to the state's pose via root.after — capture and
    # fire the scheduled callback to prove the revert actually lands.
    app.state = "thinking"
    scheduled = []
    app.root.after = lambda ms, fn=None: (scheduled.append((ms, fn)), _StubObj())[1]
    app._flash_pose("happy", 1200)
    assert app.panda_state == "happy"
    fired = [fn for _, fn in scheduled if fn]
    assert fired, "flash revert was never scheduled"
    for fn in fired:
        fn()
    assert app.panda_state == "thinking", app.panda_state

    # Small screens collapse the panda canvas into the text-only status label.
    class _FakeEvent:
        def __init__(self, widget):
            self.widget = widget

    app.root.winfo_width = lambda: 800
    app._on_resize(_FakeEvent(app.root))
    assert app._panda_compact is True
    app.root.winfo_width = lambda: 1100
    app._on_resize(_FakeEvent(app.root))
    assert app._panda_compact is False
    # Resize events from other widgets never touch the collapse flag.
    app._on_resize(_FakeEvent(object()))
    assert app._panda_compact is False

    sample = (
        "Observation: test line.\n"
        'Inference (high confidence): something — "a quoted phrase here".\n'
        'Alternative: rival reading — "another quoted phrase".\n'
    )
    app._update_cards(sample)

    # Reading-panel copy: every card line and quote stores its text for the
    # right-click copy menu, and the whole-card/all-cards targets compose from
    # exactly what is displayed (already redacted).
    for content in (app.card_notice, app.card_interp, app.card_alt):
        assert getattr(content, "_card_text", None), "card missing _card_text"
    interp_text = app.card_interp._card_text
    assert "a quoted phrase here" in interp_text, interp_text

    # The nearest-first walk used by the right-click menu: a clicked card line
    # offers itself, its card, and all cards (headless stubs cannot be walked
    # via winfo_children, so the hierarchy is mimicked with fake nodes).
    class _FakeNode:
        def __init__(self, master=None, **attrs):
            self.master = master
            for key, value in attrs.items():
                setattr(self, key, value)

    line = _FakeNode(_copy_text="a quoted phrase here")
    card = _FakeNode(line, _card_text=interp_text)
    targets = app._copy_targets(card)
    labels = [t[0] for t in targets]
    assert "Copy this text" in labels and "Copy this card" in labels and "Copy all cards" in labels, labels
    assert dict(targets)["Copy this text"] == "a quoted phrase here"
    everything = dict(targets)["Copy all cards"]
    assert "What I noticed:" in everything and "another quoted phrase" in everything, everything
    # A click on empty panel space yields at most the all-cards entry, never a crash.
    assert app._copy_targets(None)[0][0] == "Copy all cards"

    # Overview is taken from the model's section and survives unrelated replies.
    overview = "## Overall interpretation\nThey disagree about timing.\n\nThe sample is limited.\n\nObservation: A message."
    app._update_cards(overview)
    assert app.card_overview._card_text == "They disagree about timing.\nThe sample is limited."
    app._update_cards("Hello again.")
    assert "They disagree" in app.card_overview._card_text
    app._update_cards("Observation: New evidence without an overview.")
    assert "No transcript loaded" in app.card_overview._card_text
    assert jan_gui._extract_overview("**Overall interpretation:** A short view.\n\nInference: detail") == "A short view."
    assert jan_gui._extract_overview("No analysis yet.") == ""
    app._clear_overview()
    assert "No transcript loaded" in app.card_overview._card_text
    app.dataset = {"message_count": 2, "speakers": ["Ada", "Ben"],
                   "digest": {"total_words": 8, "per_speaker": {"Ada": {"messages": 1}}}}
    app._clear_analysis_cards()
    assert "2 messages" in app.card_overview._card_text
    assert "Ada: 1 message" in app.card_notice._card_text
    assert jan_gui.looks_like_transcript("Ada: Are you free?\nBen: Yes.")
    assert not jan_gui.looks_like_transcript("Question: Could you summarize this?")
    app.dataset = None
    assert not app.activity_visible
    app._toggle_activity()
    assert app.activity_visible
    app._toggle_activity()
    assert not app.activity_visible

    # PNG overrides resolve under both naming styles: state name (panda_idle.png)
    # and art name (panda_listening.png), in the app folder or a panda/ subfolder.
    for name in ("panda_idle.png", "panda/panda_listening.png"):
        os.makedirs(os.path.dirname(name), exist_ok=True) if "/" in name else None
        with open(name, "wb") as handle:
            handle.write(b"png")
        try:
            assert jan_gui._panda_specific_image("idle", "listening") == os.path.abspath(name), name
        finally:
            os.remove(name)
    # User-dropped files win over the active skin; with no dropped files the
    # lookup falls through to the skin folder, and a pose the skin lacks -> None.
    old_skin = os.environ.get("PANDA_SKIN")
    os.environ["PANDA_SKIN"] = "nosuchskin"
    try:
        assert jan_gui._panda_specific_image("no_such_pose") is None
        skin_dir = os.path.join(os.path.dirname(os.path.abspath(jan_gui.__file__)), "panda_skins", "amber")
        if os.path.isdir(skin_dir):
            os.environ["PANDA_SKIN"] = "amber"
            hit = jan_gui._panda_specific_image("idle", "listening")
            assert hit and os.path.join("panda_skins", "amber") in hit, hit
    finally:
        if old_skin is None:
            os.environ.pop("PANDA_SKIN", None)
        else:
            os.environ["PANDA_SKIN"] = old_skin

    app._animate_panda()
    app._send()
    app._tick()
    noticed, interp, alt = jan_gui._extract_cards(sample)
    assert len(noticed) == 1 and len(interp) == 1 and len(alt) == 1
    assert app.theme is jan_gui.GUI_THEMES["plum"]

    # Streaming: cumulative snapshots must replace, not stack.
    for snap in ("I", "I'm", "I'm ready", "I'm ready. Please share the file."):
        app._on_delta("entry-1", snap)
    assert app._live_buffer == "I'm ready. Please share the file.", app._live_buffer
    # True increments must append.
    app._on_delta("entry-2", "Hello")
    app._on_delta("entry-2", " world")
    assert app._live_buffer == "Hello world", app._live_buffer
    # A stale duplicate of the current text changes nothing.
    app._on_delta("entry-2", "Hello")
    assert app._live_buffer == "Hello world", app._live_buffer
    # The final text replaces the live block and clears its state.
    app._replace_live("Final reply.")
    assert app._live_entry_id is None and app._live_buffer == ""

    # Markdown rendering: PANDA's replies arrive as markdown, so the chat
    # panel formats them instead of showing raw markup. Parser-level checks.
    segs = jan_gui._md_segments(
        "## Timeline\n\nObservation: **524 days** and `find_quotes`.\n\n"
        "| | Messages |\n|---|---|\n| Amber | 2,293 |\n| B | 1,868 |\n\n"
        "- bullet one\n- bullet **bold** two\n\n> quoted line\n\n---\n\n"
        "plain *ital* and message_index stays intact\n"
    )
    joined = "".join(s for s, _ in segs)
    assert any("Timeline" in s and t == ("md_h2",) for s, t in segs), segs
    assert any("524 days" in s and "md_bold" in t for s, t in segs), segs
    assert any("find_quotes" in s and "md_code" in t for s, t in segs), segs
    assert any("Amber" in s and t == ("md_table",) for s, t in segs), segs
    assert any(t == ("md_list",) for s, t in segs), segs
    assert any("quoted line" in s and "md_quote" in t for s, t in segs), segs
    assert any(t == ("md_hr",) for s, t in segs), segs
    # Inline underscores inside words are never read as italic markers.
    assert any("message_index stays intact" in s and not t for s, t in segs), segs
    # Table separator rows disappear; markup markers are consumed, not printed.
    assert "---" not in joined and "**" not in joined and "## " not in joined, joined[:200]

    # The app paths stay crash-free on markdown-rich replies (headless stubs).
    app._append("assistant", "# Heading\n\n**bold** line\n\n- item one")
    app._replace_live("## Done\n\n| a | b |\n|---|---|\n| 1 | 2 |")
    assert app._live_entry_id is None and app._live_buffer == ""

    # Display redaction: terms -> A/B in file order, emails masked, whole words only.
    app.redact_rules = app._load_redact_rules(terms=["Rowan", "Sage"])
    masked = app._redact("Rowan told Sage: write me at rowan.garden@example.com")
    assert masked == "A told B: write me at [email]", masked
    app.redact_rules = app._load_redact_rules(terms=["amb"])
    assert app._redact("the amber lamp, amb") == "the amber lamp, A", app._redact("the amber lamp, amb")
    app.redact_rules = app._load_redact_rules(terms=[])
    assert app._redact("nothing to hide") == "nothing to hide"
    app.redact_rules = []

    # Daily-cap 429s must be told apart from per-minute 429s:
    # waiting minutes cannot outlast a daily reset, so the auto-wait stands down.
    assert jan_gui.AnalystApp._is_daily_limit(
        "HTTP 429: Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day"
    )
    assert not jan_gui.AnalystApp._is_daily_limit("HTTP 429: Provider returned error")
    assert jan_gui.AnalystApp._is_rate_limit("HTTP 429: Provider returned error")
    assert not jan_gui.AnalystApp._is_daily_limit("") and not jan_gui.AnalystApp._is_rate_limit("")

    print("All GUI smoke tests passed.")


if __name__ == "__main__":
    run()
