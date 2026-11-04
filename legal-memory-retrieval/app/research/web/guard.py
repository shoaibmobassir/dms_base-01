"""What may leave the firm in a web search (plan 38, phase 4).

Only a search query and public URLs are ever sent. Before a query goes:

- **Names stay in.** The names tied to the matters in play — the turn's scoped matters and every restricted matter the
  member can see — are confidential: client (and aliases, with and without "Private Limited" and the like), opposing
  party, matter title, matter code and number, the people on the matter. A query naming one is not sent; the model is
  told to search for the legal issue in general terms. Names the firm lists as public (``web.public_names``) may go.
- **Personal data is always removed**: e-mail addresses, phone numbers, PAN and Aadhaar numbers.

The refusal and the audit row say how many names were found, never which.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_SUFFIXES = re.compile(r"\b(private limited|pvt\.? ltd\.?|limited|ltd\.?|llp|inc\.?|plc|corporation|corp\.?|"
                       r"company|co\.?|gmbh|s\.a\.|ag)\s*$", re.I)
# A first word this common is not a name on its own ("Central Transmission Utility" is; "central" is not).
_COMMON = frozenset("""central national state states united first global international general indian india new great
    royal bank power energy capital growth fund partners holdings group services solutions technologies the
    league council nations""".split())
_PERSONAL = [
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),                       # e-mail
    re.compile(r"(?<!\w)\+?\d[\d\s().-]{8,}\d(?!\w)"),              # phone-like runs of digits
    re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),                          # PAN
    re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"),                       # Aadhaar
]


def _norm(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9]+", (text or "").lower())) + " "


def _variants(name: str) -> set[str]:
    name = " ".join((name or "").split())
    if len(name) < 3:
        return set()
    out = {name}
    bare = _SUFFIXES.sub("", name).strip(" ,")
    if bare and bare != name:
        out.add(bare)
    words = bare.split()
    if len(words) >= 2 and len(words[0]) >= 4 and words[0].lower() not in _COMMON:
        out.add(words[0])
    return {v for v in out if len(v.strip()) >= 3}


def sensitive_terms(conn, member_id: str | None, matter_ids: list[str]) -> set[str]:
    """Normalised confidential names for this member and these matters (plus every restricted matter they can see)."""
    from app.api.acl import ACL_CLAUSE
    from app.firm import settings as firm_settings

    rows = conn.execute(
        f"""SELECT m.matter_id, m.title, m.matter_code, m.matter_number, m.opposing_party,
                   cl.name AS client_name, coalesce(cl.aliases, '{{}}') AS aliases,
                   (SELECT array_agg(mb.name) FROM matter_members mm JOIN members mb ON mb.member_id = mm.member_id
                     WHERE mm.matter_id = m.matter_id) AS team
            FROM matters m JOIN clients cl ON cl.client_id = m.client_id
            LEFT JOIN permissions p ON p.matter_id = m.matter_id
            WHERE {ACL_CLAUSE} AND (m.matter_id = ANY(%(ids)s) OR coalesce(p.restricted, FALSE))""",
        {"ids": list(matter_ids or []), "member_id": member_id}).fetchall()
    names: set[str] = set()
    for r in rows:
        for value in [r["client_name"], r["opposing_party"], (r["title"] or "").split(" — ")[0], r["matter_code"],
                      r["matter_number"], *(r["aliases"] or []), *(r["team"] or [])]:
            names |= _variants(str(value or ""))
    public = {_norm(x).strip() for x in str(firm_settings.get(conn, "web.public_names") or "").split(",") if x.strip()}
    return {t for t in (_norm(n).strip() for n in names) if t and t not in public and len(t) >= 3}


@dataclass
class GuardResult:
    sendable: bool
    query: str           # with personal data removed
    names_found: int
    personal_removed: int


def check(query: str, terms: set[str]) -> GuardResult:
    removed = 0
    cleaned = query
    for rx in _PERSONAL:
        cleaned, n = rx.subn(" ", cleaned)
        removed += n
    cleaned = " ".join(cleaned.split())[:400]
    q = _norm(cleaned)
    found = sum(1 for t in terms if f" {t} " in q)
    return GuardResult(sendable=found == 0 and bool(cleaned.strip()), query=cleaned, names_found=found,
                       personal_removed=removed)
