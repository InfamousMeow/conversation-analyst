"""Optional NLP engines for PANDA: VADER sentiment, spaCy linguistics, Empath
lexicon categories (the free LIWC-style substitute).

Design rules, in keeping with the rest of the agent:
- Deterministic: same input, same numbers, every time. No model guessing.
- Lazy: engines load on first use and cache. If a package or the spaCy model
  is missing, callers get a RuntimeError with the exact fix, not a traceback.
- Never fatal to the session: tools in main.py convert these errors into
  agents.ToolError with the install hint, so PANDA can tell the user what to
  do instead of crashing the turn.

All three engines run fully offline. Empath's 194 categories are the honest
poor-cousin of LIWC: LIWC itself is commercial licensed software and cannot
be bundled; category counting (affect, cognition, power...) is what it does,
and Empath does a research-grade version of it for free.
"""

from __future__ import annotations

import os
import re

VADER_INSTALL_HINT = "VADER is missing: run `uv sync` in the program folder (it installs with the program)."
SPACY_MODEL_HINT = "The spaCy English model is not downloaded yet. Run this once in the program folder: uv run python -m spacy download en_core_web_sm"
EMPATH_INSTALL_HINT = "Empath is missing: run `uv sync` in the program folder (it installs with the program)."

_SENTIMENT = None
_NLP = None
_EMPATH = None

# spaCy processing cap: keeps very long exports from tying up a turn.
MAX_SPACY_MESSAGES = 6000

# VADER compound score bands (standard practice).
POSITIVE_BAND = 0.05
NEGATIVE_BAND = -0.05


def sentiment_available() -> bool:
    try:
        import vaderSentiment  # noqa: F401
    except ImportError:
        return False
    return True


def spacy_available() -> bool:
    try:
        import spacy  # noqa: F401
        import en_core_web_sm  # noqa: F401
    except ImportError:
        return False
    return True


def empath_available() -> bool:
    try:
        import empath  # noqa: F401
    except ImportError:
        return False
    return True


def sentiment_analyzer():
    """Return the shared VADER analyser (lazy, cached)."""
    global _SENTIMENT
    if _SENTIMENT is None:
        try:
            from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
        except ImportError as error:
            raise RuntimeError(VADER_INSTALL_HINT) from error
        _SENTIMENT = SentimentIntensityAnalyzer()
    return _SENTIMENT


def compound_scores(texts: list[str]) -> list[float]:
    """VADER compound score per text (range -1 darkest to +1 brightest)."""
    analyzer = sentiment_analyzer()
    return [float(analyzer.polarity_scores(text)["compound"]) for text in texts]


def spacy_model():
    """Return the shared spaCy pipeline (lazy, cached)."""
    global _NLP
    if _NLP is None:
        try:
            import spacy
        except ImportError as error:
            raise RuntimeError(SPACY_MODEL_HINT) from error
        try:
            _NLP = spacy.load("en_core_web_sm")
        except OSError as error:
            raise RuntimeError(SPACY_MODEL_HINT) from error
    return _NLP


_PRONOUN_MAP = (
    ("first_person", ("i", "me", "my", "mine", "myself")),
    ("second_person", ("you", "your", "yours", "yourself")),
    ("third_person", ("he", "him", "his", "she", "her", "hers", "herself",
                      "they", "them", "their", "theirs", "themself")),
)


def linguistic_stats(texts: list[str]) -> dict:
    """spaCy stats over a batch of messages: sentences, pronoun persons, named entities."""
    nlp = spacy_model()
    words = 0
    sentences = 0
    persons: dict[str, int] = {}
    entities: dict[str, dict[str, int]] = {}
    pronouns = {name: 0 for name, _ in _PRONOUN_MAP}
    processed = 0
    # nlp.pipe batches for speed; skip whitespace-only fragments.
    docs = nlp.pipe((text for text in texts if text.strip()))
    for doc in docs:
        processed += 1
        sentences += len(list(doc.sents))
        for token in doc:
            if token.is_space:
                continue
            words += 1
            if token.pos_ == "PRON":
                lowered = token.lower_
                for name, members in _PRONOUN_MAP:
                    if lowered in members:
                        pronouns[name] += 1
                        break
        for entity in doc.ents:
            if entity.label_ in ("PERSON", "ORG", "GPE"):
                bucket = entities.setdefault(entity.label_, {})
                bucket[entity.text] = bucket.get(entity.text, 0) + 1
    top = {
        label: sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:10]
        for label, counts in entities.items()
    }
    return {
        "messages_processed": processed,
        "words": words,
        "sentences": sentences,
        "avg_sentence_words": round(words / sentences, 2) if sentences else 0.0,
        "pronouns": pronouns,
        "entities_top10": top,
    }


# Category labels that read as LIWC-style psychological buckets; Empath has
# 194 and most are noise for conversation work, so the tool reports these
# by default and can report any category on request.
CORE_CATEGORIES = (
    "love", "affection", "warmth", "joy", "contentment", "optimism", "cheerfulness",
    "sadness", "suffering", "pain", "torment", "shame", "disappointment", "neglect",
    "anger", "rage", "irritability", "exasperation", "hate", "disgust", "envy",
    "fear", "nervousness", "timidity", "horror",
    "aggression", "fight", "violence", "war", "weapon", "kill",
    "ridicule", "mocking", "deception", "trust", "sympathy", "politeness",
    "dominant_personality", "weakness", "power", "independence",
    "sexual", "lust", "swearing_terms", "death", "medical_emergency",
    "family", "friends", "children", "party", "alcohol",
)


def empath_lexicon():
    """Return the shared Empath lexicon (lazy, cached)."""
    global _EMPATH
    if _EMPATH is None:
        try:
            from empath import Empath
        except ImportError as error:
            raise RuntimeError(EMPATH_INSTALL_HINT) from error
        _EMPATH = Empath()
    return _EMPATH


def category_counts(texts: list[str], categories: list[str] | None = None) -> dict[str, float]:
    """Raw Empath category match counts over a batch of messages.

    Uses Empath's local vocabulary only - no server, no network. When
    `categories` is None the agent's core psychological set is counted; pass
    the reserved word "all" (via the tool parameter) for all 194.
    """
    lexicon = empath_lexicon()
    totals: dict[str, float] = {}
    use_all = categories is None or "all" in categories
    wanted = None if use_all else [c for c in categories if c in lexicon.cats]
    for text in texts:
        if not text.strip():
            continue
        try:
            result = lexicon.analyze(text, categories=wanted, normalize=False)
        except Exception:
            continue  # a single odd message never kills the tool
        for category, count in result.items():
            if count:
                totals[category] = totals.get(category, 0.0) + count
    return totals


# ---------------------------------------------------------------------------
# Stylometry — who writes like what (pure Python, no dependencies)
# ---------------------------------------------------------------------------

import math
from collections import Counter

# Classic closed-class function words: the standard stylometric fingerprint
# (content words carry topic, function words carry the hand behind the typing).
FUNCTION_WORDS = (
    "i", "me", "my", "mine", "myself", "we", "us", "our", "ours", "you", "your",
    "yours", "he", "him", "his", "she", "her", "hers", "it", "its", "they", "them",
    "their", "theirs", "this", "that", "these", "those", "am", "is", "are", "was",
    "were", "be", "been", "being", "have", "has", "had", "do", "does", "did",
    "will", "would", "shall", "should", "can", "could", "may", "might", "must",
    "just", "really", "very", "too", "also", "so", "not", "no", "never", "always",
    "but", "and", "or", "because", "if", "then", "than", "when", "while", "ok",
    "yeah", "haha", "lol", "u", "ur", "im", "dont", "cant", "wont", "id", "ive",
)

_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]")
_WORD_RE = re.compile(r"[a-z']+")
_SENTENCE_SPLIT_RE = re.compile(r"[.!?]+\s|[.!?]+$")


def _stylometric_features(texts: list[str]) -> dict:
    """Per-text-batch stylometric profile (pure Python)."""
    words: list[str] = []
    sentences: list[int] = []
    counts = {"exclaims": 0, "questions": 0, "ellipsis": 0, "allcaps_words": 0, "emojis": 0}
    for text in texts:
        lowered = text.lower()
        words.extend(_WORD_RE.findall(lowered))
        parts = [p for p in _SENTENCE_SPLIT_RE.split(text) if p.strip()]
        sentences.extend(max(1, len(_WORD_RE.findall(p))) for p in parts)
        counts["exclaims"] += text.count("!")
        counts["questions"] += text.count("?")
        counts["ellipsis"] += len(re.findall(r"\.{3}|…", text))
        counts["allcaps_words"] += sum(1 for w in re.findall(r"\b[A-Z]{2,}\b", text))
        counts["emojis"] += len(_EMOJI_RE.findall(text))
    total = len(words)
    freq = Counter(words)
    hapax = sum(1 for count in freq.values() if count == 1)
    if total and sentences:
        avg_sentence = total / len(sentences)
        mean = avg_sentence
        variance = sum((s - mean) ** 2 for s in sentences) / len(sentences)
    else:
        avg_sentence, variance = 0.0, 0.0
    return {
        "messages": len(texts),
        "words": total,
        "vocabulary": len(freq),
        "ttr": round(len(freq) / total, 4) if total else 0.0,
        "root_ttr": round(len(freq) / math.sqrt(total), 4) if total else 0.0,
        "hapax_ratio": round(hapax / len(freq), 4) if freq else 0.0,
        "avg_word_length": round(sum(len(w) for w in words) / total, 3) if total else 0.0,
        "avg_sentence_words": round(avg_sentence, 2),
        "sentence_length_stddev": round(math.sqrt(variance), 2),
        "exclaims_per_1000": round(counts["exclaims"] * 1000 / total, 2) if total else 0.0,
        "questions_per_1000": round(counts["questions"] * 1000 / total, 2) if total else 0.0,
        "ellipsis_per_1000": round(counts["ellipsis"] * 1000 / total, 2) if total else 0.0,
        "allcaps_per_1000": round(counts["allcaps_words"] * 1000 / total, 2) if total else 0.0,
        "emojis_per_1000": round(counts["emojis"] * 1000 / total, 2) if total else 0.0,
        "_freq": freq,
    }


def stylometry_profiles(per_speaker_texts: dict[str, list[str]], fingerprint_size: int = 150) -> dict:
    """Per-speaker stylometry plus Burrows's Delta between every speaker pair.

    Burrows's Delta (2002): the classic authorship-distance measure. Take the
    corpus's most frequent words (topic-neutral, so mostly function words),
    z-score each speaker's relative frequency against the corpus, and average
    the absolute differences per pair. 0 = identical hands; lower = more
    similar. Deterministic, offline, no model.
    """
    profiles: dict[str, dict] = {}
    for who, texts in per_speaker_texts.items():
        profile = _stylometric_features(texts)
        profile["distinctive_function_words"] = {}
        profiles[who] = profile

    # Corpus fingerprint: the most frequent words across everyone.
    corpus_freq: Counter = Counter()
    for profile in profiles.values():
        corpus_freq.update(profile.pop("_freq"))
    fingerprint = [word for word, _ in corpus_freq.most_common(fingerprint_size) if len(corpus_freq) >= 1]

    # Relative frequencies per speaker over the fingerprint.
    rel: dict[str, dict[str, float]] = {}
    for who, profile in profiles.items():
        freq: Counter = Counter()
        for text in per_speaker_texts[who]:
            freq.update(_WORD_RE.findall(text.lower()))
        total = sum(freq.values()) or 1
        rel[who] = {word: freq.get(word, 0) / total for word in fingerprint}

    # z-scores against the across-speaker mean/std per feature.
    z: dict[str, dict[str, float]] = {}
    for who in profiles:
        z[who] = {}
        for word in fingerprint:
            values = [rel[w][word] for w in profiles]
            mean = sum(values) / len(values)
            std = math.sqrt(sum((v - mean) ** 2 for v in values) / len(values)) or 1e-12
            z[who][word] = (rel[who][word] - mean) / std

    # Distinctive function words per speaker: highest |z| among function words.
    for who in profiles:
        distinctive = sorted(
            ((word, round(z[who][word], 2)) for word in fingerprint if word in FUNCTION_WORDS),
            key=lambda item: -abs(item[1]),
        )[:8]
        profile = profiles[who]
        profile["distinctive_function_words"] = dict(distinctive)

    # Pairwise Burrows's Delta.
    delta: dict[str, dict[str, float]] = {}
    names = sorted(profiles)
    for a in names:
        delta[a] = {}
        for b in names:
            if a == b:
                continue
            delta[a][b] = round(sum(abs(z[a][word] - z[b][word]) for word in fingerprint) / len(fingerprint), 4)
    for profile in profiles.values():
        profile.pop("_freq", None)
    return {"profiles": profiles, "burrows_delta": delta, "fingerprint_size": len(fingerprint)}


# ---------------------------------------------------------------------------
# Readability (textstat): Flesch Reading Ease, Flesch-Kincaid grade, and
# polysyllable load. Deterministic and offline.
#
# Honest caveat, baked into every result: these formulas were normed on
# written prose, not chat fragments. Their real value here is *relative* —
# comparing two speakers' register, or one speaker's register across months —
# never absolute school-grade readings of a three-word message.
# ---------------------------------------------------------------------------

TEXTSTAT_INSTALL_HINT = "textstat is missing: run `uv sync` in the program folder (it installs with the program)."

_TEXTSTAT = None


def readability_available() -> bool:
    try:
        import textstat  # noqa: F401
    except ImportError:
        return False
    return True


def readability_scores(texts: list[str]) -> dict:
    """Flesch Reading Ease / Flesch-Kincaid grade over an aggregated chat run."""
    global _TEXTSTAT
    if _TEXTSTAT is None:
        try:
            import textstat as module
        except ImportError as error:
            raise RuntimeError(TEXTSTAT_INSTALL_HINT) from error
        _TEXTSTAT = module
    joined = "\n".join(texts)
    words = len(_WORD_RE.findall(joined.lower()))
    if words == 0:
        return {
            "words": 0,
            "flesch_reading_ease": None,
            "flesch_kincaid_grade": None,
            "polysyllables_per_1000_words": None,
        }

    def metric(callable_):
        try:
            return round(callable_(joined), 1)
        except (ZeroDivisionError, ValueError):
            return None

    polysyllables = 0
    try:
        polysyllables = _TEXTSTAT.polysyllabcount(joined)
    except (ZeroDivisionError, ValueError):
        pass
    return {
        "words": words,
        "flesch_reading_ease": metric(_TEXTSTAT.flesch_reading_ease),
        "flesch_kincaid_grade": metric(_TEXTSTAT.flesch_kincaid_grade),
        "polysyllables_per_1000_words": round(polysyllables * 1000 / words, 2),
        "caveat": "normed on prose, not chat — compare speakers/times, not school grades",
    }
