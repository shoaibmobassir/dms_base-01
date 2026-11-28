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

import hashlib
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher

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
    heading: str = ""
    sequence: int = 0


@dataclass(frozen=True)
class ChangeStep:
    version_number: int
    version_status: str
    recorded_at: str
    text: str
    text_hash: str
    section_id: str = ""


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


_CLAUSE = re.compile(r"^\s*(?:(?:section|clause|article)\s+)?(\d+(?:\.\d+)*)(?:[.)]|\s|$)", re.I)


def _heading(block: VersionBlock) -> str:
    return norm(_CLAUSE.sub("", block.heading.strip()))


def _clause(block: VersionBlock) -> str:
    number = _CLAUSE.match(block.section_id) or _CLAUSE.match(block.text)
    return number[1] if number else ""


def _alignment(previous: list[VersionBlock], current: list[VersionBlock], minimum: float) -> dict[int, int]:
    """Match one-to-one in descending order of clause, heading, and token evidence."""
    right_runs = [tokens(_CLAUSE.sub("", b.text)) for b in current]
    right_terms = [set(run) for run in right_runs]
    index: dict[str, set[int]] = defaultdict(set)
    for j, terms in enumerate(right_terms):
        for term in terms - _STOP:
            index[term].add(j)
    pairs: list[tuple[int, float, int, int, int]] = []
    for i, old in enumerate(previous):
        left = tokens(_CLAUSE.sub("", old.text))
        terms = set(left)
        clause, heading = _clause(old), _heading(old)
        hits: dict[int, int] = defaultdict(int)
        for term in terms - _STOP:
            for j in index[term]:
                hits[j] += 1
        for j, count in hits.items():
            if count < min(3, len(terms - _STOP)):
                continue
            new = current[j]
            same_clause = bool(clause and clause == _clause(new))
            new_heading = _heading(new)
            same_heading = bool(heading and heading == new_heading)
            overlap = len(terms & right_terms[j]) / len(terms | right_terms[j])
            if overlap < (minimum if same_clause or same_heading else max(minimum, 0.36)):
                continue
            comparison = SequenceMatcher(None, left, right_runs[j], autojunk=False)
            cutoff = 0.35 if same_clause or same_heading else 0.64
            if comparison.quick_ratio() < cutoff:
                continue
            similarity = comparison.ratio()
            if similarity < cutoff:
                continue
            # Renumbering can give an old number to an unrelated section.
            # Where headings disagree, require stronger text support for that number.
            conflicting = heading and new_heading and not same_heading
            tier = 3 if same_clause and (not conflicting or similarity >= 0.8) else 2 if same_heading else 1
            pairs.append((-tier, -similarity, abs(i - j), i, j))
    result: dict[int, int] = {}
    used: set[int] = set()
    for _, _, _, i, j in sorted(pairs):
        if i not in result and j not in used:
            result[i] = j
            used.add(j)
    return result


def build_change_records(
    blocks: list[VersionBlock],
    *,
    min_tokens: int = 8,
    min_jaccard: float = 0.2,
) -> list[ChangeRecord]:
    """Build chains over adjacent stored versions, retaining intermediate revisions."""
    by_version: dict[int, list[VersionBlock]] = defaultdict(list)
    for block in blocks:
        if len(tokens(block.text)) >= min_tokens:
            by_version[block.version_number].append(block)
    chains: list[list[VersionBlock]] = []
    active: dict[int, list[VersionBlock]] = {}
    previous: list[VersionBlock] = []
    for _, blocks_for_version in sorted(by_version.items()):
        current = sorted(blocks_for_version, key=lambda b: b.sequence)
        aligned = _alignment(previous, current, min_jaccard)
        following = {j: active[i] for i, j in aligned.items()}
        for j, block in enumerate(current):
            if j not in following:
                following[j] = []
                chains.append(following[j])
            following[j].append(block)
        previous, active = current, following

    return [
        ChangeRecord(
            section_id=chain[0].section_id or next((b.section_id for b in chain if b.section_id), "")
            or f"paragraph {chain[0].sequence + 1}",
            steps=tuple(ChangeStep(b.version_number, b.version_status, b.recorded_at, b.text, b.text_hash, b.section_id)
                        for b in chain),
        )
        for chain in chains
        if len(chain) > 1 and len({(" ".join(b.text.split()), b.section_id) for b in chain}) > 1
    ]


_SIMPLE_DATE = re.compile(
    r"^(?P<dated>dated\s+)?(?:\d{1,2}\s+[a-z]+\s+\d{4}|[a-z]+\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2})[.]?$",
    re.I,
)
_SIGNED = re.compile(r"^signed\s*:", re.I)


def execution_records(versions: list[VersionBlock]) -> list[ChangeRecord]:
    """Retain exact document-date and signature lines from the immutable version body."""
    fields: dict[str, list[ChangeStep]] = defaultdict(list)
    for v in sorted(versions, key=lambda v: v.version_number):
        observed: dict[str, list[str]] = defaultdict(list)
        for line in v.text.splitlines():
            quote = line.strip()
            if _SIGNED.match(quote):
                role = re.search(r"\bPosition:\s*(.+)$", quote, re.I)
                label = f"Signature · {role[1].strip()}" if role else "Signature"
            elif match := _SIMPLE_DATE.fullmatch(quote):
                label = "Dated line" if match["dated"] else "Standalone document date"
            else:
                continue
            observed[label].append(quote)
        for label, lines in observed.items():
            # Multiple indistinguishable dates or signers cannot be aligned reliably.
            if len(lines) != 1:
                continue
            quote = lines[0]
            digest = hashlib.sha256(quote.encode()).hexdigest()
            fields[label].append(ChangeStep(v.version_number, v.version_status, v.recorded_at, quote, digest, label))
    return [
        ChangeRecord(label, tuple(steps))
        for label, steps in fields.items()
        if len(steps) == len(versions) and len({step.text_hash for step in steps}) > 1
    ]


def record_text(title: str, record: ChangeRecord) -> str:
    lines = [title, f"section {record.section_id}"]
    for step in record.steps:
        lines.append(
            f"version {step.version_number} {step.version_status} recorded {step.recorded_at}"
            + (f" section {step.section_id}" if step.section_id and step.section_id != record.section_id else "")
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
