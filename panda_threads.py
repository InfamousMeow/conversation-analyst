"""Local sentence provenance and explainable conversation reconstruction."""

from collections import defaultdict, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from panda_analysis import PLACEHOLDERS, speaker_known, timestamp as parse_stamp

# Word offsets and span offsets are Python Unicode code-point offsets, not bytes.
_TOKEN = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
_TERMINAL = re.compile(r"[.!?…。！？]+[”’\"'»）)\]]*")
_ABBREVIATION = re.compile(r"(?:\b(?:mr|mrs|ms|dr|prof|sr|jr|st|vs|etc)|\b[a-z]|\b(?:e\.g|i\.e))\.$", re.I)
_STOP = set(("a an the i you he she they we me my your it its is are was were be to at in on "
             "of for with and or that this can do did will just yes no not about how what").split())
_ACK = {"yes", "yeah", "yep", "no", "sure", "okay", "ok", "thanks", "nope"}
_ROOT_SCORE = 0.66
_MARGIN = 0.18
_CONCEPTS = (
    ("access", r"\block(?:ed)? out\b|\bspare key\b|\bunder the (?:door)?mat\b|\bunlock(?:ed|ing)?\b"),
    ("reschedule", r"\breschedul\w*\b|\bpostpon\w*\b|\bpush (?:it|the [a-z]+) back\b"),
    ("payment", r"\b(?:invoice|bill|payment|paid|paying|refund|reimburse)\w*\b"),
    ("transport", r"\b(?:pick you up|give you a lift|give me a ride|drive you)\b"),
    ("location", r"\b(?:venue|meeting place|address|location)\b"),
    ("delivery", r"\b(?:shipment|parcel|package|deliver(?:ed|y))\b"),
    ("appointment", r"\b(?:appointment|reservation|booking|booked)\b"),
    ("cancellation", r"\b(?:cancel\w*|call (?:it|the [a-z]+) off)\b"),
    ("apology", r"\b(?:sorry|apologi[sz]\w*|my fault)\b"),
)
_CONCEPTS = tuple((name, re.compile(pattern)) for name, pattern in _CONCEPTS)
_TOPIC = (("new", "topic"), ("by", "the", "way"), ("separate", "question"),
          ("on", "another", "note"), ("unrelated",), ("switching", "topics"))
_REFERENTS = {"that", "this", "it", "they", "those", "them", "he", "she", "there", "the former", "the latter"}
_OFFER = re.compile(r"^(?:i can|i could|i'll|shall i|want me to|would you like me to|let me)\b")
_REQUEST = re.compile(r"^(?:please|could you|can you|would you|will you|check|try|look|bring|send|tell|let me know)\b")
_REACTION = re.compile(r"^(?:thank you|that's fine|sounds good|no problem|works for me|sorry|i see|got it)\b")
_REPAIR = re.compile(r"^(?:i meant|to clarify|actually|i mean|what i meant|correction)\b")
_ANSWER = re.compile(r"^(?:yes|no|yeah|yep|nope|not yet|i did|i didn't|it is|it was)\b")
_ADDRESS = re.compile(r"^\s*([^,!?;:\n]{1,80})[,!:]|(?<!\w)@([\w.-]+)", re.UNICODE)


Reason = Literal["shared_terms", "question_answer", "addressed_speaker", "same_message",
                 "nearby_turn", "timestamp_proximity", "adjacent_speaker_change",
                 "new_topic_cue", "no_previous_utterance", "start_baseline", "referential_followup",
                 "concept_similarity", "speech_act_continuity", "floor_handoff",
                 "possible_coreference", "thread_context", "speaker_continuation"]
Uncertainty = Literal["close_candidates", "weak_link", "timestamp_unavailable",
                      "speaker_unknown", "new_thread_hypothesis"]


class ThreadContract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Utterance(ThreadContract):
    id: str = Field(pattern=r"^M[1-9][0-9]*\.S[1-9][0-9]*$")
    message_index: int = Field(ge=1)
    sentence_index: int = Field(ge=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    speaker: str
    timestamp: str
    text: str = Field(min_length=1)

    @model_validator(mode="after")
    def valid_span(self):
        if self.id != f"M{self.message_index}.S{self.sentence_index}" or self.end - self.start != len(self.text):
            raise ValueError("Invalid utterance identity or source span.")
        return self


class Candidate(ThreadContract):
    parent_id: str
    score: float = Field(ge=0, allow_inf_nan=False)
    reasons: tuple[Reason, ...] = Field(min_length=1)


class ReplyLink(ThreadContract):
    utterance_id: str
    thread_id: str
    parent: Candidate
    alternatives: tuple[Candidate, ...] = Field(max_length=3)
    uncertainty: tuple[Uncertainty, ...]


class ThreadGraph(ThreadContract):
    schema_version: Literal[1] = 1
    dataset_id: str = Field(min_length=1)
    utterances: tuple[Utterance, ...]
    links: tuple[ReplyLink, ...]

    @model_validator(mode="after")
    def valid_graph(self):
        if len(self.links) != len(self.utterances):
            raise ValueError("Each utterance needs exactly one link.")
        seen: dict[str, str] = {}
        previous: Utterance | None = None
        for node, link in zip(self.utterances, self.links):
            if node.id != link.utterance_id or node.id in seen:
                raise ValueError("Invalid link order or duplicate utterance.")
            if previous is not None and node.message_index < previous.message_index:
                raise ValueError("Utterances must preserve source order.")
            if previous is not None and node.message_index == previous.message_index:
                if node.sentence_index != previous.sentence_index + 1 or node.start < previous.end:
                    raise ValueError("Invalid order of sentence spans.")
            elif node.sentence_index != 1:
                raise ValueError("Each message starts at sentence one.")
            choices = (link.parent, *link.alternatives)
            refs = [item.parent_id for item in choices]
            if len(set(refs)) != len(refs) or any(ref != node.id and ref not in seen for ref in refs):
                raise ValueError("Parents must be distinct earlier utterances or a self-link.")
            if any(a.score < b.score for a, b in zip(choices, choices[1:])):
                raise ValueError("Parent candidates must be ranked by descending score.")
            parent = link.parent.parent_id
            if link.thread_id != (node.id if parent == node.id else seen[parent]):
                raise ValueError("Thread identity must match the root of the parent chain.")
            seen[node.id] = link.thread_id
            previous = node
        return self

    def verify_source(self, dataset_id: str, messages: Sequence[Mapping[str, str]]) -> None:
        """Validate a graph against the dataset that will be used to show sources."""
        if self.dataset_id != dataset_id:
            raise ValueError("Graph belongs to a different dataset.")
        for node in self.utterances:
            if node.message_index > len(messages):
                raise ValueError("Utterance source row does not exist.")
            message = messages[node.message_index - 1]
            if (node.text != message["text"][node.start:node.end] or node.end > len(message["text"])
                    or node.speaker != message["speaker"] or node.timestamp != message.get("timestamp", "")):
                raise ValueError("Utterance does not match the source row.")


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """Return exact spans; blank lines mark paragraph breaks, not thread breaks."""
    spans: list[tuple[int, int]] = []

    def collect(start: int, end: int) -> None:
        while start < end and text[start].isspace():
            start += 1
        while start < end and text[end - 1].isspace():
            end -= 1
        if start < end:
            spans.append((start, end))

    start = 0
    for mark in re.finditer(_TERMINAL.pattern + r"|\r?\n[^\S\r\n]*\r?\n", text):
        end = mark.end()
        punct = mark[0]
        if "\n" in punct:
            collect(start, mark.start())
            start = end
            continue
        if end < len(text) and not text[end].isspace() and punct[0] not in "。！？":
            continue  # interior punctuation in decimals, domains and links
        if punct == "." and end < len(text) and _ABBREVIATION.search(text[max(0, end - 8):end]):
            continue
        collect(start, end)
        start = end
    collect(start, len(text))
    return spans


@dataclass(frozen=True)
class _Signals:
    terms: frozenset[str]
    concepts: frozenset[str]
    addresses: tuple[tuple[str, ...], ...]
    speaker_tokens: tuple[str, ...]
    time: datetime | None
    act: str
    topic_cue: bool
    referential: bool


def _tokens(text: str) -> tuple[str, ...]:
    return tuple(m[0].replace("’", "'").casefold() for m in _TOKEN.finditer(text))


def concept_tags(text: str) -> frozenset[str]:
    """Shared, local phrase vocabulary used by link and retrieval ranking."""
    lower = text.casefold().replace("’", "'")
    return frozenset(name for name, pattern in _CONCEPTS if pattern.search(lower))


def _signals(text: str, speaker: str, stamp: datetime | None, known: bool) -> _Signals:
    tokens = _tokens(text)
    lower = text.strip().casefold().replace("’", "'")
    addresses = tuple(_tokens(match[1] or match[2]) for match in _ADDRESS.finditer(text))
    # A name with a comma is a vocative; strip it from the speech-act cues.
    body = lower.split(",", 1)[1].strip() if "," in lower and len(lower.split(",", 1)[0].split()) <= 2 else lower
    if _REPAIR.match(body):
        act = "repair"
    elif _OFFER.match(body):
        act = "offer"
    elif _REQUEST.match(body):
        act = "request"
    elif _REACTION.match(body) or (tokens and tokens[0] in _ACK) or _ANSWER.match(body):
        act = "acknowledgment"
    elif "?" in text or "？" in text:
        act = "question"
    else:
        act = "statement"
    concepts = concept_tags(lower)
    terms = frozenset(token for token in tokens if token not in _STOP and len(token) > 1)
    lead = _tokens(body)
    return _Signals(terms, concepts, addresses, _tokens(speaker) if known else (), stamp, act,
                    any(tokens[:len(cue)] == cue for cue in _TOPIC),
                    bool(lead and (lead[0] in _REFERENTS or " ".join(lead[:2]) in _REFERENTS)))


def _retrieval_keys(info: _Signals):
    return info.terms | {f"@concept:{name}" for name in info.concepts}


def _addresses(info: _Signals, speaker_tokens: tuple[str, ...]) -> bool:
    return bool(speaker_tokens and any(address == speaker_tokens or
                address == ("".join(speaker_tokens),) for address in info.addresses))


def _seconds(current: _Signals, prior: _Signals) -> float | None:
    a, b = current.time, prior.time
    if a is None or b is None or (a.utcoffset() is None) != (b.utcoffset() is None) or a < b:
        return None
    return (a - b).total_seconds()


def _score(node: Utterance, current: _Signals, parent: Utterance, prior: _Signals,
           index_gap: int, context: frozenset[str]) -> Candidate | None:
    components: list[tuple[Reason, float]] = []
    overlap = current.terms & prior.terms
    concepts = current.concepts & prior.concepts
    if overlap:
        components.append(("shared_terms", 1.1 * len(overlap) / len(current.terms | prior.terms) + 0.40))
    if concepts:
        components.append(("concept_similarity", 0.68 if not overlap else 0.25))
    known_speakers = bool(current.speaker_tokens and prior.speaker_tokens)
    turn_change = known_speakers and current.speaker_tokens != prior.speaker_tokens
    addressed = turn_change and _addresses(current, prior.speaker_tokens)
    handed_off = turn_change and _addresses(prior, current.speaker_tokens)
    if addressed:
        components.append(("addressed_speaker", 0.72))
    if handed_off:
        components.append(("floor_handoff", 0.40 / index_gap + 0.17))
    seconds = _seconds(current, prior)
    # Elapsed time decays smoothly and never excludes a candidate.
    adjacency = 1 / index_gap
    time_weight = 1 / (1 + seconds / 900) if seconds is not None else 0.55
    topical = bool(overlap or concepts)
    linked_context = (_retrieval_keys(current) & context) - _retrieval_keys(prior)
    if prior.act == "question" and turn_change and current.act in {"acknowledgment", "statement"}:
        reply = current.act == "acknowledgment"
        components.append(("question_answer", (0.63 if reply else 0.29) * adjacency * time_weight
                           + (0.37 * adjacency if reply or topical else 0)))
    elif turn_change and prior.act in {"offer", "request"} and current.act in {"acknowledgment", "repair"}:
        components.append(("speech_act_continuity", 0.67 * adjacency + (0.14 if topical else 0)))
    elif current.act == "repair" and not turn_change and known_speakers and (topical or index_gap == 1):
        components.append(("speech_act_continuity", 0.54 * adjacency + 0.18))
    if current.referential and turn_change and (prior.terms or prior.concepts) and prior.act != "acknowledgment":
        components.append(("possible_coreference", (0.28 + (0.14 if topical or linked_context else 0))
                           * adjacency * time_weight))
    if linked_context and not current.topic_cue and not prior.topic_cue and (topical or current.referential):
        components.append(("thread_context", 0.12 * min(len(linked_context), 3)))
    if parent.message_index == node.message_index and not current.topic_cue:
        components.append(("same_message", 0.76 * adjacency))
    elif known_speakers and not turn_change and (topical or current.act == "repair") and not current.topic_cue:
        components.append(("speaker_continuation", 0.18 * adjacency))
    if turn_change and index_gap == 1:
        components.append(("adjacent_speaker_change", 0.14))
    if not components:
        return None
    components.append(("nearby_turn", 0.15 * adjacency))
    if seconds is not None:
        components.append(("timestamp_proximity", 0.12 * time_weight * adjacency))
    reasons = tuple(reason for reason, weight in components if weight >= 0.035)
    score = sum(weight for _, weight in components)
    if current.topic_cue:
        score *= 0.75
    return Candidate(parent_id=parent.id, score=round(score, 4), reasons=reasons or ("nearby_turn",))


def hanging_utterances(graph: ThreadGraph) -> frozenset[str]:
    """Flag prompts with no likely answer/uptake in this export."""
    answered = {link.parent.parent_id for link in graph.links
                if link.parent.parent_id != link.utterance_id and
                {"question_answer", "speech_act_continuity"} & set(link.parent.reasons)
                and not {"weak_link", "close_candidates"} & set(link.uncertainty)}
    return frozenset(node.id for node in graph.utterances
                     if _signals(node.text, node.speaker, None, True).act in {"question", "request", "offer"}
                     and node.id not in answered)


def reconstruct(dataset_id: str, messages: Sequence[Mapping[str, str]],
                parse_timestamp: Callable[[str], datetime | None]) -> ThreadGraph:
    """Return a read-only graph of hypotheses, using file order as direction."""
    utterances: list[Utterance] = []
    links: list[ReplyLink] = []
    features: list[_Signals] = []
    contexts: list[frozenset[str]] = []
    speaker_index: defaultdict[tuple[str, ...], deque[int]] = defaultdict(lambda: deque(maxlen=4))
    term_index: defaultdict[str, deque[int]] = defaultdict(lambda: deque(maxlen=6))
    for row, message in enumerate(messages, 1):
        if not message["text"].strip() or message["text"].strip().casefold() in PLACEHOLDERS:
            continue  # skip missing content and recognized parser placeholders
        original_time = message.get("timestamp", "")
        time = parse_stamp(message.get("timestamp_iso") or original_time, parse_timestamp)
        known = speaker_known(message)
        for number, (start, end) in enumerate(sentence_spans(message["text"]), 1):
            node = Utterance(id=f"M{row}.S{number}", message_index=row, sentence_index=number,
                             speaker=message["speaker"], timestamp=original_time, start=start, end=end,
                             text=message["text"][start:end])
            info = _signals(node.text, node.speaker, time, known)
            index = len(utterances)
            terms = sorted(_retrieval_keys(info), key=lambda term: (term not in term_index, len(term_index.get(term, ())), term))[:16]
            candidates = set(range(max(0, index - 12), index))
            for term in terms:
                candidates.update(term_index.get(term, ()))
            for address in info.addresses:
                candidates.update(speaker_index.get(address, ()))
            ranked = [(item, match) for item in candidates
                      if (match := _score(node, info, utterances[item], features[item], index - item, contexts[item])) is not None]
            ranked.append((index, Candidate(parent_id=node.id, score=_ROOT_SCORE + (0.68 if info.topic_cue else 0),
                                            reasons=(("new_topic_cue",) if info.topic_cue else
                                                     ("start_baseline",) if index else ("no_previous_utterance",)))))
            ranked.sort(key=lambda item: (-item[1].score, item[0] == index, -item[0]))
            best_index, parent = ranked[0]
            uncertainty: list[Uncertainty] = []
            if info.time is None or (best_index != index and _seconds(info, features[best_index]) is None):
                uncertainty.append("timestamp_unavailable")
            if not info.speaker_tokens or (best_index != index and not features[best_index].speaker_tokens):
                uncertainty.append("speaker_unknown")
            if len(ranked) > 1 and parent.score - ranked[1][1].score <= _MARGIN:
                uncertainty.append("close_candidates")
            if best_index == index and index and not info.topic_cue:
                uncertainty.append("new_thread_hypothesis")
            elif best_index != index and parent.score < _ROOT_SCORE + _MARGIN:
                uncertainty.append("weak_link")
            links.append(ReplyLink(utterance_id=node.id,
                                   thread_id=node.id if best_index == index else links[best_index].thread_id,
                                   parent=parent, alternatives=tuple(match for _, match in ranked[1:4]),
                                   uncertainty=tuple(uncertainty)))
            utterances.append(node)
            features.append(info)
            contexts.append(frozenset(terms) if best_index == index else
                            frozenset(sorted(_retrieval_keys(features[best_index]))[:16]) |
                            frozenset(sorted(contexts[best_index])[:16]))
            if info.speaker_tokens:
                speaker_index[info.speaker_tokens].append(index)
                compact = ("".join(info.speaker_tokens),)
                if compact != info.speaker_tokens:
                    speaker_index[compact].append(index)
            for term in terms:
                term_index[term].append(index)
    graph = ThreadGraph(dataset_id=dataset_id, utterances=tuple(utterances), links=tuple(links))
    graph.verify_source(dataset_id, messages)
    return graph
