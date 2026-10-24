#!/usr/bin/env python3
"""Build Aster Rowe Legal LLP as a second firm on legal_memory_dummy (beside Harbour).

Safe to run twice: keyed by email, client name, matter title and document title.
Refuses unless the database name is legal_memory_dummy (or --force-db).

    python scripts/seed_aster_rowe.py --base http://127.0.0.1:8070
    python scripts/seed_aster_rowe.py --base http://127.0.0.1:8070 --skip-docs
    python scripts/seed_aster_rowe.py --base http://127.0.0.1:8070 --limit-matters 5
    python scripts/seed_aster_rowe.py --base http://127.0.0.1:8070 --from-matter 100

Requires AUTH_ENABLED=false (X-Member-Id). Firm context comes from the caller's members.firm_id.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from aster_rowe_content import (  # noqa: E402
    CLIENTS,
    CONTACT_ROLES,
    DECLINED_CLIENT,
    DEV_PASSWORD,
    DOMAIN,
    DUPLICATE_A,
    DUPLICATE_B,
    FIRM_NAME,
    FIRM_SLUG,
    FLAGSHIP_BY_ARCHETYPE,
    MATTERS,
    PEOPLE,
    SIZE_BUDGET_GB,
    SIZE_HARD_CAP_GB,
    TEAMS,
    WALL_CLIENT_A,
    WALL_CLIENT_B,
    WALL_MATTER_A,
    WALL_NAME,
    gold_tasks,
)
from aster_rowe_docs import (  # noqa: E402
    email_thread_pack,
    estimate_corpus_bytes,
    flagship_version_docx,
    matter_document_pack,
)

SUMMARY: dict = {
    "people": {}, "clients": {}, "matters": {}, "documents": 0, "emails": 0,
    "upload_bytes": 0, "bugs": [], "notes": [], "firm_id": None,
}
# Shares the clone object store with Harbour (.env OBJECT_STORE_ROOT).
OBJECT_STORE = ROOT / "var" / "dummy-firm-object-store"
PROGRESS_PATH = ROOT / "var" / "aster-rowe-progress.json"


class Api:
    def __init__(self, base: str):
        self.http = httpx.Client(base_url=base.rstrip("/"), timeout=180)

    def call(self, who: str, method: str, path: str, ok=(200, 201, 202, 204), allow=(409, 404), **kw):
        r = self.http.request(method, path, headers={"X-Member-Id": who}, **kw)
        if r.status_code in ok:
            if not r.content:
                return None
            if r.headers.get("content-type", "").startswith("application/json"):
                return r.json()
            return r.content
        if r.status_code in allow:
            return {"_status": r.status_code, "_body": r.text[:400]}
        raise SystemExit(f"{method} {path} as {who} → {r.status_code}: {r.text[:500]}")


def say(msg: str) -> None:
    print(f"· {msg}", flush=True)


def bug(msg: str) -> None:
    SUMMARY["bugs"].append(msg)
    print(f"! BUG: {msg}", flush=True)


def refuse_wrong_db(force: bool) -> None:
    from app.config import settings

    name = urlparse(settings.database_url).path.lstrip("/")
    if name != "legal_memory_dummy" and not force:
        sys.exit(f"refusing to seed database {name!r}; expected legal_memory_dummy (pass --force-db to override)")


def load_progress() -> dict:
    if PROGRESS_PATH.exists():
        return json.loads(PROGRESS_PATH.read_text(encoding="utf-8"))
    return {"completed_matter_titles": []}


def save_progress(data: dict) -> None:
    PROGRESS_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def ensure_firm() -> tuple[str, str]:
    """Return (firm_id, admin_member_id), creating Aster Rowe if needed."""
    from app import firms
    from app.db.connection import connect

    admin_email = f"anya.shah@{DOMAIN}"
    with connect("system") as conn:
        row = conn.execute("SELECT firm_id FROM firms WHERE slug = %s", (FIRM_SLUG,)).fetchone()
        if row:
            firm_id = row["firm_id"]
            admin = conn.execute(
                "SELECT member_id FROM members WHERE firm_id=%s AND lower(email)=%s",
                (firm_id, admin_email),
            ).fetchone()
            if not admin:
                admin = conn.execute(
                    "SELECT m.member_id FROM members m JOIN member_roles r USING (firm_id, member_id) "
                    "WHERE m.firm_id=%s AND r.role_key='firm_admin' LIMIT 1",
                    (firm_id,),
                ).fetchone()
            if not admin:
                sys.exit(f"firm {firm_id} exists but has no firm_admin")
            say(f"firm exists {firm_id}")
            SUMMARY["firm_id"] = firm_id
            return firm_id, admin["member_id"]
        try:
            made = firms.create_firm(
                conn,
                name=FIRM_NAME,
                slug=FIRM_SLUG,
                admin_name="Anya Shah",
                admin_email=admin_email,
                domains=[DOMAIN],
                office="Mumbai",
            )
        except firms.FirmError as exc:
            sys.exit(f"create_firm failed: {exc}")
        say(f"created firm {made.firm_id} admin {made.admin_member_id}")
        SUMMARY["firm_id"] = made.firm_id
        return made.firm_id, made.admin_member_id


def find_person_id_by_email(firm_id: str, email: str) -> str | None:
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        row = conn.execute(
            "SELECT member_id FROM members WHERE firm_id=%s AND lower(email)=%s",
            (firm_id, email.lower()),
        ).fetchone()
        return row["member_id"] if row else None


def ensure_people(api: Api, firm_id: str, admin: str) -> dict[str, str]:
    ids: dict[str, str] = {}
    for local, name, title, office, joined, areas, specs, roles in PEOPLE:
        email = f"{local}@{DOMAIN}"
        is_service = local.startswith("svc.") or "integration" in roles
        mid = find_person_id_by_email(firm_id, email)
        if mid:
            api.call(admin, "PUT", f"/api/admin/users/{mid}/roles", json={"roles": list(roles)})
            api.call(admin, "PATCH", f"/api/people/{mid}", json={
                "name": name, "role": title, "office": office, "joined_year": joined,
                "practice_areas": areas, "specializations": specs, "is_lawyer": not is_service,
            }, ok=(200, 201, 204))
            say(f"person exists {name} ({mid})")
        else:
            made = api.call(admin, "POST", "/api/people", json={
                "name": name, "email": email, "role": title, "office": office, "joined_year": joined,
                "practice_areas": areas, "specializations": specs, "is_lawyer": not is_service,
                "roles": list(roles),
            })
            person = made.get("person") or made
            mid = person["member_id"]
            api.call(admin, "PUT", f"/api/admin/users/{mid}/roles", json={"roles": list(roles)})
            say(f"created {name} ({mid})")
        if is_service:
            _mark_service_account(firm_id, mid)
        ids[local] = mid
        SUMMARY["people"][email] = mid
    return ids


def _mark_service_account(firm_id: str, member_id: str) -> None:
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        conn.execute(
            "UPDATE members SET is_service = true, is_lawyer = false WHERE member_id = %s AND firm_id = %s",
            (member_id, firm_id),
        )
        conn.commit()


def ensure_teams(api: Api, admin: str, ids: dict[str, str]) -> dict[str, str]:
    data = api.call(admin, "GET", "/api/admin/teams")
    items = data.get("items") or data.get("teams") or []
    by_name = {t["name"]: t for t in items}
    out: dict[str, str] = {}
    for name, kind in TEAMS:
        if name in by_name:
            out[name] = by_name[name]["team_id"]
            continue
        made = api.call(admin, "POST", "/api/admin/teams", json={"name": name, "kind": kind})
        team = made.get("team") or made
        out[name] = team["team_id"]
        say(f"team {name}")
    for local, mid in ids.items():
        if local.startswith("svc."):
            continue
        person = next((p for p in PEOPLE if p[0] == local), None)
        if not person:
            continue
        office = person[3]
        areas = person[5]
        for team_name in [office] + list(areas):
            tid = out.get(team_name)
            if not tid:
                continue
            api.call(admin, "PUT", f"/api/admin/teams/{tid}/members/{mid}",
                     json={"team_role": "member"}, ok=(200, 201, 204, 409))
    return out


def conflict_then_client(api: Api, creator: str, risk: str, name: str, *, industry: str, hq: str,
                         decision: str = "clear", notes: str = "No conflict on the firm's records.") -> dict:
    clients = api.call(creator, "GET", "/api/clients", params={"q": name[:40], "limit": 50})
    items = clients.get("items") or []
    hit = next((c for c in items if c["name"] == name), None)
    if hit:
        return hit
    check = api.call(creator, "POST", "/api/conflicts/check", json={"names": [name], "purpose": f"New client: {name}"})
    check_id = check.get("check_id") or check.get("id")
    cur = api.call(risk, "GET", f"/api/conflicts/{check_id}")
    if cur.get("decision") not in ("clear", "waived", "conflict"):
        if cur.get("status") != "cleared" and not cur.get("decision"):
            api.call(risk, "POST", f"/api/conflicts/{check_id}/decision",
                     json={"decision": decision, "notes": notes})
    if decision == "conflict":
        SUMMARY["clients"][name] = {"declined": True, "check_id": check_id}
        say(f"declined client {name}")
        return {"client_id": None, "name": name, "declined": True}
    made = api.call(creator, "POST", "/api/clients", json={
        "name": name, "check_id": check_id, "industry": industry, "headquarters": hq,
        "confirm_not_duplicate": True,
    })
    return made.get("client") or made


def ensure_clients(api: Api, risk: str, partner: str, ids: dict[str, str]) -> dict[str, str]:
    client_ids: dict[str, str] = {}
    groups: dict[str, str] = {}
    rng = random.Random(42)
    for name, industry, hq, group, status_hint, notes_kind in CLIENTS:
        if status_hint == "declined":
            conflict_then_client(api, partner, risk, name, industry=industry, hq=hq,
                                 decision="conflict",
                                 notes="Possible conflict; intake declined.")
            continue
        client = conflict_then_client(api, partner, risk, name, industry=industry, hq=hq)
        if client.get("declined") or not client.get("client_id"):
            continue
        cid = client["client_id"]
        client_ids[name] = cid
        SUMMARY["clients"][name] = cid
        if status_hint == "inactive":
            api.call(partner, "PATCH", f"/api/clients/{cid}", json={"status": "inactive"}, ok=(200, 201, 204))
        if group:
            if group not in groups:
                groups[group] = cid
            elif groups[group] != cid:
                api.call(partner, "PUT", f"/api/clients/{cid}/parent",
                         json={"parent_client_id": groups[group]}, ok=(200, 201, 204, 409))
        detail = api.call(partner, "GET", f"/api/clients/{cid}")
        client_row = detail.get("client") or detail
        contacts = client_row.get("contacts") or detail.get("contacts") or []
        if len(contacts) < 2:
            for i in range(rng.randint(2, 3) - len(contacts)):
                role = CONTACT_ROLES[(hash(name) + i) % len(CONTACT_ROLES)]
                api.call(partner, "POST", f"/api/clients/{cid}/contacts", json={
                    "name": f"{role.split()[0]} Contact {i + 1}",
                    "title": role,
                    "email": f"contact{i + 1}.{cid[-6:].lower()}@example.invalid",
                    "phone": f"+91-22-4{rng.randint(100000, 999999)}",
                }, ok=(200, 201, 409))
        if notes_kind:
            notes = client_row.get("notes") or detail.get("notes") or []
            if not notes:
                text = {
                    "prefers": "Prefers written updates on Fridays; board papers in Word.",
                    "avoid": "Do not contact the trading desk directly; all instructions via GC.",
                    "terms": "Standard engagement letter; 30-day billing.",
                }[notes_kind]
                api.call(partner, "POST", f"/api/clients/{cid}/notes",
                         json={"kind": notes_kind, "text": text}, ok=(200, 201, 409))
        say(f"client {name} → {cid}")
    if DUPLICATE_A not in client_ids:
        bug(f"missing duplicate pair client {DUPLICATE_A}")
    return client_ids


def resolve_templates(api: Api, who: str) -> dict[str, str]:
    data = api.call(who, "GET", "/api/matter-templates")
    items = data.get("items") or []
    out: dict[str, str] = {}
    for t in items:
        name = (t.get("name") or "").lower()
        tid = t["template_id"]
        if "litigation" in name:
            out["TPL-LITIGATION"] = tid
        elif "arbitration" in name:
            out["TPL-ARBITRATION"] = tid
        elif "transaction" in name:
            out["TPL-TRANSACTION"] = tid
        elif "advisory" in name:
            out["TPL-ADVISORY"] = tid
        elif "general" in name:
            out["TPL-GENERAL"] = tid
    return out


def ensure_matter(api: Api, creator: str, lead_id: str, team_ids: list[tuple[str, str]],
                  client_id: str, spec, risk: str, templates: dict[str, str]) -> dict:
    found = api.call(lead_id, "GET", "/api/matters", params={"q": spec.title[:50], "limit": 50})
    items = found.get("items") or []
    existing = next((m for m in items if m.get("title") == spec.title), None)
    if existing:
        return existing

    decision = spec.conflict or "clear"
    names = [spec.client] + ([spec.opposing] if spec.opposing else [])
    check = api.call(risk, "POST", "/api/conflicts/check",
                     json={"names": names, "purpose": spec.title})
    check_id = check.get("check_id") or check.get("id")
    cur = api.call(risk, "GET", f"/api/conflicts/{check_id}")
    if cur.get("decision") not in ("clear", "waived", "conflict"):
        if decision != "possible":
            api.call(risk, "POST", f"/api/conflicts/{check_id}/decision",
                     json={"decision": "waived" if decision == "waived" else "clear",
                           "notes": "Cleared on the firm's records."})

    template_id = templates.get(spec.template) or templates.get("TPL-GENERAL")
    facts = list(spec.facts or [])
    facts.append(f"Our role: {spec.our_role}. Currency: {spec.currency}.")
    body = {
        "title": spec.title,
        "client_id": client_id,
        "practice_area": spec.practice,
        "lead_member_id": lead_id,
        "template_id": template_id,
        "access_mode": spec.access,
        "team": [{"member_id": mid, "role": role} for mid, role in team_ids],
        "facts": facts,
        "legal_issues": spec.issues,
        "opposing_party": spec.opposing,
        "court": spec.forum,
        "claim_amount": float(spec.claim) if spec.claim and str(spec.claim).replace(".", "").isdigit() else None,
    }
    if spec.stage != "Pending" and decision != "possible":
        body["conflict_check_id"] = check_id
    made = api.call(creator, "POST", "/api/matters", json={k: v for k, v in body.items() if v is not None})
    if isinstance(made, dict) and made.get("_status"):
        bug(f"matter create failed for {spec.title}: {made.get('_body')}")
        return {}
    matter = made.get("matter") or made
    if not matter.get("matter_id"):
        bug(f"matter create missing id for {spec.title}: {made}")
        return {}
    mid = matter["matter_id"]

    if spec.stage == "Pending" or decision == "possible":
        say(f"pending matter {spec.title}")
        return matter

    if matter.get("status") == "Pending":
        api.call(lead_id, "POST", f"/api/matters/{mid}/open", ok=(200, 201, 204, 400, 409))
        matter = api.call(lead_id, "GET", f"/api/matters/{mid}") or matter
        matter = (matter.get("matter") or matter) if isinstance(matter, dict) else matter

    if spec.access == "restricted":
        api.call(risk, "PUT", f"/api/access/matters/{mid}",
                 json={"mode": "restricted", "hide_existence": True}, ok=(200, 201, 204))

    if spec.stage == "On hold":
        api.call(lead_id, "PATCH", f"/api/matters/{mid}",
                 json={"changes": {"status": "On hold"}}, ok=(200, 201, 204, 409))
    elif spec.stage == "Closed":
        api.call(lead_id, "POST", f"/api/matters/{mid}/close",
                 json={"outcome": "Completed — file closed"}, ok=(200, 201, 204, 409))
    elif spec.stage == "Archived":
        api.call(lead_id, "POST", f"/api/matters/{mid}/close",
                 json={"outcome": "Archived after retention review"}, ok=(200, 201, 204, 409))
        api.call(lead_id, "POST", f"/api/matters/{mid}/archive", ok=(200, 201, 204, 409))

    say(f"matter {spec.stage}: {spec.title} → {mid}")
    return matter if isinstance(matter, dict) else api.call(lead_id, "GET", f"/api/matters/{mid}")


def uploaded_gb() -> float:
    return SUMMARY["upload_bytes"] / 1e9


def object_store_gb() -> float:
    if not OBJECT_STORE.exists():
        return 0.0
    total = 0
    for p in OBJECT_STORE.rglob("*"):
        if p.is_file():
            total += p.stat().st_size
    return total / 1e9


def check_size_budget(max_gb: float, hard_gb: float) -> None:
    """Stop before we exceed the disk budget (raw uploads or object store)."""
    raw = uploaded_gb()
    store = object_store_gb()
    # Overhead proxy: max of tracked uploads and on-disk store.
    used = max(raw, store)
    if used >= hard_gb:
        raise SystemExit(
            f"hard size cap hit: {used:.2f} GB >= {hard_gb} GB "
            f"(uploads={raw:.2f} GB, object_store={store:.2f} GB). Reduce --limit-matters or doc packs."
        )
    if used >= max_gb:
        raise SystemExit(
            f"size budget hit: {used:.2f} GB >= {max_gb} GB "
            f"(uploads={raw:.2f} GB, object_store={store:.2f} GB). Pass a higher --max-gb only if intentional."
        )


def upload_batch(api: Api, who: str, *, matter_id: str, files: list[tuple[str, str, bytes]],
                 folder_prefix: str | None = None, doc_date: str | None = None,
                 author_name: str | None = None, profile: dict | None = None) -> list[str]:
    if not files:
        return []
    SUMMARY["upload_bytes"] += sum(len(b) for _, _, b in files)
    data: dict = {"matter_id": matter_id, "container_kind": "matter", "container_id": matter_id}
    if folder_prefix:
        data["folder_prefix"] = folder_prefix
    profile = dict(profile or {})
    if doc_date:
        profile["doc_date"] = doc_date
    if author_name:
        profile["author_name"] = author_name
    if profile:
        data["profile"] = json.dumps(profile)
    multipart = [("files", (name, blob, mime)) for name, mime, blob in files]
    batch = api.call(who, "POST", "/api/uploads/batches", data=data, files=multipart)
    if not isinstance(batch, dict) or batch.get("_status"):
        say(f"  upload batch refused: {batch}")
        return []
    batch_id = batch.get("batch_id") or (batch.get("batch") or {}).get("batch_id")
    if not batch_id:
        say(f"  upload batch missing id: {str(batch)[:200]}")
        return []
    api.call(who, "POST", f"/api/uploads/batches/{batch_id}/run")
    doc_ids: list[str] = []
    for _ in range(180):
        info = api.call(who, "GET", f"/api/uploads/batches/{batch_id}")
        if not isinstance(info, dict) or info.get("_status"):
            say(f"  batch {batch_id} status poll failed: {info}")
            return doc_ids
        rows = (info.get("batch") or info).get("files") or []
        if rows and all(r.get("status") in ("indexed", "duplicate", "failed", "rejected", "skipped") for r in rows):
            for r in rows:
                if r.get("document_id"):
                    doc_ids.append(r["document_id"])
                    SUMMARY["documents"] += 1
                elif r.get("status") not in ("duplicate",):
                    say(f"  upload {r.get('filename')}: {r.get('status')} {r.get('error') or ''}")
            return doc_ids
        time.sleep(0.4)
    say(f"  batch {batch_id} still processing")
    return doc_ids


def seed_matter_docs(api: Api, ids: dict[str, str], matter: dict, spec, rng: random.Random) -> list[str]:
    mid = matter["matter_id"]
    who = ids[spec.lead]
    reopened = False
    # Refresh status — list payloads can be stale after close/archive.
    fresh = api.call(who, "GET", f"/api/matters/{mid}", ok=(200, 201, 403, 404))
    if isinstance(fresh, dict) and not fresh.get("_status"):
        matter = fresh.get("matter") or fresh
    status = (matter.get("status") or "").lower()
    if status in ("closed", "archived"):
        api.call(who, "POST", f"/api/matters/{mid}/unarchive",
                 json={"reason": "File the working papers"}, ok=(200, 201, 204, 400, 409, 422))
        api.call(who, "POST", f"/api/matters/{mid}/reopen",
                 json={"reason": "File the working papers"}, ok=(200, 201, 204, 400, 409, 422))
        reopened = True
        # Confirm open before uploading — closed matters reject batches.
        again = api.call(who, "GET", f"/api/matters/{mid}")
        again = (again.get("matter") or again) if isinstance(again, dict) else {}
        if (again.get("status") or "").lower() in ("closed", "archived"):
            say(f"  skip docs — could not reopen {spec.title} (status={again.get('status')})")
            return []

    pack = matter_document_pack(spec, rng=rng, ref=matter.get("matter_code") or matter.get("matter_number"))
    existing = api.call(who, "GET", f"/api/documents?matter_id={mid}&limit=200")
    titles = {d["title"] for d in (existing.get("items") or [])}
    todo = []
    for row in pack:
        name, mime, blob, folder = row[0], row[1], row[2], row[3]
        doc_date = row[4] if len(row) > 4 else None
        profile = row[5] if len(row) > 5 else {}
        stem = name.replace(".docx", "").replace(".xlsx", "").replace(".eml", "").replace(".csv", "")
        if name in titles or stem in titles:
            continue
        todo.append((name, mime, blob, folder, doc_date, profile))
    if not todo and titles:
        return [d["document_id"] for d in (existing.get("items") or [])]

    author_name = next((p[1] for p in PEOPLE if p[0] == spec.lead), None)
    doc_ids: list[str] = []
    by_key: dict[tuple, list] = {}
    for name, mime, blob, folder, doc_date, profile in todo:
        key = (folder, doc_date.isoformat() if doc_date else "", json.dumps(profile, sort_keys=True))
        by_key.setdefault(key, []).append((name, mime, blob))
    for (folder, doc_date_s, profile_s), files in by_key.items():
        api.call(who, "POST", f"/api/workspaces/matter/{mid}/folders",
                 json={"path": folder}, ok=(200, 201, 204, 409, 403))
        for i in range(0, len(files), 10):
            ids_up = upload_batch(
                api, who, matter_id=mid, files=files[i:i + 10], folder_prefix=folder,
                doc_date=doc_date_s or None, author_name=author_name, profile=json.loads(profile_s),
            )
            doc_ids.extend(ids_up)

    # Flagship version history
    if spec.flagged and "flagship" in str(spec.flagged) and doc_ids:
        listing = api.call(who, "GET", f"/api/documents?matter_id={mid}&limit=200")
        from aster_rowe_content import ARCHETYPES
        from aster_rowe_docs import _short, fact_document_name

        draft_title = fact_document_name(spec.archetype, ARCHETYPES[spec.archetype]["fact_keys"][0], _short(spec.title), draft=True)
        agree = next((d for d in (listing.get("items") or []) if d.get("title") in (draft_title, draft_title[:-5])), None)
        if agree:
            for v in (2, 3):
                blob = flagship_version_docx(spec, v)
                api.call(
                    who, "POST", f"/api/editor/documents/{agree['document_id']}/versions",
                    data={"note": f"Version {v} — negotiation markup"},
                    files={"file": (f"Agreement v{v}.docx", blob, DOCX_MIME)},
                    ok=(200, 201, 409, 422, 403),
                )

    if reopened:
        api.call(who, "POST", f"/api/matters/{mid}/close",
                 json={"outcome": "Completed — file closed"}, ok=(200, 201, 204, 409))
        if spec.stage == "Archived":
            api.call(who, "POST", f"/api/matters/{mid}/archive", ok=(200, 201, 204, 409))
    return doc_ids


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


WITH_EMAILS = False  # email filing is not in the MVP (plan 32); --with-emails is for a build that has it


def seed_emails(api: Api, ids: dict[str, str], spec, matter_id: str) -> None:
    if not WITH_EMAILS:
        return
    who = ids[spec.lead]
    api.call(who, "POST", f"/api/mail/matters/{matter_id}/address", ok=(200, 201, 204, 409))
    lead = next(p for p in PEOPLE if p[0] == spec.lead)
    peer_local = spec.team[0] if spec.team else "anika.bose"
    if peer_local not in ids:
        peer_local = "anika.bose"
    peer = next((p for p in PEOPLE if p[0] == peer_local), PEOPLE[0])
    pack = email_thread_pack(
        spec,
        lead_name=lead[1],
        lead_email=f"{lead[0]}@{DOMAIN}",
        peer_name=peer[1],
        peer_email=f"{peer[0]}@{DOMAIN}",
        n=5,
    )
    for i in range(0, len(pack), 5):
        upload_batch(api, who, matter_id=matter_id, files=pack[i:i + 5])
        SUMMARY["emails"] += len(pack[i:i + 5])


def seed_wall(api: Api, ids: dict[str, str], client_ids: dict[str, str], matter_map: dict[str, dict]) -> None:
    risk = ids["rita.fernandes"]
    a = client_ids.get(WALL_CLIENT_A)
    b = client_ids.get(WALL_CLIENT_B)
    if not a or not b:
        bug("wall clients missing")
        return
    walls = api.call(risk, "GET", "/api/access/opposing-walls")
    if any(w.get("name") == WALL_NAME for w in (walls.get("items") or [])):
        say("opposing wall exists")
        return
    body = {
        "name": WALL_NAME,
        "reason": "Firm acts for Vertex and, separately, for Summit Peak Capital.",
        "label_a": "Vertex team",
        "label_b": "Summit Peak team",
        "side_a": [{"scope": "client", "id": a}],
        "side_b": [{"scope": "client", "id": b}],
    }
    preview = api.call(risk, "POST", "/api/access/opposing-walls/preview", json=body, ok=(200, 201))
    both = (preview or {}).get("both") or (preview or {}).get("on_both") or []
    if both:
        body["keep"] = {p["member_id"]: "a" for p in both}
        if "jonas.berg" in ids:
            body["keep"][ids["jonas.berg"]] = "b"
    if WALL_MATTER_A in matter_map and "jonas.berg" in ids:
        api.call(ids["kira.malhotra"], "DELETE",
                 f"/api/matters/{matter_map[WALL_MATTER_A]['matter_id']}/team/{ids['jonas.berg']}",
                 ok=(200, 201, 204, 404, 409))
    api.call(risk, "POST", "/api/access/opposing-walls", json=body)
    say("opposing-team wall created")
    if WALL_MATTER_A in matter_map:
        code = api.http.get(
            f"/api/matters/{matter_map[WALL_MATTER_A]['matter_id']}",
            headers={"X-Member-Id": ids["jonas.berg"]},
        ).status_code
        say(f"Jonas → Vertex Series C status {code}")
        if code != 404:
            bug(f"wall leak: Jonas got {code} on Vertex (expected 404)")


def plant_credentials(firm_id: str, ids: dict[str, str]) -> None:
    from app.auth import passwords, totp
    from app.auth.key_vault import get_key_vault
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    vault = get_key_vault()
    hashed = passwords.hash_password(DEV_PASSWORD)
    lines = [
        f"Aster Rowe accounts — firm {firm_id}",
        f"Password (all): {DEV_PASSWORD}",
        "TOTP: python scripts/totp_code.py <secret>",
        "",
    ]
    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        conn.execute(
            """INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, 'auth.password_enabled', 'true'::jsonb)
               ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value""",
            (firm_id,),
        )
        for local, mid in ids.items():
            if local.startswith("svc."):
                continue
            email = f"{local}@{DOMAIN}"
            conn.execute(
                """INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, %s)
                   ON CONFLICT (member_id) DO UPDATE SET password_hash = EXCLUDED.password_hash,
                   failed_count = 0, locked_until = NULL""",
                (mid, firm_id, hashed),
            )
            secret = totp.new_secret()
            conn.execute(
                """INSERT INTO member_totp (member_id, firm_id, secret_enc, confirmed_at, last_step)
                   VALUES (%s, %s, %s, now(), 0)
                   ON CONFLICT (member_id) DO UPDATE SET secret_enc = EXCLUDED.secret_enc,
                   confirmed_at = now(), last_step = 0""",
                (mid, firm_id, vault.encrypt_key(secret)),
            )
            lines += [f"{local} <{email}> {mid}", f"  secret: {secret}", ""]
        conn.commit()
    out = ROOT / "var" / "aster-rowe-accounts.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out.chmod(0o600)
    say(f"credentials → {out}")


def write_gold(matters) -> None:
    path = ROOT / "evals" / "aster_rowe_gold.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    tasks = gold_tasks(matters)
    with path.open("w", encoding="utf-8") as f:
        for t in tasks:
            f.write(json.dumps(t) + "\n")
    say(f"wrote {path} ({len(tasks)} tasks)")


def write_ids(firm_id: str, matter_map: dict, ids: dict, client_ids: dict) -> None:
    path = ROOT / "var" / "aster-rowe-ids.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "firm_id": firm_id,
        "slug": FIRM_SLUG,
        "people": SUMMARY["people"],
        "clients": client_ids,
        "matters": {t: m.get("matter_id") for t, m in matter_map.items()},
        "member_local": ids,
        "flagships": FLAGSHIP_BY_ARCHETYPE,
        "summary": {k: v for k, v in SUMMARY.items() if k != "people"},
    }, indent=2, default=str), encoding="utf-8")
    say(f"ids → {path}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8070")
    ap.add_argument("--force-db", action="store_true")
    ap.add_argument("--skip-docs", action="store_true", help="structure only (faster)")
    ap.add_argument("--limit-matters", type=int, default=0, help="seed only the first N matters (smoke)")
    ap.add_argument("--from-matter", type=int, default=0, help="skip matters with index < N (resume)")
    ap.add_argument("--gold-matters", action="store_true",
                    help="seed only the matters evals/aster_rowe_gold.jsonl asks about (the retrieval eval's working set)")
    ap.add_argument("--max-gb", type=float, default=SIZE_BUDGET_GB,
                    help=f"soft disk budget for uploads/object store (default {SIZE_BUDGET_GB})")
    ap.add_argument("--hard-gb", type=float, default=SIZE_HARD_CAP_GB,
                    help=f"hard abort ceiling (default {SIZE_HARD_CAP_GB})")
    ap.add_argument("--estimate-only", action="store_true",
                    help="print corpus size estimate and exit without seeding")
    args = ap.parse_args()
    if args.estimate_only:
        est = estimate_corpus_bytes(MATTERS)
        print(json.dumps({**est, "budget_gb": SIZE_BUDGET_GB, "hard_cap_gb": SIZE_HARD_CAP_GB}, indent=2))
        if est["est_with_overhead_gb"] > SIZE_BUDGET_GB:
            sys.exit(f"estimate {est['est_with_overhead_gb']} GB exceeds budget {SIZE_BUDGET_GB} GB")
        return
    refuse_wrong_db(args.force_db)

    firm_id, admin = ensure_firm()
    api = Api(args.base)
    api.call(admin, "GET", "/api/system/health")
    say(f"seeding Aster Rowe {firm_id} against {args.base} as {admin}")

    ids = ensure_people(api, firm_id, admin)
    admin = ids.get("anya.shah", admin)
    ensure_teams(api, admin, ids)
    client_ids = ensure_clients(api, ids["rita.fernandes"], ids["kira.malhotra"], ids)

    matters = list(MATTERS)
    if args.from_matter > 0:
        matters = [m for m in matters if m.index >= args.from_matter]
    if args.gold_matters:
        # From the generator that writes the gold file, not from the file: a stale copy (titles changed since) would
        # match almost nothing and seed almost nothing.
        wanted = {t.get("matter_title") for t in gold_tasks(MATTERS)}
        matters = [m for m in matters if m.title in wanted]
    if args.limit_matters > 0:
        # Prefer wall / restricted / open so smoke runs exercise ACL and docs.
        def _prio(m) -> int:
            if m.flagged in ("wall_a", "wall_b"):
                return 0
            if (m.flagged or "").startswith("restricted"):
                return 1
            if m.stage == "Open":
                return 2
            if m.stage == "Pending":
                return 4
            return 3
        matters = sorted(matters, key=_prio)[: args.limit_matters]

    # Plan 33: most matters are open to the firm (D3); sensitive, walled and intake matters stay with their team;
    # intake documents may be filed on a Pending matter (D1).
    for spec in matters:
        if (spec.access == "team" and spec.stage != "Pending" and not spec.flagged
                and spec.archetype not in ("internal_investigation", "employment", "sanctions_advice")):
            spec.access = "open"
    api.call(admin, "PUT", "/api/settings/matters.pending_accepts_documents", json={"value": True}, ok=(200, 201, 204))

    matter_map: dict[str, dict] = {}
    role_cycle = ["Associate", "Counsel", "Junior", "Paralegal", "Associate"]
    roles_by_local = {p[0]: p[7] for p in PEOPLE}
    templates = resolve_templates(api, ids["kira.malhotra"])
    say(f"templates: {templates}")

    # After the opposing wall exists, keep Vertex / Summit Peak teams on their own side.
    wall_a_locals = {"kira.malhotra", "anika.bose", "zara.ahmed", "ravi.mehta"}
    wall_b_locals = {"jonas.berg", "noah.park", "felix.brandt", "wei.chen"}

    for spec in matters:
        if spec.client not in client_ids:
            if spec.client == DECLINED_CLIENT:
                continue
            say(f"skip matter (no client): {spec.title}")
            continue
        lead_local = spec.lead
        team_locals = list(spec.team)
        if spec.client == WALL_CLIENT_A:
            lead_local = "kira.malhotra" if lead_local in wall_b_locals else lead_local
            team_locals = [t for t in team_locals if t not in wall_b_locals]
            if not team_locals:
                team_locals = ["anika.bose", "zara.ahmed"]
        elif spec.client == WALL_CLIENT_B:
            lead_local = "jonas.berg" if lead_local in wall_a_locals else lead_local
            team_locals = [t for t in team_locals if t not in wall_a_locals]
            if not team_locals:
                team_locals = ["noah.park", "felix.brandt"]
        lead = ids[lead_local]
        team = []
        for i, local in enumerate(team_locals):
            if local in ids and local != lead_local:
                team.append((ids[local], role_cycle[i % len(role_cycle)]))
        lead_roles = roles_by_local.get(lead_local, ())
        if "risk_compliance" in lead_roles:
            creator = ids["rita.fernandes"]
        elif "partner" in lead_roles or "firm_admin" in lead_roles:
            creator = lead
        else:
            creator = ids["kira.malhotra"] if spec.client != WALL_CLIENT_B else ids["jonas.berg"]
        m = ensure_matter(api, creator, lead, team, client_ids[spec.client], spec, ids["rita.fernandes"], templates)
        if m and m.get("matter_id"):
            matter_map[spec.title] = m
            SUMMARY["matters"][spec.title] = m["matter_id"]

    progress = load_progress()
    done = set(progress.get("completed_matter_titles") or [])

    if not args.skip_docs:
        rng = random.Random(42)
        email_budget = 0
        for spec in matters:
            if spec.title not in matter_map:
                continue  # every matter gets its file, a Pending one its intake documents (plan 33 D1)
            if spec.title in done:
                say(f"skip docs (progress): {spec.title}")
                continue
            try:
                check_size_budget(args.max_gb, args.hard_gb)
            except SystemExit as exc:
                bug(str(exc))
                SUMMARY["notes"].append(str(exc))
                break
            docs = seed_matter_docs(api, ids, matter_map[spec.title], spec, rng)
            say(f"docs on {spec.title}: {len(docs)} (uploads {uploaded_gb():.2f} GB)")
            if spec.stage == "Open" and email_budget < 200 and docs:
                try:
                    seed_emails(api, ids, spec, matter_map[spec.title]["matter_id"])
                    email_budget += 1
                except SystemExit as exc:
                    bug(f"email seed on {spec.title}: {exc}")
            # Only mark complete when files landed (or matter has no doc target).
            if docs:
                done.add(spec.title)
            progress["completed_matter_titles"] = sorted(done)
            progress["documents"] = SUMMARY["documents"]
            progress["emails"] = SUMMARY["emails"]
            progress["upload_bytes"] = SUMMARY["upload_bytes"]
            save_progress(progress)

    seed_wall(api, ids, client_ids, matter_map)
    plant_credentials(firm_id, ids)
    write_gold(MATTERS)
    write_ids(firm_id, matter_map, ids, client_ids)

    print(json.dumps({
        "firm_id": firm_id,
        "people": len(SUMMARY["people"]),
        "clients": len(client_ids),
        "matters": len(matter_map),
        "documents": SUMMARY["documents"],
        "emails": SUMMARY["emails"],
        "upload_gb": round(uploaded_gb(), 3),
        "object_store_gb": round(object_store_gb(), 3),
        "budget_gb": args.max_gb,
        "bugs": SUMMARY["bugs"],
        "notes": SUMMARY["notes"],
        "flagships": FLAGSHIP_BY_ARCHETYPE,
    }, indent=2))
    print("done")


if __name__ == "__main__":
    main()
