"""Live check of the desktop-client door (plan 35 F1): a real browser goes through the firm's IdP (the local test
provider), the confirmation page, and back to a loopback listener standing in for the desktop app; the app then redeems
the code with PKCE, refreshes, and a reused refresh token kills the chain.

Needs a server with sign-in on, FEATURE_AGENT_OAUTH and FEATURE_AGENT_OAUTH_DESKTOP, OIDC_ISSUER at
scripts/agents/local_test_idp.py, on a private database.

    python scripts/agents/desktop_door_check.py http://127.0.0.1:8091 http://127.0.0.1:8097 MEM-00011 MEM-00001 MEM-00002 var/f2-check/shots
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(ROOT, ".env"))
from app.auth import sessions  # noqa: E402
from app.db.connection import system_connect  # noqa: E402

BASE, IDP, ADMIN, LAWYER, OTHER, OUT = sys.argv[1:7]
PORT = 33418
REDIRECT = f"http://127.0.0.1:{PORT}/callback"
results: list[bool] = []


def check(label, ok, extra=""):
    ok = bool(ok)
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + label + (f" — {extra}" if extra else ""))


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
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data=data, method=method, headers=h), timeout=60) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode()[:200]


got: dict[str, str] = {}


class App(BaseHTTPRequestHandler):
    """The desktop app's loopback listener."""

    def do_GET(self):  # noqa: N802
        got.update({k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()})
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<p>Signed in. You can close this window.</p>")

    def log_message(self, *a):
        pass


listener = ThreadingHTTPServer(("127.0.0.1", PORT), App)
threading.Thread(target=listener.serve_forever, daemon=True).start()

admin = sessions.issue(ADMIN, subject=None, ip="127.0.0.1", user_agent="door-check", amr="test")
lawyer = sessions.issue(LAWYER, subject=None, ip="127.0.0.1", user_agent="door-check", amr="test")
st, ag = call("POST", "/api/agents", cookie=admin, body={"name": f"Door check {uuid.uuid4().hex[:5]}", "allowed_actions": ["matter.note"]})
st, cl = call("POST", f"/api/agents/{ag['agent_id']}/oauth-clients", cookie=admin, body={"label": "Desktop app", "public": True, "redirect_uris": [REDIRECT]})
check("a public desktop client is registered with its exact loopback address", st == 201 and cl["public"] and "client_secret" not in cl, str(st))
APP = f"desktop-app-{uuid.uuid4().hex[:6]}"
st, _ = call("PUT", f"/api/agents/oauth-clients/{cl['client_id']}/idp-apps", cookie=admin, body={"idp_client_ids": [APP]})
check("its own app at the firm's IdP is registered (F16)", st == 200, str(st))
st, _ = call("PUT", f"/api/agents/oauth-clients/{cl['client_id']}/grant", cookie=lawyer)
check("the lawyer allows it (signed in)", st == 200, str(st))
subs = {LAWYER: f"door-{uuid.uuid4().hex[:8]}", OTHER: f"door-{uuid.uuid4().hex[:8]}"}
with system_connect() as db:
    for who, sub in subs.items():
        firm = db.execute("SELECT firm_id FROM members WHERE member_id = %s", (who,)).fetchone()["firm_id"]
        db.execute("DELETE FROM member_identities WHERE issuer = %s AND member_id = %s", (IDP, who))
        db.execute("INSERT INTO member_identities (issuer, subject, member_id, email_at_link, firm_id) VALUES (%s, %s, %s, 'door@example.test', %s)",
                   (IDP, sub, who, firm))
    db.commit()


def browser(who, step):
    urllib.request.urlopen(f"{IDP}/as?sub={subs[who]}").read()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = uuid.uuid4().hex[:10]
    url = BASE + "/api/oauth/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": cl["client_id"], "redirect_uri": REDIRECT, "code_challenge": challenge,
        "code_challenge_method": "S256", "state": state, "resource": BASE + "/api/mcp", "scope": "agent"})
    out = subprocess.run(["node", os.path.join(ROOT, "scripts", "agents", "desktop_door_check.cjs")], capture_output=True, text=True,
                         env={**os.environ, "URL": url, "STEP": step, "OUT": OUT})
    print("   browser:", out.stdout.strip().replace("\n", " | "), out.stderr.strip()[-300:])
    return verifier, state, out.stdout


got.clear()
_v, _s, seen = browser(OTHER, "stop")
check("a lawyer who never allowed the client is stopped, no code", "stopped: true" in seen and "code" not in got)

got.clear()
verifier, state, seen = browser(LAWYER, "allow")
check("the confirmation page names the client and the loopback port", "confirm page: true" in seen and f"127.0.0.1:{PORT}" in seen)
check("Allow sends a code and the state back to the app", bool(got.get("code")) and got.get("state") == state and got.get("iss") == BASE, json.dumps({k: (v[:8] + '…' if k == 'code' else v) for k, v in got.items()}))

st, tok = call("POST", "/api/oauth/token", form={"grant_type": "authorization_code", "code": got.get("code", ""), "redirect_uri": REDIRECT,
                                                 "code_verifier": verifier, "client_id": cl["client_id"]})
check("the app redeems the code with its PKCE verifier", st == 200 and tok.get("refresh_token"), f"expires_in={tok.get('expires_in') if isinstance(tok, dict) else tok}")
st, man = call("GET", "/api/agent/manifest", headers={"Authorization": f"Bearer {tok['access_token']}"})
check("the token acts for the lawyer as the agent", st == 200 and man["acting_as"]["member_id"] == LAWYER and man["agent"]["agent_id"] == ag["agent_id"])
st, again = call("POST", "/api/oauth/token", form={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"], "client_id": cl["client_id"]})
check("refresh rotates", st == 200 and again["refresh_token"] != tok["refresh_token"])
st, replay = call("POST", "/api/oauth/token", form={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"], "client_id": cl["client_id"]})
check("within 10 s the same refresh token gets the same successor (F17)", st == 200 and replay == again)
import time  # noqa: E402

time.sleep(11)
st, reused = call("POST", "/api/oauth/token", form={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"], "client_id": cl["client_id"]})
st2, _ = call("GET", "/api/agent/manifest", headers={"Authorization": f"Bearer {again['access_token']}"})
check("after the grace, reuse kills the chain and its live token", st == 400 and reused.get("error") == "invalid_grant" and st2 == 401, f"{st} {st2}")
st, replay = call("POST", "/api/oauth/token", form={"grant_type": "authorization_code", "code": got.get("code", ""), "redirect_uri": REDIRECT,
                                                    "code_verifier": verifier, "client_id": cl["client_id"]})
check("the code does not work twice", st == 400 and replay.get("error") == "invalid_grant")
st, md = call("GET", "/.well-known/oauth-authorization-server")
check("discovery offers the door", md.get("authorization_endpoint", "").endswith("/api/oauth/authorize") and "authorization_code" in md["grant_types_supported"])

st, listed = call("GET", "/api/agents", cookie=admin)
version = next(a["row_version"] for a in listed["agents"] if a["agent_id"] == ag["agent_id"])
st, _ = call("PATCH", f"/api/agents/{ag['agent_id']}", cookie=admin, body={"status": "retired", "reason": "door check finished", "row_version": version})
check("tidy: the check's agent is retired", st == 200)
with system_connect() as db:
    db.execute("DELETE FROM member_identities WHERE issuer = %s", (IDP,))
    db.commit()
listener.shutdown()
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
