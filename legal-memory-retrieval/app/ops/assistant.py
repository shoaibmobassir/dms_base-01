"""The partner assistant (plan 48, 4.1; paid tier): questions about the firm's own matters, time, billing and receivables.

Two steps. (1) The model picks tools; each tool runs under the asking person's permissions and returns rows with money
already formatted. (2) The model writes the answer in OpenUI Lang using only the registered MatterOps components and only
values from the tool data. Without a configured model, a keyword router picks one tool and the server renders the card.
"""
from __future__ import annotations

import json
from datetime import date
import logging
import re
from collections.abc import Iterator
from typing import Any

from app.firm import FirmError, one
from app.ops import common, dashboard, payments, readiness
from app.ops.invoices import list_invoices
from app.ops.openui import Program, fmt_hours, fmt_money, system_prompt

log = logging.getLogger(__name__)
MAX_ROUNDS = 3


# ── tools (each runs as the asking person) ──────────────────────────────────

def _t_receivables(conn, actor, args):
    rec = payments.receivables(conn, actor)
    rows = rec["items"]
    filtered = False
    if args.get("overdue_days_min") not in (None, "", 0, "0"):   # 0 means "unpaid", which includes not yet due
        rows = [r for r in rows if (r["days_overdue"] or 0) >= int(args["overdue_days_min"])]
        filtered = True
    if args.get("client"):
        rows = [r for r in rows if args["client"].lower() in (r["client_name"] or "").lower()]
        filtered = True
    total: dict[str, int] = {}
    overdue: dict[str, int] = {}
    for r in rows:     # totals of exactly the rows returned, so the card never disagrees with itself
        total[r["currency"]] = total.get(r["currency"], 0) + r["balance_minor"]
        if r["overdue"]:
            overdue[r["currency"]] = overdue.get(r["currency"], 0) + r["balance_minor"]
    all_total: dict[str, int] = {}
    for r in rec["items"]:
        all_total[r["currency"]] = all_total.get(r["currency"], 0) + r["balance_minor"]
    # Bills not sent yet are not owed, but a partner asking "what is overdue" needs to know they are waiting.
    unsent = [i for i in list_invoices(conn, actor, stage="in_progress")]
    return {"scope": rec["scope"], "filtered": filtered,
            "all_outstanding": {c: fmt_money(v, c) for c, v in all_total.items()},
            "not_yet_sent": {"count": len(unsent), "awaiting_you": sum(1 for i in unsent if i.get("stage_owner") == actor),
                             "numbers": [i["invoice_number"] for i in unsent[:5]]},
            "total": {c: fmt_money(v, c) for c, v in total.items()},
            "overdue_total": {c: fmt_money(v, c) for c, v in overdue.items()},
            "invoices": [{"invoice_id": r["invoice_id"], "number": r["invoice_number"], "client": r["client_name"],
                          "client_id": r["client_id"], "matter": r["matter_code"], "matter_id": r["matter_id"],
                          "balance": fmt_money(r["balance_minor"], r["currency"]),
                          "due_on": str(r["due_on"]), "days_overdue": r["days_overdue"] if r["overdue"] else 0} for r in rows[:60]]}


def _t_unbilled(conn, actor, args):
    u = dashboard.unbilled(conn, actor, mine=not common.firm_view(conn, actor))
    return {"total": {c: fmt_money(v, c) for c, v in u["total_by_currency"].items()},
            "older_than_days": u["older_than_days"],
            "matters": [{"matter_id": r["matter_id"], "matter": r["matter_code"], "title": r["title"], "client": r["client_name"],
                         "hours": f"{r['hours']:g} h", "value": fmt_money(r["value_minor"], r["currency"]), "oldest": str(r["oldest"])}
                        for r in u["items"][:40]]}


def _t_matters(conn, actor, args):
    where, params = ["mm.member_id = %(me)s", "mm.ended_at IS NULL"], {"me": actor}
    if common.firm_view(conn, actor) and args.get("whole_firm"):
        where = ["1=1"]
    if args.get("status"):
        where.append("m.status = %(status)s"); params["status"] = args["status"]
    if args.get("practice_area"):
        where.append("m.practice_area ILIKE %(pa)s"); params["pa"] = f"%{args['practice_area']}%"
    if args.get("client"):
        where.append("m.client_name ILIKE %(cl)s"); params["cl"] = f"%{args['client']}%"
    if args.get("opened_within_days"):
        where.append("m.opened_date >= current_date - %(d)s::int"); params["d"] = int(args["opened_within_days"])
    rows = conn.execute(f"""SELECT DISTINCT m.matter_id, m.matter_code, m.title, m.client_name, m.status, m.practice_area, m.opened_date
                            FROM matters m LEFT JOIN matter_members mm ON mm.matter_id = m.matter_id
                            WHERE {' AND '.join(where)} ORDER BY m.opened_date DESC NULLS LAST LIMIT 60""", params).fetchall()
    return {"matters": [{**r, "opened_date": str(r["opened_date"])} for r in rows]}


def _t_invoices(conn, actor, args):
    rows = list_invoices(conn, actor, stage=args.get("stage"))
    return {"invoices": [{"invoice_id": r["invoice_id"], "number": r["invoice_number"], "matter": r["matter_code"], "client": r["client_name"],
                          "stage": r["stage_label"], "owner": r["stage_owner_name"], "total": fmt_money(r["total_minor"], r["currency"]),
                          "balance": fmt_money(r["balance_minor"], r["currency"]),
                          "due_on": str(r["due_on"]) if r["due_on"] else None,
                          "days_overdue": r["days_overdue"] if (r["days_overdue"] or 0) > 0 else None,
                          "payment_status": None if r["days_overdue"] is None else "overdue" if r["days_overdue"] > 0
                          else "due today" if r["days_overdue"] == 0 else "not yet due"} for r in rows[:60]]}


def _t_client_billing(conn, actor, args):
    name = str(args.get("client") or "")
    c = one(conn, "SELECT client_id, name FROM clients WHERE name ILIKE %s ORDER BY length(name) LIMIT 1", (f"%{name}%",))
    if c is None:
        return {"error": f"No client matching '{name}'"}
    try:
        b = payments.client_behaviour(conn, actor, c["client_id"])
    except FirmError as exc:
        return {"error": exc.detail}
    cur = b.get("currency") or "INR"
    return {"client": c["name"], "client_id": c["client_id"], "invoices_raised": b["raised"], "invoices_paid": b["paid"],
            "avg_days_to_pay": b["avg_days_to_pay"], "avg_delay_days": b["avg_delay_days"],
            "outstanding": fmt_money(b["outstanding_minor"], cur), "overdue": fmt_money(b["overdue_minor"], cur),
            "billed_this_year": fmt_money(b["billed_this_year_minor"], cur)}


def _t_deadlines(conn, actor, args):
    """The person's dates (the calendar's "My dates": court dates, hearings, events and MatterOps deadlines on their
    matters), the next ``days`` plus anything missed in the last 30 days, so the answer matches Home and the Calendar."""
    from datetime import timedelta

    from app import clock
    from app.firm import calendar

    days = max(1, min(int(args.get("days") or 14), 120))
    today = clock.today()
    items = calendar.list_items(conn, actor, today - timedelta(days=120), today + timedelta(days=days), "mine")["items"]
    out = []
    for it in items:
        if it["status"] != "open":
            continue
        due = it["start"][:10]
        left = (date.fromisoformat(due) - today).days
        if left < 0 and it["source"] == "event":
            continue                       # a past meeting is not "missed"
        out.append({"label": it["title"], "matter": it.get("matter_title") or it.get("matter_number") or it.get("matter_code") or "",
                    "matter_id": it.get("matter_id"), "due_on": due, "days_left": left, "kind": it["kind"].replace("_", " "),
                    "missed": left < 0})
    return {"from": str(today), "days": days, "deadlines": out[:60]}


def _t_my_time(conn, actor, args):
    from app.ops import time as time_svc

    w = time_svc.my_entries(conn, actor, args.get("start"), args.get("end"))
    return {"from": w["start"], "to": w["end"], "total": fmt_hours(w["total_minutes"]), "billable": fmt_hours(w["billable_minutes"]),
            "by_day": {d: fmt_hours(m) for d, m in w["minutes_by_day"].items()}}


TOOLS: dict[str, tuple[Any, str, dict]] = {
    "receivables": (_t_receivables, "Outstanding (sent, unpaid) invoices; optional filters.",
                    {"overdue_days_min": {"type": "integer"}, "client": {"type": "string"}}),
    "unbilled_work": (_t_unbilled, "Recorded time not yet invoiced, per matter.", {}),
    "matters": (_t_matters, "Matters the person is on (or the whole firm for finance with whole_firm=true).",
                {"status": {"type": "string", "enum": ["Open", "Pending", "Closed"]}, "practice_area": {"type": "string"},
                 "client": {"type": "string"}, "opened_within_days": {"type": "integer"}, "whole_firm": {"type": "boolean"}}),
    "invoices": (_t_invoices, "Invoices by stage (awaiting_me, in_progress, open, paid, draft ...).",
                 {"stage": {"type": "string"}}),
    "client_billing": (_t_client_billing, "A client's billing and payment behaviour this year.", {"client": {"type": "string"}}),
    "deadlines": (_t_deadlines, "The person's dates: court deadlines, hearings, events and limitation dates on their matters "
                  "for the next `days` (default 14), plus anything still open that was missed in the last 120 days.", {"days": {"type": "integer"}}),
    "my_time": (_t_my_time, "The person's recorded time for a period (default this week).",
                {"start": {"type": "string"}, "end": {"type": "string"}}),
}


def _tool_specs() -> list[dict]:
    return [{"type": "function", "function": {"name": n, "description": d, "parameters": {"type": "object", "properties": p}}}
            for n, (_, d, p) in TOOLS.items()]


def run_tool(conn, actor: str | None, name: str, args: dict) -> dict:
    if name not in TOOLS:
        return {"error": f"unknown tool {name}"}
    try:
        return TOOLS[name][0](conn, actor, args or {})
    except FirmError as exc:
        return {"error": exc.detail}


# ── fallback router (no model configured) ───────────────────────────────────

def route(question: str) -> tuple[str, dict]:
    q = question.lower()
    m = re.search(r"(\d+)\s*days", q)
    if "unbilled" in q or "not been billed" in q or "not billed" in q:
        return "unbilled_work", {}
    if "deadline" in q or "hearing" in q or "limitation" in q:
        return "deadlines", {"days": int(m.group(1)) if m else 14}
    if "billed" in q and ("client" in q or re.search(r"\bhave we billed\b", q)):
        name = re.sub(r".*billed\s+", "", question).replace("this year", "").strip(" ?.")
        return "client_billing", {"client": name}
    if "awaiting" in q or "approve" in q or "invoice" in q and "overdue" not in q and "unpaid" not in q:
        return "invoices", {"stage": "awaiting_me" if ("awaiting" in q or "approve" in q) else "in_progress"}
    if "unpaid" in q or "overdue" in q or "receivable" in q or "paid" in q:
        return "receivables", {"overdue_days_min": int(m.group(1)) if m and "overdue" in q else None}
    if "my time" in q or "hours" in q or "timesheet" in q:
        return "my_time", {}
    if "matter" in q:
        args: dict = {"status": "Open"} if "active" in q or "open" in q else {}
        pa = re.search(r"(?:active|open|all)\s+(\w+)\s+matters", q)
        if pa and pa.group(1) not in ("my", "the"):
            args["practice_area"] = pa.group(1)
        if m and ("new" in q or "last" in q):
            args["opened_within_days"] = int(m.group(1))
        return "matters", args
    return "receivables", {}


def _blocks(p: Program, tool: str, data: dict, conn=None, actor: str | None = None) -> list:
    """Cards for one tool's data, built from the records by the server (exact figures; no model involved)."""
    blocks = []
    if data.get("error"):
        blocks.append(p.add("Note", text=data["error"], tone="warning"))
    elif tool == "receivables" and not data["invoices"]:
        overall = " + ".join(data.get("all_outstanding", {}).values()) or fmt_money(0)
        blocks.append(p.add("Note", text=("No bills match that filter. " if data.get("filtered") else "No sent bill is unpaid. ")
                            + f"Owed to the firm in total: {overall}.", tone="muted"))
        ns = data.get("not_yet_sent") or {}
        if ns.get("count"):
            blocks.append(p.add("Note", text=f"{ns['count']} bill(s) not sent yet"
                                + (f", {ns['awaiting_you']} waiting for your approval" if ns.get("awaiting_you") else "") + ".", tone="warning"))
            blocks.append(p.add("ActionButton", label="See bills to approve", op="open_link", target="/billing?tab=queue"))
    elif tool == "receivables":
        items = [p.add("ReceivableItem", invoiceId=r["invoice_id"], number=r["number"], client=r["client"] or "", matter=r["matter"],
                       balance=r["balance"], due=(f"{r['days_overdue']} days overdue" if r["days_overdue"] else f"due {r['due_on']}"),
                       overdue=bool(r["days_overdue"])) for r in data["invoices"]]
        blocks.append(p.add("ReceivablesChecklist", items=items, total=" + ".join(data["total"].values()) or fmt_money(0),
                            overdueTotal=" + ".join(data["overdue_total"].values()) or None))
    elif tool == "unbilled_work":
        blocks += [p.add("StatRow", stats=[p.add("Stat", label=f"Unbilled ({c})", value=v) for c, v in data["total"].items()] or
                         [p.add("Stat", label="Unbilled", value=fmt_money(0))]),
                   (p.add("Table", columns=["Matter", "Client", "Hours", "Value", "Oldest"],
                          rows=[[r["matter"], r["client"] or "", r["hours"], r["value"], r["oldest"]] for r in data["matters"]],
                          rowLinks=[f"/matters/{r['matter_id']}?tab=billing" for r in data["matters"]])
                    if data["matters"] else p.add("Note", text="No time is waiting to be billed.", tone="muted"))]
        blocks += [p.add("ActionButton", label=f"Draft invoice for {r['matter']}", op="draft_invoice", target=r["matter_id"])
                   for r in data["matters"][:3]]
    elif tool == "deadlines":
        blocks += [p.add("DeadlineAlert", label=d["label"], matter=d["matter"], due=d["due_on"], daysLeft=d["days_left"], kind=d["kind"],
                         matterId=d.get("matter_id"))
                   for d in data["deadlines"]] or [p.add("Note", text="Nothing due in that window, and nothing missed.", tone="muted")]
    elif tool == "client_billing":
        blocks += [p.add("StatRow", stats=[p.add("Stat", label="Billed this year", value=data["billed_this_year"]),
                                           p.add("Stat", label="Outstanding", value=data["outstanding"]),
                                           p.add("Stat", label="Overdue", value=data["overdue"], tone="danger" if data["overdue"] != fmt_money(0) else None),
                                           p.add("Stat", label="Avg. days to pay", value=str(data["avg_days_to_pay"] or "—"))]),
                   p.add("ActionButton", label=f"Open {data['client']}", op="view_client", target=data["client_id"])]
    elif tool == "invoices":
        blocks.append(p.add("Table", columns=["Invoice", "Matter", "Client", "Stage", "Due", "Overdue", "Balance"],
                            rows=[[r["number"], r["matter"], r["client"] or "", r["stage"], r["due_on"] or "",
                                   f"{r['days_overdue']} days" if r["days_overdue"] else "", r["balance"]] for r in data["invoices"]],
                            rowLinks=[f"/billing/invoices/{r['invoice_id']}" for r in data["invoices"]])
                      if data["invoices"] else p.add("Note", text="No bills match.", tone="muted"))
    elif tool == "my_time":
        blocks.append(p.add("StatRow", stats=[p.add("Stat", label=f"Total {data['from']} to {data['to']}", value=data["total"]),
                                              p.add("Stat", label="Billable", value=data["billable"])]))
    elif tool == "matters":
        blocks.append(p.add("Table", columns=["Code", "Title", "Client", "Status", "Practice", "Opened"],
                            rows=[[r["matter_code"], r["title"], r["client_name"] or "", r["status"], r["practice_area"] or "", r["opened_date"]]
                                  for r in data["matters"]],
                            rowLinks=[f"/matters/{r['matter_id']}" for r in data["matters"]])
                      if data["matters"] else p.add("Note", text="No matters match.", tone="muted"))
    return blocks


TITLES = {"receivables": "Outstanding receivables", "unbilled_work": "Unbilled work", "deadlines": "Upcoming deadlines",
          "invoices": "Invoices", "my_time": "Your time", "matters": "Matters", "client_billing": "Client billing"}


def render_fallback(tool: str, data: dict, conn=None, actor: str | None = None) -> str:
    """A whole answer for one tool's data with no model: a heading and the cards."""
    p = Program()
    title = data.get("client") if tool == "client_billing" and data.get("client") else TITLES.get(tool, "Answer")
    blocks = [p.add("Heading", text=title)] + _blocks(p, tool, data, conn, actor)
    root = p.add("Stack", children=blocks or [p.add("Note", text="No data.", tone="muted")], _id="root")
    return p.text(root)


DATA_REF = "precentis_data"


_ACTION_CALL = re.compile(r'ActionButton\(\s*("(?:[^"\\]|\\.)*")\s*,\s*"([a-z_]+)"\s*,\s*"((?:[^"\\]|\\.)*)"[^)]*\)')


def _defuse(line: str, known: str) -> str:
    """An ActionButton whose target is not an id from the tool data (or an in-app path) becomes plain text."""
    def fix(m: re.Match) -> str:
        label, op, target = m.group(1), m.group(2), m.group(3)
        if (op == "open_link" and target.startswith("/")) or (target and f'"{target}"' in known):
            return m.group(0)
        return f'Note({label}, "muted")'
    return _ACTION_CALL.sub(fix, line)




def data_statements(gathered: list[dict]) -> str:
    """``precentis_data = Stack([...])`` with every tool's cards (per tool, the call that returned the most wins:
    a narrower follow-up call must not hide rows the broader one found)."""
    p = Program()
    best: dict[str, dict] = {}
    for g in gathered:
        if g["tool"] not in best or len(json.dumps(g["data"], default=str)) > len(json.dumps(best[g["tool"]]["data"], default=str)):
            best[g["tool"]] = g
    blocks = [b for g in best.values() for b in _blocks(p, g["tool"], g["data"])]
    p.add("Stack", children=blocks or [p.add("Note", text="No records matched.", tone="muted")], _id=DATA_REF)
    return "\n".join(p.lines) + "\n"


GROUNDED_RULES = f"""
## Precentis grounding (overrides anything above)
- The records are ALREADY rendered by the system as a statement named `{DATA_REF}`. Reference it in your root, e.g.
  `root = Stack([title, summary, {DATA_REF}, next1])`. NEVER define `{DATA_REF}` yourself and never re-list rows, tables or checklists.
- Write only: one Heading, at most two short Note statements, and optionally up to three ActionButton statements with ids from TOOL DATA.
- Do not state amounts, counts or dates in your Notes (the data block shows them exactly). Say what stands out and what to do next.
- In headings, notes and button labels name an invoice by its number (INV/…), never by its invoice_id.
"""


# ── the answer stream ───────────────────────────────────────────────────────

def answer_stream(conn, actor: str | None, question: str) -> Iterator[dict]:
    """Yields {"type": "tool", ...} then {"type": "delta", "text": ...} chunks, then {"type": "done"}."""
    from app.llm import chat_gateway

    question = (question or "").strip()[:2000]
    if not question:
        raise FirmError(422, "Ask a question")
    if not chat_gateway.chat_configured():
        tool, args = route(question)
        data = run_tool(conn, actor, tool, args)
        yield {"type": "tool", "name": tool, "args": args}
        for line in render_fallback(tool, data, conn, actor).splitlines(keepends=True):
            yield {"type": "delta", "text": line if line.endswith("\n") else line + "\n"}
        yield {"type": "done", "method": "rules"}
        return
    from app import usage

    usage.set_member(actor)
    usage.count(conn, actor, "ai_requests")
    messages: list[dict] = [
        {"role": "system", "content": "Pick the tools needed to answer a law-firm partner's question about their firm's operations. "
                                      "Call tools; do not answer in prose."},
        {"role": "user", "content": question},
    ]
    gathered: list[dict] = []
    for _ in range(MAX_ROUNDS):
        resp = chat_gateway.chat_complete(messages, tools=_tool_specs(), max_tokens=600, timeout=45)
        calls = resp.get("tool_calls") or []
        if not calls:
            break
        messages.append({"role": "assistant", "content": resp.get("content") or "", "tool_calls": calls})
        for c in calls[:6]:
            fn = c.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            data = run_tool(conn, actor, fn.get("name", ""), args)
            gathered.append({"tool": fn.get("name"), "args": args, "data": data})
            yield {"type": "tool", "name": fn.get("name"), "args": args}
            messages.append({"role": "tool", "tool_call_id": c.get("id"), "content": json.dumps(data, default=str)[:30000]})
    if not gathered:
        tool, args = route(question)
        gathered.append({"tool": tool, "args": args, "data": run_tool(conn, actor, tool, args)})
        yield {"type": "tool", "name": tool, "args": args}
    final = [{"role": "system", "content": system_prompt() + GROUNDED_RULES},
             {"role": "user", "content": f"QUESTION: {question}\n\nTOOL DATA (for your understanding; the system renders it):\n"
                                         + json.dumps(gathered, default=str)[:60000]}]
    # The exact cards first (they resolve as soon as the model's root references them), then the model's framing.
    yield {"type": "delta", "text": data_statements(gathered)}
    line, referenced = "", False
    known = json.dumps(gathered, default=str)
    try:
        for delta in chat_gateway.chat_stream(final, max_tokens=1200, timeout=90):
            line += delta
            while "\n" in line:
                out, line = line.split("\n", 1)
                if out.strip().startswith(f"{DATA_REF} ="):
                    continue            # the model may not redefine the records
                out = _defuse(out, known)   # nor point a button at an id it made up
                referenced |= DATA_REF in out
                yield {"type": "delta", "text": out + "\n"}
        line = _defuse(line, known)
        if line and not line.strip().startswith(f"{DATA_REF} ="):
            referenced |= DATA_REF in line
            yield {"type": "delta", "text": line + "\n"}
        if not referenced:      # the model forgot the records: show them under its words
            yield {"type": "reset"}
            yield {"type": "delta", "text": render_fallback(gathered[-1]["tool"], gathered[-1]["data"])}
        yield {"type": "done", "method": "model"}
    except Exception as exc:  # noqa: BLE001 — fall back to the server-rendered card
        log.warning("ops assistant stream failed, rendering fallback: %s", exc)
        yield {"type": "reset"}
        first = gathered[-1]
        for ln in render_fallback(first["tool"], first["data"], conn, actor).splitlines(keepends=True):
            yield {"type": "delta", "text": ln}
        yield {"type": "done", "method": "rules"}
