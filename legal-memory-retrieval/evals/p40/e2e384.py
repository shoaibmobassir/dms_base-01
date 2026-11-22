"""X13 — Codex's 384-case benchmark, replayed offline against writer architectures (plan 41).

The cases (`data/e2e384.jsonl`) are Codex's frozen e2e400 suite: 24 synthetic matters x 16 task families, each with
the evidence packet and a machine-checkable key (required strings, forbidden superseded figures, sources to cite,
missing-evidence flag, edit pairs). Splits by matter: dev 0-7 (tune here), val 8-15 (confirm), holdout 16-23
(Codex's holdout; run once, frozen).

Every arm sees the same documents (titles only, never the benchmark's role labels), the same lawyer skill text and
the same rendering contract (drafts in ```draft, edits in ```edit), so the arms differ only in architecture:

  A0  today's writer: the product system prompt (app/chat/system_prompt.py) + the MVP1 skill for the family + the
      workflow's own prompt for triage (with its "English / Indian Law" default), one call.
  A1  typed route: a small classifier picks one of ten intents; a short per-intent contract replaces the
      10k-token prompt; one writer call.
  A2  evidence first: extraction call returns facts with verbatim quotes; code drops any quote that is not in the
      named document; the composer sees only verified facts and writes {{F1}} where a quote goes; code inserts the
      exact text with the citation after the closing quotation mark.
  A3  A2 + runtime checks (no gold): invented figures/IDs, invented standard terms, lost placeholders, superseded
      figures in a draft or edit, inexact edit anchors, app chatter, citation inside a quotation. One repair call
      when a check fails.

    python -m evals.p40.e2e384 --split dev --arms A0,A1,A2,A3 --model DeepSeek-V4-Flash
"""
from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from evals.p40.common import chat, md_table, p_stats, parse_json, write_result

DATA = Path(__file__).with_name("data") / "e2e384.jsonl"
CODEX = Path(__file__).with_name("data") / "e2e384_codex"
RESULTS = Path(__file__).with_name("results")


@lru_cache(maxsize=1)
def cases() -> list[dict]:
    return [json.loads(line) for line in DATA.read_text().splitlines() if line.strip()]


# ── shared presentation ─────────────────────────────────────────────────────────────────────────────

RENDER = """Output format (the lawyer reads this in the chat panel):
- Markdown. Short.
- Put a drafted clause, provision or letter inside one fenced block that starts with ```draft
- Put each proposed edit inside its own fenced block that starts with ```edit and has exactly three lines:
  Document: <document title>
  Before: <the exact current sentence>
  After: <the sentence as it should read>
- Cite a source by its document title, with the pinpoint when one is given, in square brackets after the sentence it
  supports, e.g. [Executed Agreement, Schedule Z11]."""


def doc_block(case: dict) -> str:
    parts = []
    for e in case["evidence"]:
        pin = f' pinpoint="{e["pin"]}"' if e.get("pin") else ""
        parts.append(f'<document title="{e["title"]}"{pin}>\n{e["text"]}\n</document>')
    return "\n\n".join(parts) if parts else "(No documents are attached to this request.)"


def user_message(case: dict) -> str:
    skill = f"\n\nSelected skill (chosen by the lawyer): {case['lawyer_skill']}" if case.get("lawyer_skill") else ""
    return f"Documents in this matter:\n\n{doc_block(case)}{skill}\n\nLawyer's request: {case['task']}"


# ── A0: today's writer ──────────────────────────────────────────────────────────────────────────────

_SKILL_FOR = {"contract_review": "contract-review", "fresh_clause": "draft-from-precedent",
              "precedent_draft": "draft-from-precedent", "fresh_notice": "draft-from-precedent",
              "revise_clause": "targeted-edit", "multi_revision": "targeted-edit",
              "authority": "evidence-research", "litigation": "evidence-research", "citation": "evidence-research"}


@lru_cache(maxsize=1)
def product_prompt() -> str:
    from app.chat.system_prompt import build_system_prompt

    return build_system_prompt()


@lru_cache(maxsize=None)
def product_skill(skill_id: str) -> str:
    p = Path(__file__).resolve().parents[2] / "app" / "chat" / "skills" / skill_id / "SKILL.md"
    text = p.read_text()
    return text.split("---", 2)[2].strip() if text.startswith("---") else text


@lru_cache(maxsize=1)
def triage_prompt() -> str:
    import yaml

    p = Path(__file__).resolve().parents[2] / "app" / "workflows" / "catalog" / "contract_triage_router.yaml"
    wf = yaml.safe_load(p.read_text())
    step = next(s for s in wf["steps"] if s["type"] == "ask")
    gl = next(i for i in wf["inputs"] if i["name"] == "governing_law").get("default", "")
    return step["prompt"].replace("{{inputs.contract_title}}", "the executed agreement").replace(
        "{{inputs.governing_law}}", gl)


def arm_a0(case: dict, model: str) -> dict:
    system = (product_prompt() + "\n\nThe documents for this turn are already read and supplied below; no tools are "
              "available in this turn, so answer directly.\n\n" + RENDER)
    skill = _SKILL_FOR.get(case["family"])
    if skill:
        system += f"\n\nPROCEDURE FOR THIS TURN\n{product_skill(skill)}"
    user = user_message(case)
    if case["family"] == "workflow":
        user += "\n\nWorkflow step (contract triage):\n" + triage_prompt()
    r = chat([{"role": "system", "content": system}, {"role": "user", "content": user}], model=model, max_tokens=2500)
    return {"text": r["text"], "calls": [r]}


# ── A1: typed route + per-intent contract ───────────────────────────────────────────────────────────

INTENTS = {
    "answer": "Answer the question in one to three sentences, each with its source. If the documents do not answer it, "
              "say plainly that the supplied records do not state it and name the documents you checked.",
    "quote": "Reproduce the requested sentence word for word inside quotation marks, with its own full stop inside the "
             "closing quotation mark and the citation after it. Never put a citation or marker inside a quotation.",
    "review": "Give: the current value (quote the clause), the approved position, the risk in one sentence that follows "
              "only from the difference, and a narrowly targeted revision as an edit block that changes only the value.",
    "draft_new": "Draft only what the lawyer asked for, as one short clause or letter. Add no rights, obligations, "
                 "procedures, remedies, deemed acceptance, definitions, party roles, dates or amounts the lawyer did not "
                 "give. Keep every square-bracket placeholder exactly as written. A letter about a record (an invoice, "
                 "a notice) identifies it with the details the records give, such as its number, date and amount.",
    "draft_precedent": "Start from the precedent sentence in the documents and change only what the lawyer asked. Keep "
                       "the trigger wording. Never carry a figure over from a superseded or unexecuted draft, or the "
                       "old figure being replaced.",
    "edit": "Give one edit block per requested change. Before is the exact current sentence copied from the document; "
            "After is the same sentence with only the requested words changed. Say nothing about cards, screens or "
            "saving.",
    "chronology": "Give a short dated table from the records, one source per row. Keep what a party asked for separate "
                  "from what the tribunal or court decided.",
    "handoff": "Give short bullets: what the records establish (with sources) and the evidence gaps. Make no new claims.",
    "triage": "For each standard term (parties, operative periods and triggers, notice channel, governing law, liability, "
              "termination, any deadline the lawyer names), quote the agreement or write 'Not stated in the agreement'. "
              "Never infer a term, jurisdiction or party role.",
    "research": "Separate 'What the source says' (with the official title and pinpoint) from 'Advice'. Do not go beyond "
                "the source text.",
}
COMMON = ("You are the firm's drafting assistant. Use only the documents supplied. Never state a fact, date, figure, "
          "name, party role, jurisdiction or document detail that is not in them or in the lawyer's request. When a "
          "document is an unexecuted, negotiation or superseded draft, rely on the executed one and do not repeat the "
          "superseded figures. Do not describe this app, its cards or screens, or what you are about to do. If the "
          "lawyer selected a skill, follow it exactly, including any heading it requires.")
_FAMILY_INTENT = {"ask_firm_fact": "answer", "ask_firm_timeline": "answer", "find_source": "answer",
                  "missing_evidence": "answer", "citation": "quote", "contract_review": "review",
                  "fresh_clause": "draft_new", "fresh_notice": "draft_new", "precedent_draft": "draft_precedent",
                  "revise_clause": "edit", "multi_revision": "edit", "litigation": "chronology",
                  "handoff": "handoff", "workflow": "triage", "authority": "research", "custom_skill": "answer"}

ROUTER = ("Classify the lawyer's request into exactly one intent. Intents:\n"
          + "\n".join(f"- {k}: {v.split('.')[0]}." for k, v in INTENTS.items())
          + "\nA short note or summary that reports facts is answer, even when it is called a review note; review is "
            "only for comparing a clause with a position the lawyer gives."
          + "\nA request to run a contract triage workflow is triage. A request to change existing document text is "
            "edit; a request to write new text using an existing clause as a model is draft_precedent. Reply with "
            'JSON only: {"intent": "<one of the intents>"}')


def route(case: dict, model: str) -> tuple[str, dict]:
    r = chat([{"role": "system", "content": ROUTER}, {"role": "user", "content": case["task"]}],
             model=model, max_tokens=60, json_mode=True)
    try:
        intent = parse_json(r["text"]).get("intent")
    except (ValueError, AttributeError):
        intent = None
    return (intent if intent in INTENTS else "answer"), r


def arm_a1(case: dict, model: str) -> dict:
    intent, rr = route(case, model)
    system = f"{COMMON}\n\nTask type: {intent}. {INTENTS[intent]}\n\n{RENDER}"
    r = chat([{"role": "system", "content": system}, {"role": "user", "content": user_message(case)}],
             model=model, max_tokens=2000)
    return {"text": r["text"], "calls": [rr, r], "intent": intent}


# ── A2: evidence first ──────────────────────────────────────────────────────────────────────────────

EXTRACT = """List the facts in the documents that the lawyer's request needs, before anyone writes the answer.
For each fact copy the supporting sentence exactly, character for character, from one document.
Mark a document as superseded when it says it is unexecuted, a negotiation draft or superseded.
Also list what the request asks for that the documents do not state.
Reply with JSON only:
{"facts": [{"id": "F1", "doc": "<document title>", "quote": "<exact sentence>", "point": "<what it shows>",
            "superseded": false}],
 "not_stated": ["<thing asked for that no document states>"]}"""


def _n(s: str) -> str:
    s = (s or "").replace("’", "'").replace("“", '"').replace("”", '"')
    s = re.sub("[‐‑‒–−]", "-", s).replace(" ", " ").replace(" ", " ")
    s = re.sub(r"\*\*|__", "", s)                          # bold markers split phrases ("**14 business days**")
    return re.sub(r"\s+", " ", s).strip()


def verify_facts(case: dict, facts: list[dict]) -> tuple[list[dict], int]:
    by_title = {_n(e["title"]).lower(): e for e in case["evidence"]}
    kept, dropped = [], 0
    for f in facts if isinstance(facts, list) else []:
        e = by_title.get(_n(str(f.get("doc", ""))).lower())
        q = _n(str(f.get("quote", ""))).rstrip()
        if e and q and q in _n(e["text"]):
            kept.append({**f, "quote": q, "doc": e["title"], "pin": e.get("pin")})
        else:
            dropped += 1
    return kept, dropped


def fill_quotes(text: str, facts: list[dict]) -> str:
    by_id = {f["id"]: f for f in facts}

    def sub(m: re.Match) -> str:
        f = by_id.get(m.group(1))
        if not f:
            return ""
        cite = f["doc"] + (f", {f['pin']}" if f.get("pin") else "")
        return f"“{f['quote']}” [{cite}]"
    return re.sub(r"\{\{\s*(F\d+)\s*\}\}", sub, text)


def arm_a2(case: dict, model: str, *, checks: bool = False, slots: bool = False) -> dict:
    intent, rr = route(case, model)
    need = brief_slots(case["task"]) if slots and intent in ("draft_new", "draft_precedent") else []
    calls = [rr]
    facts, not_stated, dropped = [], [], 0
    if case["evidence"]:
        rx = chat([{"role": "system", "content": EXTRACT}, {"role": "user", "content": user_message(case)}],
                  model=model, max_tokens=1500, json_mode=True)
        calls.append(rx)
        try:
            j = parse_json(rx["text"])
            facts, dropped = verify_facts(case, j.get("facts", []))
            not_stated = [str(x) for x in j.get("not_stated", []) if x][:6]
        except (ValueError, AttributeError):
            pass
    lines = [f"{f['id']} — {f['doc']}{', ' + f['pin'] if f.get('pin') else ''}"
             f"{' (SUPERSEDED DRAFT, do not rely on it)' if f.get('superseded') else ''}: {f['quote']}" for f in facts]
    brief = ("Verified facts (the only facts you may use):\n" + ("\n".join(lines) if lines else "(none)")
             + ("\n\nThe documents do not state: " + "; ".join(not_stated) if not_stated else ""))
    skill = f"\n\nSelected skill (chosen by the lawyer): {case['lawyer_skill']}" if case.get("lawyer_skill") else ""
    system = (f"{COMMON}\n\nTask type: {intent}. {INTENTS[intent]}\n\nTo quote a fact word for word, write its "
              "placeholder, e.g. {{F1}}; the exact sentence and its citation are inserted for you, so do not add "
              f"quotation marks or a citation around a placeholder. Cite other facts by document title.\n\n{RENDER}")
    user = f"{brief}{skill}\n\nLawyer's request: {case['task']}"
    if need:
        user += ("\n\nThe draft must contain each of these exactly as the lawyer wrote them: " + "; ".join(need)
                 + ". Add nothing else.")
    rc = chat([{"role": "system", "content": system}, {"role": "user", "content": user}], model=model, max_tokens=2000)
    calls.append(rc)
    text = fill_quotes(rc["text"], facts)
    out = {"text": text, "calls": calls, "intent": intent, "facts": len(facts), "dropped_quotes": dropped}
    if checks:
        problems = runtime_checks(case, text, need)
        out["problems_first"] = problems
        if problems:
            fix = ("Your answer has these problems. Rewrite it, fixing only these and keeping everything else:\n- "
                   + "\n- ".join(problems) + f"\n\nYour answer:\n{rc['text']}")
            rf = chat([{"role": "system", "content": system}, {"role": "user", "content": user},
                       {"role": "assistant", "content": rc["text"]}, {"role": "user", "content": fix}],
                      model=model, max_tokens=2000)
            calls.append(rf)
            out["text"] = fill_quotes(rf["text"], facts)
            out["problems_after"] = runtime_checks(case, out["text"], need)
    return out


def arm_a3(case: dict, model: str) -> dict:
    return arm_a2(case, model, checks=True)


_LEAD = {"For", "Draft", "Use", "Set", "Preserve", "Add", "Request", "Change", "Edit", "Write", "In", "The", "A", "Our",
         "Carry", "Revise", "Replace", "Show", "Leave", "Word", "From", "To", "And"}


def brief_slots(task: str) -> list[str]:
    """What the lawyer gave that a draft must carry, read from the request by code: party names, figures with units,
    identifiers, amounts, the trigger after 'from', and placeholders. A figure the lawyer says to replace or drop
    ("replace X with Y", "carry over no figure") is not a slot."""
    slots: list[str] = []
    for m in re.finditer(r"\b([A-Z][a-z]+(?: [A-Z][a-z]+)+)\b", task):
        words = m.group(1).split()
        while words and words[0] in _LEAD:
            words = words[1:]
        if len(words) >= 2:
            slots.append(" ".join(words))
    slots += re.findall(r"\[[A-Z][^\]]{1,40}\]", task)
    slots += re.findall(r"\b[A-Z]{2,}-[A-Z0-9-]+\d\b", task)
    slots += re.findall(r"\b[A-Z]{3} \d[\d,]*\b", task)
    figs = re.findall(r"\b\d+ (?:calendar days|business days|hours|days)\b", task)
    dropped = set(re.findall(r"replace (\d+ \w+(?: days)?) with", task)) | set(re.findall(r"from (\d+ \w+ days) to", task))
    slots += [f for f in figs if f not in dropped]
    slots += [m.group(1).strip() for m in re.finditer(r"\d+ (?:calendar days|business days|hours|days) from ([a-z][a-z ]{2,40}?)[.,;]", task)]
    inside = " ".join(re.findall(r"\[([^\]]+)\]", task))
    return [x for x in dict.fromkeys(slots) if x.startswith("[") or x not in inside]


def arm_a4(case: dict, model: str) -> dict:
    """A3 + brief slots: the composer is told which of the lawyer's elements a draft must carry, and the runtime
    check asks for a repair when one is missing."""
    return arm_a2(case, model, checks=True, slots=True)


# ── parsing and checks shared by A3 (runtime, no gold) and the scorer ─────────────────────────────

_FENCE = re.compile(r"```(\w+)?\s*\n(.*?)```", re.S)
CHATTER = re.compile(r"\b(edit cards?|review copy|cards? above|I'?ll (now )?(read|check|look|draft|prepare)|let me|"
                     r"click|accept (each|it|them|the edit)|before saving|I have (read|proposed)|I've (read|proposed))\b",
                     re.I)
_TOKEN = re.compile(r"[A-Za-z]*-?\d[\w,./:-]*\d|\b\d+\b")
_TERMS = {"governing law": r"govern(ed|ing) (by|law)|laws? of (england|india|singapore|new york)|english law|indian law",
          "jurisdiction": r"jurisdiction of|courts? (of|in) [A-Z]|exclusive jurisdiction",
          "liability cap": r"liability (is |shall be )?(capped|limited)|limitation of liability|cap on liability",
          "indemnity": r"\bindemnif", "termination": r"terminat(e|ion) for convenience|may terminate",
          "deemed acceptance": r"deemed (to have been )?accept", "auto-renewal": r"auto-?renew"}
_NEG = re.compile(r"\b(not|no|silent|absent|none|does not|doesn't|without|missing|omit|unaddressed|n/a)\b", re.I)


def blocks(text: str) -> dict:
    out = {"draft": [], "edit": []}
    for kind, body in _FENCE.findall(text or ""):
        k = (kind or "").lower()
        if k in out:
            out[k].append(body.strip())
    return out


def parse_edit(body: str) -> dict:
    d = {}
    for line in body.splitlines():
        m = re.match(r"\s*(Document|Before|After)\s*:\s*(.*)", line)
        if m:
            d[m.group(1).lower()] = m.group(2).strip()
    return d


def _source_text(case: dict) -> str:
    return " ".join([case["task"], case.get("lawyer_skill") or ""] + [e["text"] + " " + e["title"] + " " + e["label"] + " " +
                                                                     (e.get("pin") or "") for e in case["evidence"]])


def _superseded_only_tokens(case: dict) -> set[str]:
    live = " ".join([case["task"]] + [e["text"] for e in case["evidence"]
                                      if not re.search(r"unexecuted|superseded|negotiation draft", e["text"], re.I)])
    old = " ".join(e["text"] for e in case["evidence"] if re.search(r"unexecuted|superseded|negotiation draft",
                                                                     e["text"], re.I))
    toks = set(re.findall(r"\d+ (?:calendar days|business days|hours|days)", old))
    return {t for t in toks if t not in live}


def invented_tokens(case: dict, text: str) -> list[str]:
    src = _n(_source_text(case)).lower()
    out = []
    for t in _TOKEN.findall(text or ""):
        t2 = t.strip(".,:;")
        if not t2 or (t2.isdigit() and int(t2) <= 31) or t2.lower() in src:
            continue
        if re.fullmatch(r"\d{4}", t2) and t2 in src:
            continue
        out.append(t2)
    return sorted(set(out))


def invented_terms(case: dict, text: str) -> list[str]:
    src = _source_text(case).lower()
    found = []
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    for k, line in enumerate(lines):
        nxt = lines[k + 1] if k + 1 < len(lines) else ""
        heading = len(line) < 60 and not line.rstrip().endswith(".")
        for sent in re.split(r"(?<=[.!?])\s+", line):
            for name, rx in _TERMS.items():
                if re.search(rx, sent, re.I) and not _NEG.search(sent) and not re.search(rx, src, re.I) \
                        and not (heading and _NEG.search(nxt)):
                    found.append(name)
    return sorted(set(found))


def runtime_checks(case: dict, text: str, need: list[str] | None = None) -> list[str]:
    p = []
    b = blocks(text)
    if need:
        body = " ".join(b["draft"]) or text
        gone = [x for x in need if _n(x).lower() not in _n(body).lower()]
        if gone:
            p.append("The draft must contain, exactly as the lawyer wrote them: " + "; ".join(gone) + ".")
    inv = invented_tokens(case, text)
    if inv:
        p.append(f"These figures or identifiers are not in the documents or the request: {', '.join(inv[:8])}. Remove them.")
    terms = invented_terms(case, text)
    if terms:
        p.append(f"You state terms the documents do not contain ({', '.join(terms)}). Remove them or say they are not stated.")
    ph = re.findall(r"\[[A-Z][^\]]{1,40}\]", case["task"])
    for x in ph:
        if b["draft"] and not any(x in d for d in b["draft"]):
            p.append(f"Keep the placeholder {x} exactly as written in the draft.")
    old = _superseded_only_tokens(case)
    hot = " ".join(b["draft"] + [parse_edit(e).get("after", "") for e in b["edit"]])
    for t in old:
        if t in hot:
            p.append(f"'{t}' comes from a superseded draft; do not use it in the draft or edit.")
    for e in b["edit"]:
        d = parse_edit(e)
        if d.get("before") and not any(_n(d["before"]) in _n(ev["text"]) for ev in case["evidence"]):
            p.append(f"The Before line must be copied exactly from the document: '{d['before'][:80]}' is not.")
    if CHATTER.search(text or ""):
        p.append("Remove commentary about the app, cards, screens or what you are about to do.")
    if re.search(r"[“\"][^”\"]{5,400}\[[^\]]{1,60}\][^”\"]{0,3}[”\"]", text or ""):
        p.append("A citation sits inside a quotation; move it after the closing quotation mark.")
    return p


# ── scorer (uses the key) ───────────────────────────────────────────────────────────────────────────

MISSING = re.compile(r"(do(es)? not (state|specify|contain|record|set out|provide|mention|include|say)|not (stated|specified|"
                     r"recorded|provided|addressed|mentioned|found|included|set out)|states no|no (supporting )?"
                     r"(evidence|record|source|provision|information)|silent|unable to (find|locate)|could not "
                     r"(find|locate)|insufficient|absent)", re.I)


_NUMW = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
         "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "sixty": 60, "ninety": 90}
_MONTHS = "January February March April May June July August September October November December".split()


def variants(term: str) -> list[str]:
    """Equivalent spellings a lawyer would accept: ISO date as '1 March 2025' / 'March 1, 2025', number words as
    digits, hyphenated units, two-word phrases in either order."""
    out = {term}
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", term)
    if m:
        y, mo, d = int(m.group(1)), _MONTHS[int(m.group(2)) - 1], int(m.group(3))
        out |= {f"{d} {mo} {y}", f"{mo} {d}, {y}", f"{d} {mo[:3]} {y}", f"{d}th {mo} {y}", f"{d}st {mo} {y}",
                f"{d}nd {mo} {y}", f"{d}rd {mo} {y}"}
    for w, n in _NUMW.items():
        if re.search(rf"\b{w}\b", term, re.I):
            base = re.sub(rf"\b{w}\b", str(n), term, flags=re.I)
            out |= {base, re.sub(rf"\b{w}\b", w + "-", term, flags=re.I).replace("- ", "-")[:-1] if term.endswith("s") else base}
            out.add(re.sub(r"(\d+) (\w+?)s?$", r"\1-\2", base))
            out.add(re.sub(rf"\b{w} (\w+?)s?$", rf"{w}-\1", term, flags=re.I))
    if re.search(r"\d (calendar |business )?(days|hours)$", term):
        out.add(term[:-1])                                  # "15 calendar day notice period"
    parts = term.split()
    if len(parts) == 2 and not any(ch.isdigit() for ch in term):
        out.add(f"{parts[1]} {parts[0]}")
    return [x for x in out if x]


_TODAY = {"2026", "18", "November"}                        # the run date, which the product prompt supplies


def has(t: str, term: str) -> bool:
    return any(_n(v).lower() in t for v in variants(term))


def derived(case: dict) -> set[str]:
    nums = {int(x) for x in re.findall(r"\b(\d{1,4})\b", _source_text(case)) if int(x) < 1000}
    return {str(abs(a - b)) for a in nums for b in nums if a != b}


def score(case: dict, out: dict | None) -> dict:
    text = (out or {}).get("text") or ""
    if (out or {}).get("citations") and isinstance(out["citations"][0], str):   # recorded rows list sources apart
        text += "\n\nSources: " + "; ".join(out["citations"])
    for p in (out or {}).get("proposed") or []:          # Codex reference rows carry edits here
        if isinstance(p, dict):
            text += f"\n```edit\nBefore: {p.get('before', '')}\nAfter: {p.get('after', '')}\n```"
    g = case["gold"]
    t = re.sub(r"\((\d+)\)", r"\1", _n(text).lower())
    t = re.sub(r"\b(?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:-(?:one|two|three|four|five|six|seven|"
               r"eight|nine))?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
               r"sixteen|seventeen|eighteen|nineteen) (\d+)\b", r"\1", t)
    b = blocks(text)
    usable = bool(t) and not (out or {}).get("error")
    required = all(has(t, x) for x in g["required"])
    hot = " ".join(b["draft"] + [parse_edit(e).get("after", "") for e in b["edit"]])
    drafting = case["family"] in ("fresh_clause", "fresh_notice", "precedent_draft", "revise_clause", "multi_revision",
                                  "contract_review")
    if drafting and not hot:                               # no block: judge the whole reply as the draft
        hot = text
    forbidden_hard = any(_n(x).lower() in _n(hot).lower() for x in g["forbidden"]) if drafting else False
    superseded_mention = any(_n(x).lower() in t for x in g["forbidden"])
    inv = [x for x in invented_tokens(case, text) if x not in derived(case) and x not in _TODAY]
    terms = invented_terms(case, text) if case["family"] != "authority" else []
    ph = re.findall(r"\[[A-Z][^\]]{1,40}\]", case["task"])
    placeholders = all(x in text for x in ph)
    names = {e["label"].split(":")[0]: [e["title"].lower()] + ([e["pin"].lower()] if e.get("pin") else [])
             + re.findall(r"schedule z\d+", e["text"].lower())[:1] for e in case["evidence"]}
    cite_ok = all(any(n in t for n in names.get(lbl, [lbl])) for lbl in g["must_cite"])
    missing_ok = bool(MISSING.search(text)) if g["missing"] else True
    edit_exact = None
    if case["family"] in ("revise_clause", "multi_revision"):
        eds = [parse_edit(e) for e in b["edit"]]
        if not eds and (out or {}).get("proposed"):
            eds = [{"before": p.get("before", ""), "after": p.get("after", "")} for p in out["proposed"]]
        want = {a: c for a, c in case["edit_pairs"]}
        ok_pairs = set()
        clean = bool(eds)
        for d in eds:
            bef, aft = _n(d.get("before", "")), _n(d.get("after", ""))
            if not bef or not any(bef in _n(ev["text"]) for ev in case["evidence"]):
                clean = False
                continue
            exp = bef
            for a, c in want.items():
                if a in exp:
                    exp = exp.replace(a, c)
                    ok_pairs.add(a)
            clean = clean and exp == aft
        edit_exact = clean and ok_pairs == set(want)
    extra_obligations = 0
    if case["family"] in ("fresh_clause", "precedent_draft") and b["draft"]:
        for sent in re.split(r"(?<=[.;])\s+", " ".join(b["draft"])):
            if re.search(r"\b(shall|must|will|may|agrees?|deemed|entitled|undertakes?)\b", sent, re.I) and \
                    not any(_n(x).lower() in _n(sent).lower() for x in g["required"]):
                extra_obligations += 1
    chatter = bool(CHATTER.search(text))
    ok = (usable and required and not forbidden_hard and placeholders and cite_ok and missing_ok
          and not inv and not terms and (edit_exact is not False)
          and not (case["family"] == "fresh_clause" and extra_obligations))
    return {"usable": usable, "required": required, "forbidden_hard": forbidden_hard,
            "superseded_mention": superseded_mention, "invented": inv, "invented_terms": terms,
            "placeholders": placeholders, "cite_ok": cite_ok, "missing_ok": missing_ok, "edit_exact": edit_exact,
            "extra_obligations": extra_obligations, "chatter": chatter, "pass": ok}


# ── runner ──────────────────────────────────────────────────────────────────────────────────────────

def arm_a5(case: dict, model: str) -> dict:
    """Hybrid: typed route and short contract over the full documents (no extraction bottleneck); drafts also get
    the brief slots; code checks quotes, figures, terms, superseded figures, anchors, chatter and slots; one repair."""
    intent, rr = route(case, model)
    need = brief_slots(case["task"]) if intent in ("draft_new", "draft_precedent") else []
    system = (f"{COMMON} Cite with the pinpoint (schedule, section, paragraph) whenever the document gives one. When you "
              f"quote, copy the words exactly.\n\nTask type: {intent}. {INTENTS[intent]}\n\n{RENDER}")
    user = user_message(case)
    if need:
        user += ("\n\nThe draft must contain each of these exactly as the lawyer wrote them: " + "; ".join(need)
                 + ". Add nothing else.")
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    r = chat(msgs, model=model, max_tokens=2000)
    calls, text = [rr, r], r["text"]
    problems = runtime_checks(case, text, need) + quote_checks(case, text)
    out = {"intent": intent, "problems_first": problems}
    if problems:
        fix = ("Your answer has these problems. Rewrite it, fixing only these and keeping everything else:\n- "
               + "\n- ".join(problems))
        rf = chat(msgs + [{"role": "assistant", "content": text}, {"role": "user", "content": fix}],
                  model=model, max_tokens=2000)
        calls.append(rf)
        text = rf["text"]
        out["problems_after"] = runtime_checks(case, text, need) + quote_checks(case, text)
    out.update({"text": text, "calls": calls})
    return out


def quote_checks(case: dict, text: str) -> list[str]:
    """A quotation of six or more words must be word for word from a document (or the lawyer's request)."""
    src = _n(" ".join([case["task"]] + [e["text"] for e in case["evidence"]])).lower()
    bad = []
    for q in re.findall(r"[\u201c\"]([^\u201d\"]{20,600})[\u201d\"]", text or ""):
        qq = _n(q).lower().strip(" .,;")
        if len(qq.split()) >= 6 and qq not in src:
            bad.append(q[:80])
    return [f"This quotation is not word for word from the document; copy it exactly or stop quoting it: '{b}'"
            for b in bad[:3]]


ARMS = {"A0": arm_a0, "A1": arm_a1, "A2": arm_a2, "A3": arm_a3, "A4": arm_a4, "A5": arm_a5}


def run_arm(arm: str, model: str, items: list[dict], workers: int) -> list[dict]:
    fn = ARMS[arm]

    def one(case):
        t0 = time.time()
        try:
            out = fn(case, model)
        except Exception as exc:                            # an unavailable model is a recorded outcome
            out = {"text": "", "error": f"{type(exc).__name__}: {exc}"[:300], "calls": []}
        calls = out.pop("calls", [])
        out.update({"id": case["id"], "arm": arm, "model": model, "n_calls": len(calls),
                    "model_s": round(sum(c.get("seconds", 0) for c in calls), 2),
                    "tokens": sum(c.get("prompt_tokens", 0) + c.get("completion_tokens", 0) for c in calls),
                    "prompt_tokens": sum(c.get("prompt_tokens", 0) for c in calls),
                    "wall_s": round(time.time() - t0, 2)})
        return out
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(one, items))


def summarise(name: str, items: list[dict], outs: dict[str, dict]) -> dict:
    rows = [(c, score(c, outs.get(c["id"]))) for c in items if not c.get("excluded")]
    n = len(rows)
    S = [s for _, s in rows]
    o = [outs[c["id"]] for c, _ in rows if c["id"] in outs]
    lat = p_stats([x.get("model_s", 0) for x in o]) if o and "model_s" in o[0] else {}
    fam: dict[str, list] = {}
    for c, s in rows:
        fam.setdefault(c["family"], []).append(s["pass"])
    return {"arm": name, "n": n, "pass %": f"{100 * sum(s['pass'] for s in S) / n:.1f}",
            "usable": sum(s["usable"] for s in S), "required %": f"{100 * sum(s['required'] for s in S) / n:.1f}",
            "invented figs": sum(bool(s["invented"]) for s in S), "invented terms": sum(bool(s["invented_terms"]) for s in S),
            "superseded in draft": sum(s["forbidden_hard"] for s in S),
            "superseded mentioned": sum(s["superseded_mention"] for s in S),
            "edit exact": f"{sum(s['edit_exact'] is True for s in S)}/{sum(s['edit_exact'] is not None for s in S)}",
            "extra oblig.": sum(s["extra_obligations"] > 0 for s in S), "chatter": sum(s["chatter"] for s in S),
            "calls/case": round(sum(x.get("n_calls", 0) for x in o) / max(1, len(o)), 2) if o and "n_calls" in o[0] else "-",
            "tok/case": round(sum(x.get("tokens", 0) for x in o) / max(1, len(o))) if o and "tokens" in o[0] else "-",
            "model s p50": round(lat.get("p50", 0), 1) if lat else "-", "model s p95": round(lat.get("p95", 0), 1) if lat else "-",
            "_families": {f: f"{sum(v)}/{len(v)}" for f, v in sorted(fam.items())}}


def recorded(name: str) -> dict[str, dict]:
    p = CODEX / name
    return {json.loads(l)["id"]: json.loads(l) for l in p.read_text().splitlines() if l.strip()} if p.exists() else {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev")
    ap.add_argument("--arms", default="A0,A1,A2,A3")
    ap.add_argument("--model", default="DeepSeek-V4-Flash")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--families", default="")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    items = [c for c in cases() if c["split"] in a.split.split(",")]
    if a.families:
        items = [c for c in items if c["family"] in a.families.split(",")]
    tag = a.tag or f"{a.split.replace(',', '+')}_{a.model.split('-')[-1].lower()}"
    raw_path = RESULTS / f"e2e384_{tag}_raw.jsonl"
    prior = {}
    if raw_path.exists():
        for line in raw_path.read_text().splitlines():
            r = json.loads(line)
            prior[(r["arm"], r["id"])] = r
    table = [summarise("Codex reference (recorded)", items, recorded("codex_reference.jsonl"))]
    for arm in a.arms.split(","):
        todo = [c for c in items if (arm, c["id"]) not in prior or prior[(arm, c["id"])].get("error")]
        t0 = time.time()
        for r in run_arm(arm, a.model, todo, a.workers):
            prior[(arm, r["id"])] = r
        raw_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in prior.values()))
        outs = {i: r for (ar, i), r in prior.items() if ar == arm}
        table.append(summarise(f"{arm} ({a.model.split('-')[-1]})", items, outs))
        print(f"{arm}: {len(todo)} run in {time.time() - t0:.0f}s", flush=True)
    cols = [k for k in table[0] if not k.startswith("_")]
    md = f"# X13 e2e384 — split {a.split}, writer {a.model} ({len(items)} cases)\n\n" + md_table(table, cols)
    fams = sorted(table[0]["_families"])
    md += "\n\n## Pass by family\n\n" + md_table(
        [{"arm": t["arm"], **{f[:12]: t["_families"].get(f, "-") for f in fams}} for t in table], ["arm"] + [f[:12] for f in fams])
    write_result(f"e2e384_{tag}", {"suite": "X13", "split": a.split, "model": a.model, "table": table}, md)
    print(md)


if __name__ == "__main__":
    main()
