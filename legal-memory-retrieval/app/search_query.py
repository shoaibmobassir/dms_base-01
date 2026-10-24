"""What a person types in a search box, read as words plus filters (plan 21, S12).

    indemnity "limitation of liability" type:agreement status:final after:2026-01-01 -draft

Words, "exact phrases", OR and -exclusions go to the full-text search. ``name:value`` pairs become
filters when the name is one we know; anything else stays a word, so a clause number like ``12:30``
or a citation still searches as text. Values with spaces are quoted: ``author:"Helena Voss"``.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from datetime import date

# operator -> (what it filters, example)
DOCUMENT_OPERATORS: dict[str, tuple[str, str]] = {
    "type": ("Document class", "type:agreement"),
    "status": ("Status", "status:final"),
    "author": ("Author", 'author:"Helena Voss"'),
    "matter": ("Matter number, reference or words of its title", "matter:00901-0004"),
    "client": ("Client number or name", "client:00901"),
    "number": ("Document number", "number:85423"),
    "title": ("Words in the name only", "title:lease"),
    "folder": ("Folder", "folder:pleadings"),
    "ext": ("File type", "ext:pdf"),
    "tag": ("A tag someone put on the document", "tag:closing"),
    "before": ("Dated before", "before:2026-04-01"),
    "after": ("Dated on or after", "after:2026-01-01"),
    "date": ("Dated on a day, in a month or in a year", "date:2026-03"),
    "is": ("checkedout, mine, favourite, recent, official, private", "is:checkedout"),
}
MATTER_OPERATORS: dict[str, tuple[str, str]] = {
    "status": ("Status", "status:open"),
    "client": ("Client number or name", "client:00901"),
    "practice": ("Practice area", "practice:disputes"),
    "type": ("Matter type", "type:litigation"),
    "lead": ("Lead", 'lead:"Helena Voss"'),
    "court": ("Court", 'court:"Delhi High Court"'),
    "opposing": ("Other side", "opposing:globex"),
    "before": ("Opened before", "before:2026-04-01"),
    "after": ("Opened on or after", "after:2026-01-01"),
    "is": ("mine, pinned", "is:mine"),
}
ALIASES = {"class": "type", "doctype": "type", "by": "author", "no": "number", "num": "number", "filetype": "ext", "extension": "ext",
           "since": "after", "from": "after", "until": "before", "to": "before", "in": "matter", "name": "title", "area": "practice",
           "partner": "lead", "against": "opposing"}
IS_DOCUMENT = {"checkedout": "checked_out", "checked-out": "checked_out", "mine": "mine", "favourite": "favourite", "favorite": "favourite",
               "starred": "favourite", "recent": "recent", "official": "official", "private": "private"}
IS_MATTER = {"mine": "mine", "pinned": "pinned"}
_PAIR = re.compile(r"^(-?)([A-Za-z][A-Za-z_]*):(.+)$", re.S)
_DATE = re.compile(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$")


@dataclass
class Parsed:
    text: str = ""                                      # what is left for the full-text search
    filters: dict[str, list[str]] = field(default_factory=dict)
    excluded: dict[str, list[str]] = field(default_factory=dict)   # -type:draft
    flags: list[str] = field(default_factory=list)      # from is:
    problems: list[str] = field(default_factory=list)   # said back to the person, never an error

    def chips(self) -> list[dict]:
        """The filters as the page shows them, each removable."""
        out = [{"operator": k, "value": v, "negated": False} for k, vs in self.filters.items() for v in vs]
        out += [{"operator": k, "value": v, "negated": True} for k, vs in self.excluded.items() for v in vs]
        out += [{"operator": "is", "value": f, "negated": False} for f in self.flags]
        return out


def _tokens(q: str) -> list[str]:
    """Split on spaces, keeping "quoted phrases" and name:"quoted value" whole (quotes kept on phrases)."""
    out, buf, quoted = [], "", False
    for ch in q.strip():
        if ch == '"':
            quoted = not quoted
            buf += ch
        elif ch.isspace() and not quoted:
            if buf:
                out.append(buf)
            buf = ""
        else:
            buf += ch
    if buf:
        out.append(buf + ('"' if quoted else ""))  # an unclosed quote closes at the end
    return out


def day_range(value: str) -> tuple[date, date] | None:
    """``2026`` / ``2026-03`` / ``2026-03-09`` as the first day and the day after the last."""
    m = _DATE.match(value.strip())
    if not m:
        return None
    y, mo, d = int(m.group(1)), m.group(2), m.group(3)
    try:
        if d:
            start = date(y, int(mo), int(d))
            return start, date.fromordinal(start.toordinal() + 1)
        if mo:
            start = date(y, int(mo), 1)
            return start, date(y + (int(mo) == 12), int(mo) % 12 + 1, 1)
        return date(y, 1, 1), date(y + 1, 1, 1)
    except ValueError:
        return None


def parse(q: str | None, kind: str = "document") -> Parsed:
    operators = DOCUMENT_OPERATORS if kind == "document" else MATTER_OPERATORS
    is_values = IS_DOCUMENT if kind == "document" else IS_MATTER
    out = Parsed()
    words: list[str] = []
    for token in _tokens(q or ""):
        m = _PAIR.match(token)
        name = ALIASES.get(m.group(2).lower(), m.group(2).lower()) if m else None
        if not m or name not in operators:
            words.append(token)
            continue
        negated, raw = bool(m.group(1)), m.group(3)
        try:
            value = " ".join(shlex.split(raw)) if '"' in raw else raw
        except ValueError:
            value = raw.replace('"', "")
        value = value.strip()
        if not value:
            continue
        if name == "is":
            flag = is_values.get(value.lower())
            if flag is None:
                out.problems.append(f"is:{value} is not something we can filter by (try {', '.join(sorted(set(is_values.values())))})")
            elif negated:
                out.problems.append(f"-is:{value} is not supported")
            elif flag not in out.flags:
                out.flags.append(flag)
            continue
        if name in ("before", "after", "date") and day_range(value) is None:
            out.problems.append(f"{name}:{value} is not a date (write 2026, 2026-03 or 2026-03-09)")
            continue
        (out.excluded if negated else out.filters).setdefault(name, []).append(value)
    out.text = " ".join(words).strip()
    return out


def split_tokens(q: str | None, kind: str = "document") -> tuple[list[str], str]:
    """The operator tokens of a query (``type:agreement``, ``-status:draft``) and the free words that are left,
    each kept exactly as typed. Lets another layer read the words without touching what the person already filtered by."""
    table = DOCUMENT_OPERATORS if kind == "document" else MATTER_OPERATORS
    ops: list[str] = []
    words: list[str] = []
    for token in _tokens(q or ""):
        m = _PAIR.match(token)
        if m and ALIASES.get(m.group(2).lower(), m.group(2).lower()) in table:
            ops.append(token)
        else:
            words.append(token)
    return ops, " ".join(words).strip()


def operators(kind: str = "document") -> list[dict]:
    table = DOCUMENT_OPERATORS if kind == "document" else MATTER_OPERATORS
    return [{"operator": k, "filters": what, "example": example} for k, (what, example) in table.items()]


def text_groups(text: str) -> list[list[tuple[str, bool]]]:
    """The words left after the filters, as alternatives (split at OR) of terms that must all match.

    Each term is ``(text, excluded)``: a word, or a "quoted phrase" taken whole; a leading minus excludes it.
    """
    groups: list[list[tuple[str, bool]]] = [[]]
    for token in _tokens(text or ""):
        if token == "OR":
            groups.append([])
            continue
        excluded = token.startswith("-") and len(token) > 1
        term = (token[1:] if excluded else token).strip('"').strip()
        if term:
            groups[-1].append((term, excluded))
    return [g for g in groups if g]


def text_clause(text: str, params: dict, term_sql, key: str = "t") -> str | None:
    """SQL for the free words: ``term_sql(param_name)`` says how one term is matched (it reads ``%(param_name)s``,
    an ILIKE pattern). None when there are no words."""
    alternatives = []
    for gi, group in enumerate(text_groups(text)):
        parts = []
        for ti, (term, excluded) in enumerate(group):
            name = f"sq_{key}_{gi}_{ti}"
            params[name] = f"%{term}%"
            parts.append(f"NOT coalesce({term_sql(name)}, false)" if excluded else term_sql(name))
        alternatives.append("(" + " AND ".join(parts) + ")")
    if not alternatives:
        return None
    return "(" + " OR ".join(alternatives) + ")"


# ── SQL ──────────────────────────────────────────────────────────────────────

def _any(column_sql: str, values: list[str], params: dict, key: str, *, exact: bool = False) -> str:
    """(col ILIKE v1 OR col ILIKE v2 ...): several values of one operator widen the search."""
    parts = []
    for i, v in enumerate(values):
        name = f"sq_{key}_{i}"
        params[name] = v if exact else f"%{v}%"
        parts.append(f"{column_sql} {'=' if exact else 'ILIKE'} %({name})s")
    return "(" + " OR ".join(parts) + ")"


def document_clauses(p: Parsed, params: dict, d: str = "d", m: str = "m") -> list[str]:
    """WHERE clauses for a parsed document query. The query must join matters as ``m`` and have ``member_id`` in params."""
    out: list[str] = []
    columns = {
        "type": f"{d}.document_type", "status": f"{d}.status", "author": f"{d}.author_name", "title": f"{d}.title",
        "folder": f"coalesce({d}.folder_path, '')",
        "matter": f"(coalesce({m}.matter_number, '') || ' ' || coalesce({m}.matter_code, '') || ' ' || coalesce({m}.title, ''))",
        "client": f"(coalesce({m}.client_name, '') || ' ' || coalesce((SELECT c.client_number FROM clients c WHERE c.client_id = {m}.client_id), ''))",
    }
    for source, negate in ((p.filters, False), (p.excluded, True)):
        for name, values in source.items():
            tag = f"{'x' if negate else 'f'}{name}"
            if name in columns:
                clause = _any(columns[name], values, params, tag)
            elif name == "number":
                nums = [int(v.split(".")[0]) for v in values if v.split(".")[0].isdigit()]
                if not nums:
                    p.problems.append("number: takes a document number, e.g. number:85423")
                    continue
                params[f"sq_{tag}"] = nums
                clause = f"{d}.doc_number = ANY(%(sq_{tag})s)"
            elif name == "tag":
                params[f"sq_{tag}"] = [v.lstrip("#").strip().lower() for v in values]
                clause = (f"EXISTS (SELECT 1 FROM document_tags dt WHERE dt.document_id = {d}.document_id "
                          f"AND lower(dt.tag) = ANY(%(sq_{tag})s))")
            elif name == "ext":
                params[f"sq_{tag}"] = [f"%.{v.lstrip('.').lower()}" for v in values]
                clause = (f"(lower({d}.title) LIKE ANY(%(sq_{tag})s) OR EXISTS (SELECT 1 FROM document_versions sv "
                          f"WHERE sv.version_id = {d}.current_version_id AND lower(coalesce(sv.storage_uri, '')) LIKE ANY(%(sq_{tag})s)))")
            elif name in ("before", "after", "date"):
                parts = []
                for i, v in enumerate(values):
                    start, end = day_range(v)  # checked in parse()
                    a, b = f"sq_{tag}_{i}a", f"sq_{tag}_{i}b"
                    params[a], params[b] = start, end
                    parts.append({"before": f"{d}.doc_date < %({a})s", "after": f"{d}.doc_date >= %({a})s",
                                  "date": f"({d}.doc_date >= %({a})s AND {d}.doc_date < %({b})s)"}[name])
                clause = "(" + " OR ".join(parts) + ")"
            else:
                continue
            out.append(f"NOT coalesce({clause}, false)" if negate else clause)
    flag_sql = {
        "checked_out": f"EXISTS (SELECT 1 FROM document_checkouts sc WHERE sc.document_id = {d}.document_id)",
        "mine": f"""(EXISTS (SELECT 1 FROM document_versions sv WHERE sv.document_id = {d}.document_id AND sv.created_by_member_id = %(member_id)s)
                     OR EXISTS (SELECT 1 FROM upload_batch_files sf JOIN upload_batches sb ON sb.batch_id = sf.batch_id
                                WHERE sf.document_id = {d}.document_id AND sb.created_by = %(member_id)s))""",
        "favourite": f"EXISTS (SELECT 1 FROM member_favourites sf WHERE sf.member_id = %(member_id)s AND sf.object_type = 'document' AND sf.object_id = {d}.document_id)",
        "recent": f"EXISTS (SELECT 1 FROM member_recents sr WHERE sr.member_id = %(member_id)s AND sr.object_type = 'document' AND sr.object_id = {d}.document_id)",
        "official": f"EXISTS (SELECT 1 FROM document_versions sv WHERE sv.document_id = {d}.document_id AND sv.is_official)",
        "private": f"EXISTS (SELECT 1 FROM document_access sa WHERE sa.document_id = {d}.document_id)",
    }
    out += [flag_sql[f] for f in p.flags if f in flag_sql]
    return out


def matter_clauses(p: Parsed, params: dict, m: str = "m") -> list[str]:
    """WHERE clauses for a parsed matter query (``member_id`` in params)."""
    out: list[str] = []
    columns = {
        "status": f"{m}.status", "practice": f"{m}.practice_area", "type": f"{m}.matter_type", "court": f"coalesce({m}.court, '')",
        "opposing": f"coalesce({m}.opposing_party, '')",
        "client": f"(coalesce({m}.client_name, '') || ' ' || coalesce((SELECT c.client_number FROM clients c WHERE c.client_id = {m}.client_id), ''))",
    }
    for source, negate in ((p.filters, False), (p.excluded, True)):
        for name, values in source.items():
            tag = f"{'x' if negate else 'f'}{name}"
            if name in columns:
                clause = _any(columns[name], values, params, tag)
            elif name == "lead":
                clause = (f"EXISTS (SELECT 1 FROM matter_members sl JOIN members sp ON sp.member_id = sl.member_id WHERE sl.matter_id = {m}.matter_id "
                          f"AND lower(sl.role_on_matter) = 'lead' AND {_any('sp.name', values, params, tag)})")
            elif name in ("before", "after"):
                parts = []
                for i, v in enumerate(values):
                    start, _end = day_range(v)
                    a = f"sq_{tag}_{i}"
                    params[a] = start
                    parts.append(f"{m}.opened_date {'<' if name == 'before' else '>='} %({a})s")
                clause = "(" + " OR ".join(parts) + ")"
            else:
                continue
            out.append(f"NOT coalesce({clause}, false)" if negate else clause)
    if "mine" in p.flags:
        out.append(f"EXISTS (SELECT 1 FROM matter_members sm WHERE sm.matter_id = {m}.matter_id AND sm.member_id = %(member_id)s "
                   "AND (sm.ended_at IS NULL OR sm.ended_at >= current_date))")
    if "pinned" in p.flags:
        out.append(f"EXISTS (SELECT 1 FROM member_pins sp WHERE sp.matter_id = {m}.matter_id AND sp.member_id = %(member_id)s)")
    return out
