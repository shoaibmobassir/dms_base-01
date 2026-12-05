"""Deterministic binding labels (design doc §22.6).

Rules live in ``legal_systems.yaml`` (lawyer-reviewed). This module only
applies them: given an authority (and, for resolutions, the operative paragraph
cited) and the forum, it returns a label with the reason the lawyer will see.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_CONFIG = Path(__file__).with_name("legal_systems.yaml")


@dataclass(frozen=True)
class BindingLabel:
    label: str
    reason: str

    @property
    def weight(self) -> float:
        return float(config()["labels"].get(self.label, 0.2))

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, "reason": self.reason}


@dataclass(frozen=True)
class Forum:
    """Where the answer will be used. Built from the conversation's matter."""
    legal_system: str | None = None
    court: str | None = None
    matter_id: str | None = None


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    with _CONFIG.open() as fh:
        return yaml.safe_load(fh)


_US_JURISDICTIONS = frozenset({"us", "usa", "u.s.", "united states", "united states of america"})


def forum_from_matter(matter: dict[str, Any] | None) -> Forum:
    if not matter:
        return Forum()
    juris = str(matter.get("jurisdiction") or "").lower()
    system = ("international" if juris == "international" else "india" if juris == "india"
              else "us" if juris in _US_JURISDICTIONS else (juris or None))
    return Forum(legal_system=system, court=matter.get("court"), matter_id=matter.get("matter_id"))


def _india_court(name: str | None) -> str | None:
    n = (name or "").lower()
    for key, spec in config()["india"]["courts"].items():
        if any(alias.lower() in n for alias in spec["names"]):
            return key
    return None


def label_for(authority: dict[str, Any], forum: Forum | None = None, passage: dict[str, Any] | None = None) -> BindingLabel:
    """Label for ``authority`` (normalized dict from the provider) relative to ``forum``.

    ``passage`` is the cited passage (role, lead_verb) when known; for a resolution the
    label is per operative paragraph, so without a passage the label says so.
    """
    forum = forum or Forum()
    cfg = config()
    system = authority.get("legal_system")
    kind = authority.get("kind")

    if system == "international" and kind == "resolution":
        r = cfg["international"]["unsc"]
        reasons = r["reasons"]
        if passage is None:
            return BindingLabel("unknown", reasons["whole"])
        role = passage.get("role")
        if role == "headnote":
            return BindingLabel("not_binding", reasons["headnote"])
        if role == "preamble":
            return BindingLabel("not_binding", reasons["preamble"])
        number = (authority.get("citation") or {}).get("number")
        override = (r.get("overrides") or {}).get(number)
        if override and (not override.get("paras") or passage.get("para") in override["paras"]):
            return BindingLabel(override["label"], " ".join(str(override["reason"]).split()))
        verb = (passage.get("lead_verb") or "").lower()
        ch7 = bool(authority.get("chapter_vii"))
        if verb in r["binding_verbs"]:
            return BindingLabel("binding", reasons["decides_ch7"]) if ch7 else BindingLabel("likely_binding", reasons["decides"])
        if verb in r["likely_binding_verbs"]:
            return BindingLabel("likely_binding", reasons["demands_ch7"]) if ch7 else BindingLabel("unknown", reasons["demands"])
        if verb in r["permissive_verbs"]:
            return BindingLabel("not_binding", reasons["permissive"])
        if verb in r["recommendatory_verbs"]:
            return BindingLabel("recommendatory", reasons["recommendatory"])
        return BindingLabel("not_binding", reasons["other_operative"])

    if system == "international" and authority.get("provider_kind") == "pcij":
        p = cfg["international"]["pcij"]
        role = (passage or {}).get("role") or authority.get("role") or "majority"
        if role in p["opinion_roles"]:
            spec = p["opinion_roles"][role]
            return BindingLabel(spec["label"], spec["reason"])
        rules = p.get({"case": "judgment"}.get(kind, kind)) or p["order"]
        same = bool(forum.matter_id) and forum.matter_id == authority.get("matter_id")
        spec = rules.get("any") or (rules["same_case"] if same else rules["other"])
        return BindingLabel(spec["label"], spec["reason"])

    if system == "india":
        reasons = cfg["india"]["reasons"]
        if kind in ("statute", "regulation"):
            return BindingLabel("binding", reasons["statute"])
        src = _india_court((authority.get("court") or {}).get("name") if isinstance(authority.get("court"), dict) else authority.get("court"))
        dst = _india_court(forum.court)
        if src == "supreme_court":
            return BindingLabel("binding", reasons["supreme_court"])
        if src == "aptel" and dst in cfg["india"]["binding_on"]["aptel"]:
            return BindingLabel("binding", reasons["aptel_on_regulator"])
        if src and dst and src == dst:
            return BindingLabel("persuasive", reasons["same_level"])
        return BindingLabel("persuasive" if src else "unknown", reasons["other"])

    if system == "us":
        return _us_label(authority, forum, passage)

    if forum.legal_system and system and forum.legal_system != system:
        return BindingLabel("persuasive", f"Authority from another legal system ({system}) than the forum's ({forum.legal_system}).")
    return BindingLabel("unknown", "No binding rule configured for this authority and forum.")


# ── United States (plan 38 R7.3) ─────────────────────────────────────────────

_STATES = {
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca", "colorado": "co", "connecticut": "ct",
    "delaware": "de", "district of columbia": "dc", "florida": "fl", "georgia": "ga", "hawaii": "hi", "idaho": "id",
    "illinois": "il", "indiana": "in", "iowa": "ia", "kansas": "ks", "kentucky": "ky", "louisiana": "la", "maine": "me",
    "maryland": "md", "massachusetts": "ma", "michigan": "mi", "minnesota": "mn", "mississippi": "ms", "missouri": "mo",
    "montana": "mt", "nebraska": "ne", "nevada": "nv", "new hampshire": "nh", "new jersey": "nj", "new mexico": "nm",
    "new york": "ny", "north carolina": "nc", "north dakota": "nd", "ohio": "oh", "oklahoma": "ok", "oregon": "or",
    "pennsylvania": "pa", "rhode island": "ri", "south carolina": "sc", "south dakota": "sd", "tennessee": "tn", "texas": "tx",
    "utah": "ut", "vermont": "vt", "virginia": "va", "washington": "wa", "west virginia": "wv", "wisconsin": "wi",
    "wyoming": "wy", "puerto rico": "pr", "guam": "gu", "virgin islands": "vi",
}
# Bluebook abbreviations of states as they appear in district court names ("N.D. Cal.", "E.D. Pa.", "W.D. Wash.").
_BLUEBOOK = {
    "ala": "al", "alaska": "ak", "ariz": "az", "ark": "ar", "cal": "ca", "colo": "co", "conn": "ct", "del": "de", "dc": "dc",
    "fla": "fl", "ga": "ga", "haw": "hi", "idaho": "id", "ill": "il", "ind": "in", "iowa": "ia", "kan": "ks", "ky": "ky",
    "la": "la", "me": "me", "md": "md", "mass": "ma", "mich": "mi", "minn": "mn", "miss": "ms", "mo": "mo", "mont": "mt",
    "neb": "ne", "nev": "nv", "nh": "nh", "nj": "nj", "nm": "nm", "ny": "ny", "nc": "nc", "nd": "nd", "ohio": "oh",
    "okla": "ok", "or": "or", "pa": "pa", "ri": "ri", "sc": "sc", "sd": "sd", "tenn": "tn", "tex": "tx", "utah": "ut",
    "vt": "vt", "va": "va", "wash": "wa", "wva": "wv", "wis": "wi", "wyo": "wy", "pr": "pr", "guam": "gu", "vi": "vi",
}
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
             "ninth": 9, "tenth": 10, "eleventh": 11}
_DISTRICT_TAIL = ("nd", "sd", "ed", "wd", "md", "cd", "nb", "sb", "eb", "wb", "mb", "cb", "d", "b")
_SIDE = {"northern": "n", "southern": "s", "eastern": "e", "western": "w", "middle": "m", "central": "c"}


def _us_cfg() -> dict[str, Any]:
    return config()["us"]


def us_court_id(court: str | None) -> str | None:
    """A CourtListener court id from an id or a court's usual name ("9th Cir.", "S.D.N.Y.", "Supreme Court of the United States")."""
    import re

    if not court:
        return None
    c = court.strip()
    low = c.lower()
    cfg = _us_cfg()
    known = {cfg["federal"]["supreme"], *cfg["federal"]["circuits"], *cfg["state_supreme"]}
    if low in known or us_classify(low)[0] != "unknown":
        return low
    if "supreme court of the united states" in low or low in ("u.s. supreme court", "us supreme court", "supreme court (u.s.)"):
        return "scotus"
    if "d.c. cir" in low or "district of columbia circuit" in low:
        return "cadc"
    if "federal circuit" in low or "fed. cir" in low:
        return "cafc"
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th|d)\s+cir", low) or re.search(r"(" + "|".join(_ORDINALS) + r")\s+circuit", low)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _ORDINALS[m.group(1)]
        return f"ca{n}" if 1 <= n <= 11 else None
    abbr = re.fullmatch(r"([nsewmc])?\.?\s*d\.\s*(.+?)\.?", low)          # "s.d.n.y.", "d. mass."
    m = re.search(r"(northern|southern|eastern|western|middle|central)?\s*district of ([a-z .]+)", low)
    if m:
        state = _STATES.get(m.group(2).strip().rstrip("."))
        if state:
            return state + (_SIDE[m.group(1)] if m.group(1) else "") + "d"
    if abbr:
        letters = re.sub(r"[^a-z]", "", abbr.group(2))
        if letters in _BLUEBOOK:
            return _BLUEBOOK[letters] + (abbr.group(1) or "") + "d"
        for name, st in _STATES.items():
            if letters in (st, "".join(w[0] for w in name.split())) or letters == name.replace(" ", "")[: len(letters)] and len(letters) >= 4:
                return st + (abbr.group(1) or "") + "d"
    for sid, st in cfg["state_supreme"].items():
        name = next((n for n, a in _STATES.items() if a == st), None)
        if name and f"supreme court of {name}" in low:
            return sid
    return None


def us_classify(court_id: str | None) -> tuple[str, str | None]:
    """(kind, region): supreme | circuit (circuit id) | cafc | district (circuit id) | state_supreme (state) |
    state_lower (state) | unknown."""
    if not court_id:
        return "unknown", None
    cid = court_id.lower()
    fed = _us_cfg()["federal"]
    if cid == fed["supreme"]:
        return "supreme", None
    if cid == "cafc":
        return "cafc", None
    if cid in fed["circuits"]:
        return "circuit", cid
    states = {st: circ for circ, sts in fed["circuits"].items() for st in sts}
    for st in sorted(states, key=len, reverse=True):
        if cid.startswith(st) and cid[len(st):] in _DISTRICT_TAIL:
            return "district", states[st]
    supreme = _us_cfg()["state_supreme"]
    if cid in supreme:
        return "state_supreme", supreme[cid]
    prefix = max((k for k in supreme if cid.startswith(k)), key=len, default=None)
    if prefix:
        return "state_lower", supreme[prefix]
    return "unknown", None


def _state_of_federal(kind: str, court_id: str) -> str | None:
    if kind != "district":
        return None
    states = {st for sts in _us_cfg()["federal"]["circuits"].values() for st in sts}
    return next((st for st in sorted(states, key=len, reverse=True) if court_id.startswith(st)), None)


def _us_label(authority: dict[str, Any], forum: Forum, passage: dict[str, Any] | None) -> BindingLabel:
    cfg = _us_cfg()
    reasons = cfg["reasons"]
    role = (passage or {}).get("role") or authority.get("role") or "majority"
    if role in cfg["opinion_roles"]:
        spec = cfg["opinion_roles"][role]
        return BindingLabel(spec["label"], spec["reason"])
    court = authority.get("court")
    src_id = (court.get("id") if isinstance(court, dict) else court) or ""
    src, src_region = us_classify(us_court_id(src_id) or src_id)
    if src == "supreme":
        return BindingLabel("binding", reasons["supreme"])
    if src == "unknown":
        return BindingLabel("unknown", reasons["unknown_court"])
    dst_id = us_court_id(forum.court)
    dst, dst_region = us_classify(dst_id)
    if dst == "unknown":
        return BindingLabel("unknown", reasons["unknown_forum"])
    federal_forum = dst in ("circuit", "district", "cafc")
    if src == "circuit":
        if federal_forum and dst_region == src_region:
            return BindingLabel("binding", reasons["own_circuit"])
        return BindingLabel("persuasive", reasons["other_circuit"] if federal_forum else reasons["federal_on_state"])
    if src == "cafc":
        return BindingLabel("binding", reasons["cafc_own"]) if dst == "cafc" else BindingLabel("persuasive", reasons["cafc_other"])
    if src == "district":
        return BindingLabel("persuasive", reasons["district"] if federal_forum else reasons["federal_on_state"])
    # A state court.
    if federal_forum:
        if src == "state_supreme" and dst == "district" and _state_of_federal(dst, dst_id or "") == src_region:
            return BindingLabel("likely_binding", reasons["state_supreme_in_federal"])
        return BindingLabel("persuasive", reasons["state_other"])
    if src_region != dst_region:
        return BindingLabel("persuasive", reasons["state_other"])
    if src == "state_supreme":
        return BindingLabel("binding", reasons["state_supreme_same"])
    return BindingLabel("persuasive", reasons["state_lower_same"])
