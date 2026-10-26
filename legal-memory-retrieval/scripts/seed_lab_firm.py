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
    a = ap.parse_args()
    refuse_wrong_db()
    api = Api(a.base)
    man = json.loads(Path(a.manifest).read_text())
    files_root = Path(a.root) / "dms" / "matters"
    names = {f"{local}@{man['domain']}": name for local, name, _, _ in ADDED_PEOPLE} | {p["email"]: p["name"] for p in man["people"]}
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
            total += n
            say(f"{m['number']} {m['title'][:60]} → {mid}: {n} files")
        if m["number"] in closing and matter.get("status") != "Closed":
            api.call(lead, "POST", f"/api/matters/{mid}/close", json={"outcome": "Engagement completed; file closed"},
                     ok=(200, 201, 204, 409))
    say(f"{len(man['matters'])} matters, {total} files filed")
    plant_credentials(people, names)


if __name__ == "__main__":
    main()
