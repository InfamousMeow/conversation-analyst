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
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:a3e75b2b5571f30dd0450ada7fc56c17d8877c392ca5b909f054c9fcd357ea79 -->

Setup: create a key at openrouter.ai/keys. Open PANDA and choose **Settings →
Add OpenRouter key** to store it in Windows Credential Manager. If you already
use `openrouter_key.txt`, choose **Protect existing key**, then use **Remove
key file** after checking the stored copy. The app checks that the copies match
before deleting the file. Key files and explicit environment variables remain
supported. Choose a model ID from openrouter.ai/models and save it as
`openrouter_model.txt` in the app folder (one line, just the

<!-- /coderabbit-ai-generated:v1 -->
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:9604fc1d75d7588e97c99b2477bb5643918ec9f527e2d77beff243ff29aaa5ad -->

ID — both files survive re-downloads, unlike edits to the bat; no model file
means `openrouter/free` auto-picks one).

**Privacy:** The OpenRouter edition sends conversation text to its model provider.
The Ollama edition keeps conversation analysis on your machine. The optional
Research button sends the concept you enter to the search providers separately.

<!-- /coderabbit-ai-generated:v1 -->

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
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:3d02f12dea51c9c7b6c36e77a183df7db7c4c4aebe24a058637aae9b353bd2d2 -->

the local edition exposes **eight tools**: `load_conversation_path`,
`load_conversation_text`, `count_terms`, `find_quotes`, `list_messages`,
`activity_timeline`, `linguistic_markers`, and `flag_anomalies`.

<!-- /coderabbit-ai-generated:v1 --> The tools the digest replaced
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

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:1902f4abe4971a4760fa0b69d17d768cd15c8c9d2f30e344d22d3e8355f85254 -->

## Research and text documents

- **Research** in the GUI looks up a general concept (for example, `attachment anxiety`).
  PANDA reads journal abstracts indexed by [Europe PMC](https://europepmc.org/RestfulWebService)
  and health education summaries from [MedlinePlus](https://medlineplus.gov/about/developers/webservices/).
  It shows source links and paraphrases the excerpts that are relevant. Coverage varies by topic,
  and a journal abstract is only a summary of the paper.
- The search providers receive the concept you type when you submit the dialog.
  Keep names and private messages out of that field. The explanation uses a separate
  model session without conversation history or file tools.
- To make a document, ask PANDA to draft one in chat, then click **Save reply**
  and choose where to save its latest completed reply as a UTF-8 `.txt` file.
  **Save chat** still saves the conversation for later use in PANDA.

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:bc0fe649e8ee74eda55252b3ae88b8be20ce48af0e1e3955b2d365497fa61bd7 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:b8349910da9fef066600570701f31f75e97dad2b76f1f659c80e86f9cd57ec12 -->

## Evidence-first analysis

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:67cb15b49187bec7c03b28dd198eb4a8eafd55e12ee02497a85660031fc49f79 -->

Load a transcript, then ask a question in Chat. PANDA checks exact sentence IDs
and sends draft findings to a separate review session before publication.
The review checks scope, competing evidence, alternative explanations and
missing context. If the review cannot confirm a finding, PANDA withholds it.
Click an ID such as **M8.S2** to see the exact sentence and its surroundings.
An **S** reference points to a deterministic measurement.

Results distinguish **Directly stated**, **Observable**, **Inferred**,
**Alternative interpretation** and **Unknown**. Model verification is a second
judgment over a limited evidence selection and can still be wrong. Analysis
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:cb1dd08c7b679df888a7a80a94743fc64c07ab98ce12d38aad678fe5df9d3014 -->

and verification sessions have no file tools. PANDA asks permission before
sharing transcript excerpts with a remote model. Restoring a saved chat opens
its history locally; select the original files again to analyze them. Local
loading and the Thread explorer do not send passages to a model.

<!-- /coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:fef5d2aa56f247cc0176ff7f4e3c1d5c27005ae6724bbc38b124a83ea740a829 -->

- **Search conversation** ranks matching words, exact quoted phrases, participant
  names and a small vocabulary of related concepts. Open a result to see the
  original message. Matching user event notes are shown separately. Searches
  stay on this computer and respect a numbered file range when included.
- **Search saved research** ranks journal and educational excerpts in the active
  project's existing research history. It makes no web request and keeps those
  records separate from conversation evidence.
- The analysis workflow retrieves supporting passages, validates a draft, then
  searches for competing passages before a separate review. It checks for a stop
  request or a change of source before using results. Retrieval is limited to the
  active conversation and uses local ranking rules rather than embeddings.

- **Thread explorer** proposes a link to an earlier sentence or a new thread.

<!-- /coderabbit-ai-generated:v1 -->
  It combines local concept and wording matches with speaker, speech act,
  timing and possible co-reference cues. The heuristics are strongest in
  English. Filter to the selected thread or prompts without a clear linked
  response. Suggested links are hypotheses.
- **Intent & perspectives** analyses up to four utterances relevant to the
  passage or question you choose. It separates readings of the wording,
  possible motives, conversational functions and misunderstandings; sender,
  recipient, interaction and missing context are described separately.

<!-- /coderabbit-ai-generated:v1 -->

- **Data quality** reports missing or invalid timestamps, unidentified speakers,
  incomplete messages, possible duplicates and parser concerns. Matched clocks
  do not establish that all messages were exported.
- **Timeline** compares matched periods, weekday and weekend rates, monthly
  exposure, high activity, repeated text and long gaps. Initiations mean an
  observed message after at least six hours; response figures are intervals
  between adjacent dated messages by different speakers, not confirmed replies.
  Timezone offsets are normalised to UTC; mixed offset and local timestamps
  prevent timing comparisons. Partial calendar periods are marked.
- **Profiles** describes measured communication and phrase matches per speaker.
  It cannot infer personality or emotional investment from message counts.
- **Mark event** saves a date and a user annotation in the active project for
  the loaded dataset. Comparison windows are equal and exclude the event day.
  The annotation is not independently verified.
- **Consistency** compares dated statements from the same speaker. The model
  can flag a possible contradiction, change in recollection, additional
  information, ambiguity or a context-dependent difference. These are
  candidates for review; they do not establish dishonesty.
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:af7adbec0e5b8e44b1dc963ea53bb3c74d0902a8db994b08818256de214eab1b -->

- **Critical Review** opens from the analysis reply or the Analysis workspace
  for another look. The automatic review runs before each initial result,
  using a separate session and additional retrieved material. Both selections
  are bounded and may miss material.

<!-- /coderabbit-ai-generated:v1 -->
- **Use as background** in Research adds selected excerpts to a new analysis
  session. Those **R** references provide general context and cannot count as
  evidence about a participant. In OpenRouter mode, retrieved passages and
  research excerpts used in an analysis are sent to the configured model.

Run `uv run --locked python test_evidence.py` for deterministic checks against
synthetic conversations. To compare models, configure a provider in Settings
and run:

```text
uv run --locked python panda_evaluate.py --model YOUR_MODEL_ID --out model-score.json
```

The comparison runner sends synthetic examples only, may make billed requests
to the configured provider, and records per-case pass and validation results.
The benchmark is a smoke test for contradictions, context and insufficient
evidence. Scores do not establish general analytical accuracy.

## PANDA's research desk

<!-- /coderabbit-ai-generated:v1 -->

Start the desktop app with your usual launcher. The sidebar switches between
**Chat**, **Research**, **Documents**, **Analysis**, **Projects** and **Settings**.

- In Chat, choose or drop one conversation file, or paste a transcript. The
  upload indicator shows the supported formats. A PDF needs selectable text.
  The filename, counts and dates appear after the existing file tool has loaded it.
- The dashboard separates observations from interpretations. Expand a section
  with its heading. Expand a quoted item, then select the quote to locate it in
  the active dataset. Use **Analysis panel** to open or close the right column.
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:1c11edf8fb611afa280627f1929e672c0f1854c035bd3e9f50282e89b5f9af30 -->

- A chat tab has its own conversation, dataset and model session. **Save chat**
  asks for a password and saves an encrypted local `.panda` file. Keep the
  password: PANDA cannot recover it. Chat filenames remain visible. Open saved
  chats from **Projects**, then reload the original dataset for evidence tools.
  Existing JSON sessions remain readable and are listed separately; they are not
  encrypted automatically. Projects can also export a selected chat to readable
  JSON or delete the selected saved file. Exports and backups remain readable.

<!-- /coderabbit-ai-generated:v1 -->
- **Research** shows sourced excerpts and keeps its model session separate from
  the active conversation. Submitted concepts go to Europe PMC and MedlinePlus.
- **Documents** lists TXT exports made in the active project. **Save reply**
  exports the latest completed reply to your chosen folder.
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:45df6b56dc3cb9556d49405e57aab0a5d0370c5509336ee2e4bad4b7b4280686 -->

- **Projects** keep saved chats, research records and export lists separate.
  Choose **Protect project records** to encrypt project names, research history,
  event markers and document paths with a vault password. Remember this password:
  PANDA cannot recover it. The app asks for it at startup once protection is
  enabled. Existing readable records are copied into the vault and kept until
  you choose **Remove old records** after checking the vault. That action refuses
  to remove records changed since the copy. The original `sessions/` folder
  remains available in **Personal desk**; chats use their own passwords.

<!-- /coderabbit-ai-generated:v1 -->
- **Settings** saves provider and model choices for the next launch, switches
  themes, controls display redaction and opens local logs. **Privacy & data**
  is also available in the sidebar.

The Windows app loads the bundled Fredoka and Nunito fonts for its own use.
On other systems, install the fonts from `panda_fonts/` for the same typography.
The font licenses are included in that folder.

## The window (jan_gui.py)

<!-- /coderabbit-ai-generated:v1 -->

<!-- /coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:959cb4956f7546bcecbe5999f23cbd6b1cc78129547482d7689ae769a30d42e0 -->

The conversation appears in the centre of the window. The reading panel on
the right shows the analyst's overall interpretation, observations, possible
interpretations and other explanations. Click an interpretation to reveal its
quoted wording; right-click a card to copy its text. Use **Show activity** to
expand tool calls and progress messages. Errors and the current progress remain
visible while activity is collapsed.

The red panda below the cards changes pose as the analyst works, with a text
label describing its status. Its PNG fits inside a 200-pixel display box.

<!-- /coderabbit-ai-generated:v1 --> While the analyst runs its tools a
progress line under the panda names the current step, and a **Stop** button
next to Send halts the running turn — everything already found stays in
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:d6a30529a0dd7baf5dc8f43b7116e63fbc992d326ccd8c956642424bd5b14ff5 -->

memory and you can redirect it or say "continue". Below 1,050 px wide the
right column collapses by default. Use **Analysis panel** to reopen it.

<!-- /coderabbit-ai-generated:v1 --> Want a different panda? Drop your own PNGs next to the app (or in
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
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:7688cdaeffa045c4b50fe912f3795c1420d3c7b0bb6b9e921e790bd75929cf4c -->

text you would not upload in the local Ollama edition. New audit and stream
diagnostic entries contain operational metadata rather than message text. Old
audit logs may still contain sensitive text. Project records, TXT/JSON exports,
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:09cb9eb8a24a9a16631b3d63283435dd7f890dba3d22dda72a52adb474cc0913 -->

legacy JSON sessions, terminal sessions and an existing `openrouter_key.txt`
are not encrypted. The Windows Credential Manager option protects the key under
your Windows account; removing the old file is a separate action. Set
`PANDA_REDACT=1` to enable display redaction with no term list

<!-- /coderabbit-ai-generated:v1 -->
(auto-masking only).

<!-- /coderabbit-ai-generated:v1 -->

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
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:ddb5e8031e127fffb76607c83bd1f16d4ba0c9e4729fcb8d16ae71488ab76b55 -->

- **Audit trail** — local `audit_log.jsonl` records fixed event types, tool
  names, error flags and check counts. New entries omit arguments, text and turn
  IDs. Existing entries are not removed. Opt out with `PANDA_AUDIT=0`.

<!-- /coderabbit-ai-generated:v1 -->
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
