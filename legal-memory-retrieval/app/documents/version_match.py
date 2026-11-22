"""Which stored document a returning file is a version of (plan 40, S1: V6).

A lawyer's file comes back re-saved, through email, marked up by the other side, printed to PDF or renamed. Today only
a file that still carries our identity stamp, or is byte-identical, is recognised; everything else becomes a new
document (S1: 50% right). The cascade, cheapest and surest first:

  1. identity stamp (a copy taken from the DMS)                         → that document            auto
  2. exact bytes (content hash)                                         → that version              auto
  3. same text, with tracked changes rejected or accepted               → that version              auto
  4. weighted 5-word shingles + "own text kept" (the shingles no other document in the matter has: names,
     references, dates, facts) → the closest version, in three bands:
        own text kept ≥ 0.9 and similarity ≥ 0.6     auto     (added as the next version)
        own text kept ≥ 0.4 and similarity ≥ 0.25    suggest  (filed separately; the lawyer is offered "make it a
                                                               new version of …")
        otherwise                                     new document

S1 holdout: 50% → 100% final, 0 wrong auto-attach, 8% asked. ``match`` is pure (no database) so the benchmark runs
the same code the upload pipeline runs.
"""
from __future__ import annotations

import hashlib
import io
import math
import re
from collections import Counter
from dataclasses import dataclass, field

AUTO_OWN, AUTO_SIM, SUGGEST_OWN, FLOOR, IDENTICAL = 0.9, 0.6, 0.4, 0.25, 0.985
MAX_LIBRARY = 4000          # versions compared by text; a larger home is matched by stamp and hash only

_W = re.compile(r"[a-z0-9]+")


@dataclass
class LibraryVersion:
    document_id: str
    version_id: str
    version_number: int
    text: str
    sha256: str | None = None
    title: str = ""


@dataclass
class Match:
    document_id: str | None
    version_id: str | None = None
    relation: str = "new_document"     # same_as_current | older_version | edited_from | new_document
    band: str = "new"                  # auto | suggest | new
    reason: str = ""
    similarity: float = 0.0
    own_kept: float = 0.0
    title: str = ""
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"document_id": self.document_id, "version_id": self.version_id, "relation": self.relation,
                "band": self.band, "reason": self.reason, "similarity": round(self.similarity, 3),
                "own_kept": round(self.own_kept, 3), "title": self.title}


def norm(text: str) -> str:
    return " ".join((text or "").split())


def shingles(text: str, k: int = 5) -> set[str]:
    w = _W.findall((text or "").lower().replace("page", " "))
    return {" ".join(w[i:i + k]) for i in range(max(1, len(w) - k + 1))}


class _Index:
    def __init__(self, lib: list[LibraryVersion]):
        self.sets = [shingles(v.text) for v in lib]
        per_doc: dict[str, set[str]] = {}
        for v, s in zip(lib, self.sets):
            per_doc.setdefault(v.document_id, set()).update(s)
        df = Counter()
        owner: dict[str, set[str]] = {}
        for d, s in per_doc.items():
            df.update(s)
            for g in s:
                owner.setdefault(g, set()).add(d)
        n = len(per_doc)
        self.idf = {g: math.log((n + 1) / (c + 0.5)) for g, c in df.items()}
        self.default_idf = math.log((n + 1) / 0.5)
        self.own = [{g for g in s if len(owner[g]) == 1} for s in self.sets]

    def similarity(self, i: int, q: set[str]) -> float:
        s = self.sets[i]
        w = lambda g: self.idf.get(g, self.default_idf)  # noqa: E731
        return sum(w(g) for g in s & q) / max(1e-9, sum(w(g) for g in s | q))

    def own_kept(self, i: int, q: set[str]) -> float:
        own = self.own[i]
        return len(own & q) / len(own) if own else 0.0


def _latest(lib: list[LibraryVersion], document_id: str) -> int:
    return max(v.version_number for v in lib if v.document_id == document_id)


def _relation(lib: list[LibraryVersion], v: LibraryVersion, identical: bool) -> str:
    if not identical:
        return "edited_from"
    return "same_as_current" if v.version_number == _latest(lib, v.document_id) else "older_version"


def _docx_views(data: bytes | None, text: str) -> tuple[str, str]:
    """(text with tracked changes rejected, text with them accepted); the same text twice for a clean file."""
    if not data or data[:2] != b"PK":
        return text, text
    try:
        from app.documents import docx_review

        if not docx_review.has_revisions(data):
            return text, text
        return _docx_text(docx_review.reject_everything(data)), _docx_text(docx_review.accept_everything(data))
    except Exception:
        return text, text


def _docx_text(data: bytes) -> str:
    import docx

    d = docx.Document(io.BytesIO(data))
    out = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables:
        for row in t.rows:
            for cell in row.cells:
                out += [p.text for p in cell.paragraphs if p.text.strip()]
    return "\n".join(out)


def match(lib: list[LibraryVersion], data: bytes | None, text: str) -> Match:
    """Identify ``data`` (or, for a PDF print or pasted text, only ``text``) against a home's stored versions."""
    if not lib:
        return Match(None, reason="no documents to compare")
    by_doc = {v.document_id: v for v in sorted(lib, key=lambda v: v.version_number)}  # latest per document
    if data:
        try:
            from app.documents.docx_identity import identity

            stamped_doc, stamped_ver = identity(data) if data[:2] == b"PK" else (None, None)
        except Exception:
            stamped_doc, stamped_ver = None, None
        sha = hashlib.sha256(data).hexdigest()
        same = next((v for v in lib if v.sha256 and v.sha256 == sha), None)
        if same:
            return Match(same.document_id, same.version_id, _relation(lib, same, True), "auto", "same file",
                         1.0, 1.0, same.title)
        if stamped_doc and stamped_doc.upper() in by_doc:
            v = next((x for x in lib if x.version_id == stamped_ver), by_doc[stamped_doc.upper()])
            return Match(v.document_id, v.version_id, "edited_from", "auto", "taken from the DMS (identity stamp)",
                         1.0, 1.0, v.title)
    before, after = _docx_views(data, text)
    tracked = before != after
    for view, is_before in ((before, True), (after, False)):
        t = norm(view)
        for v in lib:
            if norm(v.text) == t:
                rel = "edited_from" if (tracked and is_before) else _relation(lib, v, True)
                why = "its untouched text is this version (with tracked changes)" if rel == "edited_from" else "same text"
                return Match(v.document_id, v.version_id, rel, "auto", why, 1.0, 1.0, v.title)
    if len(lib) > MAX_LIBRARY:
        return Match(None, reason="home too large for text matching")
    ix = _Index(lib)
    q = shingles(before) | shingles(after)
    scored = sorted(((ix.similarity(i, q), lib[i].version_number, i) for i in range(len(lib))), reverse=True)
    sim, _, i = scored[0]
    own = ix.own_kept(i, q)
    v = lib[i]
    if sim < FLOOR or own < SUGGEST_OWN:
        return Match(None, similarity=sim, own_kept=own, reason="no stored document is close enough")
    identical = sim >= IDENTICAL
    band = "auto" if identical or (own >= AUTO_OWN and sim >= AUTO_SIM) else "suggest"
    return Match(v.document_id, v.version_id, _relation(lib, v, identical), band,
                 "same text" if identical else "most of its own wording is kept", sim, own, v.title)


def library(conn, home_kind: str, home_id: str) -> list[LibraryVersion]:
    """The stored versions of a home's live documents (a matter, or a workspace container)."""
    rows = conn.execute(
        """
        SELECT v.document_id, v.version_id, v.version_number, coalesce(v.body, '') AS body, v.file_sha256, d.title
        FROM document_versions v JOIN documents d ON d.document_id = v.document_id
        WHERE d.archived_at IS NULL
          AND CASE WHEN %(kind)s = 'matter' THEN d.home_kind = 'matter' AND d.matter_id = %(hid)s
                   ELSE d.home_kind = %(kind)s AND d.home_id = %(hid)s END
        ORDER BY v.document_id, v.version_number
        LIMIT %(cap)s
        """,
        {"kind": home_kind, "hid": home_id, "cap": MAX_LIBRARY + 1},
    ).fetchall()
    return [LibraryVersion(r["document_id"], r["version_id"], int(r["version_number"] or 0), r["body"],
                           r.get("file_sha256"), r.get("title") or "") for r in rows]
