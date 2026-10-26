#!/usr/bin/env python3
"""Build Calderwood & Harkness LLP on the lab database from Harvey LAB's files, through the API (plan 29 W9).

Reads the manifest from scripts/lab_firm_extract.py, then, as the firm's own people would: adds the people with roles
that follow their titles, clears each client through a conflict check, opens each matter (C&H's own number as the
matter code, the engagement letter's date as the opening date, the letter's partner as lead and its team), and files
every file into its folder. A few of the oldest matters are closed. Safe to run twice (keyed by email, client name,
matter code and file).

    DATABASE_URL=…/legal_memory_lab DEFAULT_FIRM_ID=FIRM-00002 \\
      python scripts/seed_lab_firm.py --base http://127.0.0.1:8072 --root <…/tasks/firm-knowledge>

Requires AUTH_ENABLED=false on that API (X-Member-Id). Refuses any database but legal_memory_lab.
Sign-in details for the people go to var/lab/lab-firm-accounts.txt (git-ignored).
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from seed_dummy_firm import Api, conflict_then_client, say, upload_batch  # noqa: E402

DEV_PASSWORD = "calderwood-ledger-brief-5307"
ROLE_FOR = {"Partner": ["partner"], "Senior Counsel": ["fee_earner"], "Counsel": ["fee_earner"],
            "Of Counsel": ["fee_earner"], "Senior Associate": ["fee_earner"], "Associate": ["fee_earner"],
            "Senior Paralegal": ["paralegal"], "Paralegal": ["paralegal"], "Law Clerk": ["paralegal"],
            "Legal Assistant": ["staff"]}
# The dataset names the firm's General Counsel's Office and records team but no people in them: these are ours.
ADDED_PEOPLE = [
    ("gideon.marsh", "Gideon Marsh", "Conflicts Counsel, General Counsel's Office", ["risk_compliance"]),
    ("helen.okafor", "Helen Okafor", "Records Manager", ["records_manager"]),
    ("simon.reyes", "Simon Reyes", "Knowledge Management Counsel", ["knowledge_manager", "fee_earner"]),
]
# A person's place on one matter, from their title at the firm (the matter roles the app knows).
MATTER_ROLE = {"Partner": "Counsel", "Senior Counsel": "Counsel", "Counsel": "Counsel", "Of Counsel": "Counsel",
               "Senior Associate": "Associate", "Associate": "Associate", "Law Clerk": "Junior",
               "Senior Paralegal": "Paralegal", "Paralegal": "Paralegal", "Legal Assistant": "Paralegal"}
CLOSED_SHARE = 0.2  # the oldest fifth of the matters are closed files


def refuse_wrong_db() -> None:
    from urllib.parse import urlparse

    from app.config import settings
    name = urlparse(settings.database_url).path.lstrip("/")
    if name != "legal_memory_lab":
        sys.exit(f"refusing to seed database {name!r}; expected legal_memory_lab")


def member_by_email(email: str) -> str | None:
    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm
    with use_firm(settings.default_firm_id), connect("system", fallback_firm=settings.default_firm_id) as conn:
        row = conn.execute("SELECT member_id FROM members WHERE firm_id = %s AND lower(email) = %s",
                           (settings.default_firm_id, email.lower())).fetchone()
        return row["member_id"] if row else None


def ensure_person(api: Api, admin: str, name: str, email: str, title: str, practices: list[str], roles: list[str]) -> str:
    mid = member_by_email(email)
    if not mid:
        made = api.call(admin, "POST", "/api/people", json={
            "name": name, "email": email, "role": title, "office": "New York", "practice_areas": practices,
            "is_lawyer": roles[0] not in ("firm_admin", "records_manager", "staff"), "roles": roles,
        })
        mid = (made.get("person") or made)["member_id"]
    api.call(admin, "PUT", f"/api/admin/users/{mid}/roles", json={"roles": roles})
    return mid


def parse_date(text: str | None) -> str | None:
    try:
        return datetime.strptime(text, "%B %d, %Y").date().isoformat() if text else None
    except ValueError:
        return None


def ensure_matter(api: Api, risk: str, lead: str, client_id: str, client: str, m: dict, team: list[tuple[str, str]]) -> dict:
    found = api.call(lead, "GET", "/api/matters", params={"q": m["number"], "limit": 20})
    hit = next((x for x in (found.get("items") or []) if x.get("matter_code") == m["number"]), None)
    if hit:
        return hit
    check = api.call(risk, "POST", "/api/conflicts/check", json={"names": [client], "purpose": m["title"]})
    check_id = check.get("check_id") or check.get("id")
    cur = api.call(risk, "GET", f"/api/conflicts/{check_id}")
    if cur.get("decision") not in ("clear", "waived"):
        api.call(risk, "POST", f"/api/conflicts/{check_id}/decision",
                 json={"decision": "clear", "notes": "No adverse interest on the firm's records."})
    made = api.call(lead, "POST", "/api/matters", json={k: v for k, v in {
        "title": m["title"], "client_id": client_id, "practice_area": m["practice"], "matter_code": m["number"],
        "opened_date": parse_date(m.get("date")), "office": "New York", "lead_member_id": lead,
        "team": [{"member_id": mid, "role": role} for mid, role in team], "conflict_check_id": check_id,
    }.items() if v not in (None, [], "")})
    matter = made.get("matter") or made
    if not matter.get("matter_id"):
        sys.exit(f"matter {m['number']} was not opened: {made}")
    return matter


def file_matter(api: Api, who: str, matter_id: str, root: Path, m: dict) -> int:
    by_folder: dict[str, list[dict]] = defaultdict(list)
    for f in m["files"]:
        by_folder[f["folder"]].append(f)
    filed = 0
    for folder, files in sorted(by_folder.items()):
        for i in range(0, len(files), 25):
            chunk = files[i:i + 25]
            blobs = [(Path(f["path"]).name, mimetypes.guess_type(f["path"])[0] or "application/octet-stream",
                      (root / m["number"] / f["path"]).read_bytes()) for f in chunk]
            filed += len(upload_batch(api, who, matter_id=matter_id, files=blobs, folder_prefix=folder or None))
    return filed


ACRONYMS = {"hsr", "ftc", "doj", "nda", "spa", "apa", "llc", "lp", "ipo", "sec", "irs", "ucc", "jv", "pno", "ppa", "fcc",
             "ferc", "fda", "gdpr", "itar", "ear", "ofac", "cfius", "esg", "kyc", "aml", "ip", "ma", "nwc", "loi", "sow",
             "msa", "saas", "abl", "ppm", "lpa", "rofr", "mac", "ebitda", "hhi", "pe", "us", "uk", "eu", "ceo", "cfo", "gc",
            "rfp", "rfa", "cid", "doj", "pcaob", "edgar", "nasdaq", "nyse", "spac", "pipe", "ppp", "nol", "tcja"}
SMALL = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "v", "vs", "with"}
CLASS_WORDS = [  # first match wins; the file name is tried before the title
    ("pleading", r"complaint|answer|motion|petition|brief|pleading|counterclaim|summons|interrogator|\brfp\b|\brfa\b|subpoena|requests? for (production|admission)"),
    ("opinion", r"opinion"),
    ("research_memo", r"memo|memorandum|research"),
    ("invoice", r"invoice|billing"),
    ("internal", r"checklist|tracker|chart|\blog\b|minutes|schedule|timeline|report|summary|deck|presentation|model|analysis|certificate|list"),
    ("contract", r"engagement.letter|agreement|contract|term.sheet|side.letter|lease|amendment|indenture|guarant|note.purchase|credit|commitment|charter|bylaws|consent|resolution"),
    ("written_submission", r"submission|filing|white.paper|response|request|notification|form|application|protest|comment"),
    ("correspondence", r"letter|correspondence|notice|update|instruction"),
]
DATE_RE = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2}), (\d{4})\b")


def humanise(stem: str) -> str:
    """'market-definition-competitive-analysis-memo' → 'Market definition competitive analysis memo' (acronyms kept)."""
    words = re.split(r"[-_\s]+", stem.strip())
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if lw in ACRONYMS:
            out.append(lw.upper())
        elif re.fullmatch(r"\d+[a-z]?|[a-z]{1,3}\d+", lw):
            out.append(w.upper() if re.match(r"[a-z]", lw) or (re.search(r"[a-z]", lw) and len(lw) <= 3) else w)  # FY2022, 10K
        else:
            out.append(lw.capitalize() if i == 0 else lw)
    return " ".join(out)


def profile_of(path: Path) -> dict:
    """What a records clerk would type for this file: its own title, the date on it, its class, its status."""
    import docx
    stem, ext = path.stem, path.suffix.lower()
    title, when = humanise(stem), None
    if ext == ".docx":
        try:
            paras = [p.text.strip() for p in docx.Document(str(path)).paragraphs if p.text.strip()][:40]
        except Exception:  # noqa: BLE001 — an unreadable file keeps its file name
            paras = []
        re_line = next((p for p in paras if re.match(r"^\s*(Re|RE|Subject)\s*[:—–]", p)), None)
        if re_line:
            t = re.sub(r"^\s*(Re|RE|Subject)\s*[:—–]\s*", "", re_line)
            t = re.split(r"\s+(?:—\s*)?(?:New\s+)?(?:C&H )?Matter No\.?|\s+PROPOSED MATTER", t)[0].strip(" —–-;:.")
            # "Preliminary Antitrust Risk Assessment — Acquisition of …": the matter is known; keep what the paper is,
            # unless the first part is only a reference ("HSR Transaction No. 20241487 — Voluntary Submission …").
            parts = [x.strip() for x in re.split(r"\s+[—–]\s+", t) if x.strip()]
            if len(parts) > 1:
                t = parts[1] if re.search(r"\bNo\.\s*\S+$|^(Re|Ref)\b", parts[0]) else parts[0]
            # A "Re:" line naming the deal, not the paper ("Agreement of Lease dated …" on a certificate transmittal)
            # shares no word with the file's own name: then the file name says better what the paper is.
            ours = {w[:5] for w in re.findall(r"[a-z]{4,}", stem.lower())}
            theirs = {w[:5] for w in re.findall(r"[a-z]{4,}", t.lower())}
            if 12 <= len(t) and ours & theirs and not stem.startswith("engagement-letter"):
                title = t if len(t) <= 110 else t[:110].rsplit(" ", 1)[0].rstrip(",;:—– ") + "…"
        d = next((DATE_RE.search(p) for p in paras if DATE_RE.search(p)), None)
        if d:
            when = datetime.strptime(d.group(0), "%B %d, %Y").date().isoformat()
    elif ext == ".eml":
        import email
        from email import policy
        msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
        subj = re.sub(r"\s+", " ", str(msg.get("subject") or "")).strip()
        title = re.sub(r"\s*[\[(](C&H )?Matter No\.?[^\])]*[\])]", "", subj).strip() or title
        try:
            when = msg["date"].datetime.date().isoformat() if msg["date"] else None
        except Exception:  # noqa: BLE001
            when = None
    if stem.startswith("engagement-letter"):
        title = "Engagement letter"
    title = title[:1].upper() + title[1:]
    lower = f"{stem} {title}".lower()
    by_name = next((k for k, pat in CLASS_WORDS if re.search(pat, stem.replace("-", " ").lower())), None)
    klass = "email" if ext == ".eml" else by_name or next((k for k, pat in CLASS_WORDS if re.search(pat, title.lower())), "internal")
    status = "draft" if re.search(r"draft|redline|markup|blackline", lower) else ("executed" if re.search(r"executed|signed", lower) else "final")
    return {k: v for k, v in {"title": title, "doc_date": when, "document_type": klass, "status": status}.items() if v}


def profile_matter(api: Api, who: str, matter_id: str, root: Path, m: dict) -> int:
    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm
    with use_firm(settings.default_firm_id), connect("system", fallback_firm=settings.default_firm_id) as conn:
        # By the file each document was filed from (an email is filed under its subject, not its file name).
        docs = {(r["folder_path"] or "", r["relative_path"].rsplit("/", 1)[-1]): r["document_id"] for r in conn.execute(
            """SELECT DISTINCT d.document_id, d.folder_path, f.relative_path FROM documents d
               JOIN upload_batch_files f ON f.document_id = d.document_id
               WHERE d.matter_id = %s AND d.archived_at IS NULL""", (matter_id,))}
    planned = []
    for f in m["files"]:
        doc = docs.get((f["folder"], Path(f["path"]).name))
        if doc:
            planned.append((doc, f, profile_of(root / m["number"] / f["path"])))
    # Two papers in one folder never share a name: add what the file name says that the title does not
    # ("Witness Preparation — Vollmer", "Annual Compliance Memorandum — FY2022"), else the date.
    groups: dict[tuple[str, str], list] = defaultdict(list)
    for item in planned:
        groups[(item[1]["folder"], item[2]["title"].lower())].append(item)
    for same in (g for g in groups.values() if len(g) > 1):
        for _, f, prof in same:
            have = re.findall(r"[a-z0-9]{2,}", prof["title"].lower())
            covered = lambda w: any(h.startswith(w[:4]) or w.startswith(h[:4]) for h in have)  # noqa: E731
            extra = [w for w in re.split(r"[-_]+", Path(f["path"]).stem) if len(w) > 1 and not covered(w.lower())
                     and w.lower() not in {"memo", "letter", "docx", "final", "the", "of", "and", "to", "re"}]
            tail = " ".join(x if re.search(r"\d", x) or x.isupper() else x.capitalize() for x in humanise("-".join(extra)).split())
            prof["title"] = f"{prof['title']} — {tail}" if extra else f"{prof['title']} — {prof.get('doc_date', '')}".rstrip(" —")
    for doc, _, prof in planned:
        api.call(who, "PATCH", f"/api/documents/{doc}/profile", json={"changes": prof}, ok=(200, 201, 204), allow=(400, 403, 409, 422))
    return len(planned)


def plant_credentials(people: dict[str, str], names: dict[str, str]) -> None:
    from app.auth import passwords, totp
    from app.auth.key_vault import get_key_vault
    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    firm_id, vault = settings.default_firm_id, get_key_vault()
    hashed = passwords.hash_password(DEV_PASSWORD)
    lines = [f"Calderwood & Harkness (lab) accounts — firm {firm_id}", f"Password (all): {DEV_PASSWORD}", ""]
    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        for key in ("auth.password_enabled", "auth.require_mfa"):
            conn.execute("""INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, %s, 'true'::jsonb)
                            ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value""", (firm_id, key))
        for email, mid in sorted(people.items()):
            conn.execute("""INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, %s)
                            ON CONFLICT (member_id) DO UPDATE SET password_hash = EXCLUDED.password_hash,
                            failed_count = 0, locked_until = NULL""", (mid, firm_id, hashed))
            secret = totp.new_secret()
            conn.execute("""INSERT INTO member_totp (member_id, firm_id, secret_enc, confirmed_at, last_step)
                            VALUES (%s, %s, %s, now(), 0)
                            ON CONFLICT (member_id) DO UPDATE SET secret_enc = EXCLUDED.secret_enc, confirmed_at = now(), last_step = 0""",
                         (mid, firm_id, vault.encrypt_key(secret)))
            # "first.last <email> MEM-…": the UI tour picks people by first name (scripts/ui_tour/lib.cjs).
            label = re.sub(r"[^a-z.]", "", ".".join(names.get(email, email.split("@")[0]).lower().split()[::max(1, len(names.get(email, "x").split()) - 1)]))
            lines += [f"{label} <{email}> {mid}", f"  secret: {secret}", ""]
        conn.commit()
    out = ROOT / "var" / "lab" / "lab-firm-accounts.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out.chmod(0o600)
    say(f"sign-in details → {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8072")
    ap.add_argument("--root", required=True, help="the dataset's tasks/firm-knowledge folder")
    ap.add_argument("--manifest", default=str(ROOT / "var" / "lab" / "manifest.json"))
    ap.add_argument("--admin", default="MEM-00002", help="the firm administrator create_firm made")
    ap.add_argument("--structure-only", action="store_true")
    ap.add_argument("--credentials-only", action="store_true", help="only (re)write sign-in details for the firm's people")
    ap.add_argument("--profile-only", action="store_true", help="only give filed documents their titles, dates and classes")
    a = ap.parse_args()
    refuse_wrong_db()
    api = Api(a.base)
    man = json.loads(Path(a.manifest).read_text())
    files_root = Path(a.root) / "dms" / "matters"
    names = {f"{local}@{man['domain']}": name for local, name, _, _ in ADDED_PEOPLE} | {p["email"]: p["name"] for p in man["people"]}
    names[f"nora.whitcombe@{man['domain']}"] = "Nora Whitcombe"  # the administrator create_firm made
    if a.profile_only:
        from app.config import settings
        from app.db.connection import connect
        from app.db.firm_context import use_firm
        with use_firm(settings.default_firm_id), connect("system", fallback_firm=settings.default_firm_id) as conn:
            by_code = {r["matter_code"]: r["matter_id"] for r in conn.execute("SELECT matter_code, matter_id FROM matters WHERE matter_code IS NOT NULL")}
            leads = {r["matter_id"]: r["member_id"] for r in conn.execute(
                "SELECT matter_id, member_id FROM matter_members WHERE role_on_matter ILIKE 'lead%' AND ended_at IS NULL")}
            closed = {r["matter_id"] for r in conn.execute("SELECT matter_id FROM matters WHERE status = 'Closed'")}
        for m in man["matters"]:
            mid = by_code.get(m["number"])
            if not mid:
                continue
            if mid in closed:  # a closed file is read-only: reopen, profile, close again
                api.call(leads[mid], "POST", f"/api/matters/{mid}/reopen", json={"reason": "Completing the closed file's document profiles"},
                         ok=(200, 201, 204, 409))
            say(f"{m['number']}: {profile_matter(api, leads[mid], mid, files_root, m)} documents profiled")
            if mid in closed:
                api.call(leads[mid], "POST", f"/api/matters/{mid}/close", json={"outcome": "Engagement completed; file closed"},
                         ok=(200, 201, 204, 409))
        return
    if a.credentials_only:
        plant_credentials({e: member_by_email(e) for e in names if member_by_email(e)}, names)
        return

    people: dict[str, str] = {}
    ids: dict[str, str] = {}
    for local, name, title, roles in ADDED_PEOPLE:
        email = f"{local}@{man['domain']}"
        ids[name] = people[email] = ensure_person(api, a.admin, name, email, title, [], roles)
    for p in man["people"]:
        roles = ROLE_FOR.get(p["title"], ["fee_earner"])
        ids[p["name"]] = people[p["email"]] = ensure_person(api, a.admin, p["name"], p["email"], p["title"], p["practices"], roles)
    say(f"{len(people)} people")
    risk = ids["Gideon Marsh"]

    clients: dict[str, str] = {}
    for m in man["matters"]:
        if m["client"] not in clients:
            c = conflict_then_client(api, ids[m["lead"]], risk, m["client"], industry="", hq="")
            clients[m["client"]] = c["client_id"]
    say(f"{len(clients)} clients")

    titles = {p["name"]: p["title"] for p in man["people"]}
    dated = sorted(man["matters"], key=lambda m: parse_date(m.get("date")) or "9999")
    closing = {m["number"] for m in dated[: int(len(dated) * CLOSED_SHARE)]}
    total = 0
    for m in man["matters"]:
        lead = ids[m["lead"]]
        team = [(ids[t["name"]], MATTER_ROLE.get(titles.get(t["name"], t["title"]), "Associate")) for t in m["team"] if t["name"] in ids]
        matter = ensure_matter(api, risk, lead, clients[m["client"]], m["client"], m, team)
        mid = matter["matter_id"]
        if not a.structure_only:
            if matter.get("status") == "Closed":  # a closed file takes nothing: reopen, file, close again
                api.call(lead, "POST", f"/api/matters/{mid}/reopen", json={"reason": "Bringing the closed file's papers in"},
                         ok=(200, 201, 204, 409))
                matter["status"] = "Open"
            n = file_matter(api, lead, mid, files_root, m)
            profile_matter(api, lead, mid, files_root, m)
            total += n
            say(f"{m['number']} {m['title'][:60]} → {mid}: {n} files")
        if m["number"] in closing and matter.get("status") != "Closed":
            api.call(lead, "POST", f"/api/matters/{mid}/close", json={"outcome": "Engagement completed; file closed"},
                     ok=(200, 201, 204, 409))
    say(f"{len(man['matters'])} matters, {total} files filed")
    plant_credentials(people, names)


if __name__ == "__main__":
    main()
