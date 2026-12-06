"""MatterOps routes (plan 48), mounted at /api/ops; intake webhooks at /api/ops-hooks.

Services live in ``app/ops``; every write emits a domain event, so other screens update live through /api/events/stream.
"""
from __future__ import annotations

import hmac
import json
import re
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import PlainTextResponse, StreamingResponse

from app.auth.deps import resolve_member
from app.config import settings
from app.db.connection import connect
from app.firm import FirmError
from app.ops import assistant, billing, codes, dashboard, intake, invoices, payments, readiness, time as time_svc
from app.ops import openui

router = APIRouter(tags=["matter ops"])
hooks_router = APIRouter(tags=["matter ops intake hooks"])


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except FirmError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail=jsonable_encoder({"message": exc.detail, **exc.extra})) from exc


def _ui(text_fn, *args) -> StreamingResponse:
    """An OpenUI Lang program streamed line by line (root first) as server-sent events."""
    with connect() as conn:
        try:
            program = text_fn(conn, *args)
        except FirmError as exc:
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail}) from exc

    def gen():
        for line in program.splitlines(keepends=True):
            yield f"event: delta\ndata: {json.dumps({'text': line if line.endswith(chr(10)) else line + chr(10)})}\n\n"
        yield f"event: done\ndata: {json.dumps({'method': 'server'})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/health")
def health() -> dict:
    return {"service": "ops", "status": "ok"}


# ── codes and clients ───────────────────────────────────────────────────────

@router.get("/codes/preview")
def code_preview(practice_area: str = Query(..., max_length=100), client_id: str | None = None, office: str | None = None,
                 member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(lambda c: codes.preview(c, client_id=client_id, practice=practice_area, office=office))


_GENERIC = {"capital", "holdings", "holding", "limited", "private", "group", "partners", "global", "india", "indian",
            "services", "solutions", "systems", "ventures", "international", "trust", "company", "corporation", "industries",
            "technologies", "enterprises", "investments", "associates", "legal", "bank", "fund", "management"}


@router.get("/conflicts/preview")
def conflict_preview(name: list[str] = Query(default=[], max_length=10), member_id: str | None = Depends(resolve_member)) -> dict:
    """Names searched against clients and other sides while a matter is being opened. Read-only: nothing is recorded
    and nothing is cleared; the recorded check runs when the matter is submitted (doc: AI never clears conflicts)."""
    from app.firm import clients as client_svc

    def go(c):
        client_svc._may_request(c, member_id)
        names = [n.strip() for n in name if n and n.strip()][:10]
        hits = [h for n in names for h in client_svc._search(c, n)]
        # A related entity rarely has the same full name ("Brightpath Capital" / "Brightpath Holdings"): also search
        # each distinctive word, and show those as weaker "shares a name" matches for the conflict team to judge.
        seen = {(h["kind"], h.get("client_id") or h.get("matter_id")) for h in hits}
        for n in names:
            for word in {w for w in re.findall(r"[A-Za-z][A-Za-z&]{4,}", n) if w.lower() not in _GENERIC}:
                for h in client_svc._search(c, word):
                    key = (h["kind"], h.get("client_id") or h.get("matter_id"))
                    if key not in seen:
                        seen.add(key)
                        hits.append({**h, "query": n, "shared_word": word, "score": min(h["score"], 0.5)})
        return {"names": names, "hits": hits[:30]}
    return _run(go)


@router.get("/clients/match")
def client_match(q: str = Query(..., min_length=2, max_length=200), member_id: str | None = Depends(resolve_member)) -> dict:
    def go(c):
        items = intake.client_matches(c, q)
        best = intake.best_match(q, items)
        return {"items": items, "card": intake.client_card(c, member_id, best["client_id"]) if best else None}
    return _run(go)


@router.get("/clients/{client_id}/card")
def client_card(client_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(intake.client_card, member_id, client_id)


@router.get("/clients/{client_id}/kyc")
def get_kyc(client_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(readiness.kyc, member_id, client_id)


@router.put("/clients/{client_id}/kyc")
def put_kyc(client_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(readiness.set_kyc, member_id, client_id, body)


@router.get("/clients/{client_id}/payments")
def client_payments(client_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(payments.client_behaviour, member_id, client_id)


@router.patch("/clients/{client_id}/billing-contact")
def client_billing_contact(client_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    def go(c):
        from app.ops import readiness as r

        if not r._may_kyc(c, member_id, client_id):
            raise FirmError(403, "You cannot change this client's billing contact")
        email = str(body.get("billing_email") or "").strip()[:300]
        if email and "@" not in email:
            raise FirmError(422, "billing_email: an email address")
        c.execute("UPDATE clients SET billing_email = %s, billing_contact = %s WHERE client_id = %s",
                  (email or None, str(body.get("billing_contact") or "").strip()[:200] or None, client_id))
        c.commit()
        return {"client_id": client_id, "billing_email": email, "billing_contact": body.get("billing_contact")}
    return _run(go)


# ── intake ──────────────────────────────────────────────────────────────────

def _require_ai():
    if not settings.feature_ops_ai:
        raise HTTPException(status_code=404, detail="Not found")


@router.post("/intake/quick-open", status_code=201)
def quick_open(body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(intake.wrap_quick_open, member_id, body)


@router.post("/intake/drafts", status_code=201)
def create_draft(body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    _require_ai()
    return _run(intake.create_draft, member_id, str(body.get("text") or ""), body.get("source") or "text")


@router.get("/intake/drafts")
def list_drafts(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(intake.list_drafts, member_id)}


@router.get("/intake/drafts/{draft_id}")
def get_draft(draft_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(intake.get_draft, member_id, draft_id)


@router.get("/intake/drafts/{draft_id}/ui")
def draft_ui(draft_id: str, member_id: str | None = Depends(resolve_member)) -> StreamingResponse:
    return _ui(lambda c: openui.draft_card(intake.get_draft(c, member_id, draft_id)))


@router.delete("/intake/drafts/{draft_id}", status_code=204)
def discard_draft(draft_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(intake.discard_draft, member_id, draft_id)


@router.post("/intake/drafts/{draft_id}/open", status_code=201)
def open_draft(draft_id: str, body: dict = Body(default={}), member_id: str | None = Depends(resolve_member)) -> dict:
    """Confirm & open: the draft's understood fields, with whatever the person corrected on the card."""
    def go(c):
        d = intake.get_draft(c, member_id, draft_id)
        if d["status"] != "draft":
            raise FirmError(409, "This draft was already opened or discarded")
        f = d["fields"]
        data: dict[str, Any] = {
            "title": f.get("matter_title"), "practice_area": f.get("practice_area"), "matter_type": f.get("matter_type"),
            "opposing_parties": f.get("opposing_parties") or [], "description": f.get("description"), "forum": f.get("forum"),
            "billing": f.get("billing") or {}, "key_dates": [k for k in (f.get("key_dates") or []) if k.get("date")],
            "lead_member_id": (d.get("lead") or {}).get("member_id"),
            "team": [{"member_id": t["member_id"], "role": "Associate"} for t in d.get("team") or []
                     if t["member_id"] != (d.get("lead") or {}).get("member_id")],
            "office": f.get("office") or None, "draft_id": draft_id,
        }
        if d.get("client_match"):
            data["client_id"] = d["client_match"]["client_id"]
        else:
            data["client_name"] = f.get("client_name")
        data.update({k: v for k, v in body.items() if v is not None})
        return intake.wrap_quick_open(c, member_id, data)
    return _run(go)


# ── time ────────────────────────────────────────────────────────────────────

@router.get("/time")
def my_time(start: str | None = None, end: str | None = None, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(time_svc.my_entries, member_id, start, end)


@router.post("/time", status_code=201)
def record_time(body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(time_svc.record, member_id, body)


@router.patch("/time/{entry_id}")
def update_time(entry_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(time_svc.update, member_id, entry_id, body.get("changes") or {}, body.get("row_version"))


@router.delete("/time/{entry_id}", status_code=204)
def delete_time(entry_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(time_svc.delete, member_id, entry_id)


@router.post("/time/timer/start", status_code=201)
def start_timer(body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(time_svc.start_timer, member_id, body)


@router.post("/time/timer/stop")
def stop_timer(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"entry": _run(time_svc.stop_timer, member_id)}


@router.get("/time/pickable")
def pickable(q: str | None = None, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(time_svc.pickable_matters, member_id, q)}


@router.get("/pending")
def list_pending(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(time_svc.visible_pending, member_id)}


@router.post("/pending", status_code=201)
def create_pending(body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(time_svc.create_pending, member_id, body)


@router.delete("/pending/{pending_id}", status_code=204)
def drop_pending(pending_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(time_svc.drop_pending, member_id, pending_id)


@router.post("/pending/{pending_id}/convert")
def convert_pending(pending_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(time_svc.convert, member_id, pending_id, str(body.get("matter_id") or ""))


# ── per matter ──────────────────────────────────────────────────────────────

@router.get("/matters/{matter_id}/pending-suggestions")
def pending_suggestions(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(time_svc.suggestions_for_matter, member_id, matter_id)}


@router.get("/matters/{matter_id}/time")
def matter_time(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(time_svc.matter_entries, member_id, matter_id)


@router.get("/matters/{matter_id}/billing")
def get_billing(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(billing.get_terms, member_id, matter_id)


@router.put("/matters/{matter_id}/billing")
def put_billing(matter_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(billing.set_terms, member_id, matter_id, body.get("terms") or body, body.get("row_version"))


@router.post("/matters/{matter_id}/milestones", status_code=201)
def add_milestone(matter_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(billing.add_milestone, member_id, matter_id, body)


@router.post("/matters/{matter_id}/milestones/{milestone_id}/reach")
def reach_milestone(matter_id: str, milestone_id: str, body: dict = Body(default={}), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(billing.reach_milestone, member_id, matter_id, milestone_id, bool(body.get("reached", True)))


@router.get("/matters/{matter_id}/expenses")
def list_expenses(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(billing.list_expenses, member_id, matter_id)}


@router.post("/matters/{matter_id}/expenses", status_code=201)
def add_expense(matter_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(billing.add_expense, member_id, matter_id, body)


@router.get("/matters/{matter_id}/economics")
def economics(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(billing.economics, member_id, matter_id)


@router.get("/matters/{matter_id}/readiness")
def matter_readiness(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(readiness.readiness, member_id, matter_id)


@router.get("/matters/{matter_id}/health")
def matter_health(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    def go(c):
        from app.ops import common

        if common.LEVELS.get(common.level(c, member_id, matter_id), 0) < 1:
            raise FirmError(404, "Matter not found or access denied")
        return dashboard.health(c, matter_id)
    return _run(go)


@router.get("/matters/{matter_id}/deadlines")
def list_deadlines(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(readiness.matter_deadlines, member_id, matter_id)}


@router.post("/matters/{matter_id}/deadlines", status_code=201)
def add_deadline(matter_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(readiness.add_deadline, member_id, matter_id, body)


@router.post("/deadlines/{deadline_id}/done")
def deadline_done(deadline_id: str, body: dict = Body(default={}), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(readiness.complete_deadline, member_id, deadline_id, bool(body.get("done", True)))


@router.post("/matters/{matter_id}/invoices", status_code=201)
def draft_invoice(matter_id: str, body: dict = Body(default={}), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(invoices.draft, member_id, matter_id, body)


# ── rates ───────────────────────────────────────────────────────────────────

@router.get("/rates")
def list_rates(matter_id: str | None = None, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(billing.list_rates, member_id, matter_id)}


@router.put("/rates")
def set_rate(body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(billing.set_rate, member_id, body)


@router.delete("/rates/{rate_id}", status_code=204)
def delete_rate(rate_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(billing.delete_rate, member_id, rate_id)


# ── invoices and payments ───────────────────────────────────────────────────

@router.get("/invoices")
def list_invoices(stage: str | None = None, matter_id: str | None = None, client_id: str | None = None, mine: bool = False,
                  member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(invoices.list_invoices, member_id, stage=stage, matter_id=matter_id, client_id=client_id, mine=mine)}


@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(invoices.view, member_id, invoice_id)


@router.get("/invoices/{invoice_id}/ui")
def invoice_ui(invoice_id: str, member_id: str | None = Depends(resolve_member)) -> StreamingResponse:
    return _ui(lambda c: openui.invoice_card(invoices.view(c, member_id, invoice_id)))


@router.patch("/invoices/{invoice_id}")
def update_invoice(invoice_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(invoices.update_header, member_id, invoice_id, body.get("changes") or {}, body.get("row_version"))


@router.post("/invoices/{invoice_id}/lines", status_code=201)
def add_line(invoice_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(invoices.add_line, member_id, invoice_id, body)


@router.patch("/invoices/{invoice_id}/lines/{line_id}")
def update_line(invoice_id: str, line_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(invoices.update_line, member_id, invoice_id, line_id, body)


@router.delete("/invoices/{invoice_id}/lines/{line_id}")
def remove_line(invoice_id: str, line_id: str, row_version: int | None = None, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(invoices.remove_line, member_id, invoice_id, line_id, row_version)


@router.post("/invoices/{invoice_id}/actions")
def invoice_action(invoice_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(invoices.transition, member_id, invoice_id, str(body.get("action") or ""), str(body.get("note") or ""),
                body.get("row_version"))


@router.post("/invoices/{invoice_id}/payments", status_code=201)
def record_payment(invoice_id: str, body: dict = Body(default={}), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(payments.record_payment, member_id, invoice_id, body)


@router.get("/receivables")
def receivables(mine: bool = False, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(payments.receivables, member_id, mine=mine)


@router.get("/receivables/ui")
def receivables_ui(mine: bool = False, member_id: str | None = Depends(resolve_member)) -> StreamingResponse:
    return _ui(lambda c: openui.receivables_card(payments.receivables(c, member_id, mine=mine)))


@router.get("/unbilled")
def unbilled(mine: bool = True, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(dashboard.unbilled, member_id, mine=mine)


# ── home, notifications, reminders ──────────────────────────────────────────

@router.get("/home")
def home(member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(dashboard.home, member_id)


@router.get("/notifications")
def notifications(unread: bool = False, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(dashboard.notifications, member_id, unread_only=unread)}


@router.post("/notifications/read")
def notifications_read(body: dict = Body(default={}), member_id: str | None = Depends(resolve_member)) -> dict:
    return {"marked": _run(dashboard.mark_read, member_id, body.get("ids"))}


@router.get("/reminders/rules")
def reminder_rules(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(payments.list_rules)}


@router.put("/reminders/rules")
def put_reminder_rule(body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(payments.set_rule, member_id, body)


@router.post("/reminders/run")
def run_reminders(member_id: str | None = Depends(resolve_member)) -> dict:
    def go(c):
        from app import access

        if not access.has_permission(c, member_id, "finance.manage"):
            raise FirmError(403, "Only finance runs reminders by hand")
        return payments.run_reminders(c)
    return _run(go)


@router.get("/reminders/drafts")
def reminder_drafts(status: str = "draft", member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(payments.list_email_drafts, member_id, status)}


@router.post("/reminders/drafts/{draft_id}")
def decide_reminder(draft_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(payments.decide_email_draft, member_id, draft_id, str(body.get("decision") or ""), body.get("subject"),
                body.get("body"), body.get("to_email"))


# ── partner assistant (paid tier) ───────────────────────────────────────────

@router.post("/assistant/ask")
def assistant_ask(body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> StreamingResponse:
    if not settings.feature_ops_assistant:
        raise HTTPException(status_code=404, detail="Not found")
    question = str(body.get("question") or "")
    from app.db.firm_context import get_firm, set_firm

    firm = get_firm()

    def gen():
        # The body streams from a worker thread with its own context: name the firm there (a token from the request's
        # context cannot be reset in this one).
        set_firm(firm)
        with connect() as conn:
            try:
                for ev in assistant.answer_stream(conn, member_id, question):
                    yield f"event: {ev['type']}\ndata: {json.dumps(jsonable_encoder(ev))}\n\n"
            except FirmError as exc:
                yield f"event: error\ndata: {json.dumps({'message': exc.detail})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/openui/prompt", response_class=PlainTextResponse)
def openui_prompt(member_id: str | None = Depends(resolve_member)) -> str:
    return openui.system_prompt()


# ── intake webhooks (no session: a shared secret, and the sender must be a member) ─

def _hook_member(conn, sender: str, by: str) -> str:
    from app.firm import one

    if by == "email":
        addr = sender.split("<")[-1].strip(" >").lower()
        row = one(conn, "SELECT member_id FROM members WHERE lower(email) = %s AND active", (addr,))
    else:
        digits = "".join(ch for ch in sender if ch.isdigit())[-10:]
        row = one(conn, """SELECT m.member_id FROM members m WHERE m.active AND right(regexp_replace(coalesce(m.phone, ''), '\\D', '', 'g'), 10) = %s""",
                  (digits,)) if digits else None
    if row is None:
        raise HTTPException(status_code=403, detail="Sender is not a member of this firm")
    return row["member_id"]


def _check_secret(given: str | None) -> None:
    if not settings.ops_intake_secret or not given or not hmac.compare_digest(given, settings.ops_intake_secret):
        raise HTTPException(status_code=401, detail="Bad intake secret")


async def _hook_body(request: Request) -> dict:
    """The secret is checked before the body is even read, so a caller without it learns nothing (401, not 422)."""
    _check_secret(request.headers.get("x-intake-secret"))
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Send JSON") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="Send a JSON object")
    return body


@hooks_router.post("/{firm_id}/email", status_code=201)
def email_intake(firm_id: str, body: dict = Depends(_hook_body)) -> dict:
    """An email forwarded to the firm's intake address (relayed by SES / Cloudflare Email Routing) becomes a draft matter
    for the member who forwarded it, who is notified to review and confirm."""
    from app.db.firm_context import use_firm
    from app.ops import common

    with use_firm(firm_id), connect() as conn:
        member = _hook_member(conn, str(body.get("from") or ""), "email")
        text = f"Subject: {body.get('subject') or ''}\n\n{body.get('text') or ''}"
        try:
            d = intake.create_draft(conn, member, text, "email", str(body.get("from") or ""))
        except FirmError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
        common.notify(conn, member, "intake.draft", "Draft matter ready to review", (d["fields"].get("matter_title") or "")[:200],
                      f"/ops/intake/{d['draft_id']}", "matter_draft", d["draft_id"])
        conn.commit()
        return {"draft_id": d["draft_id"]}


@hooks_router.get("/{firm_id}/whatsapp", response_class=PlainTextResponse)
def whatsapp_verify(firm_id: str, request: Request) -> str:
    if not settings.feature_ops_whatsapp:
        raise HTTPException(status_code=404, detail="Not found")
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and settings.whatsapp_verify_token and \
            hmac.compare_digest(q.get("hub.verify_token") or "", settings.whatsapp_verify_token):
        return q.get("hub.challenge") or ""
    raise HTTPException(status_code=403, detail="Verification failed")


@hooks_router.post("/{firm_id}/whatsapp")
def whatsapp_intake(firm_id: str, body: dict = Depends(_hook_body)) -> dict:
    """WhatsApp Cloud API messages: each text from a member's phone becomes a draft matter for them."""
    if not settings.feature_ops_whatsapp:
        raise HTTPException(status_code=404, detail="Not found")
    from app.db.firm_context import use_firm
    from app.ops import common

    made = []
    with use_firm(firm_id), connect() as conn:
        for entry in body.get("entry") or []:
            for change in entry.get("changes") or []:
                for msg in (change.get("value") or {}).get("messages") or []:
                    if msg.get("type") != "text":
                        continue
                    member = _hook_member(conn, str(msg.get("from") or ""), "phone")
                    d = intake.create_draft(conn, member, (msg.get("text") or {}).get("body") or "", "whatsapp", str(msg.get("from")))
                    common.notify(conn, member, "intake.draft", "Draft matter from WhatsApp", (d["fields"].get("matter_title") or "")[:200],
                                  f"/ops/intake/{d['draft_id']}", "matter_draft", d["draft_id"])
                    made.append(d["draft_id"])
        conn.commit()
    return {"drafts": made}
