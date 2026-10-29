"""F2 (plan 35): the lawyer's Allow / Stop for an agent's OAuth client, checked in a signed-in browser.

Needs a server with sign-in ON, FEATURE_AGENT_OAUTH and OIDC_ISSUER pointing at scripts/agents/local_test_idp.py, on a
private database. Real browser sessions are issued through app.auth.sessions (as a sign-in would) and handed to
Playwright as cookies; agent tokens come from the real token endpoint.

    python scripts/agents/oauth_allow_check.py http://127.0.0.1:8091 http://127.0.0.1:8097 MEM-00011 MEM-00001 var/f2-check
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import uuid
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(ROOT, ".env"))
from app.auth import sessions  # noqa: E402
from app.db.connection import system_connect  # noqa: E402

BASE, IDP, ADMIN, LAWYER, OUT = sys.argv[1:6]
results: list[bool] = []


def check(label, ok, extra=""):
    ok = bool(ok)
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + label + (f" — {extra}" if extra else ""))


def session(member):
    token, csrf = sessions.issue(member, subject=None, ip="127.0.0.1", user_agent="oauth-allow-check", amr="test")
    return token, csrf


def call(method, path, *, cookie=None, body=None, form=None, headers=None):
    h = dict(headers or {})
    data = None
    if cookie:
        h["Cookie"] = f"{sessions.SESSION_COOKIE}={cookie[0]}; {sessions.CSRF_COOKIE}={cookie[1]}"
        h["X-CSRF-Token"] = cookie[1]
    if form is not None:
        data, h["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    elif body is not None:
        data, h["Content-Type"] = json.dumps(body).encode(), "application/json"
    h.setdefault("Origin", BASE)
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode()[:200]


admin, lawyer = session(ADMIN), session(LAWYER)
st, ag = call("POST", "/api/agents", cookie=admin, body={"name": f"Allow check {uuid.uuid4().hex[:5]}", "allowed_actions": ["matter.note"]})
check("admin registers an agent (signed in)", st == 201, str(st))
st, cl = call("POST", f"/api/agents/{ag['agent_id']}/oauth-clients", cookie=admin, body={"label": "Desktop assistant"})
st2, _ = call("PUT", f"/api/agents/oauth-clients/{cl['client_id']}/idp-apps", cookie=admin, body={"idp_client_ids": [f"app-{uuid.uuid4().hex[:6]}"]})
app_id = _["idp_client_ids"][0] if isinstance(_, dict) else None
check("client registered with its IdP app", st == 201 and st2 == 200, f"{st} {st2}")
sub = f"allow-check-{uuid.uuid4().hex[:8]}"
with system_connect() as db:
    firm = db.execute("SELECT firm_id FROM members WHERE member_id = %s", (LAWYER,)).fetchone()["firm_id"]
    db.execute("DELETE FROM member_identities WHERE issuer = %s AND member_id = %s", (IDP, LAWYER))
    db.execute("INSERT INTO member_identities (issuer, subject, member_id, email_at_link, firm_id) VALUES (%s, %s, %s, 'check@example.test', %s)",
               (IDP, sub, LAWYER, firm))
    db.commit()


def exchange():
    with urllib.request.urlopen(f"{IDP}/mint?sub={sub}&aud={app_id}") as r:
        tok = json.loads(r.read())["id_token"]
    basic = "Basic " + base64.b64encode(f"{cl['client_id']}:{cl['client_secret']}".encode()).decode()
    return call("POST", "/api/oauth/token", headers={"Authorization": basic},
                form={"grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "subject_token": tok,
                      "subject_token_type": "urn:ietf:params:oauth:token-type:id_token"})


st, e = exchange()
check("before Allow, the exchange is refused", st == 400 and e.get("error") == "invalid_grant", e.get("error_description", ""))

browser = subprocess.run(["node", os.path.join(ROOT, "scripts", "agents", "oauth_allow_check.cjs")], capture_output=True, text=True,
                         env={**os.environ, "BASE": BASE, "CLIENT": cl["client_id"], "STEP": "allow", "OUT": OUT,
                              "COOKIES": json.dumps({sessions.SESSION_COOKIE: lawyer[0], sessions.CSRF_COOKIE: lawyer[1]})})
print(browser.stdout.strip(), browser.stderr.strip()[-400:])
check("browser: the lawyer clicks Allow and the screen says allowed", "allowed: true" in browser.stdout)

st, tok = exchange()
check("after Allow, a token issues", st == 200 and tok.get("token_type") == "Bearer", f"expires_in={tok.get('expires_in') if isinstance(tok, dict) else tok}")
bearer = {"Authorization": f"Bearer {tok['access_token']}"}
st, man = call("GET", "/api/agent/manifest", headers=bearer)
check("the token acts for the lawyer", st == 200 and man["acting_as"]["member_id"] == LAWYER, str(st))

browser = subprocess.run(["node", os.path.join(ROOT, "scripts", "agents", "oauth_allow_check.cjs")], capture_output=True, text=True,
                         env={**os.environ, "BASE": BASE, "CLIENT": cl["client_id"], "STEP": "stop", "OUT": OUT,
                              "COOKIES": json.dumps({sessions.SESSION_COOKIE: lawyer[0], sessions.CSRF_COOKIE: lawyer[1]})})
print(browser.stdout.strip(), browser.stderr.strip()[-400:])
check("browser: the lawyer clicks Stop and the screen says not allowed", "allowed: false" in browser.stdout)

st, _ = call("GET", "/api/agent/manifest", headers=bearer)
check("the live token dies at once", st == 401, str(st))
st, e = exchange()
check("the next exchange is refused", st == 400 and e.get("error") == "invalid_grant", e.get("error_description", ""))

# Tidy: retiring the agent revokes its clients and keys.
st, listed = call("GET", "/api/agents", cookie=admin)
version = next(a["row_version"] for a in listed["agents"] if a["agent_id"] == ag["agent_id"])
st, _ = call("PATCH", f"/api/agents/{ag['agent_id']}", cookie=admin, body={"status": "retired", "reason": "allow check finished", "row_version": version})
check("tidy: the check's agent is retired", st == 200, str(st))
with system_connect() as db:
    db.execute("DELETE FROM member_identities WHERE issuer = %s", (IDP,))
    db.commit()
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
