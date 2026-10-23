#!/usr/bin/env python3
"""Verify Aster Rowe Legal LLP on legal_memory_dummy. Exit non-zero on a miss.

    python scripts/aster_rowe_check.py --base http://127.0.0.1:8070
    python scripts/aster_rowe_check.py --base http://127.0.0.1:8070 --structure-only
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from aster_rowe_content import (  # noqa: E402
    DOMAIN,
    FIRM_SLUG,
    WALL_MATTER_A,
    WALL_NAME,
    restricted_titles,
)
from aster_rowe_content import MATTERS as ALL_MATTERS  # noqa: E402

FAILS: list[str] = []


def fail(msg: str) -> None:
    FAILS.append(msg)
    print(f"FAIL: {msg}")


def ok(msg: str) -> None:
    print(f"OK: {msg}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8070")
    ap.add_argument("--structure-only", action="store_true",
                    help="skip document/email floors (for --skip-docs seeds)")
    ap.add_argument("--partial", action="store_true",
                    help="accept a smoke seed (--limit-matters); lower matter/doc floors")
    args = ap.parse_args()

    from app.config import settings
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    db = urlparse(settings.database_url).path.lstrip("/")
    if db != "legal_memory_dummy":
        fail(f"database is {db!r}, expected legal_memory_dummy")
        return 1

    ids_path = ROOT / "var" / "aster-rowe-ids.json"
    if not ids_path.exists():
        fail(f"missing {ids_path}; run seed_aster_rowe.py first")
        return 1
    ids = json.loads(ids_path.read_text(encoding="utf-8"))
    firm_id = ids.get("firm_id")
    people = ids.get("member_local") or {}
    matters = ids.get("matters") or {}
    if not firm_id:
        fail("aster-rowe-ids.json missing firm_id")
        return 1

    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        row = conn.execute("SELECT slug FROM firms WHERE firm_id=%s", (firm_id,)).fetchone()
        if not row or row["slug"] != FIRM_SLUG:
            fail(f"firm {firm_id} slug is {row and row['slug']!r}, expected {FIRM_SLUG}")
        counts = {
            "members": conn.execute(
                "SELECT count(*) AS n FROM members WHERE firm_id=%s AND NOT coalesce(is_service,false)",
                (firm_id,),
            ).fetchone()["n"],
            "clients": conn.execute(
                "SELECT count(*) AS n FROM clients WHERE firm_id=%s", (firm_id,),
            ).fetchone()["n"],
            "matters": conn.execute(
                "SELECT count(*) AS n FROM matters WHERE firm_id=%s", (firm_id,),
            ).fetchone()["n"],
            "documents": conn.execute(
                "SELECT count(*) AS n FROM documents WHERE firm_id=%s", (firm_id,),
            ).fetchone()["n"],
            "emails": conn.execute(
                """SELECT count(*) AS n FROM emails e
                   JOIN documents d ON d.document_id=e.document_id WHERE d.firm_id=%s""",
                (firm_id,),
            ).fetchone()["n"],
            "walls": conn.execute(
                "SELECT count(*) AS n FROM opposing_walls WHERE firm_id=%s", (firm_id,),
            ).fetchone()["n"],
            "txt_docs": conn.execute(
                """SELECT count(*) AS n FROM documents
                    WHERE firm_id=%s AND (title ILIKE '%%.txt' OR mime_type = 'text/plain')""",
                (firm_id,),
            ).fetchone()["n"],
            "missing_csv": conn.execute(
                """SELECT count(*) AS n FROM matters m
                    WHERE m.firm_id=%s AND m.status <> 'Pending' AND NOT EXISTS (
                      SELECT 1 FROM documents d
                       WHERE d.matter_id = m.matter_id
                         AND (d.title ILIKE '%%.csv' OR d.mime_type = 'text/csv')
                    )""",
                (firm_id,),
            ).fetchone()["n"],
        }
        harbour = conn.execute(
            "SELECT firm_id FROM firms WHERE slug='harbour' LIMIT 1"
        ).fetchone()
        harbour_id = harbour["firm_id"] if harbour else None
        harbour_member = None
        if harbour_id:
            harbour_member = conn.execute(
                "SELECT member_id FROM members WHERE firm_id=%s AND email ILIKE 'helena.voss@%%' LIMIT 1",
                (harbour_id,),
            ).fetchone()
            if harbour_member:
                harbour_member = harbour_member["member_id"]
            acme = conn.execute(
                """SELECT matter_id FROM matters WHERE firm_id=%s
                   AND title ILIKE '%%Acme Technologies — Series B%%' LIMIT 1""",
                (harbour_id,),
            ).fetchone()
            acme_id = acme["matter_id"] if acme else None
        else:
            acme_id = None

    print("counts:", json.dumps(counts, indent=2))

    if counts["members"] < 79:
        fail(f"members {counts['members']} < 79")
    else:
        ok(f"members {counts['members']}")
    if counts["clients"] < 44:
        fail(f"clients {counts['clients']} < 44 (expect ~45 active+inactive)")
    else:
        ok(f"clients {counts['clients']}")
    matter_floor = 4 if args.partial else 200
    if counts["matters"] < matter_floor:
        fail(f"matters {counts['matters']} < {matter_floor}"
             + ("" if args.partial else " (full seed is 266; pass --partial for smoke)"))
    else:
        ok(f"matters {counts['matters']}")
    if counts["walls"] < 1:
        fail("no opposing wall")
    else:
        ok(f"walls {counts['walls']}")

    if not args.structure_only:
        doc_floor = 50 if args.partial else 500
        email_floor = 5 if args.partial else 50
        if counts["documents"] < doc_floor:
            fail(f"documents {counts['documents']} < {doc_floor} (use --structure-only if --skip-docs)")
        else:
            ok(f"documents {counts['documents']}")
        if counts["txt_docs"]:
            fail(f"{counts['txt_docs']} plain-text documents in the dummy set")
        else:
            ok("no .txt documents")
        if counts["missing_csv"]:
            fail(f"{counts['missing_csv']} matters have no CSV")
        else:
            ok("every matter has a CSV")
        if counts["emails"] < email_floor:
            fail(f"emails {counts['emails']} < {email_floor}")
        else:
            ok(f"emails {counts['emails']}")

    http = httpx.Client(base_url=args.base.rstrip("/"), timeout=60)
    kira = people.get("kira.malhotra")
    jonas = people.get("jonas.berg")
    hannah = people.get("hannah.blake")
    wall_mid = matters.get(WALL_MATTER_A)

    if kira and wall_mid:
        r = http.get(f"/api/matters/{wall_mid}", headers={"X-Member-Id": kira})
        if r.status_code != 200:
            fail(f"Kira → Vertex Series C expected 200 got {r.status_code}")
        else:
            ok("Kira opens Vertex Series C")
    else:
        fail("missing Kira or Vertex matter id")

    if jonas and wall_mid:
        r = http.get(f"/api/matters/{wall_mid}", headers={"X-Member-Id": jonas})
        if r.status_code != 404:
            fail(f"Jonas → Vertex Series C expected 404 got {r.status_code} (wall)")
        else:
            ok("Jonas 404 on Vertex Series C (wall)")
    else:
        fail("missing Jonas or Vertex matter id for wall check")

    # Restricted hide-existence
    restricted = [t for t in restricted_titles(ALL_MATTERS) if t in matters]
    if restricted and hannah:
        rid = matters[restricted[0]]
        r = http.get(f"/api/matters/{rid}", headers={"X-Member-Id": hannah})
        if r.status_code != 404:
            fail(f"Hannah → restricted {restricted[0]!r} expected 404 got {r.status_code}")
        else:
            ok(f"Hannah 404 on restricted matter")
        # Lead should see it
        lead_local = next((m.lead for m in ALL_MATTERS if m.title == restricted[0]), None)
        lead_id = people.get(lead_local) if lead_local else None
        if lead_id:
            r = http.get(f"/api/matters/{rid}", headers={"X-Member-Id": lead_id})
            if r.status_code != 200:
                fail(f"lead → restricted expected 200 got {r.status_code}")
            else:
                ok("restricted matter lead can open")
    elif not restricted:
        fail("no restricted matters in ids")

    # Cross-firm: Harbour member must not open Aster Rowe matter
    if harbour_member and wall_mid:
        r = http.get(f"/api/matters/{wall_mid}", headers={"X-Member-Id": harbour_member})
        if r.status_code == 200:
            fail(f"Harbour Helena opened Aster Rowe matter ({r.status_code})")
        else:
            ok(f"Harbour member cannot open Aster Rowe matter ({r.status_code})")
    else:
        print("SKIP: Harbour member / Acme not found for cross-firm check")

    # Cross-firm reverse: Aster Rowe member must not open Acme
    if kira and acme_id:
        r = http.get(f"/api/matters/{acme_id}", headers={"X-Member-Id": kira})
        if r.status_code == 200:
            fail(f"Aster Rowe Kira opened Harbour Acme ({r.status_code})")
        else:
            ok(f"Aster Rowe member cannot open Harbour Acme ({r.status_code})")
    else:
        print("SKIP: Acme matter not found for reverse cross-firm check")

    # Retrieval spot check (keyword) — only when docs exist
    if not args.structure_only and kira and wall_mid and counts["documents"] > 0:
        r = http.get(
            "/api/search",
            params={"q": "Series C preferred subscription consideration", "limit": 20},
            headers={"X-Member-Id": kira},
        )
        if r.status_code != 200:
            # Some deployments use /api/ask or /search — try documents list fallback
            r2 = http.get(
                f"/api/documents",
                params={"matter_id": wall_mid, "q": "consideration", "limit": 20},
                headers={"X-Member-Id": kira},
            )
            if r2.status_code == 200 and (r2.json().get("items") or []):
                ok("Kira can list Vertex documents matching consideration")
            else:
                print(f"SKIP: search endpoint {r.status_code}; documents q={r2.status_code}")
        else:
            body = r.json()
            items = body.get("items") or body.get("results") or body.get("hits") or []
            ok(f"search as Kira returned {len(items)} hits")
            if jonas:
                r3 = http.get(
                    "/api/search",
                    params={"q": "Series C preferred subscription consideration", "limit": 20},
                    headers={"X-Member-Id": jonas},
                )
                if r3.status_code == 200:
                    items3 = (r3.json().get("items") or r3.json().get("results") or [])
                    leaked = [
                        h for h in items3
                        if wall_mid in str(h) or WALL_MATTER_A.split("—")[0].strip() in str(h)
                    ]
                    if leaked:
                        fail(f"Jonas search leaked Vertex hits: {len(leaked)}")
                    else:
                        ok("Jonas search does not leak Vertex Series C")

    # Gold file present
    gold = ROOT / "evals" / "aster_rowe_gold.jsonl"
    if not gold.exists():
        fail(f"missing {gold}")
    else:
        n = sum(1 for _ in gold.open())
        if n < 200:
            fail(f"gold tasks {n} < 200")
        else:
            ok(f"gold tasks {n}")

    # Wall name recorded
    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        wall = conn.execute(
            "SELECT name FROM opposing_walls WHERE firm_id=%s AND name=%s",
            (firm_id, WALL_NAME),
        ).fetchone()
    if not wall:
        fail(f"opposing wall {WALL_NAME!r} not found")
    else:
        ok(f"wall {WALL_NAME}")

    if FAILS:
        print(f"\n{len(FAILS)} failure(s)")
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
