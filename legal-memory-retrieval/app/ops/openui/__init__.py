"""OpenUI Lang on the server (plan 48, 3.6).

``library.json`` is generated from ``frontend/src/ops/openui/schema.ts`` (``npm run openui:export``): the system prompt for
the model, and each component's positional argument order. ``Program`` writes OpenUI Lang from Python values, so cards for
real records (a draft matter, an invoice, the receivables checklist) are rendered from the database, never by the model;
the model is used only where language is needed (extraction, the partner assistant), and even then it may only use the
registered components with values from the tool data.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_LIB = Path(__file__).with_name("library.json")


@lru_cache(maxsize=1)
def library() -> dict:
    return json.loads(_LIB.read_text(encoding="utf-8"))


def system_prompt() -> str:
    return library()["prompt"]


class Ref(str):
    """A reference to another statement."""


class Program:
    """Build an OpenUI Lang program; root first (it streams the shell before the data)."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self._n = 0

    def add(self, component: str, *, _id: str | None = None, **props: Any) -> Ref:
        order = library()["args"].get(component)
        if order is None:
            raise ValueError(f"unknown OpenUI component {component}")
        unknown = set(props) - set(order)
        if unknown:
            raise ValueError(f"{component} has no props {sorted(unknown)}")
        args = [props.get(k) for k in order]
        while args and args[-1] is None:      # trailing optionals are omitted
            args.pop()
        ident = _id or f"{component[0].lower()}{component[1:]}{self._n}"
        self._n += 1
        self.lines.append(f"{ident} = {component}({', '.join(_value(a) for a in args)})")
        return Ref(ident)

    def text(self, root: Ref) -> str:
        """Root statement first."""
        lines = [ln for ln in self.lines if ln.startswith(f"{root} = ")] + [ln for ln in self.lines if not ln.startswith(f"{root} = ")]
        return "\n".join(lines).replace(f"{root} = ", "root = ", 1).replace(f"[{root}]", "[root]")


def _value(v: Any) -> str:
    if isinstance(v, Ref):
        return str(v)
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return json.dumps(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {_value(x)}" for k, x in v.items() if re.fullmatch(r"[A-Za-z_]\w*", k)) + "}"
    return json.dumps(str(v), ensure_ascii=False)


# ── formatting (the model never does arithmetic) ─────────────────────────────

def fmt_money(minor: int | None, currency: str = "INR") -> str:
    if minor is None:
        return "—"
    neg, n = minor < 0, abs(int(minor))
    major, paise = divmod(n, 100)
    if currency == "INR":     # Indian grouping: 12,34,56,789
        s = str(major)
        head, tail = s[:-3], s[-3:]
        if head:
            head = ",".join(re.findall(r"\d{1,2}(?=(?:\d{2})*$)", head))
            s = f"{head},{tail}"
        body = f"₹{s}" + (f".{paise:02d}" if paise else "")
    else:
        body = f"{currency} {major:,}" + (f".{paise:02d}" if paise else "")
    return f"-{body}" if neg else body


def fmt_hours(minutes: int | None) -> str:
    return f"{(minutes or 0) / 60:.2f}".rstrip("0").rstrip(".") + " h"


# ── cards rendered from records ─────────────────────────────────────────────

def draft_card(draft: dict) -> str:
    """A draft matter (from ``intake.get_draft``) as DraftMatterCard + client banner + conflicts."""
    p = Program()
    f = draft.get("fields") or {}
    best = draft.get("client_match")
    b = f.get("billing") or {}
    billing = ""
    if b.get("arrangement"):
        billing = b["arrangement"].capitalize() + (f" — {fmt_money(int(float(b['amount']) * 100), b.get('currency') or 'INR')}"
                                                   if b.get("amount") not in (None, "") else "")
    actions = [p.add("ActionButton", label="Confirm & open matter", op="open_draft", target=draft["draft_id"], primary=True)]
    blocks = [p.add("DraftMatterCard", title=f.get("matter_title") or "Untitled matter",
                    client=(best or {}).get("name") or f.get("client_name") or "Unknown client",
                    clientStatus="existing" if best else ("new" if f.get("client_name") else "unknown"),
                    practiceArea=f.get("practice_area") or "—", matterType=f.get("matter_type") or "General",
                    codePreview=draft.get("code_preview"), lead=(draft.get("lead") or {}).get("name"),
                    team=[t["name"] for t in draft.get("team") or []] or None, billing=billing or None,
                    opposing=f.get("opposing_parties") or None, missing=draft.get("missing") or None, actions=actions)]
    card = draft.get("client_card")
    if card:
        blocks.append(p.add("ClientMatchBanner", client=card["client"]["name"], clientId=card["client"]["client_id"],
                            activeMatters=card["active_matters"], totalMatters=card["matters_visible"], partners=card["partners"][:6],
                            previousWorkDocuments=card["previous_work_documents"], practiceAreas=card["practice_areas"][:6] or None))
    if draft.get("conflicts"):
        flags = [p.add("ConflictFlag", query=h.get("query", ""), kind=h.get("kind", "").replace("_", " "),
                       detail=_hit_detail(h), reference=h.get("matter_code") or h.get("client_id")) for h in draft["conflicts"][:12]]
        blocks.append(p.add("ConflictList", flags=flags, note="Surfaced for the conflict team. Opening runs a recorded check; "
                                                              "a hit keeps the matter Pending until Risk decides."))
    if draft.get("related_work"):
        blocks.append(p.add("Table", columns=["Matter", "Title", "Client", "Party"], caption="The firm has acted where these parties were on the other side",
                            rows=[[r["matter_code"], r["title"], r["client_name"] or "", r["party"]] for r in draft["related_work"][:10]]))
    root = p.add("Stack", children=blocks, _id="root")
    return p.text(root)


def _hit_detail(h: dict) -> str:
    if h.get("kind") == "existing_client":
        return f"{h.get('name')} is a client ({h.get('status')})"
    if h.get("kind") == "adverse_party":
        return f"{h.get('opposing_party')} is on the other side in {h.get('matter_code')} for {h.get('client_name')}"
    return json.dumps({k: v for k, v in h.items() if k not in ("score",)}, default=str)[:200]


def invoice_card(inv: dict) -> str:
    p = Program()
    cur = inv["currency"]
    lines = [p.add("InvoiceLine", description=l["description"] or l["kind"], amount=fmt_money(l["amount_minor"], cur),
                   who=l.get("member_name"), date=str(l["work_date"]) if l.get("work_date") else None,
                   hours=fmt_hours(l["minutes"]) if l.get("minutes") else None) for l in inv["lines"][:200]]
    acts = []
    for a, label, op in (("submit", "Send for review", "submit_invoice"), ("approve", "Approve", "approve_invoice"),
                         ("record_payment", "Record payment", "record_payment")):
        if a in inv.get("actions", []):
            acts.append(p.add("ActionButton", label=label, op=op, target=inv["invoice_id"], primary=True))
    acts.append(p.add("ActionButton", label="Open invoice", op="view_invoice", target=inv["invoice_id"]))
    card = p.add("InvoiceDraft", invoiceId=inv["invoice_id"], number=inv["invoice_number"],
                 matter=f"{inv['matter']['matter_code']} — {inv['matter']['title']}", client=inv["matter"]["client_name"] or "",
                 stage=inv["stage_label"], owner=inv.get("stage_owner_name") or "—", fees=fmt_money(inv["fees_minor"], cur),
                 expenses=fmt_money(inv["expenses_minor"], cur), tax=fmt_money(inv["tax_minor"], cur), total=fmt_money(inv["total_minor"], cur),
                 lines=lines, actions=acts)
    root = p.add("Stack", children=[card], _id="root")
    return p.text(root)


def receivables_card(rec: dict) -> str:
    p = Program()
    items = []
    for i in rec["items"][:100]:
        due = (f"{i['days_overdue']} days overdue" if i["overdue"] else
               "due today" if i.get("due_in_days") == 0 else f"due in {i.get('due_in_days')} days" if i.get("due_in_days") is not None else "")
        items.append(p.add("ReceivableItem", invoiceId=i["invoice_id"], number=i["invoice_number"], client=i["client_name"] or "",
                           matter=i["matter_code"], balance=fmt_money(i["balance_minor"], i["currency"]), due=due, overdue=bool(i["overdue"])))
    total = " + ".join(fmt_money(v, c) for c, v in rec["outstanding_by_currency"].items()) or fmt_money(0)
    overdue = " + ".join(fmt_money(v, c) for c, v in rec["overdue_by_currency"].items()) or None
    root = p.add("Stack", _id="root", children=[p.add("Heading", text="Outstanding receivables"),
                                                p.add("ReceivablesChecklist", items=items, total=total, overdueTotal=overdue)])
    return p.text(root)


def pending_convert_card(matter: dict, suggestions: list[dict]) -> str:
    p = Program()
    blocks = [p.add("PendingTimeConvert", pendingId=s["pending_id"], label=s["label"], hours=fmt_hours(s["minutes"]),
                    matterId=matter["matter_id"], matterCode=matter["matter_code"]) for s in suggestions]
    if not blocks:
        blocks = [p.add("Note", text="No pending time looks like it belongs to this matter.", tone="muted")]
    root = p.add("Stack", children=blocks, _id="root")
    return p.text(root)
