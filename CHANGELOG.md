# Changelog — conversation-analyst (PANDA)

Every upgrade to the agent gets an entry here, newest first. PANDA stands for
**P**rompt **ANd** **A**nswer (p-and-a) — the local edition of the
conversation analyst, with the red panda as its mascot.

## 2026-12-07 — the verified-analysis packet finally knows about feelings (long-file support)

- **The gap:** with a conversation loaded, every chat question runs through the
  evidence-linked analysis pipeline, whose agent sees only the packet — a
  bounded sample of messages plus volume/timing statistics, with tool calls
  switched off by design so every finding is verifiable. On multi-megabyte
  exports (the Instagram `message_N.html` files) that meant questions like
  "sentiment timeline per speaker per week" correctly answered *"the packet
  contains no sentiment scores"* — technically honest, completely useless.
- **Fix:** the packet now carries **whole-corpus computed NLP statistics**, so
  the answer to very long files is *compute locally, don't stuff*: VADER
  per-speaker sentiment means with positive/negative band counts, monthly mean
  compound scores (last twelve months), the largest month-over-month mood
  swing, the most negative and most positive messages (with dates, compound
  scores and source row numbers matching the Thread Explorer numbering),
  textstat readability per speaker, and forensic statement-marker rates per
  speaker with the not-a-deception-test frame attached. Every line is
  deterministic, computed over **all** eligible messages — no sampling, no
  context limit — and the validator accepts them as observable findings,
  so PANDA can now anchor measured mood claims on real computation instead of
  refusing, or worse, guessing. Missing or broken optional engines are skipped;
  the packet stays valid.
- **The debug log finally explains dead turns:** "View debug log" used to
  record only successful streaming lengths, so opening it to find out why a
  turn died showed nothing. It now logs the full turn lifecycle — fixed event
  names and lengths only, never content or IDs: `TURN_DONE` (reply length),
  `TURN_ERROR`, `TURN_TIMEOUT`, `RATE_LIMIT_WAIT`, `STOP`,
  `EVIDENCE_REJECTED`, `EVIDENCE_FALLBACK`. One file per launch, capped at
  1 MB, gitignored.
- **One packet per context, not three:** her live test caught the real cause of
  the "draft format was invalid… then stops thinking" pattern: every repair
  attempt reused one hidden draft session, so the packet prompt was stacked
  into the same history once per attempt — three copies by the third draft.
  On multi-megabyte exports that overran the context window, the harness
  compacted, clipped the packet out of the model's view
  (`compaction_inputs_reduced`), and the turn died mid-draft. Each draft and
  review call now gets a fresh session — every prompt already carries the full
  packet, so input size stays flat no matter how many repair rounds run. And a
  turn that compaction kills anyway now falls back to tool-mode analysis
  instead of dead-ending.
- **Per-speaker mood curves, not just combined ones:** her live test showed the
  packet carried combined monthly means and whole-dataset per-speaker means but
  not the cross-tabulation, so "sentiment timeline per speaker per week"
  correctly answered *insufficient*. The packet now also computes, for the most
  active speakers: VADER monthly mean compound per speaker (last twelve months)
  with each speaker's largest month-over-month swing, and VADER weekly mean
  compound per speaker (last twenty-six weeks, labelled by the week's starting
  date) with each speaker's largest week-over-week swing — all deterministic,
  computed over every eligible message, citable as observable statistics.
- **Built for the model you actually run:** the validator no longer rejects a
  whole analysis over prose quirks. Interpretation fields now have stray
  digits, quotes and brackets stripped and over-long text trimmed instead of
  failing validation (counts-as-words and personal-label rules still stand),
  the workflow requests a corrected draft up to three times, and if every
  draft is still rejected the chat falls back to normal tool-mode analysis
  instead of dead-ending with an error — the rejection is also recorded in the
  audit trail (`evidence_rejected`).

## 2026-12-07 — the tamper-evident audit trail, forensic statement markers, readability

- **Computational audit trail (hash chain).** `audit_log.jsonl` is no longer an
  editable list: every record now carries `seq`, `prev_hash`, and its own
  SHA-256 over the canonical record, so editing or deleting any past line
  breaks every hash after it. `/verifyaudit` (CLI and GUI, plus
  `verify_audit_log()`) recomputes the whole chain and names the exact record
  where tampering happened; the verdict prints at startup. Execution-point
  coverage grew from 5 to 13 event types: turn start/completed/failed/stopped,
  tool calls and results, quote/tone checks, session new/save/load, startup,
  and audit verifications themselves. Still strictly metadata-only — a tool
  result is recorded as its SHA-256 fingerprint and byte length, never its
  content, so the log proves integrity without ever storing a word of the
  conversations. Legacy pre-chain records are preserved verbatim and counted,
  not discarded. `PANDA_AUDIT=0`/`JAN_AUDIT=0` switches it off. Tests pin the
  three tamper modes: edited content, deleted middle record, legacy mixing.
- **`statement_markers`** — forensic statement analysis, the transparent kind.
  Counts CBCA (Criteria-Based Content Analysis) and Reality Monitoring
  criteria with plain regex: contextual embeddings (time/place anchors),
  reproduction of speech, attribution of others' intent, spontaneous
  corrections, memory doubt, self-deprecation, pardoning language, subjective
  experience, perceptual/spatial/temporal detail, affect, and verifiable
  specifics — each with hits, rates per 1000 words, a per-speaker comparison
  table, and the example passages behind every count. The honesty frame ships
  inside the tool result itself: CBCA is decision support (~70% meta-analytic
  accuracy, Amado et al. 2016; built for child-witness interviews), Reality
  Monitoring maps memory detail, neither is a deception test, SCAN is excluded
  entirely for lack of empirical support. PANDA maps structure; PANDA does not
  guess intent.
- **`readability`** — textstat (offline, deterministic) per speaker: Flesch
  Reading Ease, Flesch-Kincaid grade, polysyllable load per 1000 words, with
  the caveat built in: normed on prose, not chat — compare speakers or periods
  against each other, never against school grades.
- Toolset now 15; instructions item 3 and the skills guide updated, including
  the `/verifyaudit` entry and the never-a-verdict framing rule.

## 2026-12-07 — stylometry and regex: writing-hand fingerprints and structural pattern scans

- **`stylometry`** — per-speaker writing-hand fingerprint (computed, offline, pure
  Python, no new dependencies): vocabulary richness (TTR, root TTR, hapax ratio),
  average word/sentence length, sentence-length variance, punctuation habits per
  1000 words (exclaims, questions, ellipses, ALL-CAPS, emojis), each speaker's
  most distinctive function words (z-scored), and **Burrows's Delta** — the
  classic authorship-distance measure — between every speaker pair (lower = more
  similar hands). Built for questions like "do these read like the same person"
  and "where does the register change". Delta is a distance, not a verdict: the
  skills doc instructs 'similar hands', never 'same author'.
- **`regex_scan`** — Python regular-expression scan over messages: total hits,
  per-speaker counts, example messages with traceable indexes; speaker and date
  filters; invalid patterns fail with a clear message. Covers everything the
  word counters cannot express: ALL-CAPS runs, "sooooo" stretching, links,
  phone numbers, timestamps.
- Local toolset is now 13 tools; instructions and skills.md updated.
- Tests: two deliberately different fictional hands (Winslow/Marchall) with
  asserted habit separations, Delta symmetry and determinism; regex per-speaker
  and date-filter assertions; invalid-regex error.
- (Prosodic analysis via Praat/Parselmouth was evaluated and **deliberately not
  shipped** at the owner's request: it applies to audio files, not text exports.)

## 2026-12-07 — measured-signal NLP: VADER mood curves, spaCy register, Empath categories (the free LIWC-style set)

- **Three new deterministic tools, all fully offline, all computed — never model-guessed:**
  - `sentiment_timeline` — VADER (built for social-media text) scores every message
    from -1 to +1: per-speaker mood averages, per-day curves, the biggest daily
    swing, and the five most positive/negative messages with traceable indexes.
  - `linguistic_profile` — spaCy grammar-level register per speaker: sentence
    lengths, first/second/third-person pronoun counts (per 1000 words), and the
    named people/places each speaker pulls into their story (top 10, with counts).
  - `emotion_categories` — Empath's 194-category lexicon per speaker, reported per
    1000 words: love, anger, fear, sadness, power, family… The free, offline,
    license-clean LIWC substitute (LIWC itself is commercial software and cannot
    be bundled).
- **Setup:** VADER, spaCy and Empath install themselves via `uv sync` on the next
  launch. One one-time extra step unlocks the grammar engine:
  `uv run python -m spacy download en_core_web_sm` (~12MB). Missing engines fail
  with that exact instruction instead of crashing a turn.
- New module `panda_nlp.py` (lazy, cached, deterministic engines); tools wired into
  the local toolset and the instructions so PANDA reaches for them on mood/tone/
  register questions instead of guessing. Tests cover scores, categories, graceful
  missing-engine errors, and the determinism guarantee (same input, same number).

## 2026-12-05 — Instagram exports read properly: message_N.html support

- **The gap:** Instagram's "Download your information" message files
  (`message_1.html`, `message_2.html`, …) are not a chat log in HTML clothing —
  the whole conversation is one JSON blob inside `<script type="application/json">`,
  with millisecond timestamps, share/media/unsent entries, and Instagram's
  signature double-encoded text ('cafÃ©' for 'café'). The generic HTML path
  stripped the tags and fed raw JSON to the line-guesser: one giant "unknown"
  message, no speakers, no timeline.
- **Fix:** real Instagram files are detected and parsed directly — speakers,
  datetimes, mojibake repaired per-run (so messages mixing real emoji with
  broken accents still come out right), share links kept as `[shared content]`
  with their text, unsent/media/call entries kept in the timeline as
  placeholders instead of vanishing. Ordinary HTML logs fall through to the
  old generic path untouched. Format reports as `instagram_html`.
- Regression test with a faithful `message_1.html` fixture (mojibake, share,
  unsent, media) added to `test_tools.py`.
## 2026-12-05 — the reasoning-model fix: sessions stop dying after the first tool call

- **The bug:** on OpenRouter reasoning models (e.g. `radixark/daisyrose-27b`, the
  replacement for the 429-prone free ERNIE), the turn *after* the first tool
  call failed permanently with "OpenAI Chat Completions cannot replay assistant
  content after a tool call" — and auto-recovery could never fix it, because the
  poisoned message sits in the replayed history and every retry dies on it
  again. Reasoning models legally interleave thinking text around their tool
  calls; the completion harness's replay guard is stricter than the OpenAI wire
  format (which happily accepts content + tool_calls on one assistant message).
- **Fix 1, tolerant replay:** for every server except `api.openai.com`, the
  guard is relaxed, so thinking-around-tools history replays instead of
  killing the session.
- **Fix 2, `PANDA_REASONING`:** new setting (e.g. `set PANDA_REASONING=low`)
  dials down models that ship with extended thinking ON at maximum effort —
  which buries whole replies in an invisible thinking channel (the blank
  PANDA replies) and bills the hidden tokens. `start-gui-openrouter.bat` now
  sets `low` by default.
- Regression tests for both added to `test_jan.py`.

## 2026-12-04 — the panda on the panel, fixed to size; art pass two

- **Display fix (the bug behind "the panda is so big" and "resting is just a
  face"):** the skin PNGs are 400x400 but the panel canvas is 180x130, and the
  GUI drew them full-size — so the panel showed a centre-crop of a giant
  panda. Every loaded panda image (skin art or user-dropped files) is now
  fitted to a 112px display box, smooth-resized via PIL when available and
  integer-subsampled otherwise.
- **Art pass two, from the owner's DMC palette reference** (976 golden brown
  coat, 434 light brown, 3024 cream, 3857 rosewood blush, 938 coffee brown
  outline): big white eye circles with big dark pupils behind the glasses,
  a dark red-panda eye-patch marking (tear streak) behind the eyes, tails
  redrawn as ONE connected striped limb (spine + outline pass + rings, and
  every tail path now starts inside the body), and the resting pose rebuilt —
  a separate head circle with attached ears resting on the curled body, tail
  wrapped across the front, so head, body and tail each keep their outline.

## 2026-12-04 — the amber skin, actually delivered (v2)

- The v2 rewrite of the owner's hand-drawn panda was pushed 16 minutes *after*
  PR #6 was merged, so it never reached main — every ZIP since then shipped the
  first-attempt render (no glasses, no brow circles, oval blush). This branch
  delivers that v2 commit onto current main, plus two visibility fixes found
  while verifying it against the owner's spec: the white eyebrow circles are
  now eye-sized and the cheek blush is a true archimedean spiral in a deeper
  rose, so the swirl reads at sprite size instead of aliasing into a plain oval.

## 2026-12-04 — quote check: live-session regression pinned

- The owner's real session hit the exact false positive the span fix (PR #3)
  removed: `uses "you" at 36.91 per 1,000 words ... "Mayhaps"` — the old regex
  matched from the closing quote of the short quoted word `"you"` to the
  opening quote of `"Mayhaps"` and flagged the sentence's linguistic_markers
  statistics as a memory-spliced quote. test_jan.py now carries that exact
  sentence as a regression test; the current anchored regex extracts only the
  real quote. No behaviour change — this pins the fix so it cannot regress.

## 2026-12-04 — voice: warm surface, FINDING first

- **The Voice block now names the register instead of banning one.** The old
  line asked for "kindly, but without softening" — two pulls that fight, and
  warmth won the space, which is why the FINDING got buried in cushioning
  prose. It now asks for a sharp friend who has read the logs: warm on the
  surface, ruthless on the evidence. Greeting, sign-off, emoji and `:3` are
  explicitly allowed when they fit, with one exception — never inside a
  FINDING line or inside a quoted message, so decoration can neither bury the
  finding nor land inside a quote and trip the provenance guard.
- **FINDING first.** Every reply opens with one line: the plainest claim the
  evidence supports. Then the evidence. Short declaratives, one claim per
  sentence, no "it's worth noting" / "it seems" / "perhaps".
- **Softeners banned by name:** kindly, gently, I hear you, that sounds,
  understandably, it makes sense that, fair enough, no judgement, take care,
  hope this helps. When the user's read is wrong: "that read is not supported
  by the data", then the counter-evidence on the next line, no cushioning
  sentence first. "Never cruel, never moralising" stays — bluntness is about
  evidence, not contempt.
- **New `[tone check]` guard:** after every reply, scans for those softeners
  and prints the ones that survived — next to the quote check, audited as
  `tone_check` in `audit_log.jsonl`, disabled with `PANDA_TONE_CHECK=0`. It
  reports drift; it never rewrites the reply that was already printed. Same
  shape as the quote guard, which is the point: a prompt is a promise, a
  check is evidence.
- **`JAN_ASSISTANT.md` gets the same swap,** so the paste-in Jan edition
  can't drift back to the old wording.
- **Tests:** `test_jan.py` covers a clean reply, each softener, dedupe of
  repeats, the `PANDA_*` / `JAN_*` switches, the warning text, and that the
  tone guard and the quote guard stay independent on the same text.
- **Not yet wired in the GUI:** `jan_gui.py` calls the quote check directly,
  so the `[tone check]` warning prints in the CLI only until the same three
  lines go into the GUI's `Completed` branch.

## 2026-12-04 — markdown in the chat panel

- **PANDA's replies now render instead of showing raw markup:** headings come
  through as bold larger text, `**bold**`, `*italic*` and `` `code` `` are
  styled, `-` bullets become proper indented dots, `>` quotes are indented
  italics, `---` rules draw a divider, and the stats tables line up in aligned
  columns (monospace, separator rows dropped). During streaming the text shows
  plain for speed and snaps to the formatted version the moment the reply
  finishes. Saved chats and the reading-panel cards still keep the exact raw
  text — only the display changed. Inline underscores inside words
  (`message_index`) are never mistaken for italics.

## 2026-12-04 — quote-check false positives fixed

- **The `[quote check]` warning now only flags real quoted strings:** the span
  regex treated every quote mark as a potential opening quote, so prose sitting
  *between* two genuine quotes (counts like `5 (Amber 2, B 3),`, timeline
  arrows like `(1:20) → Amber:`) got flagged as untraceable fragments. Real
  splicing alarms still fire exactly as before — in a live long-session audit
  the guard correctly caught 62 fabricated quotes — but the noise that made the
  warning easy to ignore is gone.

## 2026-12-04 — the amber skin (the owner's own panda)

- **Your hand-drawn red panda designs are now the mascot:** the six drawings
  from the sketch page (sitting with paws on the belly, curled resting ball,
  listening, thinking, working, hunched reading) were redrawn in colour in the
  rust / cream / chocolate palette — big round eyes with glints, pointed ears
  with chocolate inner detail, oval nose, slightly open mouth, striped tail —
  and live in `panda_skins/amber/` (one PNG per pose plus a `preview.png`
  contact sheet and the `generate.py` renderer so the colours can be tweaked).
- **Skins are now one word to switch:** `panda_skin.txt` next to `jan_gui.py`
  names the active skin (starts as `amber`); `none` returns to the drawn art.
  `PANDA_SKIN` environment variable overrides it. Files you drop into `panda/`
  yourself still win over everything, and the drawn art stays as the fallback
  if a skin PNG is missing.

## 2026-12-03 — the PANDA release

- **Quote provenance (anti-hallucination guard):** ends "memory splicing" — the
  failure where a long session reconstructs plausible-looking quotes from
  scrollback and presents them as verbatim. After every turn, each quoted string
  must trace to a tool result, a pasted message, or an already-verified quote;
  anything else prints a `[quote check]` warning naming the suspects. Opt out
  with `PANDA_QUOTE_CHECK=0`. Works in CLI and GUI; quote-check events are
  audited; anti-splicing rules added to the agent's instructions.
- **Right-click copy on the reading panel:** card lines and quotes are plain
  labels, so right-click any line, quote or card for *Copy this text / this
  card / all three cards* — taken from exactly what is displayed (already
  redacted). The panda flashes "copied to clipboard :3".
- **Red panda redesign:** one pose per situation — Resting (curled ball) while
  connecting, Listening, Thinking (paw under chin, thought dots), Working
  (clipboard + progress line naming the current tool step), Oops (head tilt,
  flopped ear, friendly "?"), Success (brief bounce), Reading (holds your
  file). Status is never carried by the drawing alone: every pose pairs with a
  text label. A **Stop** button next to Send interrupts the running turn,
  keeps everything found, and skips auto-recovery. Below 900 px the panda
  collapses into its status label so the chat keeps the room.
- **Chibi art restyle** (per reference art): oversized round head, big shiny
  eyes with glints, tiny nose, pink blush, dark-tipped ears (perked / twitch /
  flopped variants), cream cheeks and muzzle, cream-and-dark striped tail
  curled around the feet. Ear and resting-ball fixes from review.
- **The program is now called PANDA:** window title, banners, greeting, speaker
  tags, bat files and README. Settings moved to `PANDA_*` environment names —
  the older `JAN_*` spellings still work, so nothing breaks.
- **Old panda art preserved:** `panda_skins/` keeps the previous art style as a
  ready-to-use PNG skin set (`classic`) next to the current one (`chibi`) —
  see `panda_skins/README.md`.
- **Fix — OpenRouter sign-in (401 "Missing Authentication header"):** the
  completion provider was still reading the old `JAN_API_KEY` name only, so the
  renamed `PANDA_API_KEY` was ignored and cloud requests went out with no real
  key. The provider now resolves `PANDA_API_KEY` (old spelling still honoured),
  and a remote server without a key fails fast at startup with instructions
  instead of a cryptic 401 mid-conversation.

## 2026-12-02 — forensics, file formats and speed

- **PDF support:** `.pdf` exports load via their text layer (encrypted and
  scanned PDFs get clear errors).
- **PDF page-footer filter:** "Discord export Page N (of M)" footers no longer
  parsed as messages or speaker names.
- **TSV Discord-export support:** tab-separated exports (with header or the
  standard headerless column order) route through the CSV column mapper —
  previously message text was misread as speaker names.
- **Forensic upgrade:** new `flag_anomalies` tool (volume explosions, silence
  spikes, off-hours bursts, one-sided days, copy-paste floods);
  `find_quotes`/`list_messages` carry message indexes; local audit trail
  (`audit_log.jsonl`, `PANDA_AUDIT=0` to opt out); confirmed/supported/uncertain
  confidence vocabulary; finding-first summaries with Limitations + Next steps.
- **Display redaction:** `redact_terms.txt` (or `PANDA_REDACT=1`) masks listed
  terms as A/B/C everywhere the window paints text — for safe screenshots.
- **Rate limits handled:** per-minute 429s auto-wait and retry (announced
  in-chat); daily free-model budget 429s fail fast with the real options.
- **Window fit + scroll:** the window fits the screen (display scaling no
  longer cuts the reading panel off) and the cards scroll.
- **Voice rules:** plain-language explanations like a friend, rigour kept in
  the counts and quotes; replies stay in the user's language.
- **Speed:** warm-up turn at startup pays the prompt prefill behind the
  connecting panda; reply cap 1500 → 900 tokens; lean 7-tool set; load-time
  digest computed in Python (no round trips); context back to 16384.
- **Streaming avalanche fix (take two):** the live reply block is deleted by
  tag, stale duplicate deltas ignored, ticker lines never interrupt a
  streaming reply.
- **Model setup:** uncensored variant built properly from `Modelfile.uncensored`
  (`USE_UNCENSORED=1`); OpenRouter cloud edition (`start-gui-openrouter.bat`);
  model choice survives re-downloads via `openrouter_model.txt`.

## 2026-12-01 — stability and setup

- GUI startup crash fixes; headless GUI smoke test (`test_gui.py`) so widget
  crashes are caught without a display.
- Turn watchdog raised to 1200s for the Ollama bats (deep analysis runs long on
  CPU); context restored to 16384.
- `.env` removed from the repo and ignored; user-local files (theme, sessions)
  ignored instead of tracked.
