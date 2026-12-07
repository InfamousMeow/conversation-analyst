"""Bounded local retrieval. Ranking scores are search signals, not confidence."""

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Iterable

from panda_threads import concept_tags

_WORDS = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
_STOP = frozenset(("a an and are as at be been by can could did do does for from had has have how i in "
                   "is it its me my of on or our that the their there they this to was we were what when where "
                   "which who will with would you your analyse analyze conversation message messages about any").split())

_RELATIONSHIP_CONCEPTS = {
    "early_relationship": re.compile(r"\b(?:relationship (?:start|began)|start of (?:my|our|the) relationship|"
                                     r"first date|first met|first time (?:we )?met|make it official|"
                                     r"started (?:going out|dating)|when we got together)\b"),
    "boundaries": re.compile(r"\b(?:boundar\w+|need (?:some )?space|make(?:s)? me uncomfortable|"
                             r"please stop|not comfortable|don.t want to)\b"),
    "reassurance": re.compile(r"\b(?:reassur\w+|here for you|you.re not alone|"
                               r"take your time|i.m not going anywhere)\b"),
    "repair": re.compile(r"\b(?:apolog\w+|said sorry|my fault|i hurt you|make (?:it|things) right)\b"),
}


def related_concepts(text):
    lower = text.casefold().replace("’", "'")
    return concept_tags(lower) | {key for key, pattern in _RELATIONSHIP_CONCEPTS.items() if pattern.search(lower)}


def _tokens(text):
    return [token for token in _WORDS.findall(text.casefold()) if token not in _STOP]


@dataclass(frozen=True)
class Document:
    text: str
    label: str = ""


@dataclass(frozen=True)
class Hit:
    index: int
    score: float
    reasons: tuple[str, ...]


def rank(documents: Iterable[tuple[int, Document]], query: str, *, limit=12,
         prefer_alternate: frozenset[int] = frozenset(), latest=False) -> list[Hit]:
    """Combine BM25, exact phrasing, labels and a small concept vocabulary."""
    query_terms = set(_tokens(re.sub(r"\bmessage_\d+\b", "", query, flags=re.I)))
    concepts = related_concepts(query)
    phrases = set(re.findall(r'["“]([^"”]{3,200})["”]', query.casefold()))
    if not (query_terms or concepts or phrases):
        return []
    candidates = []
    frequencies = Counter()
    total_docs = total_words = 0
    for index, document in documents:
        terms = _tokens(document.text)
        counter = Counter(token for token in terms if token in query_terms)
        frequencies.update(counter.keys())
        total_docs += 1
        total_words += len(terms)
        shared_concepts = concepts & related_concepts(document.text) if concepts else frozenset()
        named = query_terms & set(_tokens(document.label))
        quoted = tuple(part for part in phrases if part in document.text.casefold())
        if counter or shared_concepts or named or quoted:
            candidates.append((index, counter, len(terms), shared_concepts, named, quoted))
    mean = total_words / max(total_docs, 1) or 1.0
    weights = {term: math.log1p((total_docs - count + .5) / (count + .5))
               for term, count in frequencies.items()}
    hits = []
    for index, counts, length, shared, named, quoted in candidates:
        lexical = sum(weights[term] * count * 2.2 / (count + 1.2 * (.25 + .75 * length / mean))
                      for term, count in counts.items())
        score = lexical + 2.0 * len(shared) + 1.2 * len(named) + 6.0 * len(quoted)
        if index in prefer_alternate:
            score *= .75
        reasons = tuple(name for present, name in ((counts, "matching terms"), (shared, "related concept"),
                                                    (named, "matching name"), (quoted, "exact phrase")) if present)
        hits.append(Hit(index, score, reasons))
    return sorted(hits, key=lambda item: (-item.score, -item.index if latest else item.index))[:limit]
