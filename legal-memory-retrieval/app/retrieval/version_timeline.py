"""Change records for a document's earlier versions.

Ask searches the chunk index, and that index keeps one version of each
document: the current one. Earlier wording remains on ``document_versions``
and ``document_blocks``. A question about what a clause used to say cannot
hit text the index has dropped.

A change record is one piece of evidence for a section that was rewritten.
It carries each recorded wording, the version it belonged to, and when that
version was stored. History questions search those records. Questions about
the text in force search the latest version only. An as-of question searches
the version that was current at the point asked about.

This does not write to the database and does not replace passage search.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass

# Dotted clause numbers stay one token. Splitting "4.2" into "4" and "2" makes every
# numbered paragraph look alike, so a question that names a section cannot find it.
_TOKEN = re.compile(r"[a-z]+|[0-9]+(?:\.[0-9]+)+|[0-9]+")
_HISTORY = re.compile(
    r"\b(?:what (?:has |have )?changed|what(?:'s| is| was) (?:been )?(?:amended|revised|redlined)"
    r"|why did (?:we|the firm) change|between the first draft and the current"
    r"|how (?:has|did|have) [^?]{0,60}?(?:chang\w*|evolv\w*|develop\w*)"
    r"|(?:earlier|previous|prior|superseded|original) (?:draft|version|wording|text|iteration)s?"
    r"|used to (?:say|read|provide|state)|version history|history of (?:the |this )?(?:clause|section|draft|agreement|document)"
    r"|redline|(?:was|were|been) (?:amended|revised|reworded|rewritten)|before (?:it|the clause|the section) (?:was|were) (?:amended|changed|revised))\b",
    re.I,
)
_ASOF = re.compile(
    r"\b(?:in the first draft|as of version\s+\d+|what did version\s+\d+|(?:in|at) version\s+\d+)\b",
    re.I,
)
_STOP = frozenset(
    """
    a an the of and or to in on for by with from at as is are was were be been being
    that this these those it its their his her our not no nor if then than such any
    shall may will would can into under over per via about
    """.split()
)


@dataclass(frozen=True)
class VersionBlock:
    version_number: int
    version_status: str
    recorded_at: str
    section_id: str
    text: str
    text_hash: str


@dataclass(frozen=True)
class ChangeStep:
    version_number: int
    version_status: str
    recorded_at: str
    text: str
    text_hash: str


@dataclass(frozen=True)
class ChangeRecord:
    section_id: str
    steps: tuple[ChangeStep, ...]

    @property
    def earliest(self) -> ChangeStep:
        return self.steps[0]

    @property
    def latest(self) -> ChangeStep:
        return self.steps[-1]


def tokens(text: str) -> list[str]:
    return _TOKEN.findall((text or "").lower())


def norm(text: str) -> str:
    return " ".join(tokens(text))


def route(question: str) -> str:
    """Which evidence a question needs: history, an earlier version, or the text in force."""
    if _HISTORY.search(question or ""):
        return "history"
    if _ASOF.search(question or ""):
        return "asof"
    return "current"


def jaccard(a: str, b: str) -> float:
    left, right = set(tokens(a)), set(tokens(b))
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def distinctive_window(source: str, other: str, *, widths: tuple[int, ...] = (8, 6, 4)) -> str | None:
    """A contiguous phrase that appears in ``source`` and not in ``other``."""
    src = tokens(source)
    other_norm = norm(other)
    if not src or not other_norm:
        return None
    for width in widths:
        if len(src) < width:
            continue
        for i in range(len(src) - width + 1):
            window = " ".join(src[i : i + width])
            if window not in other_norm:
                return window
    return None


def contains_window(text: str, window: str | None) -> bool:
    return bool(window) and window in norm(text)


def topic_phrase(earlier: str, later: str) -> str | None:
    """A short phrase shared by both wordings, so a question can name the topic without quoting the edit."""
    old, new = tokens(earlier), tokens(later)
    if len(old) < 4 or len(new) < 4:
        return None
    new_grams = {" ".join(new[i : i + 4]) for i in range(len(new) - 3)}
    best: str | None = None
    best_score = 1
    for i in range(len(old) - 3):
        gram = old[i : i + 4]
        content = [w for w in gram if w not in _STOP and len(w) > 2]
        if len(content) < 2:
            continue
        phrase = " ".join(gram)
        if phrase not in new_grams:
            continue
        # Prefer a phrase with more content words; ties keep the earlier phrase.
        if len(content) > best_score:
            best_score = len(content)
            best = phrase
    return best


def build_change_records(
    blocks: list[VersionBlock],
    *,
    min_tokens: int = 25,
    min_jaccard: float = 0.2,
) -> list[ChangeRecord]:
    """One record per section whose wording changed between the earliest and latest version.

    Alignment follows the section id. A later block is the same section only when
    its tokens still overlap the previous wording. Identical text produces no record.
    """
    if not blocks:
        return []
    by_version: dict[int, list[VersionBlock]] = defaultdict(list)
    for block in blocks:
        by_version[block.version_number].append(block)
    versions = sorted(by_version)
    if len(versions) < 2:
        return []
    records: list[ChangeRecord] = []
    consumed_latest: set[str] = set()
    for origin in by_version[versions[0]]:
        if len(tokens(origin.text)) < min_tokens or not origin.section_id:
            continue
        chain: list[VersionBlock] = [origin]
        previous = origin
        aligned = True
        for version in versions[1:]:
            pool = [b for b in by_version[version] if b.section_id == previous.section_id]
            if not pool:
                aligned = False
                break
            nxt = max(pool, key=lambda b: jaccard(previous.text, b.text))
            if jaccard(previous.text, nxt.text) < min_jaccard:
                aligned = False
                break
            chain.append(nxt)
            previous = nxt
        if not aligned or chain[0].text_hash == chain[-1].text_hash:
            continue
        if chain[-1].text_hash in consumed_latest:
            continue
        consumed_latest.add(chain[-1].text_hash)
        records.append(
            ChangeRecord(
                section_id=origin.section_id,
                steps=tuple(
                    ChangeStep(
                        version_number=b.version_number,
                        version_status=b.version_status,
                        recorded_at=b.recorded_at,
                        text=b.text,
                        text_hash=b.text_hash,
                    )
                    for b in chain
                ),
            )
        )
    return records


def record_text(title: str, record: ChangeRecord) -> str:
    lines = [title, f"section {record.section_id}"]
    for step in record.steps:
        lines.append(
            f"version {step.version_number} {step.version_status} recorded {step.recorded_at}"
        )
        lines.append(step.text)
    return "\n".join(lines)


def block_text(title: str, block: VersionBlock) -> str:
    return f"{title}\nsection {block.section_id}\n{block.text}"


def rank_texts(query: str, items: list[tuple[str, str]]) -> list[str]:
    """BM25 over ``(id, text)`` pairs. Returns texts, highest score first.

    Items with a zero score stay behind items the query actually matches.
    """
    if not items:
        return []
    query_terms = tokens(query)
    docs = [tokens(text) for _id, text in items]
    if not query_terms or not docs:
        return [text for _id, text in items]
    n_docs = len(docs)
    avgdl = sum(len(doc) for doc in docs) / n_docs
    df: dict[str, int] = defaultdict(int)
    for doc in docs:
        for term in set(doc):
            df[term] += 1
    weights = []
    for term in query_terms:
        n_containing = df.get(term, 0)
        weights.append((term, math.log(1.0 + (n_docs - n_containing + 0.5) / (n_containing + 0.5))))
    k1, b = 1.2, 0.75
    scored: list[tuple[float, int, str]] = []
    for index, doc in enumerate(docs):
        tf: dict[str, int] = defaultdict(int)
        for term in doc:
            tf[term] += 1
        length = len(doc) or 1
        score = 0.0
        for term, idf in weights:
            freq = tf.get(term, 0)
            if not freq or idf <= 0:
                continue
            score += idf * (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * length / avgdl))
        scored.append((score, -index, items[index][1]))
    scored.sort(reverse=True)
    return [text for _score, _index, text in scored]
