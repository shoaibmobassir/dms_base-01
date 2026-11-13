from __future__ import annotations

import re

MATTER_ID_RE = re.compile(r"\bMTR-\d{4}-\d+\b", re.I)
# Firm matter codes: PIL/HAG/0005/1925, CORP/BLR/0901/2026 (2–6 letter segments).
MATTER_CODE_RE = re.compile(r"\b[A-Z]{2,6}/[A-Z]{2,6}/\d{3,4}/\d{4}\b")
EXACT_HINT_RE = re.compile(
    r"\b(matter code|what happened in|document id|doc-\d+)\b",
    re.I,
)

CHANNEL_WEIGHTS = {
    "metadata": 1.5,
    "keyword": 1.2,
    "vector": 0.75,
    "graph": 0.9,
}

# Cosine levels for MiniLM (kept for callers that name them). The levels in use come from the firm's embedding
# profile (app/embeddings/profiles.py), since each model spreads its scores differently.
VECTOR_MIN_SCORE = 0.42
# If FTS+metadata are empty, only keep vector if the top hit is at least this confident.
VECTOR_ABSTAIN_SCORE = 0.50


def is_exact_lookup(query: str) -> bool:
    return bool(MATTER_ID_RE.search(query) or MATTER_CODE_RE.search(query) or EXACT_HINT_RE.search(query))


def filter_vector_hits(hits: list[dict], lexical_empty: bool) -> list[dict]:
    from app.embeddings.profiles import current_profile

    profile = current_profile()
    kept = [h for h in hits if float(h.get("score") or 0) >= profile.vector_min_score]
    if lexical_empty:
        kept = [h for h in kept if float(h.get("score") or 0) >= profile.vector_abstain_score]
    return kept
