"""Matter codes in the firm's convention, made inside the transaction that opens the matter (plan 48, 1.1).

The code is in the response that opens the matter and in every colleague's timesheet picker within one tick of the
live-update stream: nobody waits for finance. Uniqueness is enforced three ways: an atomic per-firm counter
(``ops_counters``), a retry loop against existing codes, and the unique index on ``matters.matter_code``.
"""
from __future__ import annotations

import re
from datetime import date

from app.firm import FirmError, one, settings as firm_settings
from app.firm.numbering import render

MAX_TRIES = 50
_STOP = {"PVT", "PRIVATE", "LTD", "LIMITED", "LLP", "INC", "THE", "AND", "OF", "CO", "CORP", "PLC", "GMBH", "SA", "AG", "LLC"}


def _alpha(text: str | None) -> str:
    return "".join(ch for ch in (text or "").upper() if ch.isalpha())


def practice_code(practice: str | None, size: int = 3) -> str:
    return _alpha(practice)[:size] or "GEN"


def office_code(office: str | None) -> str:
    return _alpha(office)[:3] or "HQ"


def financial_year(day: date, start_month: int) -> str:
    """'2026-27' for any day in the year that starts in ``start_month`` 2026; '2026' when the year starts in January."""
    start = day.year if day.month >= start_month else day.year - 1
    return str(start) if start_month == 1 else f"{start}-{(start + 1) % 100:02d}"


def suggest_client_code(name: str) -> str:
    """ABC Solar Pvt. Ltd. -> ABC; Tata Power Company -> TPC; Infosys Limited -> INF."""
    raw = [w for w in re.findall(r"[A-Za-z]+", name) if w.upper() not in _STOP]
    if not raw:
        return "CLI"
    if 2 <= len(raw[0]) <= 4 and raw[0].isupper():   # an acronym leads the name (ABC Solar, NTPC Green)
        return raw[0]
    if len(raw) >= 3:
        return "".join(w[0] for w in raw[:3]).upper()
    return raw[0][:3].upper()


def firm_code(conn) -> str:
    code = (firm_settings.get(conn, "numbering.firm_code") or "").strip().upper()
    if code and code != "AUTO":
        return code
    firm = one(conn, "SELECT name FROM firms WHERE firm_id = nullif(current_setting('app.firm_id', true), '')")
    words = [w for w in re.findall(r"[A-Za-z]+", (firm or {}).get("name", "").upper()) if w not in _STOP]
    return "".join(w[0] for w in words[:3]) or "FRM"


def client_code(conn, client_id: str, *, assign: bool) -> str:
    """The client's short code; given (and stored, so it never changes) the first time a code needs it."""
    row = one(conn, "SELECT name, short_code, firm_id FROM clients WHERE client_id = %s", (client_id,))
    if row is None:
        raise FirmError(422, "Unknown client")
    if row["short_code"]:
        return row["short_code"]
    base = suggest_client_code(row["name"])
    candidate, n = base, 1
    while one(conn, "SELECT 1 AS ok FROM clients WHERE firm_id = %s AND upper(short_code) = upper(%s) AND client_id <> %s",
              (row["firm_id"], candidate, client_id)):
        n += 1
        candidate = f"{base}{n}"
    if assign:
        conn.execute("UPDATE clients SET short_code = %s WHERE client_id = %s AND short_code IS NULL", (candidate, client_id))
    return candidate


def next_counter(conn, scope_key: str, *, peek: bool = False) -> int:
    """Atomic per-firm counter. ``peek`` reads the value the next call would return, without taking it."""
    if peek:
        row = one(conn, "SELECT n FROM ops_counters WHERE firm_id = current_firm_id() AND scope_key = %s", (scope_key,))
        return (row["n"] if row else 0) + 1
    return one(conn, """INSERT INTO ops_counters (firm_id, scope_key, n) VALUES (current_firm_id(), %s, 1)
                        ON CONFLICT (firm_id, scope_key) DO UPDATE SET n = ops_counters.n + 1 RETURNING n""", (scope_key,))["n"]


def _uses(pattern: str, token: str) -> bool:
    return re.search(r"\{" + token + r"(:\d+)?\}", pattern) is not None


def matter_code(conn, *, client_id: str, practice: str, office: str | None, opened: date, n: int, client_seq: int | None,
                client_number: str | None, peek: bool = False) -> str:
    """Render the firm's matter-code format. ``peek`` = a provisional preview that takes no counter and assigns nothing."""
    pattern = firm_settings.get(conn, "numbering.matter_code_format")
    fy = financial_year(opened, int(firm_settings.get(conn, "numbering.fy_start_month")))
    tokens = {
        "firm": firm_code(conn), "practice": practice_code(practice, 3), "practice4": practice_code(practice, 4),
        "office": office_code(office), "year": opened.year, "fy": fy, "n": n, "seq": client_seq or 0,
        "client": client_number or "",
        "client_code": client_code(conn, client_id, assign=not peek) if _uses(pattern, "client_code") else "",
        "firm_seq": 0,
    }
    if _uses(pattern, "firm_seq"):
        tokens["firm_seq"] = next_counter(conn, f"matter:fy:{fy}", peek=peek)
    for _ in range(MAX_TRIES):
        code = render(pattern, **tokens)
        if peek or not one(conn, "SELECT 1 AS ok FROM matters WHERE firm_id = current_firm_id() AND lower(matter_code) = lower(%s)", (code,)):
            return code
        if _uses(pattern, "firm_seq"):
            tokens["firm_seq"] = next_counter(conn, f"matter:fy:{fy}")
        elif _uses(pattern, "n"):
            tokens["n"] = one(conn, "SELECT nextval('matter_number_seq') AS n")["n"]
        else:
            tokens["seq"] = tokens["seq"] + 1
    raise FirmError(409, "Could not find a free matter code; check the matter code format")


def preview(conn, *, client_id: str | None, practice: str, office: str | None, opened: date | None = None) -> dict:
    """What the next matter for this client would be called, without taking any number (live preview while typing)."""
    opened = opened or date.fromisoformat(one(conn, "SELECT current_date::text AS d")["d"])
    n = one(conn, "SELECT CASE WHEN is_called THEN last_value + 1 ELSE last_value END AS n FROM matter_number_seq")["n"]
    seq, number = None, None
    if client_id:
        c = one(conn, "SELECT client_number FROM clients WHERE client_id = %s", (client_id,))
        if c is None:
            raise FirmError(422, "Unknown client")
        seq = one(conn, "SELECT coalesce(max(client_matter_seq), 0) + 1 AS n FROM matters WHERE client_id = %s", (client_id,))["n"]
        number = c["client_number"]
    code = matter_code(conn, client_id=client_id or "", practice=practice, office=office, opened=opened, n=n,
                       client_seq=seq, client_number=number, peek=True) if client_id or not _uses(
        firm_settings.get(conn, "numbering.matter_code_format"), "client_code") else None
    return {"code": code, "provisional": True,
            "format": firm_settings.get(conn, "numbering.matter_code_format"),
            "note": "Final code is fixed the moment the matter is opened; a colleague opening one first takes this number."}


def invoice_number(conn, issued: date) -> str:
    pattern = firm_settings.get(conn, "numbering.invoice_format")
    fy = financial_year(issued, int(firm_settings.get(conn, "numbering.fy_start_month")))
    for _ in range(MAX_TRIES):
        number = render(pattern, seq=next_counter(conn, f"invoice:fy:{fy}"), fy=fy, year=issued.year, firm=firm_code(conn))
        if not one(conn, "SELECT 1 AS ok FROM invoices WHERE firm_id = current_firm_id() AND lower(invoice_number) = lower(%s)", (number,)):
            return number
    raise FirmError(409, "Could not find a free invoice number; check the invoice number format")
