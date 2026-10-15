"""Make the data a firm demo walks through (plan 24, T7), through the API as the right people.

Everything goes through the running server, so numbers, versions, walls, follows and the audit trail are real
and the rules are the product's own. Safe to run again: each step looks for what it made last time first.

    python scripts/seed_demo_story.py                      # against http://127.0.0.1:8000
    python scripts/seed_demo_story.py --base http://127.0.0.1:8030

Needs the server to trust ``X-Member-Id`` (``AUTH_ENABLED=false``), as in development and the demo build.

The story, on Acme Technologies — Series B Financing (00901-0001):
- Test leftovers ("… (test copy).docx") go to Trash; they can be restored from Admin → Trash.
- Helena Voss (lead) follows the matter and the Share Purchase Agreement, then the others act, so her Updates fill.
- A conversation with the seller's counsel is filed, with the marked-up agreement filed beside it as its own document,
  and an internal note from Priya Menon with the open disclosure items.
- Priya checks the Share Purchase Agreement out for three days (the padlock on the matter's Documents tab).
- A matter note, and a read-only link to the Disclosure Schedule for the seller's counsel.
- A new client, Northbridge Growth Fund II (the buyer), with a fund-formation matter led by Arjun Nair, and an
  opposing-team wall between Acme and Northbridge: Arjun no longer sees the Acme matter anywhere.
- A follow-on Acme matter left Pending, waiting for its conflict check (the intake step of the demo).
"""
from __future__ import annotations

import argparse
import io
import sys
import time
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from datetime import datetime, timezone

import httpx

LEAD = "MEM-00001"       # Helena Voss, partner, leads the Acme matter
ASSOCIATE = "MEM-00005"  # Priya Menon, on the Acme team
WALLED = "MEM-00016"     # Arjun Nair, will lead the Northbridge matter
RISK = "MEM-00011"       # Clara Dufour: administrator and Risk
ACME = "MTR-2026-00901"
ACME_CLIENT = "CLI-00901"
BUYER = "Northbridge Growth Fund II"
WALL_NAME = "Acme / Northbridge — Series B"
PENDING_TITLE = "Acme Technologies — ESOP pool expansion"
NOTE_TEXT = "Closing is targeted for 31 October. FC-TRS to be filed with the AD bank within 60 days of the consideration arriving."
SELLER_COUNSEL = ("Rohan Mehta", "rohan.mehta@kesarlegal.in")


class Api:
    def __init__(self, base: str):
        self.http = httpx.Client(base_url=base.rstrip("/"), timeout=120)

    def call(self, who: str, method: str, path: str, ok=(200, 201, 202, 204), **kw):
        r = self.http.request(method, path, headers={"X-Member-Id": who}, **kw)
        if r.status_code not in ok:
            raise SystemExit(f"{method} {path} as {who} → {r.status_code}: {r.text[:400]}")
        return r.json() if r.content and r.headers.get("content-type", "").startswith("application/json") else None


def say(msg: str) -> None:
    print(f"· {msg}", flush=True)


# ── helpers ──────────────────────────────────────────────────────────────────

def docx_bytes(title: str, paragraphs: list[str]) -> bytes:
    from docx import Document

    d = Document()
    d.add_heading(title, level=1)
    for p in paragraphs:
        d.add_paragraph(p)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def matter_docs(api: Api, who: str, matter_id: str) -> list[dict]:
    return api.call(who, "GET", f"/api/documents?matter_id={matter_id}&limit=200")["items"]


def upload(api: Api, who: str, matter_id: str, name: str, mime: str, data: bytes) -> str | None:
    """File one file into a matter through the ordinary upload path; return its document id once indexed."""
    batch = api.call(who, "POST", "/api/uploads/batches", data={"matter_id": matter_id}, files={"files": (name, data, mime)})
    batch_id = batch.get("batch_id") or batch.get("batch", {}).get("batch_id")
    api.call(who, "POST", f"/api/uploads/batches/{batch_id}/run")
    for _ in range(90):
        files = api.call(who, "GET", f"/api/uploads/batches/{batch_id}")["batch"]["files"]
        row = files[0] if files else {}
        if row.get("status") in ("indexed", "duplicate", "failed", "rejected", "skipped"):
            if row.get("status") != "indexed":
                say(f"  {name}: {row.get('status')} {row.get('error') or row.get('reason') or ''}".rstrip())
            return row.get("document_id")
        time.sleep(1)
    say(f"  {name}: still processing after 90 s")
    return None


def email(subject: str, sender: tuple[str, str], to: list[tuple[str, str]], when: datetime, body: str,
          msg_id: str, reply_to: str | None = None, attachment: tuple[str, bytes] | None = None) -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = f"{sender[0]} <{sender[1]}>"
    m["To"] = ", ".join(f"{n} <{a}>" for n, a in to)
    m["Date"] = format_datetime(when)
    m["Message-ID"] = msg_id
    if reply_to:
        m["In-Reply-To"] = reply_to
        m["References"] = reply_to
    m.set_content(body)
    if attachment:
        m.add_attachment(attachment[1], maintype="application",
                         subtype="vnd.openxmlformats-officedocument.wordprocessingml.document", filename=attachment[0])
    return bytes(m)


# ── the story ────────────────────────────────────────────────────────────────

def trash_leftovers(api: Api) -> None:
    for d in matter_docs(api, LEAD, ACME):
        if "(test copy)" in d["title"]:
            api.call(LEAD, "POST", f"/api/documents/{d['document_id']}/archive", json={"reason": "Test copy left by an automated test"})
            say(f"trashed {d['title']} (No. {d.get('doc_number')})")


def follow(api: Api) -> None:
    api.call(LEAD, "PUT", f"/api/me/follows/matter/{ACME}")
    spa = next((d for d in matter_docs(api, LEAD, ACME) if d["title"].startswith("Share Purchase Agreement")), None)
    if spa:
        api.call(LEAD, "PUT", f"/api/me/follows/document/{spa['document_id']}")
    say("Helena follows the Acme matter and the Share Purchase Agreement")


def file_email(api: Api) -> None:
    helena = ("Helena Voss", "helena.voss@harbourchambers.int")
    priya = ("Priya Menon", "priya.menon@harbourchambers.int")
    first_id = "<spa-seller-comments-0901@kesarlegal.in>"
    markup = docx_bytes(
        "Share Purchase Agreement — seller's comments (12 October 2026)",
        [
            "Clause 7.2 (Indemnity cap): seller proposes the cap at 25% of the purchase consideration, not 100%.",
            "Clause 7.5 (Time limit for claims): 12 months from Closing for general warranties; 36 months for tax.",
            "Clause 9.1 (Conditions precedent): add receipt of the FC-TRS acknowledgement from the authorised dealer bank.",
            "Schedule 3 (Disclosure): seller to disclose the pending GST demand of INR 18.4 lakh against the Company.",
        ],
    )
    messages = [
        (ASSOCIATE, "SPA - seller's comments.eml", email(
            "Acme Series B — SPA: seller's comments", SELLER_COUNSEL, [helena, priya],
            datetime(2026, 10, 12, 9, 40, tzinfo=timezone.utc),
            "Helena,\n\nPlease find attached our client's comments on the Share Purchase Agreement. The main points are the "
            "indemnity cap (7.2) and the claims period (7.5). We can make ourselves available for a call on Wednesday.\n\n"
            "Regards,\nRohan Mehta\nKesar Legal, counsel for Horizon Seed Partners LLP",
            first_id, attachment=("SPA - Horizon Seed comments 12 Oct.docx", markup))),
        (LEAD, "Re SPA - seller's comments.eml", email(
            "Re: Acme Series B — SPA: seller's comments", helena, [SELLER_COUNSEL],
            datetime(2026, 10, 13, 6, 15, tzinfo=timezone.utc),
            "Rohan,\n\nThank you. Our client cannot accept a 25% cap; we can discuss 60% with a separate tax indemnity "
            "uncapped for 36 months. Wednesday at 15:00 IST works for us.\n\nBest regards,\nHelena Voss",
            "<re-spa-seller-comments-0901@harbourchambers.int>", reply_to=first_id)),
        (ASSOCIATE, "Disclosure schedule - open items.eml", email(
            "Acme Series B — disclosure schedule: open items", priya, [helena],
            datetime(2026, 10, 14, 11, 5, tzinfo=timezone.utc),
            "Helena,\n\nThree items are still open on the disclosure schedule: the GST demand (INR 18.4 lakh), the lease "
            "renewal for the Whitefield office, and the ESOP grants made after the Series A. I have asked the Company for "
            "the documents and will update the schedule by Friday.\n\nPriya",
            "<disclosure-open-items-0901@harbourchambers.int>")),
    ]
    for who, name, data in messages:
        doc = upload(api, who, ACME, name, "message/rfc822", data)
        say(f"filed {name}" + (f" → {doc}" if doc else ""))


def check_out(api: Api) -> None:
    spa = next((d for d in matter_docs(api, ASSOCIATE, ACME) if d["title"].startswith("Share Purchase Agreement")), None)
    if not spa:
        return say("no Share Purchase Agreement on the matter; skipped the check-out")
    state = api.call(ASSOCIATE, "GET", f"/api/editor/documents/{spa['document_id']}/checkout")
    if state and (state.get("checked_out") or state.get("checkout")):
        return say("the Share Purchase Agreement is already checked out")
    api.call(ASSOCIATE, "POST", f"/api/editor/documents/{spa['document_id']}/checkout",
             json={"note": "Marking up 7.2 and 7.5 after the seller's comments", "days": 3})
    say("Priya checked out the Share Purchase Agreement for 3 days")


def note_and_share(api: Api) -> None:
    notes = api.call(LEAD, "GET", f"/api/matters/{ACME}/notes")
    items = notes.get("items", notes) if isinstance(notes, dict) else notes
    if not any(n.get("text") == NOTE_TEXT for n in items or []):
        api.call(LEAD, "POST", f"/api/matters/{ACME}/notes", json={"text": NOTE_TEXT, "pinned": True})
        say("matter note added")
    sched = next((d for d in matter_docs(api, LEAD, ACME) if d["title"].startswith("Disclosure Schedule")), None)
    if not sched:
        return
    links = api.call(LEAD, "GET", f"/api/sharing/documents/{sched['document_id']}/links")
    live = [l for l in (links.get("items", []) if isinstance(links, dict) else links) if not l.get("withdrawn_at") and not l.get("expired")]
    if not live:
        api.call(LEAD, "POST", "/api/sharing/links", json={
            "document_ids": [sched["document_id"]], "days": 14, "allow_download": False,
            "recipient": f"{SELLER_COUNSEL[0]}, Kesar Legal (seller's counsel)",
            "note": "Disclosure Schedule as it stands, for your client's review. Read only.",
            "title": "Acme Series B — Disclosure Schedule"})
        say("read-only link to the Disclosure Schedule made for the seller's counsel (14 days)")


def buyer_and_wall(api: Api) -> None:
    clients = api.call(RISK, "GET", "/api/clients", params={"q": BUYER, "limit": 20})
    client = next((c for c in clients.get("items", []) if c["name"] == BUYER), None)
    if not client:
        check = api.call(RISK, "POST", "/api/conflicts/check", json={"names": [BUYER], "purpose": "New client: fund formation"})
        check_id = check.get("check_id") or check.get("id")
        decision = api.call(RISK, "GET", f"/api/conflicts/{check_id}")
        if decision.get("decision") not in ("clear", "waived"):
            api.call(RISK, "POST", f"/api/conflicts/{check_id}/decision", json={
                "decision": "waived",
                "notes": "Buyer in the Acme Series B deal. Unrelated fund-formation work; both clients consent. Opposing-team wall required."})
        client = api.call(RISK, "POST", "/api/clients", json={
            "name": BUYER, "check_id": check_id, "industry": "Private equity", "headquarters": "Mumbai",
            "confirm_not_duplicate": True})
        client = client.get("client", client)
        say(f"client {BUYER} opened (conflict check waived by Risk with a reason)")
    client_id = client["client_id"]

    title = f"{BUYER} — fund formation"
    # Looked up as its lead: Risk manages access to a team matter but does not see it in lists.
    found = api.call(WALLED, "GET", "/api/matters", params={"q": BUYER, "limit": 50})
    matter = next((m for m in found.get("items", []) if m["title"] == title), None)
    if not matter:
        check = api.call(RISK, "POST", "/api/conflicts/check", json={"names": [BUYER], "purpose": title})
        check_id = check.get("check_id") or check.get("id")
        if api.call(RISK, "GET", f"/api/conflicts/{check_id}").get("decision") not in ("clear", "waived"):
            api.call(RISK, "POST", f"/api/conflicts/{check_id}/decision", json={"decision": "waived", "notes": "Same client; wall in place."})
        made = api.call(RISK, "POST", "/api/matters", json={
            "title": title, "client_id": client_id, "practice_area": "Corporate", "jurisdiction": "India",
            "lead_member_id": WALLED, "conflict_check_id": check_id, "access_mode": "team",
            "team": [{"member_id": "MEM-00009", "role": "Associate"}],
            "facts": ["Category II AIF to be registered with SEBI; first close targeted for Q1 2027."]})
        matter = made.get("matter", made)
        say(f"matter {matter.get('matter_number') or matter['matter_id']} opened for {BUYER}, led by Arjun Nair")

    walls = api.call(RISK, "GET", "/api/access/opposing-walls")
    if not any(w.get("name") == WALL_NAME for w in walls.get("items", [])):
        body = {"name": WALL_NAME, "reason": "The firm acts for the Company and, separately, for the buyer's fund.",
                "label_a": "Acme team", "label_b": "Northbridge team",
                "side_a": [{"scope": "client", "id": ACME_CLIENT}], "side_b": [{"scope": "client", "id": client_id}]}
        preview = api.call(RISK, "POST", "/api/access/opposing-walls/preview", json=body)
        both = preview.get("both") or preview.get("on_both") or []
        if both:
            body["keep"] = {p["member_id"]: "a" for p in both}
        api.call(RISK, "POST", "/api/access/opposing-walls", json=body)
        say("opposing-team wall up: Acme team | Northbridge team")
    seen = api.http.get(f"/api/matters/{ACME}", headers={"X-Member-Id": WALLED}).status_code
    say(f"Arjun Nair opening the Acme matter now gets {seen} (404 means the wall holds)")


def pending_matter(api: Api) -> None:
    found = api.call(LEAD, "GET", "/api/matters", params={"q": "ESOP", "limit": 50})
    if any(m["title"] == PENDING_TITLE for m in found.get("items", [])):
        return say("pending ESOP matter already there")
    made = api.call(LEAD, "POST", "/api/matters", json={
        "title": PENDING_TITLE, "client_id": ACME_CLIENT, "practice_area": "Corporate", "jurisdiction": "India",
        "lead_member_id": LEAD, "team": [{"member_id": ASSOCIATE, "role": "Associate"}],
        "facts": ["Increase of the ESOP pool from 8% to 12% before the Series B closing."]})
    m = made.get("matter", made)
    say(f"matter {m.get('matter_number') or m['matter_id']} created: {m.get('status', 'Pending')} until its conflict check clears")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    api = Api(args.base)
    try:
        api.call(LEAD, "GET", f"/api/matters/{ACME}")
    except SystemExit as e:
        sys.exit(f"Cannot read the Acme matter as Helena Voss: {e}")
    trash_leftovers(api)
    follow(api)
    file_email(api)
    check_out(api)
    note_and_share(api)
    buyer_and_wall(api)
    pending_matter(api)
    print("done")


if __name__ == "__main__":
    main()
