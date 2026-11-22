"""S4 — does the edit do exactly what the lawyer asked, everywhere, and nothing else? (plan 40, X5/X6)

Tasks are generated from realistic documents with a gold result computed by code:
  rename_term       rename a capitalised defined term throughout (definitions included)
  rename_trap       the same, for a term whose lower-case twin is an ordinary word that must NOT change
  party_name        a party's full name changes everywhere
  figure            a figure (percentage, amount, period) changes wherever it appears
  scoped_replace    a word changes in one named clause only, though it appears in others
  delete_clause     delete one numbered clause
  insert_after      insert given text after a numbered clause

Arms: E0 today's engine (plan → substitutions+verify → editors+verify, ``app.editing.engine.plan_edits``) ·
E1 one call over the whole document returning quote-anchored edits · E3 deterministic-first: one small call turns
the instruction into a structured edit that code executes; anything else goes to E0. Model: Flash (``--model``).

Score per task (paragraph-level, as plan 15's long-document benchmark): recall, precision, unintended changes, exact.

    python -m evals.p40.s4_editing --seeds 1 --arms E0,E1,E3 --per 5
"""
from __future__ import annotations

import argparse
import difflib
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor

from app.editing import engine
from evals.p40.common import all_paragraphs, chat, md_table, p_stats, parse_json, write_result
from evals.p40.corpus import corpus

KINDS = ["rename_term", "rename_trap", "party_name", "figure", "scoped_replace", "delete_clause", "insert_after"]
_CLAUSE = re.compile(r"^\s*(\d+(?:\.\d+)+|\d+\.)\s")
_DEFINED = re.compile(r"[“\"]([A-Z][A-Za-z]+(?: [A-Z][A-Za-z]+)?)[”\"]")
_FIGURE = re.compile(r"\b\d+(?:\.\d+)?%|\b(?:USD|GBP|INR|EUR|SGD) [\d,]+(?:\.\d+)?\b|\b\d+ (?:days|Business Days|months)\b")
NEW_PARA = "The Parties shall cooperate in good faith to give effect to this clause."


def _wb(term: str) -> re.Pattern:
    return re.compile(rf"(?<![\w]){re.escape(term)}(?![\w])")


def _sub_all(paras, pat: re.Pattern, repl: str, only: set[int] | None = None):
    return [pat.sub(repl, t) if only is None or i in only else t for i, t in enumerate(paras)]


def _clause_of(text: str) -> str | None:
    m = _CLAUSE.match(text)
    return m.group(1).rstrip(".") if m else None


def build_tasks(seed: int, per: int) -> list[dict]:
    rng = random.Random(seed * 101)
    out = []
    docs = [d for d in corpus(seed) if len([t for t in all_paragraphs(d.current) if t.strip()]) >= 15]
    by_kind: dict[str, list] = {k: [] for k in KINDS}
    for d in docs:
        paras = all_paragraphs(d.current)
        text = "\n".join(paras)
        terms = sorted({m.group(1) for m in _DEFINED.finditer(text) if len(_wb(m.group(1)).findall(text)) >= 3})
        for t in terms:
            new = {"Company": "Target", "Investor": "Subscriber", "Agreement": "Deed", "Claimant": "Applicant"}.get(t, f"{t} Party")
            kind = "rename_trap" if re.search(rf"(?<![\w]){re.escape(t.lower())}(?![\w])", text) else "rename_term"
            by_kind[kind].append((d, f'Rename the defined term "{t}" to "{new}" throughout the document.',
                                  _sub_all(paras, _wb(t), new)))
        for name in {m.group(0) for m in re.finditer(r"\b[A-Z][a-z]+ [A-Z][a-z]+ (?:Private Limited|Limited|Ltd\.|Inc\.|plc|LLP|Pte\. Ltd\.|GmbH|AG|S\.A\.|Corporation)", text)}:
            if text.count(name) >= 2:
                new = "Northstar " + name.split(" ", 1)[1]
                # a lawyer expects the short form (the name without the company suffix) to follow the change too
                short, new_short = " ".join(name.split()[:2]), " ".join(new.split()[:2])
                by_kind["party_name"].append((d, f'The party "{name}" is now called "{new}". Update its name everywhere in the document.',
                                              [_wb(short).sub(new_short, t.replace(name, new)) for t in paras]))
        for fig in {m.group(0) for m in _FIGURE.finditer(text)}:
            if "%" in fig:
                new = f"{int(float(fig[:-1])) + 15}%"
            elif fig.split()[0].isdigit():
                n, unit = fig.split(" ", 1)
                new = f"{int(n) * 2} {unit}"
            else:
                cur, amt = fig.split(" ", 1)
                new = f"{cur} {int(amt.replace(',', '').split('.')[0]) * 2:,}"
            by_kind["figure"].append((d, f'Change "{fig}" to "{new}" wherever it appears.', [t.replace(fig, new) for t in paras]))
        clauses = [(i, _clause_of(t)) for i, t in enumerate(paras) if _clause_of(t) and len(t.split()) >= 10]
        for i, num in clauses:
            words = [w for w in re.findall(r"\b[a-z]{6,}\b", paras[i]) if sum(_wb(w).search(t) is not None for t in paras) >= 2]
            if words:
                w = rng.choice(words)
                gold = list(paras)
                gold[i] = _wb(w).sub(f"{w} and agreed", paras[i])
                by_kind["scoped_replace"].append((d, f'In clause {num} only, replace "{w}" with "{w} and agreed". Do not change it anywhere else.', gold))
            nxt = next((j for j in range(i + 1, len(paras)) if paras[j].strip()), None)
            if nxt is not None and (_clause_of(paras[nxt]) or "").count(".") <= num.count("."):
                gold = list(paras)
                gold[i] = None
                by_kind["delete_clause"].append((d, f"Delete clause {num}.", gold))
            gold = list(paras)
            gold[i] = (paras[i], NEW_PARA)
            by_kind["insert_after"].append((d, f'Immediately after clause {num}, insert a new paragraph with exactly this text: "{NEW_PARA}"', gold))
    for kind, items in by_kind.items():
        for d, instr, gold in rng.sample(items, min(per, len(items))):
            flat = []
            for g in gold:
                if g is None:
                    continue
                flat += list(g) if isinstance(g, tuple) else [g]
            out.append({"id": f"s{seed}-{kind}-{len(out)}", "kind": kind, "doc": d.name, "data": d.current,
                        "instruction": instr, "gold": flat})
    return out


# ── scoring (paragraph-level change sets, whitespace-normalised) ───────────────

def _n(t: str) -> str:
    return " ".join(t.split())


def changes(original: list[str], edited: list[str]) -> set[tuple]:
    a, b = [_n(t) for t in original if t.strip()], [_n(t) for t in edited if t.strip()]
    out: set[tuple] = set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace" and i2 - i1 == j2 - j1:
            out |= {("rep", i1 + k, b[j1 + k]) for k in range(i2 - i1)}
            continue
        out |= {("del", i) for i in range(i1, i2)}
        if j2 > j1:
            out.add(("ins", i1, tuple(b[j1:j2])))
    return out


def score(original, gold, result) -> dict:
    g, r = changes(original, gold), changes(original, result)
    hit = len(g & r)
    return {"recall": hit / len(g) if g else 1.0, "precision": hit / len(r) if r else (1.0 if not g else 0.0),
            "unintended": len(r - g), "missed": len(g - r), "exact": [_n(t) for t in gold if t.strip()] == [_n(t) for t in result if t.strip()]}


# ── arms ─────────────────────────────────────────────────────────────────────

class Meter:
    def __init__(self, model: str):
        self.model, self.calls, self.prompt, self.completion = model, 0, 0, 0

    def llm(self, messages):
        r = chat(messages, model=self.model, max_tokens=8000, json_mode=True)
        self.calls += 1
        self.prompt += r["prompt_tokens"]
        self.completion += r["completion_tokens"]
        return r["text"]


def arm_e0(paras, instruction, m: Meter):
    plan = engine.plan_edits(paras, instruction, llm=m.llm)
    return engine.apply_plan(paras, plan.ops)


E1_PROMPT = """You edit a legal document. Each paragraph is shown as [id] text. Carry out the INSTRUCTION exactly — every place it applies, and nowhere else.
Return JSON {"ops":[{"op":"span","pid":1,"old":"exact text copied from that paragraph","new":"replacement"},
{"op":"insert_after","pid":1,"text":"new paragraph"},{"op":"delete","pid":1}]}. Use a span for any change inside a paragraph
("old" copied exactly and as short as possible while unique in that paragraph); one span per changed place."""


def arm_e1(paras, instruction, m: Meter):
    listing = "\n".join(f"[{i}] {t}" for i, t in enumerate(paras) if t.strip())
    raw = m.llm([{"role": "system", "content": E1_PROMPT},
                 {"role": "user", "content": f"INSTRUCTION: {instruction}\n\nDOCUMENT:\n{listing}"}])
    try:
        ops = parse_json(raw).get("ops", [])
    except ValueError:
        ops = []
    spans = [o for o in ops if o.get("op") == "span"]
    work, _ = engine._apply_spans(list(paras), spans)
    out = []
    for i, t in enumerate(work):
        if not any(o.get("op") == "delete" and o.get("pid") == i for o in ops):
            out.append(t)
        out += [str(o.get("text") or "") for o in ops if o.get("op") == "insert_after" and o.get("pid") == i]
    return out


E3_PROMPT = """Turn a lawyer's edit instruction into one structured edit, or say it needs judgement.
Return JSON with "kind" one of:
 "rename"         {"find": "...", "replace": "..."}  a defined term or name replaced everywhere (case-sensitive, whole words)
 "replace_all"    {"pairs": [{"find": "...", "replace": "..."}]}  literal text replaced everywhere it appears; for a party's
                  new name include its short form too (the name without "Limited", "Inc.", "S.A." …), longest first
 "replace_in_clause" {"clause": "7.2", "find": "...", "replace": "..."}  only inside that numbered clause
 "delete_clause"  {"clause": "7.2"}
 "insert_after_clause" {"clause": "7.2", "text": "..."}  exact text given by the lawyer
 "judgement"      {} anything else (rewording, making a clause mutual, tightening, drafting new wording)
Copy find/replace/text exactly as the lawyer wrote them. JSON only."""


def _clause_pid(paras, num: str) -> int | None:
    num = str(num).rstrip(".")
    return next((i for i, t in enumerate(paras) if (_clause_of(t) or "") == num), None)


def arm_e3(paras, instruction, m: Meter):
    raw = m.llm([{"role": "system", "content": E3_PROMPT}, {"role": "user", "content": instruction}])
    try:
        it = parse_json(raw)
    except ValueError:
        it = {"kind": "judgement"}
    k = it.get("kind")
    find, repl = str(it.get("find") or ""), str(it.get("replace") or "")
    if k == "rename" and find:
        return _sub_all(paras, _wb(find), repl)
    if k == "replace_all":
        pairs = it.get("pairs") or ([{"find": find, "replace": repl}] if find else [])
        out = list(paras)
        for pr in sorted(pairs, key=lambda x: -len(str(x.get("find") or ""))):
            if pr.get("find"):
                out = _sub_all(out, _wb(str(pr["find"])), str(pr.get("replace") or ""))
        return out
    pid = _clause_pid(paras, it.get("clause", "")) if it.get("clause") else None
    if k == "replace_in_clause" and find and pid is not None:
        return _sub_all(paras, _wb(find), repl, {pid})
    if k == "delete_clause" and pid is not None:
        return [t for i, t in enumerate(paras) if i != pid]
    if k == "insert_after_clause" and pid is not None and it.get("text"):
        return paras[:pid + 1] + [str(it["text"])] + paras[pid + 1:]
    return arm_e0(paras, instruction, m)


_SUFFIX = re.compile(r"\s+(?:Private Limited|Pvt\. Ltd\.|Limited|Ltd\.?|Inc\.?|plc|LLP|LP|Pte\. Ltd\.|GmbH|AG|S\.A\.|Corporation|Corp\.?)$")


def _with_short_forms(pairs: list[dict]) -> list[dict]:
    """A company's new name also replaces its short form (the name without its suffix), derived by code."""
    out = list(pairs)
    for pr in pairs:
        f, r = str(pr.get("find") or ""), str(pr.get("replace") or "")
        if _SUFFIX.search(f) and _SUFFIX.search(r):
            sf, sr = _SUFFIX.sub("", f), _SUFFIX.sub("", r)
            if sf != sr and not any(x.get("find") == sf for x in out):
                out.append({"find": sf, "replace": sr})
    return sorted(out, key=lambda x: -len(str(x.get("find") or "")))


def arm_e3b(paras, instruction, m: Meter):
    """E3 with code-derived short forms for company names (rename and replace_all alike)."""
    raw = m.llm([{"role": "system", "content": E3_PROMPT}, {"role": "user", "content": instruction}])
    try:
        it = parse_json(raw)
    except ValueError:
        it = {"kind": "judgement"}
    if it.get("kind") in ("rename", "replace_all"):
        pairs = it.get("pairs") or ([{"find": it.get("find"), "replace": it.get("replace")}] if it.get("find") else [])
        if pairs:
            out = list(paras)
            for pr in _with_short_forms(pairs):
                out = _sub_all(out, _wb(str(pr["find"])), str(pr.get("replace") or ""))
            return out
    return arm_e3(paras, instruction, m) if False else _e3_rest(paras, instruction, m, it)


def _e3_rest(paras, instruction, m, it):
    k = it.get("kind")
    find, repl = str(it.get("find") or ""), str(it.get("replace") or "")
    pid = _clause_pid(paras, it.get("clause", "")) if it.get("clause") else None
    if k == "replace_in_clause" and find and pid is not None:
        return _sub_all(paras, _wb(find), repl, {pid})
    if k == "delete_clause" and pid is not None:
        return [t for i, t in enumerate(paras) if i != pid]
    if k == "insert_after_clause" and pid is not None and it.get("text"):
        return paras[:pid + 1] + [str(it["text"])] + paras[pid + 1:]
    return arm_e0(paras, instruction, m)


def arm_prod(paras, instruction, m: Meter):
    """The product's plan_edits as shipped (E3b ported into app/editing/structured.py; real model, no injected llm)."""
    m.calls += 1
    return engine.apply_plan(paras, engine.plan_edits(paras, instruction).ops)


ARMS = {"PROD": ("PROD product plan_edits (E3b ported)", arm_prod), "E0": ("E0 today (plan/verify engine)", arm_e0), "E1": ("E1 one call, whole document", arm_e1),
        "E3": ("E3 deterministic-first → E0", arm_e3), "E3b": ("E3b + code-derived short names", arm_e3b)}


def run(seeds, arms, per, model, tag, workers):
    tasks = [t for s in seeds for t in build_tasks(s, per)]
    results = []

    def one(args):
        arm, t = args
        m = Meter(model)
        paras = all_paragraphs(t["data"])
        t0 = time.time()
        try:
            out = ARMS[arm][1](paras, t["instruction"], m)
            err = None
        except Exception as e:  # a crash is a failed edit, recorded
            out, err = paras, f"{type(e).__name__}: {e}"[:200]
        sc = score(paras, t["gold"], out)
        return {"arm": arm, "id": t["id"], "kind": t["kind"], "doc": t["doc"], "instruction": t["instruction"],
                "seconds": round(time.time() - t0, 1), "calls": m.calls, "prompt_tokens": m.prompt,
                "completion_tokens": m.completion, "error": err, **sc}

    with ThreadPoolExecutor(workers) as ex:
        results = list(ex.map(one, [(a, t) for a in arms for t in tasks]))
    rows = []
    for a in arms:
        for kind in KINDS + ["ALL"]:
            rs = [r for r in results if r["arm"] == a and (kind == "ALL" or r["kind"] == kind)]
            if not rs:
                continue
            rows.append({"arm": ARMS[a][0], "kind": kind, "n": len(rs),
                         "exact %": f"{100 * sum(r['exact'] for r in rs) / len(rs):.0f}",
                         "recall": f"{sum(r['recall'] for r in rs) / len(rs):.2f}",
                         "precision": f"{sum(r['precision'] for r in rs) / len(rs):.2f}",
                         "unintended": sum(r["unintended"] for r in rs),
                         "tasks w/ unintended": sum(r["unintended"] > 0 for r in rs),
                         "s p50": p_stats([r["seconds"] for r in rs])["p50"], "s p95": p_stats([r["seconds"] for r in rs])["p95"],
                         "calls/task": f"{sum(r['calls'] for r in rs) / len(rs):.1f}",
                         "tokens/task": round(sum(r["prompt_tokens"] + r["completion_tokens"] for r in rs) / len(rs)),
                         "errors": sum(bool(r["error"]) for r in rs)})
    md = f"# S4 editing — {tag} (seeds {seeds}, model {model}, {len(tasks)} tasks)\n\n" + md_table(
        [r for r in rows if r["kind"] == "ALL"], list(rows[0].keys())) + "\n\n## By kind\n\n" + md_table(rows, list(rows[0].keys()))
    bad = [r for r in results if not r["exact"]]
    md += "\n\n## Not exact\n\n" + "\n".join(
        f"- {r['arm']} · {r['kind']} · {r['instruction'][:80]} · recall {r['recall']:.2f} unintended {r['unintended']} missed {r['missed']}"
        + (f" · {r['error']}" if r["error"] else "") for r in bad)
    write_result(f"s4_editing_{tag}", {"suite": "S4", "seeds": seeds, "model": model, "rows": rows, "results": results}, md)
    print(md)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--arms", default="E0,E1,E3")
    ap.add_argument("--per", type=int, default=5)
    ap.add_argument("--model", default="DeepSeek-V4-Flash")
    ap.add_argument("--tag", default="dev")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    run([int(s) for s in a.seeds.split(",")], a.arms.split(","), a.per, a.model, a.tag, a.workers)
