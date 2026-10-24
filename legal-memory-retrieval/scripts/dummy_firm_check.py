#!/usr/bin/env python3
"""Verify the Harbour dummy firm on legal_memory_dummy (plan 28). Exit non-zero on a miss.

    python scripts/dummy_firm_check.py --base http://127.0.0.1:8070
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from dummy_firm_content import (  # noqa: E402
    ACME_TITLE,
    DOMAIN,
    NORTHBRIDGE_MATTER,
    RESTRICTED_MATTERS,
    WALL_NAME,
)

FAILS: list[str] = []


def fail(msg: str) -> None:
    FAILS.append(msg)
    print(f"FAIL: {msg}")


def ok(msg: str) -> None:
    print(f"OK: {msg}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8070")
    ap.add_argument("--force-db", action="store_true", help="check a database other than legal_memory_dummy")
    args = ap.parse_args()

    from app.config import settings
    from urllib.parse import urlparse
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    db = urlparse(settings.database_url).path.lstrip("/")
    if db != "legal_memory_dummy" and not args.force_db:
        fail(f"database is {db!r}, expected legal_memory_dummy")
        return 1

    ids_path = ROOT / "var" / "dummy-firm-ids.json"
    if not ids_path.exists():
        fail(f"missing {ids_path}; run seed_dummy_firm.py first")
        return 1
    ids = json.loads(ids_path.read_text())
    people = ids.get("member_local") or {}
    matters = ids.get("matters") or {}

    with use_firm(settings.default_firm_id), connect("system", fallback_firm=settings.default_firm_id) as conn:
        counts = {
            "members": conn.execute("SELECT count(*) AS n FROM members WHERE firm_id=%s AND (role IS NULL OR role NOT ILIKE '%%service%%')", (settings.default_firm_id,)).fetchone()["n"],
            "clients": conn.execute("SELECT count(*) AS n FROM clients WHERE firm_id=%s", (settings.default_firm_id,)).fetchone()["n"],
            "matters": conn.execute("SELECT count(*) AS n FROM matters WHERE firm_id=%s", (settings.default_firm_id,)).fetchone()["n"],
            "documents": conn.execute("SELECT count(*) AS n FROM documents WHERE firm_id=%s", (settings.default_firm_id,)).fetchone()["n"],
            "emails": 0,  # email filing is not in the MVP (plan 32); the seed no longer files emails
            "deadlines": conn.execute("SELECT count(*) AS n FROM court_deadlines WHERE firm_id=%s", (settings.default_firm_id,)).fetchone()["n"],
            "events": conn.execute("SELECT count(*) AS n FROM calendar_events WHERE firm_id=%s", (settings.default_firm_id,)).fetchone()["n"],
            "arguments": conn.execute("SELECT count(*) AS n FROM arguments WHERE firm_id=%s", (settings.default_firm_id,)).fetchone()["n"],
            "walls": conn.execute("SELECT count(*) AS n FROM opposing_walls WHERE firm_id=%s", (settings.default_firm_id,)).fetchone()["n"],
        }
        leftovers = conn.execute("""
            SELECT count(*) AS n FROM documents
            WHERE firm_id=%s AND (
              title ILIKE '%%(test copy)%%' OR title ILIKE '%%E2E-TMP%%' OR title ILIKE '%%UI-AUDIT%%'
              OR title ILIKE '%%lorem ipsum%%' OR title ~* '^share-[a-z0-9]+'
              OR title ~ '^Library note [0-9]+ —' OR title ~ '^Deadline [0-9]+:'
              OR title ~* 'Working notes — [a-z]+\\.[a-z]+'
              OR title ~* ' — [a-z]+\\.[a-z]+\\.docx$'
            )""", (settings.default_firm_id,)).fetchone()["n"]
        bad_deadlines = conn.execute("""
            SELECT count(*) AS n FROM court_deadlines
            WHERE firm_id=%s AND (title ~ '^Deadline [0-9]+:' OR title ~ '^Deadline [0-9]+(\\s|$)')
            """, (settings.default_firm_id,)).fetchone()["n"]
        bad_meetings = conn.execute("""
            SELECT count(*) AS n FROM calendar_events
            WHERE firm_id=%s AND title ~ '^Meeting [0-9]+:'
            """, (settings.default_firm_id,)).fetchone()["n"]
        bad_matters = conn.execute("""
            SELECT count(*) AS n FROM matters WHERE firm_id=%s AND title ILIKE 'Restricted:%%'
            """, (settings.default_firm_id,)).fetchone()["n"]
        stages = {r["status"]: r["n"] for r in conn.execute(
            "SELECT status, count(*) AS n FROM matters WHERE firm_id=%s GROUP BY 1", (settings.default_firm_id,))}
        dup_meetings = conn.execute("""
            SELECT count(*) AS n FROM (
              SELECT title FROM calendar_events WHERE firm_id=%s GROUP BY title, matter_id HAVING count(*) > 1
            ) x
            """, (settings.default_firm_id,)).fetchone()["n"]
        svc_on_teams = conn.execute("""
            SELECT count(*) AS n FROM team_members tm
              JOIN teams t ON t.team_id = tm.team_id
              JOIN members m ON m.member_id = tm.member_id
             WHERE t.firm_id=%s AND t.kind IN ('practice','office')
               AND (m.is_service OR m.email ILIKE 'test.%%' OR m.email ILIKE 'svc.%%')
            """, (settings.default_firm_id,)).fetchone()["n"]
        test_on_matters = conn.execute("""
            SELECT count(*) AS n FROM matter_members mm
              JOIN members m ON m.member_id = mm.member_id
             WHERE mm.firm_id=%s
               AND (m.email ILIKE 'test.%%' OR m.is_service OR m.email ILIKE 'svc.%%')
            """, (settings.default_firm_id,)).fetchone()["n"]
        doc_date_span = conn.execute("""
            SELECT count(DISTINCT doc_date) AS n FROM documents
             WHERE firm_id=%s AND home_kind='matter' AND doc_date IS NOT NULL
            """, (settings.default_firm_id,)).fetchone()["n"]
    print("counts:", json.dumps(counts, indent=2))
    print("stages:", stages)

    if counts["members"] < 24:
        fail(f"people {counts['members']} < 24")
    else:
        ok(f"people {counts['members']}")
    if counts["clients"] < 28:  # 30 minus declined
        fail(f"clients {counts['clients']} < 28")
    else:
        ok(f"clients {counts['clients']}")
    if counts["matters"] < 65:
        fail(f"matters {counts['matters']} < 65")
    else:
        ok(f"matters {counts['matters']}")
    # Plan 33: each matter holds the papers its type and stage call for (about 10), not padding to a count.
    if counts["documents"] < 600:
        fail(f"documents {counts['documents']} < 600")
    else:
        ok(f"documents {counts['documents']}")
    if counts["deadlines"] < 100:
        fail(f"deadlines {counts['deadlines']} < 100")
    else:
        ok(f"deadlines {counts['deadlines']}")
    if leftovers:
        fail(f"{leftovers} leftover-looking document titles")
    else:
        ok("no leftover titles")
    if bad_deadlines:
        fail(f"{bad_deadlines} deadlines still titled 'Deadline N'")
    else:
        ok("deadline titles look human")
    if bad_meetings:
        fail(f"{bad_meetings} meetings still titled 'Meeting N:'")
    else:
        ok("meeting titles look human")
    if bad_matters:
        fail(f"{bad_matters} matters still titled 'Restricted:…'")
    else:
        ok("no Restricted: matter titles")
    if dup_meetings:
        fail(f"{dup_meetings} duplicated meeting titles")
    else:
        ok("no duplicated meetings")
    if svc_on_teams:
        fail(f"{svc_on_teams} test/service accounts still on practice/office teams")
    else:
        ok("test/service accounts off practice teams")
    if test_on_matters:
        fail(f"{test_on_matters} test/service accounts still on matter teams")
    else:
        ok("test/service accounts off matter teams")
    if doc_date_span < 30:
        fail(f"document dates only span {doc_date_span} distinct days (want ≥30)")
    else:
        ok(f"document dates span {doc_date_span} days")
    if counts["walls"] < 1:
        fail("no opposing wall")
    else:
        ok(f"opposing walls {counts['walls']}")

    # Wall matrix via HTTP
    http = httpx.Client(base_url=args.base.rstrip("/"), timeout=60)
    arjun = people.get("arjun.nair")
    helena = people.get("helena.voss")
    elena = people.get("elena.petrov")
    acme_id = matters.get(ACME_TITLE)
    if arjun and acme_id:
        r = http.get(f"/api/matters/{acme_id}", headers={"X-Member-Id": arjun})
        if r.status_code != 404:
            fail(f"wall leak: Arjun got {r.status_code} on Acme (want 404)")
        else:
            ok("Arjun cannot see Acme (404)")
        # list search
        r2 = http.get("/api/matters", params={"q": "Acme"}, headers={"X-Member-Id": arjun})
        items = (r2.json() or {}).get("items") or []
        if any(i.get("matter_id") == acme_id for i in items):
            fail("Acme appears in Arjun's matter list")
        else:
            ok("Acme absent from Arjun's list")
    if helena and acme_id:
        r = http.get(f"/api/matters/{acme_id}", headers={"X-Member-Id": helena})
        if r.status_code != 200:
            fail(f"Helena cannot open Acme: {r.status_code}")
        else:
            ok("Helena can open Acme")
        home = http.get("/api/home/my-work", headers={"X-Member-Id": helena})
        if home.status_code != 200:
            fail(f"Helena home {home.status_code}")
        else:
            ok("Helena home responds")

    # Restricted matter absent for outsider
    restricted = next((matters.get(t) for t in RESTRICTED_MATTERS if matters.get(t)), None)
    outsider = people.get("amina.elsayed")
    if restricted and outsider:
        r = http.get(f"/api/matters/{restricted}", headers={"X-Member-Id": outsider})
        if r.status_code != 404:
            fail(f"restricted leak: outsider got {r.status_code}")
        else:
            ok("restricted matter hidden (404)")

    if elena and acme_id:
        r = http.get(f"/api/matters/{acme_id}", headers={"X-Member-Id": elena})
        if r.status_code != 200:
            fail(f"reader Elena cannot open Acme: {r.status_code}")
        else:
            ok("Elena (read-only) can open Acme as a reader")

    if FAILS:
        print(f"\n{len(FAILS)} failure(s)")
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
