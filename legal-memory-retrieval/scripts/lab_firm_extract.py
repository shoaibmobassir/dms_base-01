#!/usr/bin/env python3
"""Read Harvey LAB's Calderwood & Harkness matters and write a manifest for the lab firm (plan 29 W9).

The dataset (github.com/harveyai/harvey-labs, MIT) holds 266 matters as folders of Word, Excel, PowerPoint and email
files. Nothing in it lists the matters, so each one is read from its own engagement letter: the matter title (the
"Re:" line), the client ("engaged by …"), the responsible partner and practice (the signature block), the engagement
team (the letter's table), and the date. Firm people's addresses come from the emails.

    python scripts/lab_firm_extract.py <path to tasks/firm-knowledge> [--out var/lab/manifest.json] [--matters 40]

Reads only; the files are data (never executed). The seed (scripts/seed_lab_firm.py) files them through the API.
"""
from __future__ import annotations

import argparse
import email
import json
import re
import sys
from collections import Counter, defaultdict
from email import policy
from pathlib import Path

import docx

FIRM_DOMAIN = "calderwoodharkness.com"
TITLES = ("Partner", "Senior Counsel", "Counsel", "Of Counsel", "Senior Associate", "Associate", "Paralegal",
          "Senior Paralegal", "Law Clerk", "Legal Assistant")
_TITLE_RE = "|".join(sorted(map(re.escape, TITLES), key=len, reverse=True))
NAME = r"[A-Z][a-zA-Z.'’-]+(?: [A-Z][a-zA-Z.'’-]+){1,3}"


def paragraphs(path: Path) -> tuple[list[str], list[list[str]]]:
    d = docx.Document(str(path))
    paras = [p.text.strip() for p in d.paragraphs if p.text.strip()]
    rows = [[c.text.strip() for c in r.cells] for t in d.tables for r in t.rows]
    return paras, rows


def engagement_letter(matter_dir: Path) -> Path | None:
    hits = sorted(p for p in matter_dir.rglob("*.docx") if "engagement-letter" in p.name.lower() and "amend" not in p.name.lower())
    return hits[0] if hits else None


ORG = re.compile(r"\b(Inc|LLC|L\.?L\.?C|Ltd|Limited|Corp|Corporation|PLC|LP|L\.P|LLP|Group|Holdings|Authority|Office|Fund|Partners|Company|Trust|Bank|Foundation)\b\.?")
PRACTICE_WORDS = [
    ("Antitrust & Competition", r"antitrust|HSR|merger control|competition"),
    ("Intellectual Property", r"patent|trademark|copyright|IP\b|license|licence"),
    ("Capital Markets", r"offering|IPO|notes|bond|issuer|underwrit|securities"),
    ("Banking & Finance", r"loan|credit|facility|lender|borrower|financing"),
    ("Real Estate", r"lease|real estate|property|acquisition of \d+|building|street"),
    ("Funds & Asset Management", r"fund|side.letter|limited partnership"),
    ("Tax", r"\btax\b"),
    ("Regulatory & Compliance", r"compliance|regulatory|market.conduct|sanctions|export control"),
    ("Litigation", r"litigation|arbitration|dispute|lawsuit|complaint|investigation|CID|subpoena"),
    ("Energy & Infrastructure", r"energy|FERC|power|water|infrastructure|renewable"),
    ("Healthcare & Life Sciences", r"FDA|510\(k\)|health|Stark|Anti-Kickback"),
    ("Bankruptcy & Restructuring", r"chapter 11|bankruptcy|restructuring|debtor"),
    ("Mergers & Acquisitions", r"acquisition|merger|purchase agreement|M&A|spin-off|divestiture"),
    ("Corporate & Governance", r"governance|charter|board|committee"),
    ("Commercial Contracts", r"agreement|SaaS|services|supply|license"),
]


def practice_from_words(text: str) -> str | None:
    for name, pattern in PRACTICE_WORDS:
        if re.search(pattern, text, re.I):
            return name
    return None


def clean_title(re_line: str) -> str:
    t = re.sub(r"^Re:\s*", "", re_line, flags=re.I)
    t = re.sub(r"\s*(C&H )?(Matter|Engagement) (Number|No\.?)[:\s]*[\d.\-]+.*$", "", t, flags=re.I)
    t = re.sub(r"^(Engagement Letter\s*[—–:-]\s*|Engagement of |Engagement for )?(Calderwood (&|and) Harkness LLP\s*)?", "", t, flags=re.I)
    t = re.sub(r"^(by|for) [^—–(]+?(?=\s+(as|for|in connection with|to|regarding)\b|\s*[—–]|$)", "", t, flags=re.I).strip()
    t = re.sub(r"^as [^—–]+?(?=\s*[—–]|\s+(for|in connection with|regarding)\b)", "", t, flags=re.I).strip()
    t = re.sub(r"^(for|in connection with|regarding|re:|[—–:-])\s*", "", t, flags=re.I).strip()
    t = re.sub(r"^(for|in connection with|regarding)\s+(the\s+)?", "", t, flags=re.I).strip()
    t = re.sub(r"^(Co-Counsel|Proposed Engagement|As [^—–]{0,80}? to the [^—–]{0,60}?)\s*[—–]\s*", "", t, flags=re.I)
    # A vendor's engagement ("Vantage Litigation Support LLC for E-discovery Services"): the work first, then who.
    v = re.match(r"^(?P<v>[A-Z][^—–]{2,60}?\b(?:LLC|Inc\.?|Ltd\.?|LLP))\s+(?:for|as)\s+(?P<w>.+)$", t)
    if v:
        t = f"{v.group('w').strip(' —–')} ({v.group('v')})"
    t = re.sub(r"^As [^—–]{0,80}? to (the )?", "", t, flags=re.I)
    t = re.sub(r"\s+Firm$", "", t.strip(" —–-;:.,"))
    t = re.sub(r"^(Retention of|Engagement as)\s+", "", t, flags=re.I)
    if len(t) > 120:
        t = t[:120].rsplit(" ", 1)[0].rstrip(",;:—– ") + "…"
    return t[:1].upper() + t[1:] if t else t


def clean_client(c: str | None) -> str | None:
    if not c:
        return None
    c = re.sub(r",\s*(a|an)\s+(Delaware|New York|Ohio|Washington|California|Texas|Nevada|English|Cayman|[A-Z][a-z]+)\b.*$", "", c)
    c = re.sub(r"\s+(in connection with|as licensee|and its parent|acting|through|on behalf of).*$", "", c, flags=re.I)
    c = c.strip(" ,.")
    generic = {"company", "client", "borrower", "issuer", "fund", "trust", "group", "partnership", "bank"}
    if len(c.split()) < 2 or c.lower().strip(". ") in generic or c.lower().startswith(("the company", "the client")):
        return None
    return c if ORG.search(c) and len(c) <= 90 else None


def parse_letter(path: Path) -> dict:
    paras, rows = paragraphs(path)
    text = "\n".join(paras)
    out: dict = {"letter": path.name}
    re_line = next((p for p in paras if re.match(r"^\s*(Re|Subject)\s*[:—–]", p, re.I)), None)
    if re_line:
        out["title"] = clean_title(re_line)
    m = re.search(r"engaged by (?:the )?(?P<c>[A-Z][^(\"“\n]{2,120}?)\s*\(", text) or \
        re.search(r"engagement by (?:the )?(?P<c>[A-Z][^(\"“\n]{2,120}?)\s*\(", text) or \
        re.search(r"represent (?:the )?(?P<c>[A-Z][^(\"“\n]{2,120}?)\s*\(", text)
    if m:
        out["client"] = clean_client(m.group("c"))
    sig = re.search(rf"Name:\s*(?P<n>{NAME})\s*\n\s*Title:\s*(?P<t>Partner[^\n]*)", text) or \
        re.search(rf"^(?P<n>{NAME}),?\s+(?P<t>Partner(?:,[^\n]*)?)$", text, re.M)
    if sig:
        out["lead"] = sig.group("n").strip()
        practice = re.sub(r"^Partner,?\s*", "", sig.group("t")).strip(" ,—–-()")
        practice = re.split(r"\s+(?:Tel|Telephone|Email|E-mail|Phone|Direct)\b|\s*\(|\s+\d", practice)[0]
        practice = re.sub(r"\s*(Practice Group|Group|Department|Practice)$", "", practice).strip(" ,;")
        out["practice"] = practice[:1].upper() + practice[1:] if practice and "responsible" not in practice.lower() and len(practice) < 50 else None
    # The signer's address, when the signature names nobody (resolved against the firm's mail later).
    out["sig_emails"] = re.findall(rf"[a-z.]+@{re.escape(FIRM_DOMAIN)}", text.split("ACKNOWLEDG")[0])
    d = re.search(r"^(January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, \d{4}$", text, re.M)
    if d:
        out["date"] = d.group(0)
    team: list[dict] = []
    for r in rows:
        cells = [c for c in r if c]
        if not cells:
            continue
        name = next((c for c in cells if re.fullmatch(NAME, c)), None)
        title = next((t for c in cells for t in TITLES if re.search(rf"\b{re.escape(t)}\b", c)), None)
        if name and title and name not in {x["name"] for x in team}:
            team.append({"name": name, "title": title})
    # Prose teams ("Jane Roe (Partner)", "Jane Roe, Associate") when the letter has no table.
    for m in re.finditer(rf"(?P<n>{NAME})(?:,|\s*\()\s*(?P<t>{_TITLE_RE})\b", text):
        n = m.group("n")
        if n not in {x["name"] for x in team} and not n.startswith(("Calderwood", "Name", "Title")):
            team.append({"name": n, "title": m.group("t")})
    out["team"] = team
    return out


def firm_addresses(matter_dir: Path, book: dict[str, str]) -> tuple[Counter, Counter]:
    """Adds the firm's people to the address book; returns who at the firm sent this matter's mail, and its subjects."""
    senders: Counter = Counter()
    subjects: Counter = Counter()
    for p in matter_dir.rglob("*.eml"):
        try:
            msg = email.message_from_bytes(p.read_bytes(), policy=policy.default)
        except Exception:  # noqa: BLE001 — a malformed message just adds no names
            continue
        subj = re.sub(r"\s+", " ", str(msg.get("subject") or ""))
        subj = re.sub(r"^((RE|FW|FWD)\s*:\s*)+", "", subj, flags=re.I)
        subj = re.sub(r"\s*[\[(](C&H )?Matter No\.?[^\])]*[\])]", "", subj).strip(" —–-")
        if subj:
            subjects[subj] += 1
        for field in ("from", "to", "cc"):
            for addr in getattr(msg.get(field), "addresses", ()) or ():
                if addr.domain.lower() == FIRM_DOMAIN and addr.display_name:
                    book.setdefault(addr.display_name.strip(), addr.addr_spec.lower())
                    if field == "from":
                        senders[addr.display_name.strip()] += 1
    return senders, subjects


def files_of(matter_dir: Path) -> list[dict]:
    out = []
    for p in sorted(matter_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".docx", ".xlsx", ".eml", ".pptx"):
            out.append({"path": str(p.relative_to(matter_dir)), "folder": str(p.parent.relative_to(matter_dir)).replace(".", "") or "",
                        "bytes": p.stat().st_size})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("root", help="the dataset's tasks/firm-knowledge folder")
    ap.add_argument("--out", default="var/lab/manifest.json")
    ap.add_argument("--matters", type=int, default=55, help="at most this many matters")
    ap.add_argument("--clients", type=int, default=12, help="at most this many clients")
    a = ap.parse_args()
    root = Path(a.root)
    matters_dir = root / "dms" / "matters"
    if not matters_dir.is_dir():
        sys.exit(f"no dms/matters under {root}")

    found: list[dict] = []
    book: dict[str, str] = {}
    for md in sorted(p for p in matters_dir.iterdir() if p.is_dir()):
        letter = engagement_letter(md)
        info = parse_letter(letter) if letter else {}
        info.update({"number": md.name, "client_no": md.name.split("-")[0], "files": files_of(md)})
        info["senders"], info["subjects"] = firm_addresses(md, book)
        found.append(info)
    by_email = {v: k for k, v in book.items()}

    # Matters whose letter did not say who leads or what the matter is: the signer's address, a partner on the
    # team, else the person who sends most of its mail; the title from what its mail is about.
    for m in found:
        if not m.get("lead"):
            signer = next((by_email[e] for e in m.get("sig_emails", []) if e in by_email), None)
            partner = next((t["name"] for t in m.get("team", []) if t["title"] == "Partner"), None)
            sender = m["senders"].most_common(1)[0][0] if m["senders"] else None
            m["lead"] = signer or partner or sender
        if not m.get("title") and m["subjects"]:
            m["title"] = clean_title(m["subjects"].most_common(1)[0][0])
        m.pop("senders"); m.pop("subjects"); m.pop("sig_emails", None)
        if m.get("title"):
            m["title"] = re.sub(r"\s*[\[(]\s*$", "", m["title"]).strip()

    # One name per client number: the commonest clean name the letters give it.
    names: dict[str, Counter] = defaultdict(Counter)
    for m in found:
        if m.get("client"):
            names[m["client_no"]][m["client"]] += 1
    lead_practice: dict[str, Counter] = defaultdict(Counter)
    for m in found:
        if m.get("lead") and m.get("practice"):
            lead_practice[m["lead"]][m["practice"]] += 1
    for m in found:
        if names.get(m["client_no"]):
            m["client"] = names[m["client_no"]].most_common(1)[0][0]
        if not m.get("practice"):
            m["practice"] = practice_from_words(m.get("title") or "") or \
                (lead_practice[m["lead"]].most_common(1)[0][0] if m.get("lead") and lead_practice.get(m["lead"]) else None)
        # "Ardent Capital Partners III LP — Tax Reporting …": the client is shown beside the title already.
        if m.get("title") and m.get("client") and m["title"].lower().startswith(m["client"].lower()[:15]) and "—" in m["title"]:
            m["title"] = m["title"].split("—", 1)[1].strip()
        if m.get("title") and (m["title"].lower().startswith(("engagement", "calderwood")) or len(m["title"]) < 12):
            m["title"] = None

    usable = [m for m in found if m.get("title") and m.get("client") and m.get("lead") and m.get("practice") and m["files"]]
    by_client: dict[str, list[dict]] = defaultdict(list)
    for m in usable:
        by_client[m["client_no"]].append(m)
    # Whole client relationships, chosen so the most of the dataset's questions can be answered from them: a question
    # counts when every matter its answer names is here. A client comes with all its matters, as a firm would hold them.
    questions = []
    for f in sorted((root / "tasks").glob("*/task.json")):
        t = json.loads(f.read_text())
        nums = set(re.findall(r"\b1\d{3}-\d{5}\b", json.dumps(t["criteria"])))
        if nums:
            questions.append(nums)
    numbers = {c: {m["number"] for m in ms} for c, ms in by_client.items()}
    complete = {c for c in numbers if len(numbers[c]) == sum(1 for m in found if m["client_no"] == c)}
    chosen: list[str] = []
    have: set[str] = set()
    while len(chosen) < a.clients:
        best = None
        for c in sorted(complete - set(chosen)):
            if len(have | numbers[c]) > a.matters:
                continue
            gain = sum(1 for q in questions if q <= have | numbers[c]) - sum(1 for q in questions if q <= have)
            score = (gain / len(numbers[c]), len(numbers[c]))
            if best is None or score > best[0]:
                best = (score, c)
        if best is None:
            break
        chosen.append(best[1])
        have |= numbers[best[1]]
    picked = sorted((m for c in chosen for m in by_client[c]), key=lambda m: m["number"])
    per_practice = Counter(m["practice"] for m in picked)
    answerable = sum(1 for q in questions if q <= have)

    people: dict[str, dict] = {}
    for m in picked:
        # Only the firm's own people: a lead, or someone the firm's mail addresses (client staff never are).
        m["team"] = [t for t in m["team"] if t["name"] in book and t["name"] != m["lead"]]
        for t in [{"name": m["lead"], "title": "Partner"}] + m["team"]:
            p = people.setdefault(t["name"], {"name": t["name"], "title": t["title"], "practices": Counter(), "email": book.get(t["name"])})
            if TITLES.index(t["title"]) < TITLES.index(p["title"]):
                p["title"] = t["title"]
            if m.get("practice"):
                p["practices"][m["practice"]] += 1
    taken = {p["email"] for p in people.values() if p["email"]}
    for p in people.values():
        p["practices"] = [k for k, _ in p["practices"].most_common(3)]
        if not p["email"]:  # the firm's pattern: first initial and surname (dobi@ for Daniel Obi)
            parts = re.sub(r"[^A-Za-z ]", "", p["name"]).lower().split()
            local = parts[0][0] + parts[-1]
            while f"{local}@{FIRM_DOMAIN}" in taken:
                local += "1"
            p["email"] = f"{local}@{FIRM_DOMAIN}"
            taken.add(p["email"])

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"source": str(root), "firm": "Calderwood & Harkness LLP", "domain": FIRM_DOMAIN,
                               "matters": picked, "people": sorted(people.values(), key=lambda p: p["name"]),
                               "parsed": len(found), "usable": len(usable)}, indent=1, default=list))
    print(f"{len(found)} matters read, {len(usable)} usable; {len(picked)} matters for {len(chosen)} clients, "
          f"{len(people)} people, {sum(len(m['files']) for m in picked)} files, {answerable} answerable questions → {out}")
    for k, v in per_practice.most_common():
        print(f"  {v} matters · {k}")


if __name__ == "__main__":
    main()
