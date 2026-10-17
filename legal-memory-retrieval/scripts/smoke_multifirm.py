#!/usr/bin/env python3
"""End-to-end smoke test of firms, sign-in, keys and provisioning against a running server (staging, not production).

It makes a throwaway firm in the server's database, then drives the real HTTP API the way people and programs do:
the administrator signs in with a password and an authenticator code, provisions a person and a group over SCIM,
makes and uses keys, connects the Word add-in, and tries every way the new firm could see the first firm's data.
The throwaway firm is suspended at the end (its audit trail cannot be deleted, by design).

    python scripts/smoke_multifirm.py --base-url http://127.0.0.1:8020

Needs DATABASE_URL (the owner login) for the set-up, and the server running with sign-in on and the assistant feature (FEATURE_ASSISTANT) on.
Exit status 0 when every check passes.
"""
from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

import httpx  # noqa: E402

from app import firms  # noqa: E402
from app.auth import passwords, totp  # noqa: E402
from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402

PASSWORD = "smoke test passphrase for the harbour"
failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("  ok   " if ok else "  FAIL ") + what)
    if not ok:
        failures.append(what)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base-url", required=True)
    a = ap.parse_args()
    base = a.base_url.rstrip("/")
    if settings.env == "production":
        sys.exit("refusing to run with ENV=production: this makes a firm and signs in to it")
    tag = uuid.uuid4().hex[:6]
    email = f"admin@smoke-{tag}.example"

    print("Setting up a throwaway firm")
    with connect("system") as conn:
        made = firms.create_firm(conn, name=f"Smoke Test {tag} LLP", slug=f"smoke-{tag}", admin_name="Smoke Admin",
                                 admin_email=email, domains=[f"smoke-{tag}.example"])
        for key in ("auth.password_enabled", "auth.require_mfa"):
            conn.execute("INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, %s, 'true'::jsonb)", (made.firm_id, key))
        conn.execute("INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, %s)",
                     (made.admin_member_id, made.firm_id, passwords.hash_password(PASSWORD)))
        theirs = conn.execute("""SELECT m.matter_id, d.document_id FROM matters m JOIN documents d USING (matter_id)
                                 WHERE m.firm_id = %s LIMIT 1""", (settings.default_firm_id,)).fetchone()
        conn.commit()
    print(f"  {made.firm_id}, administrator {made.admin_member_id}")

    try:
        web = httpx.Client(base_url=base, timeout=30, follow_redirects=False)

        print("Signing in")
        cfg = web.get("/api/auth/config", params={"email": email}).json()
        check(cfg.get("password_enabled") and cfg.get("firm", {}).get("slug") == f"smoke-{tag}", "sign-in screen finds the firm from the email")
        step = web.post("/api/auth/password", json={"email": email, "password": PASSWORD}).json()
        check(step.get("code_required") and step.get("enroll"), "a correct password asks for a code and sets up an authenticator")
        done = web.post("/api/auth/password/code", json={"challenge": step["challenge"], "code": totp.code_at(step["enroll"]["secret"])})
        check(done.status_code == 200 and len(done.json().get("recovery_codes", [])) == 10, "the code signs in and gives recovery codes")
        csrf = {"X-CSRF-Token": web.cookies.get("precentis_csrf") or ""}
        me = web.get("/api/people/me")
        check(me.status_code == 200 and me.json()["person"]["member_id"] == made.admin_member_id, "the session is the administrator")

        print("Keeping firms apart")
        if theirs:
            check(web.get(f"/api/matters/{theirs['matter_id']}").status_code == 404, "the first firm's matter is not found")
            check(web.get(f"/api/documents/{theirs['document_id']}").status_code == 404, "the first firm's document is not found")
        people = web.get("/api/people").json()
        ids = {p["member_id"] for p in people.get("items", [])}
        check(ids == {made.admin_member_id}, f"the people list holds only this firm ({len(ids)})")
        found = web.get("/api/search", params={"q": "court"}).json()
        check(not found.get("results") and not found.get("items"), "search finds nothing of the first firm")

        print("Keys")
        sa = web.post("/api/keys/service-accounts", json={"purpose": "scim", "name": "Smoke directory"}, headers=csrf)
        check(sa.status_code == 201, "a directory service account is made")
        scim = httpx.Client(base_url=base, timeout=30, headers={"Authorization": f"Bearer {sa.json()['secret']}"})
        check(scim.get("/api/matters").status_code == 403, "its key reaches nothing outside provisioning")
        mine = web.post("/api/keys", json={"label": "smoke", "scopes": ["read"], "expires_in_days": 1}, headers=csrf)
        check(mine.status_code == 201, "a personal read-only key is made")
        reader = httpx.Client(base_url=base, timeout=30, headers={"X-Api-Key": mine.json()["secret"]})
        check(reader.get("/api/people/me").status_code == 200, "the read key reads")
        check(reader.post("/api/keys", json={"label": "x"}).status_code == 403, "the read key cannot write, nor make keys")

        print("Directory provisioning (SCIM)")
        u = scim.post("/scim/v2/Users", json={"userName": f"jo@smoke-{tag}.example", "name": {"givenName": "Jo", "familyName": "Smoke"}})
        check(u.status_code == 201, "a person is provisioned")
        g = scim.post("/scim/v2/Groups", json={"displayName": f"Smoke team {tag}", "members": [{"value": u.json()["id"]}]})
        check(g.status_code == 201, "a group arrives as a team with its member")
        off = scim.patch(f"/scim/v2/Users/{u.json()['id']}", json={"Operations": [{"op": "replace", "path": "active", "value": False}]})
        check(off.status_code == 200 and off.json()["active"] is False, "deactivating in the directory deactivates the person")
        check(scim.get("/scim/v2/Users", params={"filter": 'userName eq "helena.voss@harbourchambers.int"'}).json()["totalResults"] == 0,
              "the directory cannot see the first firm's people")

        print("Word add-in")
        ticket = web.post("/api/auth/handoff/ticket", headers=csrf)
        check(ticket.status_code == 200, "the browser session gets a one-time ticket")
        if ticket.status_code == 200:
            pane = httpx.Client(base_url=base, timeout=30)
            ex = pane.post("/api/auth/handoff/exchange", json={"ticket": ticket.json()["ticket"]})
            check(ex.status_code == 200, "the pane trades it for a session")
            bearer = {"Authorization": f"Bearer {ex.json().get('token', '')}"}
            check(pane.get("/api/addin/me", headers=bearer).json().get("member_id") == made.admin_member_id, "the pane acts as the person")
            check(pane.get("/api/people/me", headers=bearer).status_code == 403, "the pane's session reaches the add-in routes only")
            check(pane.post("/api/auth/handoff/ticket", headers=bearer).status_code == 403, "the pane cannot ask for more tickets")
            check(pane.post("/api/auth/handoff/exchange", json={"ticket": ticket.json()["ticket"]}).status_code == 401, "a ticket works once")
            check(pane.post("/api/auth/addin/logout", headers=bearer).status_code == 204
                  and pane.get("/api/addin/me", headers=bearer).status_code == 401, "signing the pane out ends its session")

        print("Signing out")
        check(web.post("/api/auth/logout", headers=csrf).status_code == 204, "sign-out")
        check(web.get("/api/people/me").status_code == 401, "the session is over")
    finally:
        with connect("system") as conn:
            firms.set_status(conn, made.firm_id, "suspended")
        print(f"Suspended {made.firm_id}")

    print("PASSED" if not failures else f"FAILED: {len(failures)} check(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
