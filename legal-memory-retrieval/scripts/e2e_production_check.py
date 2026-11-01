#!/usr/bin/env python3
"""End-to-end check of a deployed Precentis, over its public HTTPS address, as real people (plan 36).

    python scripts/e2e_production_check.py https://<domain> <credentials.md> --check-account "E2E Check <e2e@…>" --admin "<email>"

Uses a dedicated check account from the credentials file written by scripts/create_demo_access.py (never an investor's:
the first sign-in sets up the authenticator, and the secret for the check account is kept in the same owner-only file).
Nothing secret is printed. Each step prints PASS/FAIL.

Covers: readiness and HTTPS; password + authenticator sign-in; matters and search; Ask (the model answers, the AI request
is counted); an upload scanned by ClamAV and indexed by the worker; a personal AI-client key over MCP (initialize, tools,
search); an agent registered by the admin, connected by the person, proposing over MCP, approved by a person, with its
supervision record; and a daily cap refusing with 429.
"""
from __future__ import annotations

import json
import re
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

results: list[bool] = []


def check(label: str, ok, extra: str = "") -> bool:
    ok = bool(ok)
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + label + (f" — {extra}" if extra else ""), flush=True)
    return ok


def creds(path: Path, email: str) -> dict:
    text = path.read_text()
    block = text.split(f"- Email: {email}", 1)
    if len(block) < 2:
        raise SystemExit(f"{email} is not in {path}")
    body = block[1].split("\n## ", 1)[0]
    out = {"email": email}
    for key, pat in (("password", r"- Password: (\S+)"), ("totp", r"- Authenticator secret: (\S+)"), ("key", r"- AI-client key[^:]*: (\S+)")):
        m = re.search(pat, body)
        if m and m.group(1) != "unchanged":
            out[key] = m.group(1)
    return out


def remember_totp(path: Path, email: str, secret: str) -> None:
    text = path.read_text()
    marker = f"- Email: {email}\n"
    if "- Authenticator secret:" not in text.split(marker, 1)[1].split("\n## ", 1)[0]:
        text = text.replace(marker, marker + f"- Authenticator secret: {secret}\n", 1)
        path.write_text(text)
        path.chmod(0o600)


class Person:
    def __init__(self, base: str):
        self.http = httpx.Client(base_url=base, timeout=120, follow_redirects=False, headers={"Origin": base})

    def sign_in(self, who: dict, path: Path) -> bool:
        from app.auth import totp

        r = self.http.post("/api/auth/password", json={"email": who["email"], "password": who["password"]})
        if r.status_code != 200:
            return check(f"sign in {who['email']}", False, f"{r.status_code} {r.text[:120]}")
        body = r.json()
        if body.get("code_required"):
            secret = (body.get("enroll") or {}).get("secret") or who.get("totp")
            if not secret:
                return check(f"sign in {who['email']}", False, "an authenticator is set up but its secret is not in the file")
            if body.get("enroll"):
                remember_totp(path, who["email"], secret)
            done = self.http.post("/api/auth/password/code", json={"challenge": body["challenge"], "code": totp.code_at(secret)})
            if done.status_code != 200:
                return check(f"sign in {who['email']}", False, f"code step {done.status_code} {done.text[:120]}")
        self.csrf = self.http.cookies.get("precentis_csrf")
        return check(f"sign in {who['email']} (password + authenticator)", self.http.cookies.get("precentis_session"))

    def __getattr__(self, method):
        def call(path, **kw):
            headers = kw.pop("headers", {})
            if method in ("post", "put", "patch", "delete") and getattr(self, "csrf", None):
                headers["X-CSRF-Token"] = self.csrf
            return getattr(self.http, method)(path, headers=headers, **kw)
        return call


E2E_MATTER = "E2E check (automated)"


def own_matter(me: "Person") -> str | None:
    """A matter the check account opened itself (so it may change it); made once and reused."""
    found = me.get("/api/matters", params={"q": E2E_MATTER, "limit": 5}).json().get("items") or []
    mine = next((m for m in found if m.get("title") == E2E_MATTER), None)
    if mine:
        return mine["matter_id"]
    clients = me.get("/api/clients", params={"limit": 1}).json()
    client = (clients.get("items") or clients.get("clients") or [{}])[0].get("client_id")
    made = me.post("/api/matters", json={"title": E2E_MATTER, "client_id": client, "practice_area": "General"})
    check("the check account opens its own matter", made.status_code == 201, f"{made.status_code} {made.text[:120]}")
    return made.json().get("matter_id") if made.status_code == 201 else None


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("credentials")
    ap.add_argument("--check-account", required=True, help="email of the dedicated check account")
    ap.add_argument("--admin", required=True, help="email of the admin account")
    a = ap.parse_args()
    base, path = a.base.rstrip("/"), Path(a.credentials)

    r = httpx.get(base + "/api/system/ready", timeout=30)
    check("ready over HTTPS with a valid certificate", r.status_code == 200, str(r.status_code))
    plain = httpx.get(base.replace("https://", "http://") + "/api/system/health", timeout=30, follow_redirects=False)
    check("plain http is redirected to https", plain.status_code in (301, 302, 307, 308) and plain.headers.get("location", "").startswith("https://"))
    info = httpx.get(base + "/api/system/info", timeout=30).json()
    surf = info.get("surface", {})
    check("full product served (Ask, assistant, review, projects, knowledge, MCP, agents)",
          all(surf.get(k) for k in ("ask", "assistant", "ai_review", "projects", "knowledge", "mcp", "agent_protocol")), json.dumps(surf)[:200])

    me = Person(base)
    if not me.sign_in(creds(path, a.check_account), path):
        return 1
    matters = me.get("/api/matters?limit=5").json()
    items = matters.get("items") or matters.get("matters") or []
    check("matters listed", items, f"{len(items)} shown")
    found = me.post("/api/context/search", json={"query": "share purchase agreement", "limit": 3})
    check("search with evidence", found.status_code == 200 and "items" in found.json(), str(found.status_code))

    before = {k["kind"]: k["used"] for k in me.get("/api/me/usage").json()["kinds"]}
    ask = me.post("/api/answers", json={"query": "What are the key obligations in the share purchase agreement?"})
    check("Ask answers through the model", ask.status_code == 200, f"{ask.status_code} {str(ask.json())[:120] if ask.status_code != 200 else ''}")
    after = {k["kind"]: k["used"] for k in me.get("/api/me/usage").json()["kinds"]}
    check("the AI request was counted against the day", after["ai_requests"] == before["ai_requests"] + 1 and after["ai_tokens"] >= before["ai_tokens"],
          f"requests {before['ai_requests']}→{after['ai_requests']}, tokens {before['ai_tokens']}→{after['ai_tokens']}")

    tag = uuid.uuid4().hex[:8]
    up = me.post("/api/uploads/batches", data={"container_kind": "library"},
                 files=[("files", (f"e2e-note-{tag}.txt", f"E2E check note {tag}: the quarterly board minutes.".encode(), "text/plain"))])
    if check("upload accepted (ClamAV scans it)", up.status_code == 200, f"{up.status_code} {up.text[:120]}"):
        me.post(f"/api/uploads/batches/{up.json()['batch_id']}/run")
        status = {}
        for _ in range(40):
            status = me.get(f"/api/uploads/batches/{up.json()['batch_id']}").json().get("batch") or {}
            if str(status.get("status")) in ("completed", "completed_with_errors", "failed"):
                break
            time.sleep(3)
        check("the worker indexed the upload", str(status.get("status")) == "completed", str(status.get("status")))

    key = me.post("/api/keys", json={"label": f"e2e {tag}", "scopes": ["context"], "expires_in_days": 1})
    if check("a personal AI-client key is made", key.status_code in (200, 201), str(key.status_code)):
        secret = key.json()["secret"]
        mcp = httpx.Client(base_url=base, timeout=60, headers={"Authorization": f"Bearer {secret}", "MCP-Protocol-Version": "2025-06-18"})
        init = mcp.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}).json()
        tools = mcp.post("/api/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).json()["result"]["tools"]
        hit = mcp.post("/api/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                         "params": {"name": "search_context", "arguments": {"query": "board minutes"}}}).json()["result"]
        check("an MCP client connects with the key and searches", init["result"]["serverInfo"] and len(tools) >= 5 and hit["isError"] is False,
              f"{len(tools)} tools")
        me.delete(f"/api/keys/{key.json()['key_id']}")

    admin = Person(base)
    if admin.sign_in(creds(path, a.admin), path):
        agent = admin.post("/api/agents", json={"name": f"E2E agent {tag}", "allowed_actions": ["matter.note"]})
        if check("the admin registers an agent", agent.status_code == 201, str(agent.status_code)):
            conn = me.post(f"/api/agents/{agent.json()['agent_id']}/connect", json={})
            if check("the person connects it (agent key)", conn.status_code == 201, str(conn.status_code)):
                ak = httpx.Client(base_url=base, timeout=60, headers={"Authorization": f"Bearer {conn.json()['secret']}"})
                matter = own_matter(me)
                prop = ak.post("/api/mcp", json={"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
                    "name": "propose_note", "arguments": {"matter": matter, "summary": "E2E note", "payload": {"text": f"E2E check {tag}"}}}}).json()
                res = prop.get("result", {})
                if check("the agent proposes over MCP; nothing changes yet", res.get("isError") is False and res["structuredContent"]["status"] == "pending",
                         str(res)[:160]):
                    pid = res["structuredContent"]["proposal_id"]
                    view = me.get(f"/api/approvals/{pid}").json()
                    done = me.post(f"/api/approvals/{pid}/approve", json={"row_version": view["row_version"], "attest": True})
                    check("a person approves it and the note is made", done.status_code == 200 and done.json()["status"] == "applied",
                          f"{done.status_code} {done.json().get('status') if done.status_code == 200 else done.text[:100]}")
                    rec = me.get(f"/api/approvals/{pid}/provenance?format=html")
                    check("the supervision record is available", rec.status_code == 200 and "Supervision record" in rec.text)
            admin.patch(f"/api/agents/{agent.json()['agent_id']}", json={"status": "retired", "reason": "e2e check finished",
                                                                         "row_version": agent.json()["row_version"]})
        member = me.get("/api/auth/session").json().get("person", {}).get("member_id")
        kinds = {k["kind"]: k for k in me.get("/api/me/usage").json()["kinds"]}
        used, had = kinds["ai_requests"]["used"], admin.get(f"/api/people/{member}/limits").json()["own_limits"]["ai_requests"]
        lim = admin.put(f"/api/people/{member}/limits", json={"daily_ai_requests": used})
        capped = me.post("/api/answers", json={"query": "One more?"})
        check("a daily cap refuses the next AI request with a clear message", lim.status_code == 200 and capped.status_code == 429
              and "limit" in capped.text, f"{capped.status_code}")
        back = admin.put(f"/api/people/{member}/limits", json={"daily_ai_requests": had})
        check("the person's own limit is put back", back.status_code == 200 and back.json()["own_limits"]["ai_requests"] == had, str(had))

    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
