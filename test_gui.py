"""Headless GUI smoke test: runs the real AnalystApp init and key methods against tkinter stubs.

Catches runtime crashes (missing helpers, attribute-order bugs) that py_compile cannot.
Run: uv run python test_gui.py
"""

import sys
import types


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

import jan_gui


def run() -> None:
    app = jan_gui.AnalystApp.__new__(jan_gui.AnalystApp)
    jan_gui.AnalystApp.__init__(app, _RootStub())

    required = [
        "theme", "chat", "entry", "send_button", "save_button", "panel",
        "panda_canvas", "panda_label", "cards_holder", "card_frames",
        "card_notice", "card_interp", "card_alt", "panda_state", "state",
        "font_body", "font_bold", "font_small", "font_title", "font_quote",
        "dot", "status_label", "model_label", "hint",
    ]
    missing = [a for a in required if not hasattr(app, a)]
    assert not missing, f"missing after init: {missing}"
    assert app.panda_state == "connecting", app.panda_state
    assert len(app.card_frames) == 3, app.card_frames

    app._apply_theme()
    for pose in ("thinking", "idle", "error", "connecting"):
        app._set_panda_pose(pose)
        app._draw_panda()
    app._set_theme("paper")
    app._set_theme("plum")

    sample = (
        "Observation: test line.\n"
        'Inference (high confidence): something — "a quoted phrase here".\n'
        'Alternative: rival reading — "another quoted phrase".\n'
    )
    app._update_cards(sample)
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
