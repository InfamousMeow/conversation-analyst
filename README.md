# conversation-analyst

An unflinching conversation analyst built with the Mistral Agents SDK. It reads
`.txt`, `.html`, `.csv` and `.pdf` conversation files from your Google Drive (or attached
— tab-separated `.txt` exports from Discord export tools are detected
automatically by their header row, or by the standard Discord column order if
the header is missing; PDFs are read via their text layer with `pypdf`, so
scanned/image-only PDFs can't be parsed
directly in chat) and analyzes them through psychology, sociology, and philosophy
lenses — with every number computed by fixed deterministic tools from your data.

The local edition is called **PANDA** — **P**rompt **ANd** **A**nswer (p-and-a) —
with the red panda in the corner of the window as its mascot. Every upgrade to
the agent is listed in [CHANGELOG.md](CHANGELOG.md) (newest first), and older
panda art styles are kept ready-to-use in `panda_skins/`.

## Capabilities

- Fetches files from Google Drive via the `google_drive_mcp` connector
  (`search_files`, `get_file_metadata`, `download_file_content`).
- Fixed tools: `load_conversation_file`, `load_conversation_text`,
  `dataset_stats`, `count_terms`, `find_quotes`, `activity_timeline`,
  `linguistic_markers`, `numeric_column_stats`, `crosstab`.
- Understands WhatsApp-style txt exports, Instagram HTML exports
  ("Sent: ..." blocks), Discord (DiscordChatExporter txt/CSV), generic
  `Name: message` logs, and CSV logs with speaker/message/timestamp
  columns. Parsed timestamps power `activity_timeline` (message counts
  per hour/weekday/day and the largest silence gaps).
- Reads attached files passed directly in chat.
- Writes reports back to Google Drive with the connector's `create_file`.
- Dedicated power-and-influence examinations: how a powerful party shapes
  another's beliefs, choices, and sense of what is normal.
- Task discipline for the local edition: multi-part requests are completed in
  one turn, every work reply ends with a `TASK CHECK: DONE/PARTIAL/BLOCKED`
  line, interpretations are preceded by a short visible `REASONING:` block,
  and failed turns trigger one automatic self-correction pass (disable with
  `PANDA_AUTO_RECOVER=0`).

## Local use

```bash
uv sync
uv run python test_tools.py   # deterministic tool tests, no model needed
uv run agents chat            # live chat; needs MISTRAL_API_KEY in .env
```

## Local use with Jan (private, no Mistral account needed)

Start Jan's local API server (Jan -> Settings -> Local API Server -> Start),
then either:

- double-click `start-gui.bat` — the windowed edition (chat history, message
  box, send button, live status dot, save/load chat), or
- run `start-agent.bat` — the colourful terminal edition.

Both use the same brain and tools; `PANDA_CONTEXT_WINDOW` is preset to 16384.
Settings use `PANDA_*` environment names — the older `JAN_*` spellings are
still honoured, so existing scripts keep working.

## Local use with Ollama instead of Jan

`ollama pull qwen2.5:7b-instruct-q4_K_M`, then run `start-agent-ollama.bat`
(terminal) or `start-gui-ollama.bat` (window). The script starts the server
with tuned settings (16k context, keep-alive, KV-cache quantisation) — if
Ollama was already running, quit it from the system tray first so the
settings take effect. Change `PANDA_MODEL` in the script to match any model
you have pulled (`ollama list`). The scripts also build a tuned copy
(`qwen3-fast`, from `Modelfile.fast`: `qwen3:8b` with 16384 context, 12
threads and a 900-token reply cap) and
the agent appends Qwen3's `/no_think` soft switch automatically for Qwen3
models, so replies skip the hidden thinking pass; set `PANDA_PROMPT_SUFFIX`
to override or empty it to allow thinking.

**Uncensored variant:** set `USE_UNCENSORED=1` at the top of
`start-gui-ollama.bat` to switch to `huihui_ai/qwen3-abliterated:8b` (refusal
training removed; ~5 GB download the first time). The script builds it as
`qwen3-uncensored-fast` from `Modelfile.uncensored` with the same tuning as
the standard model — never point `PANDA_MODEL` at a raw abliterated tag: an
untuned copy loses the thread pin and the reply cap, and the model rambles
for minutes. Abliterated models are less disciplined: expect more rambling
and occasional invented details, and switch `USE_UNCENSORED` back to `0` if
the standard model handles your material (it usually does — its directness
comes from the instructions, not from censorship settings).

## Use OpenRouter (cloud) instead of a local model

`start-gui-openrouter.bat` runs the same agent against OpenRouter's
OpenAI-compatible API — no Ollama, no model download, much faster replies.
Setup: create a key at openrouter.ai/keys, save it as `openrouter_key.txt`
in the app folder (gitignored), pick a model ID from openrouter.ai/models
and save it as `openrouter_model.txt` in the same folder (one line, just the
ID — both files survive re-downloads, unlike edits to the bat; no model file
means `openrouter/free` auto-picks one). **Privacy warning: this edition
(`:free` models cost nothing but rate-limit to ~50 requests/day without
credits; `openrouter/free` auto-picks one). **Privacy warning: this edition
sends your conversation text to the internet — for sensitive files use the
Ollama edition, which keeps everything on your machine.**

Every load result also carries a **digest** computed in Python at load time:
per-speaker message/word counts with word shares, total size, average words
per message, the date span, the five longest silences, and per-speaker counts
of common power-terms (always, never, sorry, reasonable, crazy, …). The model
can quote these numbers directly — no tool-call round trip needed. Small
conversations (up to 2500 words by default) are additionally pre-read: the
load result includes the entire transcript verbatim, so the analyst can quote
and analyse immediately instead of spending slow turns paging through
`list_messages`. Set `PANDA_FULL_TEXT_WORDS` to raise, lower or disable that
threshold (0 disables the pre-read).

On startup the GUI runs one **warm-up turn** in a throwaway session while the
red panda is still connecting: this pays the large system-prompt prefill once,
at launch, so your first real question skips it (the server's prompt cache
keeps the prefix). Disable with `PANDA_WARMUP=0`.

To keep the prompt (and therefore prefill time) small on a CPU-only machine,
the local edition exposes a **lean tool set of 7**: `load_conversation_path`,
`load_conversation_text`, `count_terms`, `find_quotes`, `list_messages`,
`activity_timeline`, `linguistic_markers`. The tools the digest replaced
(`dataset_stats`) and the cold-path extras (CSV stats/crosstab, notes,
knowledge-base and local-file search, attached-file loading) still exist in
`main.py` for the cloud edition, but the local agent no longer carries their
schemas.

`skills.md` is the agent's discipline file, loaded into its instructions at
every startup: the output contract (Observation / Inference / Alternative /
REASONING / TASK CHECK), the order of operations, and per-tool rules (exact
counts with denominators, verbatim quotes with their surrounding lines, no
re-loading a file the session already has). Edit it to retrain the agent's
work habits without touching any code.

## The window (jan_gui.py)

The GUI is a calm editorial layout: the conversation fills the centre with a
"You ·" / "Analyst ·" header above every message, and a reading panel on the
right holds three cards — "What I noticed" (Observation: lines), "Possible
interpretations" (Inference: lines) and "Other explanations" (Alternative:
lines). Click an interpretation to expand the exact quoted wording that
prompted it, and right-click any card line, quote or card title to copy it
(copy this text / this card / all three cards) — card text is plain Labels,
so copying goes through that menu; the panda announces "copied to clipboard
:3" when it lands. A small red panda sits above the cards, one pose per
situation and always with a text label underneath (the drawing never carries
status alone): curled up resting while connecting, leaning in and listening
while idle, paw under chin while thinking, clipboard out while working, a
friendly head-tilt on errors, a brief paw-raised bounce when a reply lands,
and holding-your-file while a file loads. While the analyst runs its tools a
progress line under the panda names the current step, and a **Stop** button
next to Send halts the running turn — everything already found stays in
memory and you can redirect it or say "continue". On windows narrower than
900 px the panda drawing collapses into its status label so the chat keeps
the room. Want a different panda? Drop your own PNGs next to the app (or in
a `panda/` folder) — both naming styles work, the state name (`panda_idle.png`)
or the art name (`panda_listening.png`): `panda_resting.png`,
`panda_thinking.png`, `panda_working.png`, `panda_oops.png`,
`panda_success.png`, `panda_reading.png`, or one `panda.png` for every pose
(around 180×130 px). `fixtures/panda_poses_preview.png` shows the seven
drawn poses, and `panda_skins/` keeps the older art styles as ready-to-use
PNG sets. The window is sized to fit your screen (Windows display scaling can
make a fixed size overflow a laptop panel), the reading panel width adapts to
the screen, and the panel scrolls with the mouse wheel when the cards run long.
The default theme is deep plum with lavender panels, warm cream
chat and a muted coral accent; the Theme menu also has orchid, midnight and
paper. Font size defaults to 11 — set `GUI_FONT_SIZE` (e.g. to 13) in the
bat script before launching for larger text, and `GUI_UPDATE_SECONDS` for
the "still working" interval.

### Display redaction (safe screenshots)

Create `redact_terms.txt` in the app folder (gitignored, survives
re-downloads; one term per line, `#` lines are comments) and the window masks
those terms everywhere it paints text — chat, live streaming and the reading
panel — replacing them in file order with `A`, `B`, `C`, … . Emails and links
are masked automatically while redaction is on, and the hint bar shows
"redaction ON". This is display-only: the analysis itself is untouched (the
model still works on the real text and quotes stay verbatim underneath), and
it does not un-send anything already sent to a cloud provider — load
text you would not upload in the local Ollama edition. The local diagnostic
file `last_stream_debug.log` intentionally records raw streaming text for
debugging; delete it if you share the folder. Set `PANDA_REDACT=1` to enable
redaction with no term list (auto-masking only).

### Rate limits (cloud editions)

Free provider endpoints answer with HTTP 429 when you send too many requests
per minute or exhaust the daily free budget. The window now handles this
itself: on a 429 it waits (default 65s) and re-sends the turn automatically,
up to 3 attempts, announcing each wait in the chat. Tune with
`PANDA_RATE_LIMIT_WAIT` (seconds) and `PANDA_RATE_LIMIT_RETRIES`. Already-loaded
files are never lost to a rate limit — they stay in memory for the session.
If you hit the *daily* budget rather than the per-minute one, no retry helps:
wait for the reset, or add one-time credit on the provider.

## Forensic features

- **`flag_anomalies`** — deterministic outlier detection over any loaded
  conversation: daily-volume explosions, multi-day silence spikes, off-hours
  (00:00–06:00) bursts, one-sided days, and copy-paste floods. Every finding
  carries its counts, thresholds and sample message indices; anomalies are
  leads, never proof.
- **Evidence traceability** — `find_quotes` results carry `message_index`,
  `speaker` and `timestamp`; `list_messages` pages carry stable `index`
  fields, so any claim can be traced back to the exact record.
- **Audit trail** — every tool call and result is appended to
  `audit_log.jsonl` in the project folder (local only, gitignored): what ran,
  with what arguments, and whether it errored. Opt out with `PANDA_AUDIT=0`.
- **Quote provenance (anti-hallucination)** — in long sessions a model's
  default failure is "memory splicing": reconstructing a plausible-looking
  quote from scrollback instead of re-pulling it, then presenting it as
  verbatim with indexes and timestamps. After every turn, each quoted string
  in the reply is checked against every tool result, every message you
  pasted, and every already-verified quote from this session; anything
  untraceable prints a `[quote check]` warning naming the suspects, so you
  can re-pull them (or compare against the raw export file) before trusting
  them. Also enforced by instruction: a 0-match sweep proves a string is
  absent only — it never licenses replacement quotes. Opt out with
  `PANDA_QUOTE_CHECK=0`; quote-check events are recorded in the audit trail.
- **Uncertainty discipline** — the analyst's instructions require conclusions
  labelled confirmed / supported / uncertain / not established, a
  finding-first summary, and Limitations + Next steps on investigations.

## Deploy (Mistral-managed)

Push this repository to GitHub, then from the project directory:

```bash
uv run agents deploy
```

The Google Drive connector runs as the session user (on-behalf-of), so the
deployment is hardened by default. Chat with it by name:

```bash
uv run agents chat conversation-analyst
```

or in Vibe Code Web at the URL the deploy prints
(`https://chat.mistral.ai/managed-agents/conversation-analyst?...`).
