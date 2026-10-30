#!/usr/bin/env python3
"""Give the demo firm the rest of a working practice (plan 36): the diary, the arguments run, firm templates, projects,
and news for the investor account — all from the matters' case files (scripts/case_corpus.py, cached).

Runs against a server with development sign-in (``X-Member-Id``), inside the same one-off container the seed uses,
after the access accounts exist (deploy/reseed_demo.sh):

    python scripts/seed_demo_extras.py --base http://127.0.0.1:8070 --investor investor@asterrowe.example

Safe to run twice: templates and projects are skipped by title, diary items and arguments by title per matter.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import case_corpus as CC  # noqa: E402
from aster_rowe_content import DOMAIN  # noqa: E402

# Firm templates: (matter kind, file plan key, template folder, template name)
TEMPLATES = [
    ("financing", "ssa", "Corporate", "Share subscription agreement (preferred round)"),
    ("financing", "sha", "Corporate", "Shareholders' agreement (investor protections)"),
    ("acquisition", "spa", "Corporate", "Share purchase agreement (private M&A)"),
    ("joint_venture", "jva", "Corporate", "Joint venture agreement"),
    ("fund_formation", "lpa", "Funds", "Contribution agreement (Category II AIF)"),
    ("ip_licence", "licence", "Technology and IP", "Licence agreement (patents and know-how)"),
    ("employment", "settlement", "Employment", "Settlement agreement (senior executive)"),
    ("financing", "engagement", "Practice management", "Engagement letter"),
    ("financing", "board", "Corporate", "Board minutes (transaction approval)"),
    ("court_claim", "poc", "Disputes", "Particulars of claim (commercial contract)"),
    ("commercial_arbitration", "notice", "Disputes", "Notice of arbitration"),
    ("sanctions_advice", "opinion", "Regulatory", "Sanctions opinion"),
]
# Projects: (title, description, [(matter kind, plan key), ...])
PROJECTS = [
    ("Know-how: warranty and indemnity positions 2026",
     "What the firm agreed on caps, baskets and survival in this year's deals, with the signed documents behind each position.",
     [("financing", "ssa"), ("acquisition", "spa"), ("acquisition", "taxdeed"), ("financing", "indemnity")]),
    ("Disputes playbook: interim relief and security for costs",
     "Applications, orders and notes from recent court and arbitration matters, for the next team that needs them fast.",
     [("court_claim", "app"), ("court_claim", "order"), ("commercial_arbitration", "po1"), ("commercial_arbitration", "skeleton")]),
    ("Sanctions desk: screening and licensing",
     "Screening reports, opinions and licence applications across the sanctions matters.",
     [("sanctions_advice", "screening"), ("sanctions_advice", "opinion"), ("sanctions_advice", "licence")]),
]


class Api:
    def __init__(self, base: str):
        self.http = httpx.Client(base_url=base, timeout=120)

    def __call__(self, who: str | None, method: str, path: str, quiet: bool = False, **kw):
        r = self.http.request(method, path, headers={"X-Member-Id": who or ""}, **kw)
        if r.status_code >= 400:
            if r.status_code != 409 and not quiet:
                print(f"  ! {method} {path}: {r.status_code} {r.text[:160]}", flush=True)
            return None
        return r.json() if r.content and r.headers.get("content-type", "").startswith("application/json") else {}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8070")
    ap.add_argument("--investor", default="investor@asterrowe.example")
    ap.add_argument("--limit-matters", type=int, default=40)
    a = ap.parse_args()
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    from app.db.connection import connect

    with connect("system") as conn:
        firm = conn.execute("SELECT firm_id FROM firms WHERE slug = 'aster-rowe'").fetchone()["firm_id"]
        people = {r["email"].lower(): r["member_id"] for r in conn.execute(
            "SELECT member_id, email FROM members WHERE firm_id = %s AND email IS NOT NULL", (firm,)).fetchall()}
        matters = {r["title"]: r["matter_id"] for r in conn.execute(
            "SELECT matter_id, title FROM matters WHERE firm_id = %s", (firm,)).fetchall()}
        km = conn.execute("""SELECT m.member_id FROM members m JOIN member_roles r USING (member_id)
                              WHERE m.firm_id = %s AND r.role_key = 'knowledge_manager' AND lower(m.email) LIKE %s
                              ORDER BY 1 LIMIT 1""", (firm, f"%@{DOMAIN}")).fetchone()
    investor = people.get(a.investor.lower())
    api = Api(a.base)
    specs = [m for m in CC.selected_matters(a.limit_matters) if m.title in matters]

    def person(handle: str) -> str | None:
        return people.get(f"{handle}@{DOMAIN}")

    # (matter kind, plan key) -> the first such document on file, for templates and projects
    by_kind: dict[tuple[str, str], tuple[str, str, str]] = {}  # -> (document, matter, its lead)
    today = datetime.now()
    followed = 0
    for spec in specs:
        mid, lead = matters[spec.title], person(spec.lead)
        junior = next((person(t) for t in spec.team if person(t)), lead)
        cf = CC.case_file(spec)
        renames = CC.real_names(spec, cf)
        cf = json.loads(CC.scrub(json.dumps(cf, ensure_ascii=False), renames))
        ex = json.loads(CC.scrub(json.dumps(CC.extras(spec, CC.case_file(spec)), ensure_ascii=False), renames))
        listing = api(lead, "GET", f"/api/documents?matter_id={mid}&limit=200") or {}
        docs = {d["title"].rsplit(".", 1)[0] if d["title"].endswith((".docx", ".pdf", ".xlsx")) else d["title"]: d["document_id"]
                for d in listing.get("items") or []}
        for plan in CC.FILE_PLAN[spec.archetype]:
            title = CC.title_for(spec, cf, plan)
            if title in docs:
                by_kind.setdefault((spec.archetype, plan.key), (docs[title], mid, lead))
        cal = api(lead, "GET", f"/api/calendar?from={today:%Y-%m-%d}&to={today + timedelta(days=120):%Y-%m-%d}"
                               f"&scope=matter&matter_id={mid}") or {}
        known = {i.get("title") for i in cal.get("items") or []}

        # the matter's overview: who is on the other side, the forum, the issues and the figures that matter
        current = api(lead, "GET", f"/api/matters/{mid}") or {}
        current = current.get("matter") or current
        hearings = sorted(i["date"] for i in (ex.get("upcoming") or []) if i.get("type") == "hearing" and i.get("date"))
        profile = {"opposing_counsel": cf["other_counsel"].get("firm"), "counterparty": cf["other_side"].get("legal_name"),
                   "related_parties": [p["name"] for p in (cf.get("other_parties") or []) if p.get("name")][:6]}
        if spec.archetype in CC.DISPUTES:
            profile.update({"bench": (cf.get("decision_maker") or "")[:300] or None, "next_hearing_date": hearings[0] if hearings else None})
        else:
            profile.update({"deal_value": float(spec.claim) if (spec.claim or "").isdigit() else None,
                            "completion_date": spec.params.get("closing_date")})
        changes = {"profile": {k: v for k, v in profile.items() if v},
                   "facts": [f"{f['label']}: {f['value']}"[:500] for f in (cf.get("key_figures") or []) if f.get("label")][:12],
                   "legal_issues": [str(i)[:500] for i in (cf.get("issues") or [])][:7],
                   "jurisdiction": spec.params.get("governing_law"), "court": spec.params.get("forum") or None}
        if current.get("row_version") is not None:
            if not api(lead, "PATCH", f"/api/matters/{mid}", json={"changes": changes, "row_version": current["row_version"]}, quiet=True):
                changes.pop("profile")  # a field this firm's list does not accept: keep the rest
                fresh = (api(lead, "GET", f"/api/matters/{mid}") or {})
                fresh = fresh.get("matter") or fresh
                api(lead, "PATCH", f"/api/matters/{mid}", json={"changes": changes, "row_version": fresh.get("row_version")})

        # the diary
        for item in ex.get("upcoming") or []:
            title = str(item.get("title") or "")[:300]
            if not title or title in known or not item.get("date"):
                continue
            owner = lead if item.get("owner") == "lead" else junior
            if item.get("type") == "deadline":
                api(owner, "POST", "/api/calendar/deadlines", json={
                    "matter_id": mid, "title": title, "kind": "filing", "due_date": item["date"],
                    "court": (item.get("where") or "")[:300] or None, "owner_member_id": owner,
                    "notes": (item.get("notes") or "")[:2000]})
                continue
            kind = {"hearing": "hearing", "closing": "internal"}.get(item.get("type"), "meeting")
            t = (item.get("time") or "").strip()
            start = datetime.fromisoformat(f"{item['date']}T{t if t else '00:00'}:00+05:30")
            end = start + timedelta(hours=3 if kind == "hearing" else 1)
            event = {"title": title, "kind": kind, "starts_at": start.isoformat(), "ends_at": end.isoformat(), "all_day": not t,
                     "location": (item.get("where") or "")[:300], "detail": (item.get("notes") or "")[:5000], "matter_id": mid}
            # Behind an ethical wall some colleagues cannot see the matter: invite those who can.
            for invited in ([lead, junior, investor], [lead, junior], [owner]):
                if api(owner, "POST", "/api/calendar/events", json={**event, "attendees": sorted({p for p in invited if p})}, quiet=True):
                    break

        # the arguments run (disputes)
        current = api(lead, "GET", f"/api/matters/{mid}/arguments") or {}
        existing = {x.get("issue") for x in (current.get("items") or current.get("arguments") or [])}
        for arg in ex.get("arguments") or []:
            issue = str(arg.get("issue") or "")[:500]
            if not issue or issue in existing:
                continue
            support = [docs[t] for t in (arg.get("supporting_titles") or []) if t in docs][:5]
            api(lead, "POST", f"/api/matters/{mid}/arguments", json={
                "issue": issue, "position": str(arg.get("position") or "Client")[:100],
                "argument": str(arg.get("argument") or "")[:20000], "outcome": str(arg.get("outcome") or "Pending")[:2000],
                "supporting_documents": support})

        # the investor follows the busiest matters; what the team records next is their news
        if investor and followed < 10 and (spec.archetype in CC.DISPUTES or spec.flagged):
            api(investor, "PUT", f"/api/me/follows/matter/{mid}")
            followed += 1
            for dev in ex.get("developments") or []:
                if dev.get("title") and dev.get("date"):
                    api(lead, "POST", f"/api/matters/{mid}/events", json={
                        "occurred_on": dev["date"], "title": str(dev["title"])[:500], "detail": str(dev.get("detail") or "")[:5000]})
        print(f"· {spec.title}: diary {len(ex.get('upcoming') or [])}, arguments {len(ex.get('arguments') or [])}", flush=True)

    def grant(lead: str, mid: str, who: str, reason: str) -> None:
        """Read access for a colleague, given by the matter's lead the way the firm records it."""
        api(lead, "POST", f"/api/access/matters/{mid}/grants", quiet=True,
            json={"principal_type": "member", "principal_id": who, "level": "read", "reason": reason})

    # firm templates, by a knowledge manager
    if km:
        curator = km["member_id"]
        held = api(curator, "GET", "/api/workspaces/firm/templates/items?recursive=true") or {}
        present = {str(d.get("title") or d.get("name") or "").rsplit(".", 1)[0] for d in (held.get("items") or held.get("documents") or [])}
        for kind, key, folder, name in TEMPLATES:
            if (kind, key) in by_kind and name not in present:
                doc, mid, lead = by_kind[(kind, key)]
                grant(lead, mid, curator, "Knowledge team: making a firm template from the signed document")
                api(curator, "POST", f"/api/workspaces/documents/{doc}/copy",
                    json={"kind": "firm", "id": "templates", "folder": folder, "title": name})
        print("· firm templates", flush=True)

    # projects the investor can open
    owner = person(specs[0].lead)
    seen = {p.get("title"): p.get("project_id") for p in ((api(owner, "GET", "/api/projects?scope=all") or {}).get("items") or [])}
    for title, description, picks in PROJECTS:
        pid = seen.get(title)
        if pid:  # made before: top it up only if it holds nothing yet
            held = api(owner, "GET", f"/api/workspaces/project/{pid}/items?recursive=true") or {}
            if held.get("items") or held.get("documents"):
                continue
        else:
            made = api(owner, "POST", "/api/projects", json={"title": title, "description": description}) or {}
            pid = made.get("project_id") or (made.get("project") or {}).get("project_id")
        if not pid:
            continue
        if investor:
            api(owner, "PUT", f"/api/projects/{pid}/members", json={"principal_type": "member", "principal_id": investor, "role": "editor"})
        for pick in picks:
            if pick in by_kind:
                doc, mid, lead = by_kind[pick]
                if lead != owner:
                    grant(lead, mid, owner, f"Know-how project: {title}")
                api(owner, "POST", f"/api/workspaces/documents/{doc}/copy", json={"kind": "project", "id": pid, "folder": ""})
        print(f"· project {title}", flush=True)
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
