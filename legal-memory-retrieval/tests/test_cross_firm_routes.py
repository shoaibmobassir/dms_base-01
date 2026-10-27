"""Every read route, asked by another firm, shows nothing of this firm (plan 35 A1, closing plan 29c N1).

The second firm's administrator calls every GET route the API publishes: those with no path parameters as they are,
and those that name a matter, document, client, person or version with an id from *this* firm. No reply may carry
an identifier or a name that belongs to this firm (the id the route was asked about may be echoed in a refusal).

Runs as the request login (row-level security). A server on the owner login is refused for agents separately
(``app.agents.runtime.request_login_isolated``) and is tested in test_agent_protocol.py.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.db.connection import connect
from app.db.firm_context import use_firm
from tests.conftest import TEST_FIRM
from tests.test_firms_rls import other_firm, rls_only  # noqa: F401  (fixture)

# Files and streams: a body that is not text, or work far too heavy to sweep; their access checks are tested where they live.
SKIP = re.compile(r"/(download|file|files|preview|content|render|raw|zip|export|exports|stream|pdf|docx|thumbnail|page-image|pages/\{)|\.ics$|/health$")
TOKEN = re.compile(r"\b(?:MTR|CLI|DOC|MEM|VER|AGT|PROP)-[A-Za-z0-9-]+\b")
SUBSTITUTE = {"matter_id", "matter", "document_id", "item", "client_id", "member_id", "version_id"}


def _this_firm() -> dict:
    with use_firm(TEST_FIRM), connect("system", fallback_firm=TEST_FIRM) as conn:
        q = lambda sql: [next(iter(r.values())) for r in conn.execute(sql, (TEST_FIRM,)).fetchall()]  # noqa: E731
        ids = set(q("SELECT matter_id FROM matters WHERE firm_id = %s") + q("SELECT client_id FROM clients WHERE firm_id = %s")
                  + q("SELECT document_id FROM documents WHERE firm_id = %s") + q("SELECT member_id FROM members WHERE firm_id = %s")
                  + q("SELECT version_id FROM document_versions WHERE firm_id = %s"))
        names = {n for n in q("SELECT name FROM clients WHERE firm_id = %s") + q("SELECT title FROM matters WHERE firm_id = %s")
                 + q("SELECT name FROM firms WHERE firm_id = %s") if n and len(n) >= 12}
        sample = conn.execute(
            """SELECT d.document_id, d.matter_id, d.current_version_id, m.client_id,
                      (SELECT member_id FROM members WHERE firm_id = %(f)s AND active ORDER BY member_id LIMIT 1) AS member_id
                 FROM documents d JOIN matters m USING (matter_id)
                WHERE d.firm_id = %(f)s AND d.archived_at IS NULL AND d.current_version_id IS NOT NULL LIMIT 1""", {"f": TEST_FIRM}).fetchone()
    return {"ids": ids, "names": names, "sample": dict(sample) if sample else None}


def _routes() -> list[str]:
    paths = app.openapi()["paths"]
    out = []
    for path, ops in sorted(paths.items()):
        if "get" not in ops or not path.startswith("/api/") or SKIP.search(path):
            continue
        params = set(re.findall(r"\{(\w+)\}", path))
        if params <= SUBSTITUTE:
            out.append(path)
    return out


def _fill(path: str, sample: dict) -> tuple[str, set[str]]:
    used = set()

    def one(m: re.Match) -> str:
        key = m.group(1)
        value = {"matter_id": sample["matter_id"], "matter": sample["matter_id"], "document_id": sample["document_id"],
                 "item": sample["document_id"], "client_id": sample["client_id"], "member_id": sample["member_id"],
                 "version_id": sample["current_version_id"]}[key]
        used.add(value)
        return value

    return re.sub(r"\{(\w+)\}", one, path), used


@rls_only
def test_another_firm_reads_nothing_of_this_firm_on_any_route(other_firm):  # noqa: F811
    mine = _this_firm()
    if not mine["sample"]:
        pytest.skip("this firm has no document to ask about")
    them = TestClient(app, headers={"X-Member-Id": other_firm["admin"]})
    # The asking firm's own configuration is its own (lists copied when it was made are tested in test_new_firm_lists).
    with use_firm(other_firm["firm_id"]), connect("system", fallback_firm=other_firm["firm_id"]) as conn:
        theirs = {r["label"] for r in conn.execute("SELECT label FROM lookup_values WHERE firm_id = %s", (other_firm["firm_id"],)).fetchall()}
        # Its own refused attempts to open this firm's records are in its own audit trail: the id it typed, refused.
        refused = {r["object_id"] for r in conn.execute("SELECT DISTINCT object_id FROM audit_events WHERE firm_id = %s AND outcome = 'denied'",
                                                        (other_firm["firm_id"],)).fetchall() if r["object_id"]}
    # What the asking firm itself asked about may come back in its own audit trail.
    sample_ids = set(mine["sample"].values()) | refused
    leaks: list[str] = []
    asked = 0
    for route in _routes():
        url, asked_about = _fill(route, mine["sample"])
        try:
            r = them.get(url)
        except Exception as exc:  # noqa: BLE001 — a crash is not a leak, but it is reported
            leaks.append(f"{route}: raised {type(exc).__name__}")
            continue
        asked += 1
        if r.status_code >= 500 and not (r.status_code == 503 and ("disabled" in r.text or route == "/api/system/ready")):
            leaks.append(f"{route}: {r.status_code}")
            continue
        text = r.text
        found = {t for t in TOKEN.findall(text) if t in mine["ids"]} - asked_about - sample_ids
        named = [n for n in mine["names"] if n in text and not any(n in label for label in theirs)]
        if found or named:
            leaks.append(f"{route} ({r.status_code}): ids {sorted(found)[:3]} names {named[:2]}")
    assert asked > 150, f"only {asked} routes were asked"
    assert not leaks, "another firm saw this firm's records:\n" + "\n".join(leaks)


@rls_only
def test_a_new_firm_does_not_inherit_the_courts_another_firm_appears_before():
    """Seeded court names describe the template firm's practice; a new firm starts that list empty."""
    import uuid

    from app import firms

    slug = f"court-check-{uuid.uuid4().hex[:6]}"
    with connect("system") as conn:
        made = firms.create_firm(conn, name=f"Court Check {slug}", slug=slug, admin_name="Court Admin",
                                 admin_email=f"admin@{slug}.example", domains=[f"{slug}.example"])
        try:
            courts = conn.execute("SELECT count(*) AS n FROM lookup_values WHERE firm_id = %s AND list_key = 'court'", (made.firm_id,)).fetchone()["n"]
            classes = conn.execute("SELECT count(*) AS n FROM lookup_values WHERE firm_id = %s AND list_key = 'document_class'", (made.firm_id,)).fetchone()["n"]
        finally:
            conn.execute("UPDATE firms SET status = 'suspended' WHERE firm_id = %s", (made.firm_id,))
            conn.commit()
    assert courts == 0 and classes > 0
