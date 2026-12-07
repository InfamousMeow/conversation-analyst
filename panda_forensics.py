"""Forensic statement analysis for PANDA: transparent, regex-level linguistic
markers mapped to established behavioural-science frameworks.

The golden rule this module serves: PANDA never guesses intent. It counts
linguistic markers that peer-reviewed statement-analysis research has mapped,
reports the counts with the actual example passages, and lets the human read
them. Every number is reproducible: same messages in, same counts out.

THE FRAMEWORKS
--------------
- CBCA (Criteria-Based Content Analysis) — the content-criteria checklist from
  Statement Validity Analysis, developed for evaluating child-witness
  interview records (Trankell; the Undeutsch hypothesis; Steller & Koehnken
  1989). Amado, Blanco & Perea (2016, meta-analysis of 49 studies) puts CBCA
  total scores around 70% accuracy at separating truthful from fabricated
  statements. Decision support — decidedly NOT a lie detector.
- Reality Monitoring (Johnson & Raye 1981; applied to statements by Vrij and
  colleagues) — memories built from real experience carry more perceptual,
  spatial, temporal and affective detail than imagined or rehearsed ones.

WHAT THIS IS NOT
----------------
- Not a deception test. A high "contextual embeddings" rate means richly
  situated narration, nothing more. Rates are for comparison — between
  speakers, or across time within one speaker — never as verdicts.
- Several CBCA criteria (unstructured production, unusual details,
  superfluous details, accurately misunderstood details) need human judgement
  of content, not pattern counting; they are deliberately absent rather than
  faked with a regex.
- SCAN (Scientific Content Analysis) is deliberately NOT implemented: it has
  no peer-reviewed empirical support and is rejected across the research
  literature. If anyone offers PANDA "SCAN analysis", the answer is no.

Every pattern below is plain regex, readable in this file. Nothing is
model-generated, nothing is black-box, nothing leaves the machine.
"""

from __future__ import annotations

import re

READING_FRAME = (
    "How to read these numbers honestly: CBCA and Reality Monitoring are "
    "decision-support frameworks, not deception tests. CBCA was developed for "
    "child-witness interview records; its meta-analytic accuracy is about 70% "
    "(Amado et al. 2016) — better than chance, useless as a lie detector. "
    "Reality Monitoring maps how detailed real memories tend to be, not what "
    "anyone intended. Compare rates BETWEEN speakers or ACROSS time within one "
    "speaker, then read the example passages yourself. PANDA maps structure; "
    "PANDA does not guess intent, and neither do these counts. Several CBCA "
    "criteria need human judgement of content (unstructured production, "
    "unusual/superfluous details) and are deliberately not faked here; SCAN is "
    "excluded entirely for lack of empirical support."
)

MARKERS = (
    {
        "criterion": "contextual_embeddings",
        "framework": "CBCA 3",
        "note": "Time and place anchors — events situated in when/where.",
        "patterns": (
            r"\b\d{1,2}:\d{2}\s*(am|pm)\b",
            r"\b\d{1,2}\s*o'?clock\b",
            r"\b\d{1,2}\s*(am|pm)\b",
            r"\b(yesterday|today|tonight|tomorrow|last night|this morning|this afternoon|this evening|last week|last month|next day|the other day)\b",
            r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b",
            r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\b",
            r"\b(at|in|to|near|outside|inside|behind|in front of) (the|my|your|his|her|their|a|an) [a-z]+",
        ),
    },
    {
        "criterion": "reproduction_of_speech",
        "framework": "CBCA 5",
        "note": "Quoted speech or speech verbs — reproducing what was said.",
        "patterns": (
            r"\"[^\"]{3,}\"",
            r"“[^”]{3,}”",
            r"\b(said|says|told me|told him|told her|told them|asked me|asked him|asked her|replied|answered)\b",
            r"\b(was like|went like|goes like)\b",
        ),
    },
    {
        "criterion": "attribution_of_intent",
        "framework": "CBCA 13",
        "note": "Claims about another person's thoughts or plans — read the examples; this is also where confabulation lives.",
        "patterns": (
            r"\b(he|she|they|it) (thought|thinks|knew|knows|wanted|wants|planned|planning|intended|hoped|hopes|was afraid|is afraid|felt|feels|tried to make)\b",
            r"\b(you|u) (thought|knew|wanted|planned|intended|hoped|did (it|that) on purpose|meant to)\b",
        ),
    },
    {
        "criterion": "spontaneous_corrections",
        "framework": "CBCA 8",
        "note": "Self-corrections made on the spot, mid-account.",
        "patterns": (
            r"\b(i mean|i meant|or rather|scratch that|correction:|sorry,? i meant|actually,? no|no wait|wait,? no)\b",
            r"\bwait,?\s",
        ),
    },
    {
        "criterion": "memory_doubt",
        "framework": "CBCA 9",
        "note": "Admitting not remembering / uncertainty about own perception — honest uncertainty, not evasion.",
        "patterns": (
            r"\b(i don'?t remember|do not remember|can'?t remember|cannot remember|i forget|i forgot)\b",
            r"\b(not sure|no idea|can'?t recall|cannot recall)\b",
            r"\bi think it was\b",
            r"\bmaybe it was\b",
            r"\bi might be wrong\b",
        ),
    },
    {
        "criterion": "self_deprecation",
        "framework": "CBCA 10",
        "note": "Admitting own mistakes or failures during the events.",
        "patterns": (
            r"\bi (panicked|froze|did nothing|did nothing wrong to stop it|messed up|was too scared|was too afraid|didn'?t know what to do|should have|shouldn'?t have|felt so stupid|was stupid)\b",
            r"\bmy fault\b",
        ),
    },
    {
        "criterion": "pardoning_language",
        "framework": "CBCA 14",
        "note": "Excusing the other person's actions — pardoning the perpetrator.",
        "patterns": (
            r"\b(he|she|they) (didn'?t mean|did not mean|couldn'?t help|could not help)\b",
            r"\bit wasn'?t (his|her|their) fault\b",
            r"\b(he|she|they) (couldn'?t|can'?t) help it\b",
        ),
    },
    {
        "criterion": "subjective_experience",
        "framework": "CBCA 12",
        "note": "Naming own feelings and internal reactions during the events.",
        "patterns": (
            r"\bi felt\b",
            r"\bi was (scared|afraid|angry|furious|happy|sad|ashamed|embarrassed|exhausted|numb|terrified|devastated|confused|hurt|lonely)\b",
            r"\bit hurt\b",
            r"\bi couldn'?t (breathe|sleep|stop (crying|thinking))\b",
        ),
    },
    {
        "criterion": "perceptual_details",
        "framework": "Reality Monitoring",
        "note": "Sensory detail: seeing, hearing, smell, taste, colours, sounds — real memories carry more of it.",
        "patterns": (
            r"\bi (saw|watched|heard|listened to|smelled|smelt|tasted|felt the)\b",
            r"\bit (smelled|smelt|tasted|sounded|looked) like\b",
            r"\b(red|orange|yellow|green|blue|purple|pink|brown|black|white|grey|gray) (shirt|car|door|wall|light|house|room|jacket|hair|eyes)\b",
            r"\b(screamed|shouting|laughing|bang|crash|whisper|loud noise|quiet)\b",
        ),
    },
    {
        "criterion": "spatial_details",
        "framework": "Reality Monitoring",
        "note": "Spatial relations and arrangement.",
        "patterns": (
            r"\b(left|right|above|below|next to|in front of|behind|beside|across from|on top of|underneath|at the end of)\b",
            r"\b(my|his|her|their|the) (room|bed|kitchen|car|bathroom|garden|table)\b",
        ),
    },
    {
        "criterion": "temporal_order",
        "framework": "Reality Monitoring",
        "note": "Sequence words — events ordered in time.",
        "patterns": (
            r"\b(then|after that|before that|afterwards|while|during|finally|first of all|later that|earlier that|the next (day|morning))\b",
        ),
    },
    {
        "criterion": "affect",
        "framework": "Reality Monitoring",
        "note": "Emotion words (overlaps CBCA 12) — affective detail.",
        "patterns": (
            r"\b(happy|sad|angry|scared|afraid|excited|nervous|anxious|guilty|ashamed|proud|lonely|jealous|hurt|heartbroken|grieving|relieved)\b",
        ),
    },
    {
        "criterion": "verifiable_details",
        "framework": "CBCA 3 / investigative",
        "note": "Numbers, times, dates — checkable specifics someone can confirm or contradict.",
        "patterns": (
            r"\b\d+\b",
        ),
    },
)

_COMPILED = tuple(
    {**marker, "regexes": tuple(re.compile(pattern, re.IGNORECASE) for pattern in marker["patterns"])}
    for marker in MARKERS
)

_EXCERPT_LIMIT = 160
_EXAMPLES_PER_MARKER = 3
_HITS_SHOWN = 3


def marker_hits(messages: list[dict], per_speaker_breakdown: bool = True) -> dict:
    """Count every marker hit across messages.

    `messages` is the standard list of {"speaker", "text", ...} dicts used by
    main.py. Returns one block per criterion (hits, rate per 1000 words, and
    example passages with their message indexes so every number is traceable),
    plus an optional per-speaker rate table for side-by-side comparison.
    """
    total_words = sum(len(str(message.get("text", "")).split()) for message in messages)
    results: dict[str, dict] = {}
    speaker_words: dict[str, int] = {}
    speaker_hits: dict[str, dict[str, int]] = {}
    for message in messages:
        speaker = str(message.get("speaker", "?"))
        speaker_words[speaker] = speaker_words.get(speaker, 0) + len(str(message.get("text", "")).split())
        speaker_hits.setdefault(speaker, {marker["criterion"]: 0 for marker in _COMPILED})
    for compiled in _COMPILED:
        count = 0
        examples: list[dict] = []
        for index, message in enumerate(messages):
            text = str(message.get("text", ""))
            speaker = str(message.get("speaker", "?"))
            hits: list[str] = []
            for regex in compiled["regexes"]:
                hits.extend(match.group(0) for match in regex.finditer(text))
            if not hits:
                continue
            count += len(hits)
            speaker_hits[speaker][compiled["criterion"]] += len(hits)
            if len(examples) < _EXAMPLES_PER_MARKER:
                examples.append({
                    "message_index": index,
                    "speaker": speaker,
                    "hits": [hit[:40] for hit in hits[:_HITS_SHOWN]],
                    "excerpt": text[:_EXCERPT_LIMIT],
                })
        results[compiled["criterion"]] = {
            "framework": compiled["framework"],
            "note": compiled["note"],
            "hits": count,
            "per_1000_words": round(count * 1000 / total_words, 2) if total_words else 0.0,
            "examples": examples,
        }
    result = {
        "engine": "transparent regex markers mapped to CBCA / Reality Monitoring (offline, deterministic)",
        "messages_analysed": len(messages),
        "total_words": total_words,
        "markers": results,
        "reading_frame": READING_FRAME,
    }
    if per_speaker_breakdown:
        result["per_speaker_per_1000_words"] = {
            speaker: {
                criterion: round(hits * 1000 / speaker_words[speaker], 2) if speaker_words[speaker] else 0.0
                for criterion, hits in sorted(criteria.items())
            }
            for speaker, criteria in sorted(speaker_hits.items())
        }
    return result
