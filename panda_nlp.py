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
