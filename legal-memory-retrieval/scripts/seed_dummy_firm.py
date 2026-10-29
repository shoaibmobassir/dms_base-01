#!/usr/bin/env python3
"""Build the Harbour International Chambers dummy firm through the API (plan 28).

Safe to run twice: keyed by email, client name, matter title and document title.
Refuses to run unless the database name is legal_memory_dummy (or --force-db).

    python scripts/seed_dummy_firm.py --base http://127.0.0.1:8070

Requires AUTH_ENABLED=false (X-Member-Id) against the clone API. Authenticator secrets
for the new people are written to var/dummy-firm-accounts.txt (gitignored).
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from dummy_firm_content import (  # noqa: E402
    ABSTAIN_QUESTIONS,
    ACME_PENDING,
    ACME_TITLE,
    CLIENTS,
    CONTACT_ROLES,
    DECLINED_CLIENT,
    DEV_PASSWORD,
    DOMAIN,
    DUPLICATE_A,
    DUPLICATE_B,
    GOLD_QUESTIONS,
    INACTIVE_CLIENT,
    MATTERS,
    NORTHBRIDGE,
    NORTHBRIDGE_MATTER,
    PEOPLE,
    PLAYBOOKS,
    PROJECTS,
    RESTRICTED_MATTERS,
    TEAMS,
    WALL_NAME,
)
import legal_docs  # noqa: E402
import legal_packs  # noqa: E402
from app.documents.pdf_render import to_pdf  # noqa: E402
from dummy_firm_docs import (  # noqa: E402
    acme_special_docs,
    days_ahead,
    days_ago,
    docx_bytes,
    eml_bytes,
    matter_document_pack,
    spa_version_docx,
)

SUMMARY: dict = {"people": {}, "clients": {}, "matters": {}, "documents": 0, "emails": 0,
                 "deadlines": 0, "events": 0, "projects": 0, "bugs": [], "notes": []}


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
    from urllib.parse import urlparse
    name = urlparse(settings.database_url).path.lstrip("/")
    if name != "legal_memory_dummy" and not force:
        sys.exit(f"refusing to seed database {name!r}; expected legal_memory_dummy (pass --force-db to override)")


def find_person_id_by_email(email: str) -> str | None:
    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm
    with use_firm(settings.default_firm_id), connect("system", fallback_firm=settings.default_firm_id) as conn:
        row = conn.execute(
            "SELECT member_id FROM members WHERE firm_id=%s AND lower(email)=%s",
            (settings.default_firm_id, email.lower()),
        ).fetchone()
        return row["member_id"] if row else None


def ensure_people(api: Api, admin: str) -> dict[str, str]:
    """local_part → member_id. Clara may already exist from create_firm."""
    ids: dict[str, str] = {}
    for local, name, title, office, joined, areas, specs, roles in PEOPLE:
        email = f"{local}@{DOMAIN}"
        is_service = local.startswith("svc.") or "integration" in roles
        mid = find_person_id_by_email(email)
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
            say(f"created {name} ({mid}) roles={','.join(roles)}")
        if is_service:
            _mark_service_account(mid)
        ids[local] = mid
        SUMMARY["people"][email] = mid
    return ids


def _mark_service_account(member_id: str) -> None:
    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm
    with use_firm(settings.default_firm_id), connect("system", fallback_firm=settings.default_firm_id) as conn:
        conn.execute(
            "UPDATE members SET is_service = true, is_lawyer = false WHERE member_id = %s AND firm_id = %s",
            (member_id, settings.default_firm_id),
        )
        conn.commit()


def ensure_teams(api: Api, admin: str, ids: dict[str, str]) -> dict[str, str]:
    data = api.call(admin, "GET", "/api/admin/teams")
    items = data.get("items") or data.get("teams") or []
    by_name = {t["name"]: t for t in items}
    out = {}
    for name, kind in TEAMS:
        if name in by_name:
            out[name] = by_name[name]["team_id"]
            continue
        made = api.call(admin, "POST", "/api/admin/teams", json={"name": name, "kind": kind})
        team = made.get("team") or made
        out[name] = team["team_id"]
        say(f"team {name}")
    # Practice/office teams: real fee-earners only — never service or plan-26 test accounts.
    for local, mid in ids.items():
        if local.startswith("svc.") or local.startswith("test."):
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
        # Auto-cleared checks are already decided; otherwise Risk decides.
        if cur.get("status") != "cleared" and not cur.get("decision"):
            api.call(risk, "POST", f"/api/conflicts/{check_id}/decision",
                     json={"decision": decision, "notes": notes})
    if decision == "conflict":
        SUMMARY["clients"][name] = {"declined": True, "check_id": check_id}
        say(f"declined client {name} (conflict decision)")
        return {"client_id": None, "name": name, "declined": True}
    made = api.call(creator, "POST", "/api/clients", json={
        "name": name, "check_id": check_id, "industry": industry, "headquarters": hq,
        "confirm_not_duplicate": True,
    })
    return made.get("client") or made


def ensure_clients(api: Api, risk: str, partner: str, ids: dict[str, str]) -> dict[str, str]:
    client_ids: dict[str, str] = {}
    groups: dict[str, str] = {}  # group_key → parent client_id
    rng = random.Random(28)
    for name, industry, hq, group, status_hint, notes_kind in CLIENTS:
        if status_hint == "declined":
            conflict_then_client(api, partner, risk, name, industry=industry, hq=hq,
                                 decision="conflict",
                                 notes="Possible conflict with an existing regulated-entity mandate; intake declined.")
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
            for i in range(rng.randint(2, 4) - len(contacts)):
                role = CONTACT_ROLES[(hash(name) + i) % len(CONTACT_ROLES)]
                slug = re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".")
                api.call(partner, "POST", f"/api/clients/{cid}/contacts", json={
                    "name": f"{role.split()[0]} Contact {i+1}",
                    "title": role,
                    "email": f"{role.split()[0].lower()}.{i+1}.{slug}@clients.harbourchambers.int",
                    "phone": f"+91-80-4{rng.randint(100000,999999)}",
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
    # Ensure duplicate pair both exist (DUPLICATE_B already in CLIENTS)
    assert DUPLICATE_A in client_ids
    assert DUPLICATE_B in client_ids or DUPLICATE_B in SUMMARY["clients"]
    return client_ids


def resolve_templates(api: Api, who: str) -> dict[str, str]:
    """Map logical template keys (TPL-LITIGATION) to this firm's template_id."""
    data = api.call(who, "GET", "/api/matter-templates")
    items = data.get("items") or []
    out = {}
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
        if decision == "possible":
            pass
        else:
            api.call(risk, "POST", f"/api/conflicts/{check_id}/decision",
                     json={"decision": "waived" if decision == "waived" else "clear",
                           "notes": "Cleared on the firm's records."})

    template_id = templates.get(spec.template) or templates.get("TPL-GENERAL")
    body = {
        "title": spec.title,
        "client_id": client_id,
        "practice_area": spec.practice,
        "lead_member_id": lead_id,
        "template_id": template_id,
        "access_mode": spec.access,
        "team": [{"member_id": mid, "role": role} for mid, role in team_ids],
        "facts": spec.facts,
        "legal_issues": spec.issues,
        "opposing_party": spec.opposing,
        "court": spec.forum,
        "claim_amount": float(spec.claim) if spec.claim and str(spec.claim).isdigit() else None,
    }
    # Keep role/currency in facts so Ask can retrieve them without firm profile-field setup.
    facts = list(spec.facts or [])
    facts.append(f"Our role: {spec.our_role}. Currency: {spec.currency}.")
    body["facts"] = facts
    # A cleared conflict_check_id makes create_matter open immediately. Pending
    # matters omit it (or leave a possible conflict undecided).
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
        say(f"pending matter {spec.title} ({matter.get('status')})")
        return matter

    # Open
    if matter.get("status") == "Pending":
        api.call(lead_id, "POST", f"/api/matters/{mid}/open", ok=(200, 201, 204, 400, 409))
        matter = api.call(lead_id, "GET", f"/api/matters/{mid}") or matter
        matter = (matter.get("matter") or matter) if isinstance(matter, dict) else matter

    if spec.access == "restricted":
        api.call(risk, "PUT", f"/api/access/matters/{mid}",
                 json={"mode": "restricted", "hide_existence": True}, ok=(200, 201, 204))

    if spec.stage == "On hold":
        current = api.call(lead_id, "GET", f"/api/matters/{mid}")
        version = ((current or {}).get("matter") or current or {}).get("row_version")
        api.call(lead_id, "PATCH", f"/api/matters/{mid}",
                 json={"changes": {"status": "On hold"}, "row_version": version}, ok=(200, 201, 204, 409))
    elif spec.stage == "Closed":
        api.call(lead_id, "POST", f"/api/matters/{mid}/close",
                 json={"outcome": "Completed — file closed"}, ok=(200, 201, 204, 409))
    elif spec.stage == "Archived":
        api.call(lead_id, "POST", f"/api/matters/{mid}/close",
                 json={"outcome": "Archived after retention review"}, ok=(200, 201, 204, 409))
        api.call(lead_id, "POST", f"/api/matters/{mid}/archive", ok=(200, 201, 204, 409))

    say(f"matter {spec.stage}: {spec.title} → {mid}")
    return matter if isinstance(matter, dict) else api.call(lead_id, "GET", f"/api/matters/{mid}")


def upload_batch(api: Api, who: str, *, matter_id: str | None = None, container_kind: str = "matter",
                 container_id: str | None = None, files: list[tuple[str, str, bytes]],
                 folder_prefix: str | None = None, doc_date: str | None = None,
                 author_name: str | None = None, profile: dict | None = None) -> list[str]:
    if not files:
        return []
    data: dict = {}
    if matter_id:
        data["matter_id"] = matter_id
    if container_kind:
        data["container_kind"] = container_kind
    if container_id:
        data["container_id"] = container_id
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
    batch_id = batch.get("batch_id") or (batch.get("batch") or {}).get("batch_id")
    if not batch_id:
        say(f"  upload not accepted: {str(batch)[:300]}")
        return []
    api.call(who, "POST", f"/api/uploads/batches/{batch_id}/run")
    doc_ids = []
    for _ in range(120):
        info = api.call(who, "GET", f"/api/uploads/batches/{batch_id}")
        rows = (info.get("batch") or info).get("files") or []
        if rows and all(r.get("status") in ("indexed", "duplicate", "failed", "rejected", "skipped") for r in rows):
            for r in rows:
                if r.get("document_id"):
                    doc_ids.append(r["document_id"])
                    SUMMARY["documents"] += 1
                elif r.get("status") not in ("duplicate",):
                    say(f"  upload {r.get('filename')}: {r.get('status')} {r.get('error') or ''}")
            return doc_ids
        time.sleep(0.5)
    say(f"  batch {batch_id} still processing")
    return doc_ids


def add_version(api: Api, who: str, document_id: str, name: str, data: bytes, note: str) -> None:
    """A later version of a filed document, with the note a lawyer would leave (Document → New version)."""
    r = api.http.post(f"/api/editor/documents/{document_id}/versions", headers={"X-Member-Id": who},
                      data={"note": note}, files={"file": (name, data, legal_docs.DOCX)})
    if r.status_code >= 300:
        bug(f"version not added to {document_id}: {r.status_code} {r.text[:200]}")


def _matter_today(spec) -> date:
    """The matter's own 'today': a finished matter's papers stop when it closed."""
    back = {"Closed": 200, "Archived": 900, "On hold": 60}.get(spec.stage, 0)
    return date.today() - timedelta(days=back)


def seed_matter_docs(api: Api, ids: dict[str, str], matter: dict, spec, rng: random.Random) -> list[str]:
    mid = matter["matter_id"]
    who = ids[spec.lead]
    # Closed/archived matters refuse edits — reopen briefly for seeding.
    reopened = False
    # The matter as created says Open; it may have been closed or archived since. Ask for its status now.
    fresh = api.call(who, "GET", f"/api/matters/{mid}")
    if isinstance(fresh, dict) and not fresh.get("_status"):
        matter = fresh.get("matter") or fresh
    status = (matter.get("status") or "").lower()
    if status in ("closed", "archived"):
        api.call(who, "POST", f"/api/matters/{mid}/unarchive",
                 json={"reason": "File the working papers"}, ok=(200, 201, 204, 400, 409, 422))
        api.call(who, "POST", f"/api/matters/{mid}/reopen",
                 json={"reason": "File the working papers"}, ok=(200, 201, 204, 400, 409, 422))
        reopened = True
    existing = api.call(who, "GET", f"/api/documents?matter_id={mid}&limit=200")
    titles = {d["title"] for d in (existing.get("items") or [])}
    if titles:
        return [d["document_id"] for d in (existing.get("items") or [])]

    names = {p[0]: p[1] for p in PEOPLE}
    member_of = {p[1]: ids[p[0]] for p in PEOPLE if p[0] in ids}
    office = next((p[3] for p in PEOPLE if p[0] == spec.lead), "The Hague")
    team = [names[t] for t in spec.team if t in names]
    paralegal = next((names[t] for t in spec.team if any("Paralegal" in p[2] for p in PEOPLE if p[0] == t)), None)
    ctx = legal_docs.Ctx(
        firm="Harbour International Chambers", firm_city=office, client=spec.client, matter_title=spec.title,
        matter_ref=matter.get("matter_code") or matter.get("matter_number") or mid, lead=names.get(spec.lead, spec.lead),
        team=[names.get(spec.lead, spec.lead), *team], when=_matter_today(spec), opposing=spec.opposing, forum=spec.forum,
        currency=spec.currency, amount=spec.claim, our_role=spec.our_role, facts=list(spec.facts or []),
        issues=list(spec.issues or []), governing_law=legal_packs.governing_law_for(spec.currency, spec.forum),
        short=spec.title.split("—", 1)[-1].strip())
    pack = legal_packs.matter_pack(ctx, template=spec.template, stage=spec.stage, practice=spec.practice,
                                   paralegal=paralegal)
    # The Acme story keeps its own documents (the gold questions are asked of them), on top of its pack.
    special = acme_special_docs() if spec.flagged == "acme" else []

    doc_ids = []
    for name, mime, blob, folder, doc_date in special:
        api.call(who, "POST", f"/api/workspaces/matter/{mid}/folders", json={"path": folder}, ok=(200, 201, 204, 409, 403))
        doc_ids += upload_batch(api, who, matter_id=mid, files=[(name, mime, blob)], folder_prefix=folder,
                                doc_date=doc_date.isoformat() if doc_date else None, author_name=names.get(spec.lead))
    for d in pack:
        author = member_of.get(d.author, who)
        api.call(author, "POST", f"/api/workspaces/matter/{mid}/folders", json={"path": d.folder}, ok=(200, 201, 204, 409, 403))
        blob = to_pdf(d.data, legal_docs.DOCX, "copy.docx") if d.pdf_of else d.data
        up = upload_batch(api, author, matter_id=mid, files=[(d.name, d.mime, blob)], folder_prefix=d.folder,
                          doc_date=d.when.isoformat(), author_name=d.author,
                          profile={"document_type": d.doc_class, "status": d.status})
        if not up:
            bug(f"pack document not filed: {spec.title} / {d.name}")
            continue
        doc_ids += up
        for data, note, by in d.versions:
            add_version(api, member_of.get(by, who), up[0], d.name, data, note)
        for tag in d.tags:
            api.call(who, "POST", f"/api/workspaces/documents/{up[0]}/tags", json={"tag": tag}, ok=(200, 201, 204, 409))
    if reopened:
        api.call(who, "POST", f"/api/matters/{mid}/close",
                 json={"outcome": "Completed — file closed"}, ok=(200, 201, 204, 409))
        if spec.stage == "Archived":
            api.call(who, "POST", f"/api/matters/{mid}/archive", ok=(200, 201, 204, 409))
    return doc_ids


WITH_EMAILS = False  # email filing is not in the MVP (plan 32); --with-emails is for a build that has it


def seed_emails(api: Api, ids: dict[str, str], matter_id: str, lead: str, titles: list[str]) -> None:
    if not WITH_EMAILS:
        return
    who = ids[lead]
    api.call(who, "POST", f"/api/mail/matters/{matter_id}/address", ok=(200, 201, 204, 409))
    helena = ("Helena Voss", f"helena.voss@{DOMAIN}")
    priya = ("Priya Menon", f"priya.menon@{DOMAIN}")
    for i, subj in enumerate(titles):
        when = days_ago(80 - i * 3)
        msg_id = f"<{matter_id[-8:]}-{i}@harbourchambers.int>"
        att = None
        if i % 3 == 0:
            att = (f"Attachment — {subj[:30]}.docx",
                   docx_bytes(f"Attachment to {subj}", [f"Filed beside the email on matter {matter_id}.",
                                                        "Figures must match the matter pleadings."]))
        data = eml_bytes(subj, priya if i % 2 else helena, [helena if i % 2 else priya],
                         when, f"Thread update {i+1} on this matter.\n\nRegards,\nHarbour team",
                         msg_id, attachment=att)
        upload_batch(api, who, matter_id=matter_id, files=[(f"{subj[:50]}.eml", "message/rfc822", data)])
        SUMMARY["emails"] += 1


def _title_exists(table: str, title: str) -> bool:
    from app.config import settings as _settings
    from app.db.connection import connect as _connect
    from app.db.firm_context import use_firm as _use_firm
    with _use_firm(_settings.default_firm_id), _connect("system", fallback_firm=_settings.default_firm_id) as _c:
        return bool(_c.execute(
            f"SELECT 1 FROM {table} WHERE firm_id=%s AND title=%s LIMIT 1",
            (_settings.default_firm_id, title),
        ).fetchone())


def seed_calendar(api: Api, ids: dict[str, str], matters: list[tuple[dict, object]]) -> None:
    rng = random.Random(120)
    open_matters = [(m, s) for m, s in matters if s.stage == "Open"]
    actions = [
        ("hearing", "Hearing of the application"),
        ("filing", "Reply to the defence"),
        ("limitation", "Limitation expiry"),
        ("compliance", "Regulatory return"),
        ("hearing", "Case management conference"),
        ("filing", "Skeleton argument"),
        ("compliance", "Witness statements"),
        ("filing", "Disclosure exchange"),
    ]
    for i in range(120):
        m, s = open_matters[i % len(open_matters)]
        who = ids[s.lead]
        due = (date.today() - timedelta(days=90)) + timedelta(days=i * 2)
        status = "open"
        if i < 15:
            status = "done"
        elif i < 25:
            status = "open"
            due = date.today() - timedelta(days=10 + (i % 10))
        kind, title = actions[i % len(actions)]
        # The matter is already on the row. The title is the legal event, not the matter's name.
        if i >= len(actions):
            title = f"{title} ({1 + i // len(actions)})"
        if _title_exists("court_deadlines", title):
            continue
        body = {
            "matter_id": m["matter_id"],
            "title": title,
            "kind": kind,
            "due_date": due.isoformat(),
            "owner_member_id": who,
            "status": status,
        }
        made = api.call(who, "POST", "/api/calendar/deadlines", json=body, ok=(200, 201, 409))
        SUMMARY["deadlines"] += 1
        if (i % 4 == 0 and kind in ("hearing", "filing", "limitation")
                and isinstance(made, dict) and (made.get("id") or made.get("deadline_id"))):
            did = made.get("id") or made.get("deadline_id")
            confirmer = next((ids[t] for t in s.team if t in ids and ids[t] != who), who)
            api.call(confirmer, "POST", f"/api/calendar/deadlines/{did}/confirm",
                     ok=(200, 201, 409, 403, 422))
    meeting_kinds = [
        "Team catch-up — {short}",
        "Client call — {short}",
        "Settlement conference — {short}",
        "Strategy meeting — {short}",
        "Counsel conference — {short}",
    ]
    for i in range(40):
        m, s = open_matters[i % len(open_matters)]
        who = ids[s.lead]
        start = days_ago(30) + timedelta(days=i * 4)
        short = s.title.split("—")[-1].strip()[:48]
        title = meeting_kinds[i % len(meeting_kinds)].format(short=short)
        if i >= len(open_matters):
            title = f"{title} ({1 + i // len(open_matters)})"
        if _title_exists("calendar_events", title):
            continue
        api.call(who, "POST", "/api/calendar/events", json={
            "title": title,
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=1)).isoformat(),
            "matter_id": m["matter_id"],
            "kind": "meeting",
            "attendees": [who],
        }, ok=(200, 201, 409, 422))
        SUMMARY["events"] += 1
    api.call(ids["helena.voss"], "POST", "/api/calendar/feed",
             json={"show_restricted": False}, ok=(200, 201, 409))


def seed_governance(api: Api, ids: dict[str, str], client_ids: dict[str, str],
                    matter_map: dict[str, dict], doc_index: dict[str, list[str]]) -> None:
    risk = ids["sofia.alvarez"]
    records = ids["nina.sorensen"]
    records2 = ids["tapas.banerjee"]
    # retention schedules
    for name, years in (("Litigation — 10 years from close", 10),
                        ("Transactional — 7 years from close", 7),
                        ("Advisory — 5 years from close", 5)):
        api.call(records, "POST", "/api/records/schedules",
                 json={"name": name, "years": years, "starts_from": "closed", "action": "review"},
                 ok=(200, 201, 409))
    # legal holds on two flagged matters
    for flag, hold_name in (("hold_a", "Hold — Cascade tariff petition"),
                            ("hold_b", "Hold — Ridgeway injunction")):
        mid = next((matter_map[t]["matter_id"] for t, sp in
                    ((k, next(s for s in MATTERS if s.title == k)) for k in matter_map)
                    if False), None)
    hold_matters = [m for title, m in matter_map.items()
                    if any(s.flagged in ("hold_a", "hold_b") and s.title == title for s in MATTERS)]
    if len(hold_matters) >= 2:
        api.call(records, "POST", "/api/records/holds", json={
            "name": "Cascade and Ridgeway — preserve work product",
            "reason": "Regulatory investigation: preserve all work product.",
            "matter_ids": [hold_matters[0]["matter_id"], hold_matters[1]["matter_id"]],
        }, ok=(200, 201, 409))
    # declare 5 records on Acme docs
    acme = matter_map.get(ACME_TITLE)
    if acme:
        docs = doc_index.get(ACME_TITLE) or []
        for did in docs[:5]:
            api.call(ids["helena.voss"], "POST", f"/api/records/documents/{did}/declare",
                     json={"reason": "Closing set — declare as record"}, ok=(200, 201, 409))
    # disposals: 3 waiting, 1 completed
    closed = [matter_map[t] for t in matter_map if any(s.title == t and s.stage == "Closed" for s in MATTERS)]
    for i, m in enumerate(closed[:4]):
        disp = api.call(records, "POST", f"/api/records/matters/{m['matter_id']}/disposition",
                        json={"action": "destroy"}, ok=(200, 201, 409))
        if i == 0 and isinstance(disp, dict) and disp.get("disposition_id") or (disp or {}).get("id"):
            did = disp.get("disposition_id") or disp.get("id")
            api.call(records2, "POST", f"/api/records/dispositions/{did}/decision",
                     json={"approve": True}, ok=(200, 201, 409))
    # opposing wall
    acme_c = client_ids.get("Acme Technologies Private Limited")
    nb_c = client_ids.get(NORTHBRIDGE)
    if acme_c and nb_c:
        walls = api.call(risk, "GET", "/api/access/opposing-walls")
        if not any(w.get("name") == WALL_NAME for w in (walls.get("items") or [])):
            body = {"name": WALL_NAME, "reason": "Firm acts for Company and, separately, for the buyer's fund.",
                    "label_a": "Acme team", "label_b": "Northbridge team",
                    "side_a": [{"scope": "client", "id": acme_c}],
                    "side_b": [{"scope": "client", "id": nb_c}]}
            preview = api.call(risk, "POST", "/api/access/opposing-walls/preview", json=body, ok=(200, 201))
            both = (preview or {}).get("both") or (preview or {}).get("on_both") or []
            if both:
                # Default to Acme (a); force Northbridge lead onto side b.
                body["keep"] = {p["member_id"]: "a" for p in both}
                body["keep"][ids["arjun.nair"]] = "b"
            # Ensure Arjun is not still staffed on Acme before the wall.
            api.call(ids["helena.voss"], "DELETE",
                     f"/api/matters/{matter_map[ACME_TITLE]['matter_id']}/team/{ids['arjun.nair']}",
                     ok=(200, 201, 204, 404, 409))
            api.call(risk, "POST", "/api/access/opposing-walls", json=body)
            say("opposing-team wall created")
            code = api.http.get(f"/api/matters/{matter_map[ACME_TITLE]['matter_id']}",
                                headers={"X-Member-Id": ids["arjun.nair"]}).status_code
            say(f"Arjun → Acme status {code}")
            if code != 404:
                bug(f"wall leak: Arjun got {code} on Acme (expected 404)")
    # client wall on Blue Harbor
    bh = client_ids.get("Blue Harbor Bank N.V.")
    if bh:
        api.call(risk, "POST", f"/api/access/clients/{bh}/screens",
                 json={"member_id": ids["yuki.tanaka"], "reason": "Client wall: personal conflict declared."},
                 ok=(200, 201, 409))
    # two screened individuals on open matters
    for title, person in ((ACME_TITLE, "lucas.moreau"),
                          ("Cascade Utilities — tariff petition before APTEL", "amina.elsayed")):
        m = matter_map.get(title)
        if m:
            api.call(risk, "POST", f"/api/access/matters/{m['matter_id']}/screens",
                     json={"member_id": ids[person], "reason": "Screened: prior contrary mandate."},
                     ok=(200, 201, 409))
    # three open access requests
    for title, requester in (("Restricted: Cascade internal investigation", "thomas.beck"),
                             ("Restricted: Blue Harbor insider trading inquiry", "priya.menon"),
                             (ACME_TITLE, "elena.petrov")):
        m = matter_map.get(title)
        if not m:
            continue
        # requester may not see restricted — request via risk creating? Use a person who can see to proxy...
        # Access requests: any caller who can see the matter. For restricted, use a team member to file on behalf? 
        # API: POST as someone who can see. For outsider requests, use open matter.
        api.call(ids.get(requester, ids["thomas.beck"]), "POST",
                 f"/api/access/matters/{m['matter_id']}/requests",
                 json={"reason": "Need read access for supporting research.", "level": "read"},
                 ok=(200, 201, 403, 404, 409))
    # share links
    if acme and doc_index.get(ACME_TITLE):
        docs = doc_index[ACME_TITLE]
        who = ids["helena.voss"]
        for i, did in enumerate(docs[:3]):
            api.call(who, "POST", "/api/sharing/links", json={
                "document_ids": [did], "days": 14, "allow_download": False,
                "passcode": "Harbour28" if i == 0 else None,
                "title": f"Acme share link {i+1}",
                "recipient": "Outside counsel (demo)",
            }, ok=(200, 201, 409))
        # expired — create with days=1 then we cannot backdate; note limitation
        SUMMARY["notes"].append("Share-link expiry cannot be backdated via API; created short-lived link instead of truly expired.")
        api.call(who, "POST", "/api/sharing/links", json={
            "document_ids": [docs[0]], "days": 1, "title": "Acme short-lived share (stand-in for expired)",
            "recipient": "Expired demo",
        }, ok=(200, 201, 409))
        # withdraw one
        links = api.call(who, "GET", f"/api/sharing/documents/{docs[1]}/links")
        live = [l for l in (links.get("items") or []) if not l.get("withdrawn_at")]
        if live:
            lid = live[0].get("link_id") or live[0].get("id")
            api.call(who, "POST", f"/api/sharing/links/{lid}/withdraw", ok=(200, 201, 204, 409))
        # upload requests
        api.call(who, "POST", "/api/sharing/upload-requests",
                 json={"matter_id": acme["matter_id"]}, ok=(200, 201, 409))
        api.call(who, "POST", "/api/sharing/upload-requests",
                 json={"matter_id": matter_map[NORTHBRIDGE_MATTER]["matter_id"]}, ok=(200, 201, 409))
    # webhook (API requires https)
    wh = api.call(ids["clara.dufour"], "POST", "/api/integrations/webhooks", json={
        "name": "Chambers local receiver",
        "url": "https://127.0.0.1:9876/hooks/precentis",
        "events": ["document.created", "matter.opened"],
    }, ok=(200, 201, 409, 422))
    if isinstance(wh, dict) and wh.get("_status") == 422:
        SUMMARY["notes"].append("Webhook create requires https://; seeded https://127.0.0.1:9876 (local receiver may need TLS).")
        bug(f"webhook create: {wh.get('_body')}")
    # practice sync sample
    svc = ids["svc.practice"]
    api.call(svc, "PUT", "/api/integrations/practice/demo-pms/clients/PMS-ACME-001",
             json={"name": "Acme Technologies Private Limited"}, ok=(200, 201, 409))


FIRM_PRECEDENTS = (
    "Engagement letter", "Non-disclosure agreement", "Share purchase agreement", "Shareholders' agreement",
    "Board minutes", "Written resolution", "Employment agreement — counsel", "Employment agreement — analyst",
    "Consultancy agreement", "Statement of claim", "Defence and counterclaim", "Witness statement",
    "Affidavit of the claimant", "Skeleton argument", "Letter before action", "Settlement agreement",
    "Tomlin order", "Disclosure list", "Legal opinion", "Comfort letter", "Side letter", "Power of attorney",
    "Board paper", "Investment term sheet", "Subscription agreement", "Loan note instrument",
    "Guarantee", "Indemnity", "Data processing addendum", "Closing checklist",
)
NOTE_TOPICS = ("indemnity research", "hearing preparation", "closing checklist", "disclosure queries")


def seed_workspaces(api: Api, ids: dict[str, str], matter_map: dict[str, dict]) -> None:
    km = ids["leila.nasser"]
    lib_topics = ("Indemnity research", "Hearing prep", "Closing checklist", "Disclosure queries")
    lib_people = [p for p in PEOPLE if not p[0].startswith("svc.")][:12]
    for local, name, *_rest in lib_people:
        who = ids.get(local)
        if not who:
            continue
        first = name.split()[0]
        files = []
        for j, topic in enumerate(lib_topics):
            fname = f"{topic} — {first}.docx"
            files.append((
                fname,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                docx_bytes(f"{topic} ({first})",
                           [f"Personal working notes for {name}.", f"Focus: {topic.lower()}.",
                            "Tagged: research, draft."]),
            ))
        # Skip if the library already has these titles (idempotent).
        existing = api.call(who, "GET", f"/api/workspaces/library/{who}/items",
                            ok=(200, 404, 409))
        have = {it.get("title") for it in ((existing or {}).get("items") or [])} if isinstance(existing, dict) else set()
        files = [f for f in files if f[0] not in have and f[0].replace(".docx", "") not in have]
        if files:
            upload_batch(api, who, container_kind="library", container_id=who, files=files,
                         folder_prefix="Notes", author_name=name)
    tmpl_files = []
    for name in FIRM_PRECEDENTS:
        paras = [f"{name}.", "Replace [Client Name], [Matter Title] and [Date].",
                 "Placeholders: [Jurisdiction] [Claim Amount]."]
        tmpl_files.append((f"{name}.docx",
                           "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                           docx_bytes(name, paras)))
    for i in range(0, 30, 10):
        upload_batch(api, km, container_kind="firm", container_id="templates", files=tmpl_files[i:i+10],
                     folder_prefix="Precedents" if i < 20 else "Engagement")
    for title, kind, linked, archived in PROJECTS:
        existing = api.call(ids["helena.voss"], "GET", "/api/projects", params={"q": title[:40]})
        items = existing.get("items") or existing.get("projects") or []
        if any(p.get("title") == title for p in items):
            SUMMARY["projects"] += 1
            continue
        body = {"title": title, "description": f"{kind} project for the chambers"}
        if linked and linked in matter_map and linked not in RESTRICTED_MATTERS:
            body["matter_id"] = matter_map[linked]["matter_id"]
        made = api.call(ids["helena.voss"], "POST", "/api/projects", json=body,
                        ok=(200, 201, 404, 409, 422))
        if isinstance(made, dict) and made.get("_status") in (404, 422):
            body.pop("matter_id", None)
            made = api.call(ids["helena.voss"], "POST", "/api/projects", json=body,
                            ok=(200, 201, 404, 409, 422))
        if isinstance(made, dict) and made.get("_status") == 404:
            bug("POST /api/projects returned 404 — FEATURE_PROJECTS may be off")
            break
        SUMMARY["projects"] += 1
    for title, scope, kind in PLAYBOOKS:
        who = km if scope != "personal" else ids["helena.voss"]
        body: dict = {
            "title": title,
            "kind": kind,
            "summary": f"{scope.capitalize()} playbook",
            "body_md": "## Steps\n\n1. Confirm the matter team.\n2. File the working papers.\n3. Record the outcome.\n",
        }
        if kind == "columns":
            body["columns"] = [
                {"label": "Party", "question": "Who is the named party?", "answer_format": "text"},
                {"label": "Amount", "question": "What amount is stated?", "answer_format": "money"},
                {"label": "Date", "question": "What date is material?", "answer_format": "date"},
            ]
        api.call(who, "POST", "/api/playbooks", json=body, ok=(200, 201, 404, 409, 422))
    for i, (title, m) in enumerate(list(matter_map.items())[:12]):
        if title in RESTRICTED_MATTERS:
            continue
        api.call(ids["helena.voss"], "POST", "/api/tabular/reviews", json={
            "title": f"Clause review — {title[:40]}",
            "kind": "matter",
            "id": m["matter_id"],
            "run": False,
        }, ok=(200, 201, 404, 409, 422))


def seed_knowledge(api: Api, ids: dict[str, str], matter_map: dict[str, dict]) -> None:
    count = 0
    for title, m in matter_map.items():
        spec = next((s for s in MATTERS if s.title == title), None)
        if not spec or spec.stage == "Pending":
            continue
        who = ids[spec.lead]
        for j in range(3):
            if count >= 200:
                break
            api.call(who, "POST", f"/api/matters/{m['matter_id']}/arguments", json={
                "issue": (spec.issues[0] if spec.issues else f"Issue {j+1}")[:120],
                "position": f"Position {j+1} for {title[:40]}",
                "argument": f"Argument text grounded in the matter facts for {title}. Claim {spec.claim or 'n/a'} {spec.currency}.",
            }, ok=(200, 201, 409))
            count += 1
        if count >= 200:
            break
    # notes / timeline / pins / follows on selected matters (idempotent by note text / event title)
    from app.config import settings as _settings
    from app.db.connection import connect as _connect
    from app.db.firm_context import use_firm as _use_firm

    for title in list(matter_map.keys())[:15]:
        m = matter_map[title]
        spec = next(s for s in MATTERS if s.title == title)
        who = ids[spec.lead]
        note_text = f"Next step on {title}: prepare the forthcoming hearing or filing pack."
        if title in list(matter_map.keys())[:10]:
            with _use_firm(_settings.default_firm_id), _connect("system", fallback_firm=_settings.default_firm_id) as _c:
                has_note = _c.execute(
                    "SELECT 1 FROM matter_notes WHERE matter_id=%s AND text=%s LIMIT 1",
                    (m["matter_id"], note_text),
                ).fetchone()
            if not has_note:
                api.call(who, "POST", f"/api/matters/{m['matter_id']}/notes",
                         json={"text": note_text, "pinned": True}, ok=(200, 201, 409))
        event_title = f"Key milestone — {title.split('—')[-1].strip()[:48]}"
        with _use_firm(_settings.default_firm_id), _connect("system", fallback_firm=_settings.default_firm_id) as _c:
            has_ev = _c.execute(
                "SELECT 1 FROM matter_events WHERE matter_id=%s AND title=%s LIMIT 1",
                (m["matter_id"], event_title),
            ).fetchone()
        if not has_ev:
            api.call(who, "POST", f"/api/matters/{m['matter_id']}/events", json={
                "occurred_on": (date.today() - timedelta(days=30)).isoformat(),
                "title": event_title,
                "detail": f"Timeline entry for {title}",
                "kind": "milestone",
            }, ok=(200, 201, 409))
        api.call(who, "PUT", f"/api/matters/{m['matter_id']}/pin", ok=(200, 201, 204, 409))
        api.call(who, "PUT", f"/api/me/follows/matter/{m['matter_id']}", ok=(200, 201, 204, 409))
    api.call(ids["helena.voss"], "POST", "/api/me/saved-searches", json={
        "name": "Open indemnity docs", "kind": "documents", "params": {"q": "indemnity"},
    }, ok=(200, 201, 409))


def plant_credentials(ids: dict[str, str]) -> None:
    """Write passwords + TOTP secrets via app.auth (no admin API for known TOTP)."""
    from app.auth import passwords, totp
    from app.auth.key_vault import get_key_vault
    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    firm_id = settings.default_firm_id
    vault = get_key_vault()
    hashed = passwords.hash_password(DEV_PASSWORD)
    lines = [f"Dummy firm accounts — firm {firm_id}",
             f"Password (all): {DEV_PASSWORD}",
             "TOTP: python scripts/totp_code.py <secret>", ""]
    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        conn.execute("""INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, 'auth.password_enabled', 'true'::jsonb)
                        ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value""", (firm_id,))
        conn.execute("""INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, 'auth.require_mfa', 'true'::jsonb)
                        ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value""", (firm_id,))
        for local, mid in ids.items():
            if local.startswith("svc."):
                continue
            email = f"{local}@{DOMAIN}"
            conn.execute("""INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, %s)
                            ON CONFLICT (member_id) DO UPDATE SET password_hash = EXCLUDED.password_hash,
                            failed_count = 0, locked_until = NULL""", (mid, firm_id, hashed))
            secret = totp.new_secret()
            conn.execute("""INSERT INTO member_totp (member_id, firm_id, secret_enc, confirmed_at, last_step)
                            VALUES (%s, %s, %s, now(), 0)
                            ON CONFLICT (member_id) DO UPDATE SET secret_enc = EXCLUDED.secret_enc,
                            confirmed_at = now(), last_step = 0""",
                         (mid, firm_id, vault.encrypt_key(secret)))
            lines += [f"{local} <{email}> {mid}", f"  secret: {secret}", ""]
        conn.commit()
    out = ROOT / "var" / "dummy-firm-accounts.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out.chmod(0o600)
    say(f"credentials written to {out}")


def _detach_test_accounts_from_practice_teams() -> None:
    """Plan-26 test people may sign in via grant; they must not sit on teams or matter rosters."""
    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm
    with use_firm(settings.default_firm_id), connect("system", fallback_firm=settings.default_firm_id) as conn:
        conn.execute("""
            DELETE FROM team_members tm
             USING teams t, members m
             WHERE tm.team_id = t.team_id AND tm.member_id = m.member_id
               AND t.firm_id = %s AND m.firm_id = %s
               AND (m.email ILIKE 'test.%%' OR m.is_service OR m.email ILIKE 'svc.%%')
               AND t.kind IN ('practice', 'office')
            """, (settings.default_firm_id, settings.default_firm_id))
        conn.execute("""
            DELETE FROM matter_members mm
             USING members m
             WHERE mm.member_id = m.member_id AND mm.firm_id = %s AND m.firm_id = %s
               AND (m.email ILIKE 'test.%%' OR m.is_service OR m.email ILIKE 'svc.%%')
            """, (settings.default_firm_id, settings.default_firm_id))
        conn.commit()
    say("detached test/service accounts from practice teams and matter rosters")


def polish_existing_clone() -> None:
    """Clean leftovers from earlier seed runs (bad titles, duplicate meetings/notes, clustered dates)."""
    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm
    firm = settings.default_firm_id
    local_to_name = {p[0]: p[1] for p in PEOPLE}
    with use_firm(firm), connect("system", fallback_firm=firm) as conn:
        conn.execute("SELECT set_config('app.firm_id', %s, true)", (firm,))
        # Rename Restricted: prefixes / short titles left from earlier seeds to canonical names.
        for old, new in (
            ("Restricted: Cascade internal investigation", "Cascade Utilities — internal investigation"),
            ("Restricted: Blue Harbor insider trading inquiry", "Blue Harbor Bank — insider trading inquiry"),
            ("Cascade internal investigation", "Cascade Utilities — internal investigation"),
            ("Blue Harbor insider trading inquiry", "Blue Harbor Bank — insider trading inquiry"),
        ):
            conn.execute(
                "UPDATE matters SET title = %s WHERE firm_id = %s AND title = %s",
                (new, firm, old),
            )
        conn.execute("""
            UPDATE matters SET title = regexp_replace(title, '^Restricted:\\s*', '')
             WHERE firm_id = %s AND title ILIKE 'Restricted:%%'
            """, (firm,))
        # Deadlines named after the matter become the legal event. The matter is already on the row.
        conn.execute("""
            UPDATE court_deadlines c
               SET title = (ARRAY[
                     'Hearing of the application', 'Reply to the defence', 'Limitation expiry',
                     'Regulatory return', 'Case management conference', 'Skeleton argument',
                     'Witness statements', 'Disclosure exchange', 'Expert reports', 'Costs submissions'
                   ])[1 + (abs(hashtext(c.deadline_id::text)) %% 10)]
                   || CASE (abs(hashtext(c.deadline_id::text)) %% 4)
                        WHEN 1 THEN ' — further directions'
                        WHEN 2 THEN ' — second round'
                        WHEN 3 THEN ' — first instance'
                        ELSE ''
                      END
              FROM matters m
             WHERE c.matter_id = m.matter_id AND c.firm_id = %s
               AND (
                 c.title = trim(regexp_replace(m.title, '^.*[—–]\\s*', ''))
                 OR c.title LIKE '%% — ' || trim(regexp_replace(m.title, '^.*[—–]\\s*', ''))
                 OR c.title LIKE '%% — ' || trim(regexp_replace(m.title, '^.*[—–]\\s*', '')) || ' (%%'
                 OR c.title ILIKE 'Restricted:%%'
               )
            """, (firm,))
        # Identical "Working notes" library files get a topic of their own.
        conn.execute("""
            WITH ranked AS (
              SELECT document_id,
                     row_number() OVER (
                       PARTITION BY coalesce(home_id, author_name, '')
                       ORDER BY document_id
                     ) AS n
              FROM documents
              WHERE firm_id = %s AND title ~ '^Working notes'
            )
            UPDATE documents d
               SET title = (ARRAY[
                     'Indemnity research', 'Hearing prep', 'Closing checklist', 'Disclosure queries',
                     'Authority notes', 'Chronology', 'Drafting notes', 'Evidence list'
                   ])[1 + ((r.n - 1) %% 8)]
                   || CASE WHEN r.n > 8 THEN ' ' || ((r.n - 1) / 8 + 1)::text ELSE '' END
                   || ' — ' || regexp_replace(coalesce(
                        nullif(trim(substring(d.title from '—\\s*(.+)$')), ''),
                        nullif(d.author_name, ''),
                        'notes'), '\\.docx$', '')
              FROM ranked r
             WHERE d.document_id = r.document_id
            """, (firm,))
        conn.execute("""
            UPDATE matters
               SET outcome = 'Completed — file closed'
             WHERE firm_id = %s AND outcome ILIKE '%%dummy firm%%'
            """, (firm,))
        conn.execute("""
            UPDATE matters
               SET facts = (
                 SELECT coalesce(array_agg(
                   regexp_replace(fact, '\\s*—\\s*dummy firm demo\\.?', '', 'i')
                 ), ARRAY[]::text[])
                 FROM unnest(facts) AS fact
               )
             WHERE firm_id = %s AND facts::text ILIKE '%%dummy firm%%'
            """, (firm,))
        conn.execute("""
            UPDATE conflict_checks
               SET notes = CASE WHEN notes ILIKE '%%debug%%' THEN 'Cleared on the firm''s records.'
                                ELSE 'Cleared on the firm''s records.' END,
                   purpose = CASE WHEN purpose ILIKE '%%debug%%' THEN 'Opening a matter'
                                  ELSE purpose END
             WHERE firm_id = %s
               AND (notes ILIKE '%%dummy%%' OR notes ILIKE '%%debug%%' OR purpose ILIKE '%%debug%%')
            """, (firm,))
        conn.execute("""
            UPDATE legal_holds
               SET name = 'Cascade and Ridgeway — preserve work product'
             WHERE firm_id = %s AND (name ILIKE '%%dummy firm%%' OR name ILIKE '%%dummy-firm%%')
            """, (firm,))
        conn.execute("""
            UPDATE projects
               SET description = replace(description, 'dummy firm', 'chambers')
             WHERE firm_id = %s AND description ILIKE '%%dummy firm%%'
            """, (firm,))
        conn.execute("""
            UPDATE playbooks
               SET summary = regexp_replace(summary, '^Dummy-firm ', '', 'i')
             WHERE firm_id = %s AND summary ILIKE '%%dummy-firm%%'
            """, (firm,))
        # Human deadline titles (drop "Deadline N:" / "Deadline N" prefixes).
        conn.execute("""
            UPDATE court_deadlines
               SET title = regexp_replace(title, '^Deadline\\s+\\d+:\\s*', '')
             WHERE firm_id = %s AND title ~ '^Deadline\\s+[0-9]+:'
            """, (firm,))
        conn.execute("""
            UPDATE court_deadlines
               SET title = regexp_replace(title, '^Deadline\\s+\\d+\\s*', '')
             WHERE firm_id = %s AND title ~ '^Deadline\\s+[0-9]+(\\s|$)'
            """, (firm,))
        # Old "Meeting N: short" → "Team catch-up — short" (and rotate kinds by number).
        conn.execute("""
            UPDATE calendar_events
               SET title = CASE (substring(title from '^Meeting\\s+([0-9]+)'))::int %% 5
                 WHEN 0 THEN 'Team catch-up — ' || trim(substring(title from '^Meeting\\s+[0-9]+:\\s*(.*)'))
                 WHEN 1 THEN 'Client call — ' || trim(substring(title from '^Meeting\\s+[0-9]+:\\s*(.*)'))
                 WHEN 2 THEN 'Settlement conference — ' || trim(substring(title from '^Meeting\\s+[0-9]+:\\s*(.*)'))
                 WHEN 3 THEN 'Strategy meeting — ' || trim(substring(title from '^Meeting\\s+[0-9]+:\\s*(.*)'))
                 ELSE 'Counsel conference — ' || trim(substring(title from '^Meeting\\s+[0-9]+:\\s*(.*)'))
               END
             WHERE firm_id = %s AND title ~ '^Meeting\\s+[0-9]+:'
            """, (firm,))
        # Library notes that used local-part filenames → display names (no email locals).
        for local, name in local_to_name.items():
            conn.execute("""
                UPDATE documents
                   SET title = replace(title, %s, %s)
                 WHERE firm_id = %s
                   AND (title ILIKE 'Library note %%' OR title ILIKE 'Working notes — %%'
                        OR title ILIKE 'Personal note %%')
                   AND title ILIKE %s
                """, (local, name, firm, f"%{local}%"))
        conn.execute("""
            UPDATE documents
               SET title = 'Working notes — ' || substring(title from '^Library note ([0-9]+)')
                            || ' — ' || trim(substring(title from '^Library note [0-9]+ — (.*)'))
             WHERE firm_id = %s AND title ~ '^Library note [0-9]+ —'
            """, (firm,))
        conn.execute("""
            UPDATE documents
               SET title = 'Working notes — ' || trim(substring(title from '^Personal note (.*)'))
             WHERE firm_id = %s AND title ~ '^Personal note '
            """, (firm,))
        # Identical "Working notes" rows each get their own topic.
        conn.execute("""
            UPDATE documents d
               SET title = 'Working notes — ' || (%s::text[])[1 + (abs(hashtext(d.document_id)) %% 4)]
                            || CASE WHEN d.title ~ ' — ' THEN ' — ' || trim(substring(d.title from '— (.*)$'))
                                    ELSE '' END
             WHERE d.firm_id = %s
               AND d.title ~ '^Working notes( — .*)?$'
               AND (
                    d.title = 'Working notes'
                    OR d.title IN (
                        SELECT title FROM documents
                         WHERE firm_id = %s AND title ~ '^Working notes'
                         GROUP BY title HAVING count(*) > 1
                    )
               )
            """, (list(NOTE_TOPICS), firm, firm))
        # Deadlines that repeat the matter's name become the legal event.
        conn.execute("""
            UPDATE court_deadlines d
               SET title = CASE lower(coalesce(d.kind, ''))
                     WHEN 'hearing' THEN 'Hearing of the application'
                     WHEN 'limitation' THEN 'Limitation expiry'
                     WHEN 'compliance' THEN 'Regulatory return'
                     ELSE 'Reply to the defence'
                   END
              FROM matters m
             WHERE d.matter_id = m.matter_id AND d.firm_id = %s AND m.firm_id = %s
               AND (d.title = m.title OR d.title ILIKE 'Deadline%%' OR d.title LIKE '%%' || m.title)
            """, (firm, firm))
        conn.execute("""
            UPDATE matters
               SET facts = (
                     SELECT coalesce(array_agg(
                       regexp_replace(regexp_replace(f, 'dummy[- ]firm', 'the chambers', 'gi'),
                                      'debug', 'review', 'gi')
                     ), ARRAY[]::text[])
                     FROM unnest(facts) AS f
                   )
             WHERE firm_id = %s
               AND EXISTS (SELECT 1 FROM unnest(facts) AS f WHERE f ~* 'dummy|debug')
            """, (firm,))
        conn.execute("""
            UPDATE matters
               SET outcome = regexp_replace(outcome, 'dummy[- ]firm', 'file', 'gi')
             WHERE firm_id = %s AND outcome ~* 'dummy|debug'
            """, (firm,))
        conn.execute("""
            UPDATE legal_holds
               SET name = regexp_replace(name, 'dummy[- ]firm', 'Chambers', 'gi'),
                   reason = regexp_replace(coalesce(reason, ''), 'dummy[- ]firm|debug', 'the chambers', 'gi')
             WHERE firm_id = %s AND (name ~* 'dummy|debug' OR coalesce(reason, '') ~* 'dummy|debug')
            """, (firm,))
        conn.execute("""
            UPDATE conflict_checks
               SET notes = regexp_replace(notes, 'dummy[- ]firm|debug', 'the firm''s records', 'gi')
             WHERE firm_id = %s AND coalesce(notes, '') ~* 'dummy|debug'
            """, (firm,))
        conn.execute("""
            UPDATE client_contacts
               SET email = replace(email, '@example.invalid', '@clients.harbourchambers.int')
             WHERE firm_id = %s AND email ILIKE '%%@example.invalid'
            """, (firm,))
        for i, name in enumerate(FIRM_PRECEDENTS, start=1):
            conn.execute("""
                UPDATE documents d
                   SET title = %s || CASE WHEN n.rn = 1 THEN '.docx' ELSE ' (' || n.rn::text || ').docx' END
                  FROM (
                    SELECT document_id, row_number() OVER (ORDER BY document_id) AS rn
                      FROM documents
                     WHERE firm_id = %s AND title IN (%s, %s)
                  ) n
                 WHERE d.document_id = n.document_id
                """, (name, firm, f"Firm template {i:02d}.docx", f"Firm template {i}.docx"))
        # Deduplicate meetings and notes from repeated seeds.
        conn.execute("""
            DELETE FROM calendar_events e
             USING calendar_events keep
             WHERE e.firm_id = %s AND keep.firm_id = %s
               AND e.title = keep.title AND e.matter_id IS NOT DISTINCT FROM keep.matter_id
               AND e.ctid > keep.ctid
            """, (firm, firm))
        conn.execute("""
            DELETE FROM matter_notes n
             USING matter_notes keep
             WHERE n.matter_id = keep.matter_id AND n.text = keep.text
               AND n.ctid > keep.ctid
            """, ())
        # Spread doc_date when everything landed on seed day.
        conn.execute("""
            UPDATE documents d
               SET doc_date = (CURRENT_DATE - (((abs(hashtext(d.document_id)) %% 540))::int || ' days')::interval)::date
             WHERE d.firm_id = %s
               AND (d.doc_date IS NULL OR d.doc_date = CURRENT_DATE
                    OR d.doc_date = (SELECT mode() WITHIN GROUP (ORDER BY doc_date)
                                       FROM documents WHERE firm_id = %s AND doc_date IS NOT NULL))
               AND d.home_kind = 'matter'
            """, (firm, firm))
        # Service account flag for practice sync.
        conn.execute("""
            UPDATE members SET is_service = true, is_lawyer = false
             WHERE firm_id = %s AND (email ILIKE 'svc.%%' OR role ILIKE '%%service account%%')
            """, (firm,))
        # create_firm leaves a disposable temp person — hide from the directory.
        conn.execute("""
            UPDATE members SET active = false, deactivated_at = coalesce(deactivated_at, now()),
                   deactivated_by = coalesce(deactivated_by, 'dummy-firm-polish')
             WHERE firm_id = %s AND email = 'temp.person@harbourchambers.int' AND active
            """, (firm,))
        conn.commit()
    say("polished existing clone titles, duplicates, dates, and service flags")


def write_gold() -> None:
    path = ROOT / "evals" / "dummy_firm_gold.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for q, gold, matter in GOLD_QUESTIONS:
            f.write(json.dumps({"question": q, "gold_answer": gold, "matter_title": matter, "must_abstain": False}) + "\n")
        for q in ABSTAIN_QUESTIONS:
            f.write(json.dumps({"question": q, "gold_answer": None, "must_abstain": True}) + "\n")
    say(f"wrote {path}")


def write_ids(matter_map: dict, ids: dict, client_ids: dict) -> None:
    path = ROOT / "var" / "dummy-firm-ids.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "people": SUMMARY["people"],
        "clients": client_ids,
        "matters": {t: m.get("matter_id") for t, m in matter_map.items()},
        "member_local": ids,
        "summary": {k: v for k, v in SUMMARY.items() if k != "people"},
    }, indent=2, default=str), encoding="utf-8")
    say(f"ids → {path}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8070")
    ap.add_argument("--force-db", action="store_true")
    ap.add_argument("--skip-docs", action="store_true", help="structure only (faster)")
    ap.add_argument("--polish-only", action="store_true",
                    help="rewrite leftover titles and wording on the clone; do not call the API")
    args = ap.parse_args()
    refuse_wrong_db(args.force_db)
    if args.polish_only:
        polish_existing_clone()
        return

    api = Api(args.base)
    # Resolve admin: Clara from create_firm, or first firm_admin
    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm
    with use_firm(settings.default_firm_id), connect("system", fallback_firm=settings.default_firm_id) as conn:
        row = conn.execute(
            "SELECT member_id FROM members WHERE lower(email)=%s",
            (f"clara.dufour@{DOMAIN}",),
        ).fetchone()
        if not row:
            row = conn.execute(
                "SELECT m.member_id FROM members m JOIN member_roles r USING (member_id) "
                "WHERE r.role_key='firm_admin' LIMIT 1"
            ).fetchone()
        if not row:
            sys.exit("no firm_admin on the clone; run scripts/create_firm.py first")
        admin = row["member_id"]

    # Health
    api.call(admin, "GET", "/api/system/health")
    say(f"seeding against {args.base} as {admin}")

    ids = ensure_people(api, admin)
    # Prefer clara from ids
    admin = ids.get("clara.dufour", admin)
    ensure_teams(api, admin, ids)
    client_ids = ensure_clients(api, ids["sofia.alvarez"], ids["helena.voss"], ids)

    # Plan 33: every dispute names its opponent; most matters are open to the firm (D3), sensitive and intake
    # matters stay with their team; intake documents may be filed on a Pending matter (D1).
    for spec in MATTERS:
        if (spec.template.split("-")[1] in ("LITIGATION", "ARBITRATION") and not spec.opposing
                and not re.search(legal_packs.NO_OPPONENT, spec.title, re.I)):
            spec.opposing = legal_packs.counterparty_for(spec.title)
        if (spec.access == "team" and spec.stage != "Pending" and not spec.flagged
                and not re.search(r"investigation|employ|sanction|whistle|restructur", spec.title, re.I)):
            spec.access = "open"
    api.call(admin, "PUT", "/api/settings/matters.pending_accepts_documents", json={"value": True}, ok=(200, 201, 204))

    # Create matters (partners / risk open them so matters.create is always present)
    matter_map: dict[str, dict] = {}
    role_cycle = ["Associate", "Counsel", "Junior", "Paralegal", "Associate"]
    roles_by_local = {p[0]: p[7] for p in PEOPLE}
    templates = resolve_templates(api, ids["helena.voss"])
    say(f"templates: {templates}")
    for spec in MATTERS:
        if spec.client not in client_ids:
            say(f"skip matter (no client): {spec.title}")
            continue
        lead = ids[spec.lead]
        team = []
        for i, local in enumerate(spec.team):
            if local in ids:
                team.append((ids[local], role_cycle[i % len(role_cycle)]))
        lead_roles = roles_by_local.get(spec.lead, ())
        if "risk_compliance" in lead_roles:
            creator = ids["sofia.alvarez"]
        elif "partner" in lead_roles or "firm_admin" in lead_roles:
            creator = lead
        else:
            creator = ids["helena.voss"]
        m = ensure_matter(api, creator, lead, team, client_ids[spec.client], spec, ids["sofia.alvarez"], templates)
        if m and m.get("matter_id"):
            matter_map[spec.title] = m
            SUMMARY["matters"][spec.title] = m["matter_id"]

    # Related matters
    for spec in MATTERS:
        if spec.related and spec.title in matter_map and spec.related in matter_map:
            api.call(ids[spec.lead], "POST", f"/api/matters/{matter_map[spec.title]['matter_id']}/related",
                     json={"related_matter_id": matter_map[spec.related]["matter_id"], "relation": "related"},
                     ok=(200, 201, 409))

    doc_index: dict[str, list[str]] = {}
    if not args.skip_docs:
        rng = random.Random(1200)
        for spec in MATTERS:
            if spec.title not in matter_map:
                continue
            docs = seed_matter_docs(api, ids, matter_map[spec.title], spec, rng)
            doc_index[spec.title] = docs
            say(f"docs on {spec.title}: {len(docs)}")

        # versions / checkout / privacy on Acme
        if ACME_TITLE in matter_map and doc_index.get(ACME_TITLE):
            who = ids["priya.menon"]
            spa = None
            listing = api.call(who, "GET", f"/api/documents?matter_id={matter_map[ACME_TITLE]['matter_id']}&limit=200")
            for d in listing.get("items") or []:
                if d["title"].startswith("Share Purchase Agreement"):
                    spa = d
                    break
            if spa:
                # Upload OOXML versions (not plain-text bodies) so Comments / tracked changes survive.
                for v in range(2, 5):
                    blob = spa_version_docx(v)
                    api.call(
                        who, "POST", f"/api/editor/documents/{spa['document_id']}/versions",
                        data={"note": f"Version {v} — negotiation markup"},
                        files={"file": (f"Share Purchase Agreement v{v}.docx", blob,
                                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                        ok=(200, 201, 409, 422, 403),
                    )
                state = api.call(who, "GET", f"/api/editor/documents/{spa['document_id']}/checkout")
                if not (state and (state.get("checked_out") or state.get("checkout"))):
                    api.call(who, "POST", f"/api/editor/documents/{spa['document_id']}/checkout",
                             json={"note": "Marking up 7.2 and 7.5", "days": 3})
                    say("Priya checked out SPA")
            # A read-only observer can open Acme as a reader (not on the matter team).
            reader = ids.get("elena.petrov")
            if reader and ACME_TITLE in matter_map:
                api.call(ids["helena.voss"], "POST",
                         f"/api/access/matters/{matter_map[ACME_TITLE]['matter_id']}/grants",
                         json={"principal_type": "member", "principal_id": reader, "level": "read",
                               "reason": "Secondment observer — read access for the Series B demo."},
                         ok=(200, 201, 409))
            docs = listing.get("items") or []
            # Privacy changes must be by the author or matter manager (Helena).
            mgr = ids["helena.voss"]
            for d in docs[3:6]:
                api.call(mgr, "PUT", f"/api/editor/documents/{d['document_id']}/privacy",
                         json={"visibility": "private"}, ok=(200, 201, 204, 409, 422, 403))
            for d in docs[6:10]:
                api.call(mgr, "PUT", f"/api/editor/documents/{d['document_id']}/privacy",
                         json={"visibility": "restricted", "share_with": [mgr]},
                         ok=(200, 201, 204, 409, 422, 403))
            for d in docs[1:6]:
                api.call(ids["thomas.beck"], "POST", f"/api/editor/documents/{d['document_id']}/checkout",
                         json={"note": "Review", "days": 7}, ok=(200, 201, 409, 400, 422, 403))
            SUMMARY["notes"].append("Checkout overdue: API only accepts days 1–90 from now; cannot create past due_at (editor.py checkout).")

        # emails on 25 matters
        email_matters = [s for s in MATTERS if s.stage == "Open" and s.title in matter_map][:25]
        for i, spec in enumerate(email_matters):
            n = 6
            titles = [f"{spec.title.split('—')[-1].strip()[:30]} — email {j+1}" for j in range(n)]
            try:
                seed_emails(api, ids, matter_map[spec.title]["matter_id"], spec.lead, titles)
            except SystemExit as exc:
                bug(f"email seed on {spec.title}: {exc}")
                continue

    seed_calendar(api, ids, [(matter_map[s.title], s) for s in MATTERS if s.title in matter_map])
    seed_workspaces(api, ids, matter_map)
    seed_knowledge(api, ids, matter_map)
    seed_governance(api, ids, client_ids, matter_map, doc_index)
    plant_credentials(ids)
    # plan-26 test accounts (sign-in only — kept off practice teams)
    import subprocess
    subprocess.run([sys.executable, str(ROOT / "scripts" / "create_test_accounts.py"),
                    "--firm", settings.default_firm_id, "--password", DEV_PASSWORD], check=False)
    _detach_test_accounts_from_practice_teams()
    polish_existing_clone()
    write_gold()
    write_ids(matter_map, ids, client_ids)

    print(json.dumps({
        "people": len(SUMMARY["people"]),
        "clients": len(client_ids),
        "matters": len(matter_map),
        "documents": SUMMARY["documents"],
        "emails": SUMMARY["emails"],
        "deadlines": SUMMARY["deadlines"],
        "events": SUMMARY["events"],
        "projects": SUMMARY["projects"],
        "bugs": SUMMARY["bugs"],
        "notes": SUMMARY["notes"],
    }, indent=2))
    print("done")


if __name__ == "__main__":
    main()
