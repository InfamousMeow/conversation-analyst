"""Windowed edition of the conversation analyst, powered by a local Jan server.

Same brain as jan_chat.py (same tools, same persona), but in a small window:
chat history with timestamps, a message box, a send button, and a live status
indicator. The model still runs on your PC via Jan's local API server — nothing
leaves your machine.

Run:  start-gui.bat   (or:  uv run python jan_gui.py)
Optional environment variables: same as jan_chat.py (JAN_MODEL, JAN_BASE_URL,
JAN_API_KEY, JAN_CONTEXT_WINDOW), plus GUI_UPDATE_SECONDS (default 60) for the
"still working" line interval.
"""

import asyncio
import json
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import simpledialog
from tkinter.scrolledtext import ScrolledText

import jan_chat
from jan_chat import HELP_TEXT, SPIN_FRAMES, SESSIONS_DIR, _eta_text, _list_transcripts, _load_transcript, _save_transcript, _turn_stats

GUI_THEMES = {
    "orchid": {
        "bg": "#241a2e", "fg": "#f2e9fa", "accent": "#e58ad8", "user": "#f7a8d8",
        "system": "#9d8fae", "tool": "#b9a6d4", "error": "#ff8f8f", "ok": "#a7e8bd",
        "entry_bg": "#2f2240", "entry_fg": "#f2e9fa", "send_bg": "#7c3aad", "send_fg": "#ffffff",
    },
    "midnight": {
        "bg": "#10141f", "fg": "#e6ecf5", "accent": "#6fd3ff", "user": "#8fd0ff",
        "system": "#7d8aa0", "tool": "#9fb3cc", "error": "#ff8f8f", "ok": "#9fe8b8",
        "entry_bg": "#1a2130", "entry_fg": "#e6ecf5", "send_bg": "#2a6f97", "send_fg": "#ffffff",
    },
    "paper": {
        "bg": "#faf5f0", "fg": "#33302e", "accent": "#a3479a", "user": "#8a2d7e",
        "system": "#948e88", "tool": "#7a746e", "error": "#b3261e", "ok": "#1b7a43",
        "entry_bg": "#ffffff", "entry_fg": "#33302e", "send_bg": "#a3479a", "send_fg": "#ffffff",
    },
}
_THEME_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui_theme.txt")

STATUS_COLORS = {"idle": "#7ddf8f", "thinking": "#ffd479", "connecting": "#ffd479", "error": "#ff8f8f"}


def _load_gui_theme() -> dict:
    name = ""
    if os.path.isfile(_THEME_FILE):
        with open(_THEME_FILE, encoding="utf-8") as handle:
            name = handle.read().strip().lower()
    return GUI_THEMES.get(name, GUI_THEMES["orchid"])


def _save_gui_theme(name: str) -> None:
    with open(_THEME_FILE, "w", encoding="utf-8") as handle:
        handle.write(name)


class AnalystApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.transcript: list[dict] = []
        self.turn_times: list[float] = []
        self.turn_started: float | None = None
        self.next_update: float = 0.0
        self.state = "connecting"
        self.agent = None
        self.session = None
        self.pick_result: str | None = None
        self.pick_event = threading.Event()
        self.frame = 0
        self.theme = _load_gui_theme()
        self.update_every = float(os.environ.get("GUI_UPDATE_SECONDS", "60"))

        root.title(f"Conversation analyst — {jan_chat._server_name()}")
        root.geometry("760x640")
        root.minsize(560, 420)
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._build_menu()
        self._build_widgets()
        self._apply_theme()

        threading.Thread(target=self._worker, daemon=True).start()
        root.after(80, self._drain)
        root.after(250, self._tick)

    def _build_menu(self) -> None:
        menu = tk.Menu(self.root)
        theme_menu = tk.Menu(menu, tearoff=0)
        for name in GUI_THEMES:
            theme_menu.add_command(label=name, command=lambda n=name: self._set_theme(n))
        menu.add_cascade(label="Theme", menu=theme_menu)
        self.root.config(menu=menu)

    def _build_widgets(self) -> None:
        header = tk.Frame(self.root)
        header.pack(fill="x", padx=8, pady=(8, 2))
        self.dot = tk.Canvas(header, width=12, height=12, highlightthickness=0)
        self.dot.pack(side="left", padx=(2, 6), pady=4)
        self.status_label = tk.Label(header, text="connecting to Jan...", anchor="w")
        self.status_label.pack(side="left")
        self.model_label = tk.Label(header, text="", anchor="e")
        self.model_label.pack(side="right")

        self.chat = ScrolledText(self.root, wrap="word", state="disabled", padx=10, pady=8)
        self.chat.pack(fill="both", expand=True, padx=8, pady=4)
        for tag in ("user", "assistant", "system", "tool", "error", "ok", "stamp"):
            self.chat.tag_configure(tag)

        input_frame = tk.Frame(self.root)
        input_frame.pack(fill="x", padx=8, pady=(2, 8))
        self.entry = tk.Text(input_frame, height=3, wrap="word", font=("Segoe UI", 10))
        self.entry.pack(side="left", fill="both", expand=True)
        self.entry.bind("<Return>", self._on_return)
        self.entry.bind("<Shift-Return>", lambda event: None)
        buttons = tk.Frame(input_frame)
        buttons.pack(side="right", fill="y", padx=(6, 0))
        self.send_button = tk.Button(buttons, text="Send", width=10, command=self._send)
        self.send_button.pack(fill="x")
        self.save_button = tk.Button(buttons, text="Save chat", width=10, command=self._on_save)
        self.save_button.pack(fill="y", pady=(4, 0))
        self.hint = tk.Label(
            self.root,
            text="Enter sends · Shift+Enter for a new line · /help for commands and examples",
            anchor="w",
        )
        self.hint.pack(fill="x", padx=10, pady=(0, 6))

    def _apply_theme(self) -> None:
        t = self.theme
        self.root.configure(bg=t["bg"])
        for widget in self.root.winfo_children():
            if isinstance(widget, tk.Menu):
                continue
            if isinstance(widget, tk.Label):
                widget.configure(bg=t["bg"], fg=t["fg"])
            elif isinstance(widget, tk.Frame):
                widget.configure(bg=t["bg"])
        self.dot.configure(bg=t["bg"])
        self.chat.configure(bg=t["entry_bg"], fg=t["fg"], insertbackground=t["fg"])
        self.chat.tag_configure("user", foreground=t["user"])
        self.chat.tag_configure("assistant", foreground=t["fg"])
        self.chat.tag_configure("system", foreground=t["system"])
        self.chat.tag_configure("tool", foreground=t["tool"])
        self.chat.tag_configure("error", foreground=t["error"])
        self.chat.tag_configure("ok", foreground=t["ok"])
        self.chat.tag_configure("stamp", foreground=t["system"])
        self.entry.configure(bg=t["entry_bg"], fg=t["entry_fg"], insertbackground=t["entry_fg"])
        self.send_button.configure(bg=t["send_bg"], fg=t["send_fg"], activebackground=t["accent"], activeforeground=t["bg"])
        self.save_button.configure(bg=t["send_bg"], fg=t["send_fg"], activebackground=t["accent"], activeforeground=t["bg"])
        self._paint_dot()

    def _set_theme(self, name: str) -> None:
        self.theme = GUI_THEMES[name]
        _save_gui_theme(name)
        self._apply_theme()

    def _paint_dot(self) -> None:
        self.dot.delete("all")
        self.dot.create_oval(2, 2, 10, 10, fill=STATUS_COLORS.get(self.state, self.theme["system"]), outline="")

    def _stamp(self) -> str:
        return time.strftime("[%H:%M:%S] ")

    def _append(self, kind: str, text: str) -> None:
        self.chat.configure(state="normal")
        self.chat.insert("end", self._stamp(), "stamp")
        self.chat.insert("end", text + "\n", kind)
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _drain(self) -> None:
        while True:
            try:
                item = self.q.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "chat":
                _, tag, text = item
                self._append(tag, text)
                if tag in {"user", "assistant"}:
                    self.transcript.append({"role": "user" if tag == "user" else "assistant", "text": text})
            elif kind == "state":
                self.state = item[1]
                self._paint_dot()
            elif kind == "ready":
                self.model_label.configure(text=item[1])
            elif kind == "pick_model":
                self._ask_model_modal(item[1])
        self.root.after(80, self._drain)

    def _tick(self) -> None:
        self.frame += 1
        if self.state == "thinking" and self.turn_started is not None:
            spin = SPIN_FRAMES[self.frame % len(SPIN_FRAMES)]
            calls = _turn_stats["calls"]
            errors = _turn_stats["errors"]
            last = _turn_stats["last"] or "reading your message"
            parts = [f"{int(time.monotonic() - self.turn_started)}s", f"{calls} tool call{'s' if calls != 1 else ''}"]
            if errors:
                parts.append(f"{errors} error{'s' if errors != 1 else ''}")
            text = f"{spin} thinking · {', '.join(parts)} · {last}"
            self.status_label.configure(text=text)
            if self.update_every > 0 and time.monotonic() >= self.next_update:
                self._append("system", f"still working: {', '.join(parts)}{_eta_text(self.turn_times)}")
                self.next_update += self.update_every
        self.root.after(250, self._tick)

    def _on_return(self, event) -> str:
        self._send()
        return "break"

    def _send(self) -> None:
        message = self.entry.get("1.0", "end").strip()
        if not message:
            return
        if message in {"/help", "help", "?"}:
            self.entry.delete("1.0", "end")
            self._append("system", HELP_TEXT)
            return
        if message == "/sessions":
            self.entry.delete("1.0", "end")
            names = _list_transcripts()
            self._append("system", "Saved sessions: " + (", ".join(names) if names else "(none yet)"))
            return
        if message == "/new":
            self.entry.delete("1.0", "end")
            if self.loop is None or self.session is None:
                self._append("error", "Not connected yet — /new is not available.")
                return
            self._append("system", "Starting a fresh session — memory cleared. Load any file again before quoting it.")
            asyncio.run_coroutine_threadsafe(self._new_session(), self.loop)
            return
        if message.startswith("/save"):
            self.entry.delete("1.0", "end")
            self._on_save(message.split(maxsplit=1)[1].strip() if len(message.split(maxsplit=1)) > 1 else None)
            return
        if message.startswith("/load"):
            self.entry.delete("1.0", "end")
            name = message.split(maxsplit=1)[1].strip() if len(message.split(maxsplit=1)) > 1 else ""
            self._on_load(name)
            return
        if self.state == "connecting":
            self._append("system", "Still connecting to Jan — give it a moment.")
            return
        if self.state == "thinking":
            self._append("system", "One thing at a time — I'm still on your last message. :3")
            return
        if self.state == "error" or self.session is None:
            self._append("error", "Not connected. Check that Jan's Local API Server is running, then restart this window.")
            return
        self.entry.delete("1.0", "end")
        _turn_stats.update(calls=0, errors=0, last=None)
        self.turn_started = time.monotonic()
        self.next_update = self.turn_started + self.update_every
        self.state = "thinking"
        self._paint_dot()
        self.status_label.configure(text=f"{SPIN_FRAMES[0]} thinking · 0s")
        asyncio.run_coroutine_threadsafe(self._turn(message), self.loop)

    async def _new_session(self) -> None:
        try:
            await self.session.cancel()
        except Exception:
            pass
        self.session = await self.agent.start_session()
        self.transcript = []
        self.turn_times = []

    def _on_save(self, name: str | None = None) -> None:
        if not self.transcript:
            self._append("system", "Nothing to save yet — this session has no turns.")
            return
        if not name:
            name = simpledialog.askstring("Save chat", "Name for this saved chat:", parent=self.root)
        if not name:
            return
        path = _save_transcript(name, self.transcript)
        self._append("ok", f"Saved {len(self.transcript)} turns to {path}")

    def _on_load(self, name: str | None = None) -> None:
        if not name:
            name = simpledialog.askstring("Load chat", "Name of the saved chat:", parent=self.root)
        if not name:
            return
        loaded = _load_transcript(name)
        if loaded is None:
            self._append("error", f"No saved session called '{name}'. Try /sessions.")
            return
        self.transcript = [e for e in loaded if isinstance(e, dict) and e.get("role") in {"user", "assistant"}]
        self._append("system", f"Loaded {len(self.transcript)} turns from '{name}'. Waking up with memory...")
        if self.loop is None or self.session is None:
            self._append("error", "Not connected yet, so the memory was loaded but the analyst could not be told. Restart, then /load again.")
            return
        restored = [f"{e.get('role', '?')}: {str(e.get('text', ''))[:4000]}" for e in self.transcript[-40:]]
        restore_message = (
            "RESTORED CONVERSATION — for continuity. Below is the earlier chat between "
            "the user and you, role-prefixed. Treat it as shared memory; do not "
            "re-analyse it unless asked. Previously loaded dataset_ids are gone, so "
            "reload any file before quoting it.\n\n" + "\n\n".join(restored) +
            "\n\nAcknowledge the restore in one short line, then wait."
        )
        _turn_stats.update(calls=0, errors=0, last=None)
        self.turn_started = time.monotonic()
        self.next_update = self.turn_started + self.update_every
        self.state = "thinking"
        self._paint_dot()
        asyncio.run_coroutine_threadsafe(self._turn(restore_message, record_user=False), self.loop)

    def _ask_model_modal(self, models: list[str]) -> None:
        chooser = tk.Toplevel(self.root)
        chooser.title("Choose a model")
        chooser.transient(self.root)
        chooser.grab_set()
        chooser.configure(bg=self.theme["bg"])
        tk.Label(chooser, text="Several models are available in Jan.\nWhich one should the analyst use?", bg=self.theme["bg"], fg=self.theme["fg"], justify="left").pack(padx=14, pady=(12, 6))
        box = tk.Listbox(chooser, height=min(len(models), 10), bg=self.theme["entry_bg"], fg=self.theme["entry_fg"], selectbackground=self.theme["accent"], selectforeground=self.theme["bg"])
        for model_id in models:
            box.insert("end", model_id)
        box.pack(padx=14, pady=6, fill="both", expand=True)
        box.selection_set(0)

        def choose(event=None) -> None:
            self.pick_result = models[box.curselection()[0]] if box.curselection() else models[0]
            chooser.destroy()
            self.pick_event.set()

        box.bind("<Double-Button-1>", choose)
        box.bind("<Return>", choose)
        tk.Button(chooser, text="Use this one", command=choose, bg=self.theme["send_bg"], fg=self.theme["send_fg"]).pack(pady=(0, 12))

    # ---- worker thread -------------------------------------------------

    def _worker(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._startup())
        self.loop.run_forever()

    async def _startup(self) -> None:
        jan_chat._model_picker = self._pick_model
        try:
            self.agent = await jan_chat.build_agent()
            self.session = await self.agent.start_session()
        except Exception as error:
            self.q.put(("state", "error"))
            self.q.put(("chat", "error", f"Could not reach Jan ({error}). Start Jan, open Settings -> Local API Server, press Start, then restart this window."))
            return
        self.q.put(("ready", self.agent.model))
        self.q.put(("state", "idle"))
        greeting = (
            "Analyst online :3 Type 'load C:\\path\\to\\file.txt and analyse it', "
            "ask me anything about it, or just say hi."
        )
        self.q.put(("chat", "system", greeting))

    def _pick_model(self, models: list[str]) -> str:
        self.q.put(("pick_model", models))
        self.pick_event.wait()
        chosen = self.pick_result or models[0]
        self.pick_result = None
        self.pick_event.clear()
        return chosen

    def _on_event(self, event) -> None:
        jan_chat._track_turn(event)
        if isinstance(event, jan_chat.agents.EntryAdded) and isinstance(event.entry, jan_chat.agents.ToolCallEntry):
            _turn_stats["calls"] += 1
            _turn_stats["last"] = f"called {event.entry.name}"
            self.q.put(("chat", "tool", f"→ {event.entry.name}"))
        elif isinstance(event, jan_chat.agents.EntryCompleted) and isinstance(event.entry, jan_chat.agents.ToolResultEntry):
            _turn_stats["last"] = f"{'error from' if event.entry.is_error else 'got'} {event.entry.name}"
            if event.entry.is_error:
                _turn_stats["errors"] += 1
            result = event.entry
            if result.structured_content:
                shown = json.dumps(result.structured_content, ensure_ascii=False)
            else:
                shown = " ".join(getattr(block, "text", "") for block in result.content)
            shown = " ".join(str(shown).split())[:200]
            self.q.put(("chat", "error" if result.is_error else "tool", f"← {shown}"))

    async def _attempt(self, message: str):
        try:
            run_task = asyncio.ensure_future(self.session.run(message, on_event=self._on_event))
            timeout = float(os.environ.get("JAN_TURN_SECONDS", "600"))
            if timeout > 0:
                state = await asyncio.wait_for(run_task, timeout)
            else:
                state = await run_task
            return state
        except asyncio.TimeoutError:
            self.q.put(("state", "idle"))
            self.q.put(("chat", "error", f"[Turn cancelled after {int(timeout)}s — the model stopped responding mid-turn. Try again; if it keeps happening, restart this window.]")
            )
            if await jan_chat.interrupt_active_turn(self.session):
                self.q.put(("chat", "system", "↻ Interrupted the stuck turn — the session stays usable."))
            return None
        except Exception as error:
            self.q.put(("state", "idle"))
            self.q.put(("chat", "error", f"[Turn failed: {error}]"))
            return None
        finally:
            if self.turn_started is not None:
                self.turn_times.append(time.monotonic() - self.turn_started)
                self.turn_started = None

    async def _turn(self, message: str, record_user: bool = True) -> None:
        if record_user:
            self.q.put(("chat", "user", message))
        state = await self._attempt(message)
        if state is None:
            return
        nudge = jan_chat.recovery_message_for(state)
        if nudge and jan_chat.auto_recover_enabled():
            self.q.put(("chat", "system", "↻ Auto-recovery: the turn didn't complete cleanly — asking the analyst to assess what happened and continue."))
            _turn_stats.update(calls=0, errors=0, last=None)
            self.turn_started = time.monotonic()
            state = await self._attempt(nudge)
            if state is None:
                return
            if jan_chat.recovery_message_for(state) is not None:
                self.q.put(("chat", "system", "↻ Auto-recovery didn't fix it — over to you."))
        if isinstance(state, jan_chat.agents.Busy):
            self.q.put(("chat", "system", "↻ The session still had a stuck turn — interrupting it and sending again."))
            await jan_chat.interrupt_active_turn(self.session, state.active_turn_id)
            _turn_stats.update(calls=0, errors=0, last=None)
            self.turn_started = time.monotonic()
            state = await self._attempt(message)
            if state is None:
                return
        match state:
            case jan_chat.agents.Completed(text=text):
                if text:
                    self.q.put(("chat", "assistant", text))
                else:
                    self.q.put(("chat", "error", "[The model ended its turn without writing a message. Ask again, e.g. 'give me the analysis now.']"))
            case jan_chat.agents.Blocked():
                self.q.put(("chat", "system", f"[Waiting on: {state.callbacks}]"))
            case jan_chat.agents.Failed(error=error):
                self.q.put(("chat", "error", f"[Turn failed: {error.code} {error.message}]"))
            case _:
                self.q.put(("chat", "system", f"[{type(state).__name__}]"))
        self.q.put(("state", "idle"))

    def _close(self) -> None:
        try:
            if self.loop is not None and self.session is not None:
                asyncio.run_coroutine_threadsafe(self.session.cancel(), self.loop).result(timeout=5)
        except Exception:
            pass
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    AnalystApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
