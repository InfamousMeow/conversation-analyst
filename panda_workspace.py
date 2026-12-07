"""Navigation, workspace layout and local UI state for PANDA's Tk window."""

import asyncio
import json
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText
import webbrowser

import jan_chat
import main
import panda_projects as local
import panda_research
from panda_retrieval import Document, rank
import panda_batch
import panda_secure as secure
import panda_credentials as credentials
import panda_vault
from panda_analysis_ui import EvidenceWorkspace

PAGES = (
    ("✦", "Chat", "Conversations and questions"),
    ("◈", "Research", "Europe PMC and MedlinePlus"),
    ("▤", "Documents", "Reports and saved replies"),
    ("◫", "Analysis", "Statistics, patterns and timelines"),
    ("▱", "Projects", "Organised workspaces"),
    ("⚙", "Settings", "Models, privacy and appearance"),
)
PRIVACY = (
    "OpenRouter sends conversation content to an online model. Jan and Ollama can analyse "
    "conversations locally. Research sends the concept you enter to Europe PMC and MedlinePlus. "
    "Display redaction does not anonymise the underlying text sent to a model. New GUI chat saves "
    "are encrypted with your password. Legacy JSON chats, exported documents, project records, "
    "the terminal's saved chats and old logs may contain sensitive information in plain text. "
    "An OpenRouter key can be protected in Windows Credential Manager; an existing key file remains readable until removed."
)
FORMATS = (("Conversation files", "*.txt *.md *.html *.htm *.csv *.pdf"),
           ("Plain text", "*.txt"), ("PDF with selectable text", "*.pdf"))
EXTENSIONS = {".txt", ".md", ".html", ".htm", ".csv", ".pdf"}


def register_fonts():
    """Load bundled font files privately on Windows. Other systems use installed families."""
    if os.name == "nt":
        from ctypes import windll
        for path in (local.APP_DIR / "panda_fonts").glob("*.ttf"):
            windll.gdi32.AddFontResourceExW(str(path), 0x10, 0)


def dataset_summary(dataset):
    if not dataset:
        return "No conversation loaded"
    digest = dataset.get("digest") or {}
    time_range = dataset.get("time_range") or {}
    start = time_range.get("first")
    end = time_range.get("last")
    dates = f"{start[:10]} → {end[:10]}" if start and end else "Date range unavailable"
    if "message_count" not in dataset:
        return f"{dataset.get('row_count', 0):,} rows · No speaker/message columns detected"
    return (f"{dataset['message_count']:,} messages  ·  {digest.get('total_words', 0):,} words  ·  "
            f"{len(dataset.get('speakers', ()))} participants\n{dates}")


def looks_like_transcript(text):
    """Recognise consecutive chat rows without interpreting the pasted text."""
    lines = [line.strip() for line in text.splitlines() if line.strip()][:20]
    if len(lines) < 2:
        return False
    matches = [match for line in lines if (match := main._match_message_line(line))]
    return (sum(bool(timestamp) for _, _, timestamp in matches) >= 2
            or len({speaker.casefold() for speaker, _, _ in matches}) >= 2 and len(matches) * 2 >= len(lines))


def passage_matches(messages, quote):
    normal = lambda text: " ".join(text.casefold().replace("’", "'").split())
    needle = normal(quote)
    return [i for i, msg in enumerate(messages) if needle and needle in normal(msg["text"])]


class Workspace(EvidenceWorkspace):
    def _init_workspace(self):
        self._init_evidence()
        self._desk_roles = []
        self._desk_buttons = []
        self.project = "default"
        self.project_names = local.projects()
        self.tab_name = "New conversation"
        self._tab_id = 1
        self._tab_serial = 1
        self._tabs = {}
        self.dataset = None
        self._dataset_context = False
        self._desk_history = []
        self._replaying = False
        self._page = "Chat"
        self._panel_choice = None
        self._research_sources = []
        self._research_reply = ""
        self._research_query = ""
        self._dataset_status = "Awaiting a conversation"
        self._pending_restore = None
        self._restored_chat = False
        self._cloud_source_approved = False
        self._desk_shapes = {}

    def _desk_widget(self, widget, role):
        self._desk_roles.append((widget, role))
        return widget

    def _desk_frame(self, parent, role="surface", **kw):
        return self._desk_widget(tk.Frame(parent, **kw), role)

    def _desk_label(self, parent, text, role="surface", font=None, **kw):
        return self._desk_widget(tk.Label(parent, text=text, font=font or self.font_body, **kw), role)

    def _desk_button(self, parent, text, command, kind="soft", **kw):
        button = ttk.Button(parent, text=text, command=command, cursor="hand2", **kw)
        self._desk_buttons.append((button, kind))
        return button

    def _build_sidebar(self, body):
        self.sidebar = self._desk_frame(body, "sidebar", width=228)
        self.sidebar.grid(row=0, column=0, sticky="ns", padx=(0, 14))
        self.sidebar.pack_propagate(False)
        self._desk_label(self.sidebar, "✧   ✦   ✧", "sidebar_muted", self.font_title).pack(pady=(23, 0))
        self._desk_label(self.sidebar, "PANDA", "sidebar", self.font_brand).pack()
        self._desk_label(self.sidebar, "Prompt ANd Answer", "sidebar_muted", self.font_small).pack()
        self._desk_label(self.sidebar, "Conversation Analyst", "sidebar", self.font_bold).pack(pady=(2, 26))
        self._desk_button(self.sidebar, "Privacy & data", self._show_privacy, "nav").pack(
            side="bottom", fill="x", padx=12, pady=10)
        self.nav_buttons = {}
        for icon, title, meaning in PAGES:
            button = self._desk_button(self.sidebar, f"{icon}  {title}", lambda name=title: self._show_page(name),
                                       "nav")
            button.pack(fill="x", padx=12, pady=(4, 0))
            self._desk_label(self.sidebar, meaning, "sidebar_muted", self.font_small,
                             anchor="w").pack(fill="x", padx=22, pady=(0, 3))
            self.nav_buttons[title] = button
        self._desk_label(self.sidebar, "✦   ·   ✧   ·   ✦", "sidebar_muted", self.font_title).pack(pady=(14, 0))
        self._desk_label(self.sidebar, "Your personal research desk", "sidebar_muted",
                         self.font_small).pack(pady=(3, 0))


    def _build_workspaces(self, stack):
        self.pages = {"Chat": self.centre}
        self._page_content = {}
        for name, subtitle in (
            ("Research", "Explore concepts using restricted sources."),
            ("Documents", "Draft in chat, then keep a local copy."),
            ("Analysis", "Review what the tools measured and where to look next."),
            ("Projects", "Keep related conversations, research and reports together."),
            ("Settings", "Choose how PANDA runs and how your data appears."),
        ):
            page = self._desk_frame(stack)
            page.grid(row=0, column=0, sticky="nsew")
            page.columnconfigure(0, weight=1)
            page.rowconfigure(1, weight=1)
            self.pages[name] = page
            banner = self._desk_frame(page, "lavender")
            banner.grid(row=0, column=0, sticky="ew", pady=(0, 10))
            self._desk_label(banner, f"✦  {name}", "lavender", self.font_heading, anchor="w").pack(
                fill="x", padx=18, pady=(10, 0))
            self._desk_label(banner, subtitle, "lavender", anchor="w").pack(fill="x", padx=20, pady=(0, 10))
            content = self._desk_frame(page)
            content.grid(row=1, column=0, sticky="nsew")
            self._page_content[name] = content
        self._build_research_page(self._page_content["Research"])
        self._build_documents_page(self._page_content["Documents"])
        self._build_analysis_page(self._page_content["Analysis"])
        self._build_projects_page(self._page_content["Projects"])
        self._build_settings_page(self._page_content["Settings"])
        self._show_page("Chat")

    def _show_page(self, name):
        self._page = name
        self.pages[name].tkraise()
        self._style_buttons()
        if name == "Analysis":
            self._render_digest()
        elif name == "Documents":
            self._refresh_documents()
        elif name == "Projects":
            self._refresh_projects()

    def _rounded_style(self, bg, fg, hover, *, backdrop, container=False):
        key = (bg, fg, hover, backdrop, container)
        if key in self._desk_shapes:
            return self._desk_shapes[key][0]
        index = len(self._desk_shapes)
        kind = "TFrame" if container else "TButton"
        name = f"Desk{index}.{kind}"
        element = f"desk{index}.rounded"
        style = ttk.Style(self.root)
        images = []
        for colour in (bg, hover) if not container else (bg,):
            picture = tk.PhotoImage(master=self.root, width=18, height=18)
            picture.put(backdrop, to=(0, 0, 18, 18))
            for y in range(18):
                dy = max(0, 7 - y, y - 10)
                inset = 8 - int((64 - dy * dy) ** 0.5)
                picture.put(colour, to=(inset, y, 18 - inset, y + 1))
            images.append(picture)
        elements = (("active", images[1]),) if not container else ()
        style.element_create(element, "image", images[0], *elements, border=7, sticky="nsew")
        inner = [("Button.focus", {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nswe"})]})
        ]})] if not container else []
        layout = {"sticky": "nsew"}
        if inner:
            layout["children"] = inner
        style.layout(name, [(element, layout)])
        style.configure(name, foreground=fg, font=self.font_bold, padding=(8, 3), anchor="w")
        style.map(name, foreground=[("disabled", "#83718F"), ("active", "#FFFFFF")])
        self._desk_shapes[key] = (name, images)
        return name

    def _style_buttons(self):
        t = self.theme
        for button, kind in self._desk_buttons:
            active = any(button is member and self._page == name for name, member in self.nav_buttons.items())
            active = active or button is getattr(self, "_selected_tab_button", None)
            if active or kind == "primary":
                pair = t["send_bg"], t["send_fg"]
            elif kind == "nav":
                pair = t["sidebar"], "#F4E9FF"
            else:
                pair = t["panel_bg"], t["panel_fg"]
            hover = t["send_bg"] if not active and kind != "primary" else t["hover"]
            backdrop = button.master.cget("bg")
            if not isinstance(backdrop, str):
                backdrop = t["panel_bg"]
            elif not backdrop.startswith("#"):
                # Windows can report a system color that widgets accept but
                # Tk photo images cannot parse. Resolve it to RGB first.
                try:
                    rgb = button.master.winfo_rgb(backdrop)
                    backdrop = "#" + "".join(f"{value >> 8:02x}" for value in rgb)
                except tk.TclError:
                    backdrop = t["panel_bg"]
            button.configure(style=self._rounded_style(*pair, hover, backdrop=backdrop))

    def _apply_desk_theme(self):
        t = self.theme
        tones = {
            "sidebar": (t["sidebar"], "#FFF8F4"),
            "sidebar_muted": (t["sidebar"], "#E9D8FF"),
            "surface": (t["chat_bg"], t["chat_fg"]),
            "muted": (t["chat_bg"], t["system"]),
            "lavender": (t["panel_bg"], t["panel_fg"]),
            "input": (t["entry_bg"], t["entry_fg"]),
        }
        for widget, role in self._desk_roles:
            bg, fg = tones[role]
            widget.configure(bg=bg)
            if isinstance(widget, (tk.Label, tk.Entry, tk.Listbox, tk.Text, tk.Radiobutton, tk.Checkbutton)):
                widget.configure(fg=fg)
            if isinstance(widget, (tk.Entry, tk.Text)):
                widget.configure(insertbackground=fg)
        self._style_buttons()

    def _desk_text(self, parent, height=6):
        return self._desk_widget(ScrolledText(parent, wrap="word", height=height, relief="flat",
                                               padx=12, pady=10, font=self.font_body), "input")

    def _replace_text(self, widget, text):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", self._redact(text))
        widget.configure(state="disabled")

    def _desk_list(self, parent, height=8):
        return self._desk_widget(tk.Listbox(parent, height=height, relief="flat", bd=0,
                                            exportselection=False, font=self.font_body), "input")

    def _list_values(self, widget, items):
        widget.delete(0, "end")
        for item in items:
            widget.insert("end", self._redact(item))

    def _show_privacy(self):
        self._show_text_window("Privacy & data", PRIVACY)

    def _show_text_window(self, title, text):
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry("690x420")
        widget = ScrolledText(window, wrap="word", padx=18, pady=14, relief="flat", font=self.font_body,
                              bg=self.theme["chat_bg"], fg=self.theme["chat_fg"])
        widget.pack(fill="both", expand=True)
        self._replace_text(widget, text)

    def _register_drop(self, target):
        if not getattr(self.root, "TkdndVersion", None):
            return
        from tkinterdnd2 import DND_FILES
        try:
            target.drop_target_register(DND_FILES)
            target.dnd_bind("<<Drop>>", self._on_file_drop)
            self.upload_button.configure(text="Drop files or choose files")
        except tk.TclError:
            pass

    def _on_file_drop(self, event):
        paths = self.root.tk.splitlist(event.data)
        if paths:
            self._start_dataset(paths=paths)
        return "copy"

    def _choose_dataset(self):
        paths = filedialog.askopenfilenames(parent=self.root, title="Choose conversation files from the same chat",
                                            filetypes=FORMATS)
        if paths:
            self._start_dataset(paths=paths)

    def _paste_dataset(self):
        if not self._idle_for("load a conversation"):
            return
        window = tk.Toplevel(self.root)
        window.title("Paste conversation text")
        window.geometry("630x410")
        tk.Label(window, text="Paste a transcript, preferably with speaker names and timestamps.",
                 font=self.font_body, wraplength=570).pack(padx=14, pady=10)
        text = ScrolledText(window, wrap="word", font=self.font_body)
        text.pack(fill="both", expand=True, padx=14)
        def submit():
            content = text.get("1.0", "end-1c")
            if content.strip() and self._start_dataset(content=content):
                window.destroy()
        tk.Button(window, text="Load text", command=submit).pack(pady=10)

    def _idle_for(self, action, *, require_session=True):
        if self.state in ("thinking", "connecting") or self._evidence_busy:
            self._append("system", f"Wait for PANDA to finish before you {action}.")
            return False
        if require_session and (self.loop is None or self.session is None):
            self._append("error", "The model isn't connected. Check the provider in Settings.")
            return False
        return True

    def _allow_model_analysis(self):
        base = jan_chat.env("BASE_URL", "http://localhost:1337/v1")
        if jan_chat.provider_is_local(base) or self._cloud_source_approved:
            return True
        self._cloud_source_approved = messagebox.askyesno(
            "Share source text with the model?",
            "Your model runs online. PANDA may send selected conversation passages or restored chat text "
            "to this provider for analysis during this window. Display redaction does not change what is sent. "
            "Choose No to keep the text local, or select Jan or Ollama in Settings for local model analysis.",
            parent=self.root)
        return self._cloud_source_approved

    def _start_dataset(self, *, path=None, paths=(), content=None):
        if not self._idle_for("load a conversation"):
            return False
        paths = tuple(paths) or ((path,) if path else ())
        if any(Path(value).suffix.lower() not in EXTENSIONS for value in paths):
            self._append("error", "Choose a TXT, MD, HTML, CSV or text-based PDF file.")
            return False
        self._show_page("Chat")
        self._begin_turn()
        self._set_panda_pose("reading")
        self._set_dataset_status("Loading conversation…")
        asyncio.run_coroutine_threadsafe(self._load_dataset(paths, content, self.session.id), self.loop)
        return True

    async def _load_dataset(self, paths, content, session_id):
        agents = jan_chat.agents
        ctx = agents.ToolCallbackContext(agents.CallbackSession(session_id, "desk-load"), tool_call_id="desk-load")
        def parse():
            if len(paths) > 1:
                return asyncio.run(panda_batch.load_pages(session_id, paths))
            tool = jan_chat.load_conversation_path(ctx, paths[0]) if paths else main.load_conversation_text(
                ctx, "Pasted conversation.txt", content)
            return asyncio.run(tool)
        try:
            data = await asyncio.to_thread(parse)
        except (OSError, ValueError, agents.ToolError) as error:
            self.q.put(("dataset_status", "Could not load the file"))
            self.q.put(("chat", "error", str(error)))
            self.q.put(("panda", "error"))
        else:
            if not self._stop_requested:
                self.q.put(("dataset", data, True))
                self.q.put(("chat", "ok", "Conversation loaded in this chat. The Analysis panel shows its details; choose Analyze conversation to generate findings."))
                self.q.put(("panda", "success"))
        finally:
            if self._stop_requested:
                self.q.put(("dataset_status", "Loading stopped"))
            self.q.put(("state", "idle"))

    def _set_dataset_status(self, status):
        self._dataset_status = status
        self.dataset_status.configure(text=status)

    def _set_dataset(self, data, direct=False):
        self.dataset = data
        self._analysis_cache = None
        self._latest_analysis = None
        self._dataset_context = bool(data and direct)
        quality = (data or {}).get("quality", {})
        missing = sum(quality.get(key, {}).get("count", 0) for key in
                      ("missing_timestamps", "unparseable_timestamps", "unidentified_speakers", "incomplete_content", "possible_duplicates"))
        self._set_dataset_status(("Dataset ready · see Data quality" if missing or quality.get("coverage") == "mixed"
                                  else "Dataset checked") if data else "Awaiting a conversation")
        self.dataset_name.configure(text=self._redact(str(data.get("title"))) if data else "Conversation dataset")
        self.dataset_metrics.configure(text=self._redact(dataset_summary(data)))
        self._clear_analysis_cards()
        self._render_digest()

    def _dataset_prompt(self, message):
        if not self._dataset_context or not self.dataset:
            return message
        record = {k: v for k, v in self.dataset.items() if k not in {"full_text", "preview"}}
        return ("PANDA's local file tool already loaded this dataset into the current session. "
                "Use its real dataset_id with the available tools; read verbatim passages with "
                "list_messages or find_quotes before citing them. Only load another file if the user requests it.\n"
                + json.dumps(record, ensure_ascii=False) + "\n\nUser question:\n" + message)

    def _locate_quote(self, quote):
        if not self.dataset or self.session is None:
            self._show_text_window("Original passage", "Load the original conversation to locate the quoted wording.")
            return
        record = main.STORE.get((self.session.id, self.dataset["dataset_id"]), {})
        messages = record.get("messages") or []
        matches = passage_matches(messages, quote)
        if not matches:
            self._show_text_window("Original passage", "No exact text match was found in this dataset. Check the original export.")
            return
        sections = []
        for match in matches[:5]:
            lines = []
            for i in range(max(match - 2, 0), min(match + 3, len(messages))):
                msg = messages[i]
                mark = "▶ " if i == match else "   "
                lines.append(f"{mark}#{i + 1} · {msg['speaker']} · {msg.get('timestamp') or 'No timestamp'}\n{msg['text']}")
            sections.append("\n\n".join(lines))
        self._show_text_window(f"Original passage · {len(matches)} matches", "\n\n─────\n\n".join(sections))

    def _build_analysis_page(self, page):
        self._build_evidence_controls(page)
        self.digest_text = self._desk_text(page)
        self.digest_text.pack(fill="both", expand=True)
        self._render_digest()

    def _analysis_question(self, question):
        if not self.dataset:
            self._show_text_window("Analysis", "Load a conversation in Chat before investigating patterns.")
            return
        if not question:
            phrase = simpledialog.askstring("Find a phrase", "Enter the exact wording to find:", parent=self.root)
            if phrase:
                self._locate_quote(phrase)
            return
        self._draft_in_chat(question)

    def _render_digest(self):
        if self._render_advanced():
            return
        data = self.dataset
        if not data:
            self._replace_text(self.digest_text, "CONVERSATION DIGEST\n\nNo transcript is loaded in this chat. "
                               "Use Choose files or Paste transcript in Chat to load one locally.")
            return
        digest = data.get("digest") or {}
        lines = ["CONVERSATION DIGEST", str(data.get("title")), dataset_summary(data)]
        if files := data.get("source_files"):
            lines += ["Imported together: " + ", ".join(files)]
        lines += ["", "PARTICIPANTS"]
        for name, stats in digest.get("per_speaker", {}).items():
            lines.append(f"{name}: {stats['messages']:,} messages · {stats['words']:,} words · "
                         f"{stats['share_of_words']:.1%} of words")
        if not digest.get("per_speaker"):
            lines.append("No speaker information available.")
        lines.extend(("", "LONGEST GAPS"))
        lines.extend(f"{gap['from']} → {gap['to']} · {gap['hours']} hours" for gap in digest.get("longest_gaps", ()))
        if not digest.get("longest_gaps"):
            lines.append("No gaps of at least one hour were returned.")
        lines.extend(("", "Counts come from the loaded dataset. Interpretations are shown separately on the right."))
        self._replace_text(self.digest_text, "\n".join(lines))

    def _build_research_page(self, page):
        intro = self._desk_frame(page, "lavender")
        intro.pack(fill="x", pady=(0, 8))
        for text in (
            "Europe PMC  ·  Up to 3 journal abstracts",
            "MedlinePlus  ·  Up to 2 educational summaries",
            "2,200 characters per excerpt. No full papers or general web search.",
            "Separate model session: no conversation history, dataset or file tools.",
        ):
            self._desk_label(intro, text, "lavender", self.font_small, anchor="w", justify="left").pack(
                fill="x", padx=12, pady=2)
        self._desk_label(page, "Research concept", font=self.font_title, anchor="w").pack(fill="x")
        concept = self._desk_frame(page)
        concept.pack(fill="x", pady=4)
        self.research_entry = self._desk_widget(tk.Entry(concept, font=self.font_body, relief="flat", bd=5), "input")
        self.research_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.research_entry.bind("<Return>", lambda _: self._submit_research())
        self.research_button = self._desk_button(concept, "Find sources", self._submit_research, "primary")
        self.research_button.pack(side="right")
        self._desk_label(page, "Your concept goes to both providers. Leave out names and private messages.",
                         "muted", self.font_small, anchor="w", justify="left", wraplength=420).pack(fill="x")
        self.research_output = self._desk_text(page, 8)
        self.research_output.pack(fill="both", expand=True, pady=(8, 0))
        actions = self._desk_frame(page)
        actions.pack(fill="x", pady=5)
        self._desk_button(actions, "Open source link", self._open_source).pack(side="left", padx=(0, 6))
        self._desk_button(actions, "Research history", self._show_research_history).pack(side="left")
        self._desk_button(actions, "Use as background", self._apply_research).pack(side="left", padx=(6, 0))
        self._desk_button(page, "Search saved research", self._search_saved_research).pack(anchor="w")
        self._paint_research()

    def _submit_research(self):
        self._on_research(self.research_entry.get())

    def _paint_research(self):
        report = self._research_reply or "Enter a concept such as attachment theory, then choose Find sources."
        sources = []
        for i, result in enumerate(self._research_sources, 1):
            sources.append(f"[{i}] {result['title']}\n{result['publisher']} · {result['kind']}\n"
                           f"{result['url']}\n\n{result['excerpt']}")
        if sources:
            report = report + "\n\nSOURCE EXCERPTS\n\n" + "\n\n─────────\n\n".join(sources)
        self._replace_text(self.research_output, report)

    def _open_source(self):
        if not self._research_sources:
            self._show_text_window("Research sources", "Run a search to retrieve source links.")
            return
        index = simpledialog.askinteger("Open source", "Source number to open in your browser:",
                                        minvalue=1, maxvalue=len(self._research_sources), parent=self.root)
        if index and not self.redact_rules:
            webbrowser.open(self._research_sources[index - 1]["url"])
        elif index:
            self._show_text_window("Redaction is on", "Turn off display redaction to open a source link.")

    def _show_research_history(self):
        records = local.index(self.project, "research")
        self._show_text_window("Project research", "\n\n".join(
            f"{entry['query']}\n" + panda_research.reference_list(entry["sources"])
            for entry in records
        ) or "No research has been recorded in this project.")

    def _search_saved_research(self):
        query = simpledialog.askstring("Search saved research",
            "Search journal and educational excerpts saved in this project. This search stays local.",
            parent=self.root)
        if not query or not query.strip():
            return
        sources = []
        seen = set()
        for item in local.index(self.project, "research"):
            if not isinstance(item, dict) or not isinstance(item.get("sources"), list):
                continue
            for source in item["sources"]:
                if not isinstance(source, dict) or not all(isinstance(source.get(key), str)
                                                           for key in ("title", "url", "publisher", "excerpt")):
                    continue
                if source["url"] not in seen:
                    sources.append(source)
                    seen.add(source["url"])
        hits = rank(((i, Document(source["excerpt"], source["title"])) for i, source in enumerate(sources)),
                    query, limit=8)
        lines = ["Research background only. These records are not evidence from your conversation.", ""]
        for hit in hits:
            source = sources[hit.index]
            lines += [f"{source['title']} · {source['publisher']}", source["url"], source["excerpt"], ""]
        if not hits:
            lines.append("No matching saved research in this project.")
        self._show_text_window("Saved research · local search", "\n".join(lines))

    def _build_documents_page(self, page):
        self._desk_label(page, "Plain text · UTF-8 TXT", "lavender", self.font_title, anchor="w").pack(
            fill="x", ipady=8)
        self._desk_label(page, "Ask PANDA to write a report or summary in Chat. Save reply exports the latest "
                         "completed assistant response to a location you choose.", "muted", anchor="w",
                         justify="left", wraplength=410).pack(fill="x", pady=8)
        controls = self._desk_frame(page)
        controls.pack(fill="x", pady=(0, 10))
        self._desk_button(controls, "Draft a report", self._draft_report, "primary").pack(side="left", padx=(0, 6))
        self._desk_button(controls, "Save reply", self._on_save_text).pack(side="left")
        self.document_status = self._desk_label(page, "", "muted", self.font_small, anchor="w")
        self.document_status.pack(fill="x", pady=(0, 8))
        self._desk_label(page, "EXPORTED IN THIS PROJECT", font=self.font_title, anchor="w").pack(fill="x")
        self.document_list = self._desk_list(page)
        self.document_list.pack(fill="both", expand=True, pady=6)
        self.document_list.bind("<Double-Button-1>", lambda _: self._view_document())
        self._desk_button(page, "View selected TXT", self._view_document).pack(anchor="w", pady=4)

    def _draft_report(self):
        self._show_page("Chat")
        self.entry.delete("1.0", "end")
        self.entry.insert("1.0", "Draft a plain-text report based on the available evidence. "
                          "Separate observations, interpretations and limitations.")
        self.entry.focus_set()

    def _draft_in_chat(self, question):
        if not self._idle_for("ask another question"):
            return
        if self._active_record() and not self._allow_model_analysis():
            return
        self._show_page("Chat")
        self._begin_turn()
        asyncio.run_coroutine_threadsafe(self._turn(question), self.loop)

    def _refresh_documents(self):
        self._document_paths = [p for p in local.index(self.project, "documents") if isinstance(p, str)]
        self._list_values(self.document_list, [Path(p).name for p in self._document_paths])
        self.document_status.configure(text=f"Display redaction: {'On' if self.redact_rules else 'Off'}")

    def _view_document(self):
        selected = self.document_list.curselection()
        if selected:
            self._read_local_text(Path(self._document_paths[selected[0]]), "Saved document")

    def _read_local_text(self, path, title):
        try:
            with path.open(encoding="utf-8", errors="replace") as stream:
                text = stream.read(128_001)
        except OSError:
            text = "This file is missing or could not be opened."
        if len(text) > 128_000:
            text = text[:128_000] + "\n\n[Preview limited to the first 128,000 characters.]"
        self._show_text_window(title, text)

    def _build_projects_page(self, page):
        self.current_project_label = self._desk_label(page, "", "lavender", self.font_title, anchor="w")
        self.current_project_label.pack(fill="x", ipady=8)
        self.project_list = self._desk_list(page, 5)
        self.project_list.pack(fill="both", expand=True, pady=6)
        self.project_list.bind("<Double-Button-1>", lambda _: self._open_project())
        actions = self._desk_frame(page)
        actions.pack(fill="x", pady=(0, 8))
        self._desk_button(actions, "New project", self._new_project, "primary").pack(side="left", padx=(0, 6))
        self._desk_button(actions, "Open project", self._open_project).pack(side="left")
        protection = self._desk_frame(page)
        protection.pack(fill="x", pady=(0, 4))
        self._desk_button(protection, "Protect project records", self._protect_projects).pack(side="left", padx=(0, 6))
        self._desk_button(protection, "Remove old records", self._remove_old_project_records).pack(side="left")
        self.project_vault_status = self._desk_label(page, "", "muted", self.font_small, anchor="w")
        self.project_vault_status.pack(fill="x", pady=(0, 4))
        self._desk_label(page, "SAVED CHATS IN ACTIVE PROJECT", font=self.font_title, anchor="w").pack(fill="x")
        self.saved_list = self._desk_list(page, 5)
        self.saved_list.pack(fill="both", expand=True, pady=6)
        self.saved_list.bind("<Double-Button-1>", lambda _: self._open_saved())
        saved_actions = self._desk_frame(page)
        saved_actions.pack(fill="x", pady=4)
        self._desk_button(saved_actions, "Restore selected chat", self._open_saved).pack(side="left", padx=(0, 5))
        self._desk_button(saved_actions, "Export JSON", self._export_saved).pack(side="left", padx=(0, 5))
        self._desk_button(saved_actions, "Delete saved chat", self._delete_saved).pack(side="left")

    def _refresh_projects(self):
        self._project_ids = list(self.project_names)
        self._list_values(self.project_list, [self.project_names[key] for key in self._project_ids])
        self.current_project_label.configure(text="Active: " + self._redact(self.project_names[self.project]))
        self.project_vault_status.configure(text=("Project records protected · old copies may still exist" if local.vault_enabled()
                                                 else "Project records are readable on disk · choose Protect project records"))
        self._saved_entries = secure.list_chats(local.chat_folder(self.project))
        self._list_values(self.saved_list, [f"{name} [{kind}]" for name, kind in self._saved_entries])

    def _protect_projects(self):
        if local.vault_enabled():
            self._show_text_window("Project protection", "Project records are already protected.")
            return
        if not self._idle_for("protect project records", require_session=False):
            return
        if not messagebox.askyesno("Protect project records",
                "Close any other PANDA windows first so they cannot write old readable records. Continue?",
                parent=self.root):
            return
        password = simpledialog.askstring(
            "Protect project records", "Choose a password with at least 12 characters. PANDA cannot recover it if lost.",
            show="*", parent=self.root)
        if password is None:
            return
        if len(password) < 12:
            self._show_text_window("Project protection", "Use a password with at least 12 characters.")
            return
        confirmation = simpledialog.askstring("Protect project records", "Enter the password again:",
                                               show="*", parent=self.root)
        if confirmation is None:
            return
        if password != confirmation:
            self._show_text_window("Project protection", "Passwords did not match; nothing was changed.")
            return
        try:
            local.enable_vault(password)
        except OSError as error:
            self._show_text_window("Project protection", str(error))
            return
        self._refresh_projects()
        self._show_text_window("Project protection",
            "Project names, research history, event markers and document paths are now protected. "
            "The old readable copies remain on disk. Restart and unlock the vault to check it, "
            "then use Remove old records if you want to remove those copies.")

    def _remove_old_project_records(self):
        if not local.vault_enabled():
            self._show_text_window("Remove old records", "Protect and unlock project records first.")
            return
        if not self._idle_for("remove old project records", require_session=False):
            return
        if not messagebox.askyesno("Remove old records",
              "Remove the old readable project name, research, event and document index files? "
              "Only files unchanged since protection are eligible. Saved chats and exported documents are separate.",
              parent=self.root):
            return
        try:
            count = local.remove_legacy_records()
        except OSError as error:
            self._show_text_window("Remove old records", str(error))
            return
        self._show_text_window("Remove old records", f"Removed {count} old readable project record files.")

    def _new_project(self):
        if not self._idle_for("create a project"):
            return
        name = simpledialog.askstring("New project", "Name this workspace:", parent=self.root)
        if name and name.strip():
            try:
                key = local.create_project(name.strip()[:80])
            except OSError as error:
                self._show_text_window("Could not create project", str(error))
                return
            self.project_names[key] = name.strip()[:80]
            self._switch_project(key)

    def _open_project(self):
        selected = self.project_list.curselection()
        if selected:
            self._switch_project(self._project_ids[selected[0]])

    def _switch_project(self, key):
        if key == self.project or not self._idle_for("switch projects"):
            return
        self._stash_tab()
        existing = [(tid, item) for tid, item in self._tabs.items() if item["project"] == key]
        if existing:
            self.project = key
            self._restore_tab(*existing[-1])
        else:
            self._request_new_tab(project=key)

    def _open_saved(self):
        selected = self.saved_list.curselection()
        if selected:
            name, kind = self._saved_entries[selected[0]]
            self._on_load(name, kind)

    def _export_saved(self):
        selected = self.saved_list.curselection()
        if not selected:
            return
        name, kind = self._saved_entries[selected[0]]
        try:
            data = self._read_saved(name, kind)
        except (OSError, ValueError) as error:
            self._show_text_window("Could not unlock chat", str(error))
            return
        if data is None:
            return
        if not messagebox.askyesno("Export readable JSON",
                                   "The exported file will be readable and may contain private information. Continue?",
                                   parent=self.root):
            return
        path = filedialog.asksaveasfilename(parent=self.root, title="Export readable chat",
                     initialfile=jan_chat._safe_name(name) + ".json", defaultextension=".json",
                     filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            if Path(path).resolve() == (secure.chat_path(local.chat_folder(self.project), name).resolve()
                                        if kind == "encrypted" else
                                        (local.chat_folder(self.project) / (jan_chat._safe_name(name) + ".json")).resolve()):
                self._show_text_window("Export chat", "Choose a different file from the original saved chat.")
                return
            local.write_json(Path(path), data)
        except (OSError, ValueError) as error:
            self._show_text_window("Could not export chat", str(error))
            return
        self._show_text_window("Export chat", "Readable JSON exported to your chosen location.")

    def _delete_saved(self):
        selected = self.saved_list.curselection()
        if not selected:
            return
        name, kind = self._saved_entries[selected[0]]
        if not messagebox.askyesno("Delete saved chat",
                                   f"Delete {self._redact(name)} [{kind}] from this project? This cannot be undone.",
                                   parent=self.root):
            return
        directory = local.chat_folder(self.project)
        path = (secure.chat_path(directory, name) if kind == "encrypted" else
                directory / (jan_chat._safe_name(name) + ".json"))
        try:
            path.unlink()
        except OSError as error:
            self._show_text_window("Could not delete chat", str(error))
            return
        self._refresh_projects()

    def _build_settings_page(self, page):
        self._desk_label(page, "MODEL PROVIDER", font=self.font_title, anchor="w").pack(fill="x")
        base = jan_chat.env("BASE_URL", "http://localhost:1337/v1")
        current = next((name for name, args in local.PROVIDERS.items() if args[0] == base), "Jan")
        self.provider = tk.StringVar(master=self.root, value=current)
        buttons = self._desk_frame(page)
        buttons.pack(fill="x", pady=4)
        for provider in local.PROVIDERS:
            self._desk_widget(tk.Radiobutton(buttons, text=provider, value=provider, variable=self.provider,
                                            font=self.font_body, command=self._provider_changed), "surface").pack(side="left")
        self._desk_label(page, "Model ID · leave blank for the provider default", "muted",
                         self.font_small, anchor="w").pack(fill="x", pady=(5, 0))
        self.model_entry = self._desk_widget(tk.Entry(page, font=self.font_body, relief="flat", bd=5), "input")
        self.model_entry.pack(fill="x", pady=(4, 6))
        self.model_entry.insert(0, jan_chat.env("MODEL", ""))
        self._desk_button(page, "Save model settings", self._save_model_settings, "primary").pack(anchor="w")
        self.settings_status = self._desk_label(page, "Model changes apply after restart.", "muted",
                                                self.font_small, anchor="w", wraplength=410, justify="left")
        self.settings_status.pack(fill="x", pady=(2, 8))
        key_actions = self._desk_frame(page)
        key_actions.pack(fill="x", pady=(0, 4))
        self._desk_button(key_actions, "Protect existing key", self._protect_existing_key).pack(side="left", padx=(0, 5))
        self._desk_button(key_actions, "Add OpenRouter key", self._add_openrouter_key).pack(side="left", padx=(0, 5))
        key_actions2 = self._desk_frame(page)
        key_actions2.pack(fill="x", pady=(0, 5))
        self._desk_button(key_actions2, "Remove key file", self._remove_legacy_key).pack(side="left", padx=(0, 5))
        self._desk_button(key_actions2, "Remove stored key", self._remove_stored_key).pack(side="left")
        self._desk_label(page, "APPEARANCE & PRIVACY", font=self.font_title, anchor="w").pack(fill="x")
        controls = self._desk_frame(page)
        controls.pack(fill="x", pady=5)
        for label, theme in (("Purple", "plum"), ("Dark", "midnight"), ("Light", "paper")):
            self._desk_button(controls, label, lambda n=theme: self._set_theme(n)).pack(side="left", padx=(0, 5))
        self.redaction_enabled = tk.BooleanVar(master=self.root, value=bool(self.redact_rules))
        self._desk_widget(tk.Checkbutton(page, text="Display redaction", variable=self.redaction_enabled,
                                        command=self._toggle_redaction, font=self.font_body), "surface").pack(anchor="w")
        self._desk_button(page, "Edit masking terms", self._edit_redaction_terms).pack(anchor="w", pady=(1, 4))
        privacy = self._desk_text(page, 5)
        privacy.pack(fill="both", expand=True, pady=5)
        self._replace_text(privacy, PRIVACY)
        logs = self._desk_frame(page)
        logs.pack(fill="x", pady=4)
        self._desk_button(logs, "View audit log",
                          lambda: self._read_local_text(Path(jan_chat.AUDIT_PATH), "Local audit log")).pack(side="left", padx=(0, 5))
        self._desk_button(logs, "View debug log",
                          lambda: self._read_local_text(Path(self._stream_debug_path), "Local debug log")).pack(side="left", padx=(0, 5))
        self._desk_button(logs, "Delete logs", self._delete_logs).pack(side="left")

    def _delete_logs(self):
        if not messagebox.askyesno("Delete local logs",
                                   "Delete the local audit and debug logs, including older entries? "
                                   "PANDA may create new logs during later activity.", parent=self.root):
            return
        try:
            for path in (Path(jan_chat.AUDIT_PATH), Path(self._stream_debug_path)):
                path.unlink(missing_ok=True)
        except OSError:
            self._show_text_window("Delete logs", "A log could not be deleted. Check file permissions.")
            return
        self._show_text_window("Delete logs", "Local audit and debug logs deleted.")

    def _protect_existing_key(self):
        try:
            key = credentials.read_legacy(local.APP_DIR / "openrouter_key.txt")
            if not key:
                raise credentials.CredentialError("No key found in openrouter_key.txt.")
            credentials.save_stored_key(key)
        except credentials.CredentialError as error:
            self.settings_status.configure(text=str(error))
            return
        self.settings_status.configure(text="Key protected in Windows Credential Manager. "
                                       "The original key file still exists; use Remove key file after verifying.")

    def _add_openrouter_key(self):
        key = simpledialog.askstring("Add OpenRouter key",
                                     "Enter your OpenRouter API key for Windows Credential Manager:",
                                     show="*", parent=self.root)
        if key is None:
            return
        try:
            credentials.save_stored_key(key)
        except credentials.CredentialError as error:
            self.settings_status.configure(text=str(error))
            return
        self.settings_status.configure(text="Key protected. Restart PANDA to use it. "
                                       "Any existing key file is unchanged.")

    def _remove_legacy_key(self):
        if not messagebox.askyesno(
                "Remove old key file",
                "Remove openrouter_key.txt from the app folder? PANDA will first check that the stored key matches.",
                parent=self.root):
            return
        try:
            credentials.remove_matching_legacy(local.APP_DIR / "openrouter_key.txt")
        except credentials.CredentialError as error:
            self.settings_status.configure(text=str(error))
            return
        self.settings_status.configure(text="Old key file removed. Restart PANDA to use the protected key.")

    def _remove_stored_key(self):
        if not messagebox.askyesno(
                "Remove protected key",
                "Remove the OpenRouter key from Windows Credential Manager? "
                "You may need to enter it again to connect.", parent=self.root):
            return
        try:
            removed = credentials.remove_stored_key()
        except credentials.CredentialError as error:
            self.settings_status.configure(text=str(error))
            return
        self.settings_status.configure(text="Protected key removed." if removed else "No protected key was found.")

    def _provider_changed(self):
        self.model_entry.delete(0, "end")
        self.model_entry.insert(0, local.PROVIDERS[self.provider.get()][1])

    def _save_model_settings(self):
        data = local.model_settings()
        data.update(provider=self.provider.get(), model=self.model_entry.get().strip())
        self._save_gui_settings(data, "Model settings saved. Restart PANDA to apply them.")

    def _save_gui_settings(self, data, message):
        try:
            local.write_json(local.SETTINGS, data)
        except OSError as error:
            self.settings_status.configure(text=f"Could not save settings: {error}")
            return False
        self.settings_status.configure(text=message)
        return True

    def _toggle_redaction(self):
        if self.state == "thinking":
            self.redaction_enabled.set(bool(self.redact_rules))
            self.settings_status.configure(text="Finish or stop the current turn before changing redaction.")
            return
        data = local.model_settings()
        data["redact"] = bool(self.redaction_enabled.get())
        if self._save_gui_settings(data, "Display and TXT export updated. Stored data stays unchanged."):
            self._refresh_redaction()
        else:
            self.redaction_enabled.set(bool(self.redact_rules))

    def _edit_redaction_terms(self):
        path = local.APP_DIR / "redact_terms.txt"
        old = ""
        try:
            old = path.read_text(encoding="utf-8")
        except OSError:
            pass
        window = tk.Toplevel(self.root)
        window.title("Masking terms")
        tk.Label(window, text="One name or term per line.", font=self.font_body).pack(pady=8)
        text = ScrolledText(window, height=11, width=45, font=self.font_body)
        text.pack(fill="both", expand=True, padx=12)
        text.insert("1.0", old)
        def save():
            if self.state == "thinking":
                return
            data = local.model_settings()
            data["redact"] = bool(self.redaction_enabled.get())
            try:
                path.write_text(text.get("1.0", "end-1c"), encoding="utf-8")
            except OSError as error:
                self.settings_status.configure(text=f"Could not write masking terms: {error}")
                return
            if self._save_gui_settings(data, "Masking terms saved."):
                self._refresh_redaction()
                window.destroy()
        tk.Button(window, text="Save terms", command=save).pack(pady=8)

    def _refresh_redaction(self):
        self.redact_rules = self._load_redact_rules()
        self.redaction_enabled.set(bool(self.redact_rules))
        self._repaint_chat()
        self._refresh_documents()
        self._paint_research()
        self._render_digest()
        self.dataset_name.configure(text=self._redact(str(self.dataset.get("title"))) if self.dataset else "Conversation dataset")

    def _stash_tab(self):
        self._tabs[self._tab_id] = {
            "project": self.project, "name": self.tab_name, "session": self.session,
            "dataset": self.dataset, "context": self._dataset_context,
            "history": self._desk_history, "transcript": self.transcript,
            "draft": self.entry.get("1.0", "end-1c"),
            "quotes": list(jan_chat._QUOTE_CORPUS),
            "analyses": self._analysis_records, "latest_analysis": self._latest_analysis,
            "analysis_view": self._analysis_view, "restored_chat": self._restored_chat,
            "research": (self._research_query, self._research_sources, self._research_reply),
        }

    def _restore_tab(self, key, item):
        self._tab_id, self.tab_name, self.session = key, item["name"], item["session"]
        self._restored_chat = item.get("restored_chat", False)
        self.project = item["project"]
        self.transcript, self._desk_history = item["transcript"], item["history"]
        self._research_query, self._research_sources, self._research_reply = item["research"]
        jan_chat._QUOTE_CORPUS[:] = item["quotes"]
        self.entry.delete("1.0", "end")
        self.entry.insert("1.0", item["draft"])
        self._analysis_records = item.get("analyses", {})
        self._analysis_view = item.get("analysis_view", "Digest")
        self._set_dataset(item["dataset"], item["context"])
        self._latest_analysis = item.get("latest_analysis")
        self._repaint_chat()
        self._paint_research()
        self._refresh_tabs()
        self._show_page("Chat")

    def _repaint_chat(self):
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self._clear_analysis_cards()
        self._replaying = True
        try:
            for kind, text in self._desk_history:
                # Include only the current dataset's analysis in the side panel.
                if kind == "dataset_boundary":
                    self._clear_analysis_cards()
                else:
                    self._append(*self._restored_reply(kind, text))
        finally:
            self._replaying = False

    def _switch_tab(self, key):
        if key != self._tab_id and self._idle_for("switch chats"):
            self._stash_tab()
            self._restore_tab(key, self._tabs[key])

    def _refresh_tabs(self):
        ids = [key for key, item in self._tabs.items() if item["project"] == self.project]
        if self._tab_id not in ids:
            ids.append(self._tab_id)
        self._visible_tab_ids = ids
        view = [self._tab_id] + [key for key in ids if key != self._tab_id][-2:]
        self._selected_tab_button = self._tab_buttons[0]
        for button in self._tab_buttons:
            button.grid_remove()
        for i, key in enumerate(view):
            button = self._tab_buttons[i]
            title = self.tab_name if key == self._tab_id else self._tabs[key]["name"]
            if len(title) > 15:
                title = title[:14] + "…"
            button.configure(text=self._redact(title), command=lambda k=key: self._switch_tab(k))
            button.grid()
        self.tabs_label.configure(text=f"All chats ({len(ids)})")
        self._style_buttons()
        self.conversation_name.configure(text=self._redact(self.tab_name))
        self.project_label.configure(text="PROJECT  /  " + self._redact(self.project_names[self.project]))

    def _select_tab(self):
        menu = tk.Menu(self.root, tearoff=False)
        for key in self._visible_tab_ids:
            title = self.tab_name if key == self._tab_id else self._tabs[key]["name"]
            menu.add_command(label=("●  " if key == self._tab_id else "○  ") + self._redact(title),
                             command=lambda k=key: self._switch_tab(k))
        menu.tk_popup(self.tabs_button.winfo_rootx(), self.tabs_button.winfo_rooty() + self.tabs_button.winfo_height())

    def _rename_tab(self):
        name = simpledialog.askstring("Rename conversation", "Conversation name:", parent=self.root,
                                      initialvalue=self._redact(self.tab_name))
        if name and name.strip():
            self.tab_name = name.strip()[:80]
            self._refresh_tabs()

    def _request_new_tab(self, project=None, restored=None, title=None):
        if not self._idle_for("open a chat"):
            return
        self._stash_tab()
        self._pending_restore = restored
        self._begin_turn()
        asyncio.run_coroutine_threadsafe(self._create_tab(project or self.project, title), self.loop)

    async def _create_tab(self, project, title):
        try:
            session = await self.agent.start_session()
        except Exception as error:
            self.q.put(("chat", "error", f"Could not open a chat: {error}"))
            self.q.put(("state", "idle"))
        else:
            self.q.put(("tab_ready", session, project, title))

    def _tab_ready(self, session, project, title):
        if self._stop_requested:
            self._pending_restore = None
            self._stop_requested = False
            self.q.put(("state", "idle"))
            asyncio.run_coroutine_threadsafe(session.cancel(), self.loop)
            return
        self._tab_serial += 1
        restored, self._pending_restore = self._pending_restore, None
        history = [(item["role"], item["text"]) for item in restored or [] if isinstance(item.get("text"), str)]
        item = {
            "project": project, "name": title or f"Conversation {self._tab_serial}", "session": session,
            "dataset": None, "context": False, "history": history, "transcript": restored or [],
            "restored_chat": restored is not None,
            "quotes": [], "research": ("", [], ""), "draft": "",
        }
        self._restore_tab(self._tab_serial, item)
        self.state = "idle"
        self.stop_button.configure(state="disabled")
        self._paint_dot()
        self._set_panda_pose("idle")
        if restored is not None:
            self._append("system", "Saved chat opened locally. To analyze its source again, use Choose files "
                         "and select the original conversation files together.")
