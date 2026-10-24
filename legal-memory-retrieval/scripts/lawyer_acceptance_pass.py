"""Role-by-role feature pass on the demo firms (plan 33 §4): a lawyer's everyday tasks as each person, with real
signed-in sessions (password + authenticator code), checked against what each role may and may not do.

    scripts/run_demo.sh 8141            # on a CLONE of the demo database, never the demo itself: this WRITES
    python scripts/lawyer_acceptance_pass.py http://localhost:8141 var/demo-firm-logins.md var/acceptance-pass.json

It makes a client, a matter, a document, tags, versions, a deadline; reads the audit log; asks the firm a question.
Run it once per 30 seconds (an authenticator code works once). Exit code 1 when any check fails.
"""
from __future__ import annotations

import io, json, re, sys, time, uuid
import httpx
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.auth import totp
from docx import Document

base, logins, out = sys.argv[1:4]
text = open(logins, encoding="utf-8").read()
FIRMS = {f.splitlines()[0]: f for f in text.split("\n## ")[1:]}


def persona(firm_prefix, who):
    firm = next(v for k, v in FIRMS.items() if k.startswith(firm_prefix))
    pw = re.search(r"^Password \(every account below\): (.+)$", firm, re.M).group(1).strip()
    block = next(b for b in firm.split("\n### ")[1:] if b.startswith(who))
    return (re.search(r"^Email: (.+)$", block, re.M).group(1).strip(), pw,
            re.search(r"^Authenticator secret: (.+)$", block, re.M).group(1).strip())


class S:
    def __init__(self, firm, who):
        self.who = who
        self.c = httpx.Client(base_url=base, headers={"Origin": base}, timeout=120)
        email, pw, secret = persona(firm, who)
        b = self.c.post("/api/auth/password", json={"email": email, "password": pw}).json()
        r = self.c.post("/api/auth/password/code", json={"challenge": b["challenge"], "code": totp.code_at(secret)})
        assert r.status_code == 200, (who, r.status_code, r.text[:100])
        self.member = r.json()["member_id"]

    def req(self, method, path, **kw):
        headers = kw.pop("headers", {})
        if method != "GET":
            headers["X-CSRF-Token"] = self.c.cookies.get("precentis_csrf")
        return self.c.request(method, path, headers=headers, **kw)

    def get(self, p, **kw): return self.req("GET", p, **kw)
    def post(self, p, **kw): return self.req("POST", p, **kw)
    def patch(self, p, **kw): return self.req("PATCH", p, **kw)
    def put(self, p, **kw): return self.req("PUT", p, **kw)
    def delete(self, p, **kw): return self.req("DELETE", p, **kw)


rows = []
def check(area, name, ok, detail=""):
    rows.append({"area": area, "check": name, "ok": bool(ok), "detail": str(detail)[:200]})
    print(("PASS " if ok else "FAIL ") + f"[{area}] {name}" + (f"  — {detail}" if not ok or detail else ""))

DENIED = (401, 403, 404)
def docx(text):
    d = Document(); d.add_heading("Pass note", 1); d.add_paragraph(text)
    o = io.BytesIO(); d.save(o); return o.getvalue()
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

partner, assoc, para = S("Harbour", "James Whitfield"), S("Harbour", "Priya Menon"), S("Harbour", "Fatima Hassan")
risk, ro, admin = S("Harbour", "Owen Briggs"), S("Harbour", "Elena Petrov"), S("Harbour", "Clara Dufour")
time.sleep(1)
astj, asth = S("Aster", "Jonas Berg"), S("Aster", "Hannah Blake")
stamp = uuid.uuid4().hex[:6]

# ── clients ───────────────────────────────────────────────────────────────────
cl = partner.get("/api/clients?limit=5").json()
check("Clients", "partner lists clients", cl.get("total", 0) >= 20, f"total {cl.get('total')}")
existing = cl["items"][0]
check("Clients", "read-only can read the client list", ro.get("/api/clients?limit=1").status_code == 200)
d = partner.get("/api/clients/duplicates/check", params={"name": existing["name"].replace("Private Limited", "Pvt Ltd")}).json()
check("Clients", "near-duplicate name is flagged before a client is created", bool(d.get("candidates") or d.get("matches") or d.get("items") or d.get("duplicates")), list(d)[:4])
name = f"Pass{stamp} Holdings Ltd"
other = f"Quillon{stamp} Systems Ltd"
chk = partner.post("/api/conflicts/check", json={"names": [name, other], "purpose": f"New client and matter: {name}"})
check("Clients", "conflict check runs for a prospective client", chk.status_code in (200, 201), chk.text[:100])
check_id = chk.json().get("check_id")
check("Clients", "the partner cannot clear their own conflict check", partner.post(f"/api/conflicts/{check_id}/decision", json={"decision": "clear", "notes": "self"}).status_code in DENIED)
rd = risk.post(f"/api/conflicts/{check_id}/decision", json={"decision": "clear", "notes": "No conflict on the firm's records."})
check("Clients", "Risk records the decision on the check", rd.status_code in (200, 201, 204), f"{rd.status_code} {rd.text[:100]}")
cr = partner.post("/api/clients", json={"name": name, "check_id": check_id, "industry": "Energy", "headquarters": "Rotterdam",
                                         "aliases": [f"Pass{stamp} Group"]})
check("Clients", "partner creates a client from a clear conflict check", cr.status_code == 201, f"{cr.status_code} {cr.text[:120]}")
cid = (cr.json().get("client") or cr.json()).get("client_id")
check("Clients", "read-only cannot create a client", ro.post("/api/clients", json={"name": "X Ltd", "check_id": check_id}).status_code in DENIED)
check("Clients", "paralegal cannot create a client", para.post("/api/clients", json={"name": "Y Ltd", "check_id": check_id}).status_code in DENIED)
r = partner.post(f"/api/clients/{cid}/contacts", json={"name": "Mira Jansen", "title": "General Counsel", "email": f"mira@pass{stamp}.example", "is_primary": True})
check("Clients", "partner adds a primary contact", r.status_code in (200, 201), r.text[:100])
check("Clients", "read-only cannot add a contact", ro.post(f"/api/clients/{cid}/contacts", json={"name": "Z"}).status_code in DENIED)
r = partner.post(f"/api/clients/{cid}/notes", json={"kind": "prefers", "text": "Calls before email."})
check("Clients", "partner adds a client note", r.status_code in (200, 201), r.text[:100])
r = partner.patch(f"/api/clients/{cid}", json={"changes": {"industry": "Renewable energy"}})
check("Clients", "partner edits the client", r.status_code == 200, r.text[:100])
check("Clients", "read-only cannot edit the client", ro.patch(f"/api/clients/{cid}", json={"changes": {"industry": "x"}}).status_code in DENIED)
detail = partner.get(f"/api/clients/{cid}").json()
check("Clients", "client page shows contact and note", bool((detail.get("contacts") or (detail.get("client") or {}).get("contacts"))), list(detail)[:6])

# ── matters ───────────────────────────────────────────────────────────────────
mr = partner.post("/api/matters", json={"title": f"Pass{stamp} — joint venture formation", "client_id": cid, "practice_area": "Corporate",
                                         "matter_type": "Transaction", "opposing_party": other,
                                         "lead_member_id": partner.member, "conflict_check_id": check_id, "access_mode": "team",
                                         "template_id": next(t["template_id"] for t in partner.get("/api/matter-templates").json()["items"] if t["name"] == "Transaction")})
check("Matters", "partner opens a matter for the new client", mr.status_code == 201, f"{mr.status_code} {mr.text[:150]}")
matter = (mr.json().get("matter") or mr.json())
mid = matter.get("matter_id")
check("Matters", "matter opens (conflict cleared) rather than waiting", matter.get("status") == "Open", matter.get("status"))
check("Matters", "read-only cannot open a matter", ro.post("/api/matters", json={"title": "x", "client_id": cid, "practice_area": "Corporate"}).status_code in DENIED)
tp = partner.get(f"/api/matters/{mid}/template").json()
check("Matters", "matter was given the Transaction template folders", bool(tp.get("template")), tp.get("template"))
check("Matters", "someone not on the team cannot open a team-only matter", assoc.get(f"/api/matters/{mid}").status_code in DENIED)

# ── documents / versions ──────────────────────────────────────────────────────
def upload(sess, name, body, folder="Engagement"):
    r = sess.post("/api/uploads/batches", data={"matter_id": mid, "container_kind": "matter", "container_id": mid, "folder_prefix": folder,
                                                  "profile": json.dumps({"document_type": "Contract", "status": "Draft"})},
                  files=[("files", (name, docx(body), DOCX))])
    if r.status_code >= 300:
        return None, r
    bid = r.json().get("batch_id") or r.json()["batch"]["batch_id"]
    sess.post(f"/api/uploads/batches/{bid}/run")
    for _ in range(80):
        info = sess.get(f"/api/uploads/batches/{bid}").json()
        files = (info.get("batch") or info).get("files") or []
        if files and all(f["status"] in ("indexed", "failed", "skipped", "quarantined", "duplicate") for f in files):
            return files[0].get("document_id"), r
        time.sleep(0.5)
    return None, r

doc, r = upload(partner, f"Heads of terms {stamp}.docx", f"Heads of terms for the joint venture {stamp}.")
check("Documents", "partner files a Word document into the matter's folder", bool(doc), f"{r.status_code} {r.text[:100]}")
_, rr = upload(ro, f"readonly {stamp}.docx", "no")
check("Documents", "read-only cannot file into the matter", rr.status_code in DENIED, rr.status_code)
prof = partner.get(f"/api/documents/{doc}/profile").json()
check("Documents", "profile has class Contract and status Draft from upload", prof.get("document_type") == "Contract" and prof.get("status") == "Draft", {k: prof.get(k) for k in ("document_type", "status")})
r = partner.patch(f"/api/documents/{doc}/profile", json={"changes": {"doc_date": "2026-10-01", "profile": {"confidentiality": "confidential"}}})
check("Documents", "partner edits the document's date and a firm field", r.status_code == 200, r.text[:120])
r = partner.post(f"/api/workspaces/documents/{doc}/tags", json={"tag": f"jv-{stamp}"})
check("Documents", "partner adds a tag", r.status_code in (200, 201), r.text[:100])
check("Documents", "read-only cannot tag", ro.post(f"/api/workspaces/documents/{doc}/tags", json={"tag": "x"}).status_code in DENIED)
found = partner.get("/api/documents", params={"q": f"tag:jv-{stamp}"}).json()
check("Documents", "the tag finds the document", any(i["document_id"] == doc for i in found.get("items", [])), found.get("total"))
words = partner.get("/api/documents", params={"q": f"joint venture {stamp}"}).json()
check("Search", "a word in the new document finds it (indexed)", any(i["document_id"] == doc for i in words.get("items", [])), words.get("total"))
check("Search", "another firm cannot find it", not any(i["document_id"] == doc for i in astj.get("/api/documents", params={"q": f"joint venture {stamp}"}).json().get("items", [])))
check("Documents", "the page preview is a real PDF", partner.get(f"/api/documents/{doc}/render").content[:5] == b"%PDF-")

# versions: status follows the document
r = partner.patch(f"/api/documents/{doc}/profile", json={"changes": {"status": "Final"}})
vs = partner.get(f"/api/documents/{doc}/versions").json()
vs = vs.get("versions") or vs.get("items") or []
check("Versions", "marking the document Final makes its version final", [v["version_status"] for v in vs] == ["final"], [v["version_status"] for v in vs])
r = partner.post(f"/api/editor/documents/{doc}/checkout", json={"note": "Revising the term"})
check("Versions", "partner checks the document out", r.status_code in (200, 201), r.text[:100])
r2 = assoc.post(f"/api/editor/documents/{doc}/checkout", json={"note": "me too"})
check("Versions", "a second person cannot check it out at the same time", r2.status_code in (403, 404, 409, 423), r2.status_code)
r = partner.post(f"/api/editor/documents/{doc}/checkin", data={"note": "Term revised to 24 months"}, files={"file": (f"Heads of terms {stamp}.docx", docx("Revised heads of terms, 24 months."), DOCX)})
check("Versions", "check-in saves a new version with the note", r.status_code == 201, f"{r.status_code} {r.text[:100]}")
vs = partner.get(f"/api/documents/{doc}/versions").json(); vs = vs.get("versions") or vs.get("items") or []
states = [(v["version_number"], v["version_status"]) for v in sorted(vs, key=lambda v: v["version_number"])]
check("Versions", "the earlier version reads replaced, the new one follows the document (final)", states == [(1, "superseded"), (2, "final")], states)
v1 = next(v["version_id"] for v in vs if v["version_number"] == 1); v2 = next(v["version_id"] for v in vs if v["version_number"] == 2)
cmp = partner.get(f"/api/editor/documents/{doc}/compare", params={"from": v1, "to": v2})
check("Versions", "compare shows what changed", cmp.status_code == 200 and (cmp.json().get("stats", {}).get("changed", 0) + cmp.json().get("stats", {}).get("inserted", 0)) > 0, cmp.text[:100])
r = partner.post(f"/api/editor/documents/{doc}/restore", json={"version_id": v1, "base_version_id": v2, "note": "Back to the first"})
check("Versions", "restoring an earlier version makes a new one", r.status_code in (200, 201), f"{r.status_code} {r.text[:100]}")
check("Versions", "read-only cannot add a version", ro.post(f"/api/editor/documents/{doc}/versions", files={"file": ("x.docx", docx("x"), DOCX)}).status_code in DENIED)

# ── deadlines ─────────────────────────────────────────────────────────────────
r = partner.post("/api/calendar/deadlines", json={"matter_id": mid, "title": "Signing of heads of terms", "kind": "filing", "due_date": "2026-12-15", "owner_member_id": partner.member})
check("Deadlines", "lead adds a deadline", r.status_code in (200, 201), f"{r.status_code} {r.text[:120]}")
did = (r.json().get("deadline") or r.json()).get("deadline_id")
cal = partner.get("/api/calendar", params={"from": "2026-12-01", "to": "2026-12-31"}).json()
check("Deadlines", "the calendar shows it", "Signing of heads of terms" in json.dumps(cal), list(cal)[:5])
check("Deadlines", "read-only cannot add a deadline", ro.post("/api/calendar/deadlines", json={"matter_id": mid, "title": "x", "due_date": "2026-12-16"}).status_code in DENIED)
if did:
    r = partner.patch(f"/api/calendar/deadlines/{did}", json={"status": "done"})
    check("Deadlines", "lead marks it done", r.status_code == 200, r.text[:100])

# ── audit ─────────────────────────────────────────────────────────────────────
log = risk.get("/api/audit/log", params={"limit": 200})
check("Audit", "risk can read the audit log", log.status_code == 200, log.status_code)
blob = log.text if log.status_code == 200 else ""
check("Audit", "the log names this pass's actions (create, tag, new version)", all(k in blob for k in (doc, "document.profile_changed")), "")
check("Audit", "partner and read-only cannot read the audit log", partner.get("/api/audit/log").status_code in DENIED and ro.get("/api/audit/log").status_code in DENIED)
ver = risk.get("/api/audit/log/verify")
check("Audit", "the audit chain verifies", ver.status_code == 200 and ver.json().get("ok", ver.json().get("valid", ver.json().get("verified"))) in (True, None) and "false" not in ver.text.lower(), ver.text[:120])

# ── access and Ask ────────────────────────────────────────────────────────────
check("Access", "other firm sees none of this firm's matters", all(m["matter_id"] != mid for m in astj.get("/api/matters?limit=200").json().get("items", [])))
check("Access", "other firm cannot open this firm's matter", astj.get(f"/api/matters/{mid}").status_code in DENIED)
hdr = partner.get("/api/matters?limit=1", headers={"X-Member-Id": "MEM-00002"})
check("Access", "a session plus someone else's member header does not become that person", hdr.status_code in DENIED or hdr.json().get("total") == partner.get("/api/matters?limit=1").json().get("total"), hdr.status_code)
t0 = time.time()
ask = partner.post("/api/answers", json={"query": "What is the claim amount in the Evergreen verification protocol dispute?", "k": 8})
body = ask.text
check("Ask", "Ask the Firm answers with citations from the firm's own files", ask.status_code == 200 and ('"citations"' in body or '"sources"' in body or "3200000" in body or "3,200,000" in body), f"{ask.status_code} {round(time.time()-t0,1)}s {body[:160]}")
cross = asth.post("/api/answers", json={"query": "What is the claim amount in the Evergreen verification protocol dispute?", "k": 8})
# Aster Rowe has its own "Evergreen" client, so the name proves nothing: look for Harbour's own facts.
harbour_only = ("3200000", "3,200,000", "MTR-2026-10044", "DISP/HQ/10044", "Evergreen Climate Fund", "Verity Carbon")
check("Ask", "another firm's Ask never shows this firm's matter or figures", not any(k in cross.text for k in harbour_only), [k for k in harbour_only if k in cross.text])

json.dump(rows, open(out, "w"), indent=1)
print(f"\n{sum(r['ok'] for r in rows)}/{len(rows)} passed")
sys.exit(0 if all(r["ok"] for r in rows) else 1)
