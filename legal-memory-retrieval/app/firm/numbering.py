"""Client and matter numbers in the firm's own format (plan 21 S4).

The formats are firm settings (``numbering.client_format``, ``numbering.matter_format``),
validated when saved so only the documented {tokens} can appear. A number, once given,
never changes when the format changes: formats apply to new clients and matters only.
"""
from __future__ import annotations

import string

from app.firm import FirmError, one, settings as firm_settings

MAX_TRIES = 50


def render(pattern: str, **tokens: object) -> str:
    """Fill a number format. Only plain ``{name}`` / ``{name:05}`` fields are honoured, so a
    format can never reach into an object (``{seq.__class__}`` is refused when it is saved,
    and again here)."""
    out: list[str] = []
    for literal, field, spec, conversion in string.Formatter().parse(pattern):
        out.append(literal)
        if field is None:
            continue
        if field not in tokens or conversion or (spec and not spec.isdigit()):
            raise FirmError(422, f"The number format uses {{{field}}}, which is not available")
        value = tokens[field]
        out.append(str(value).zfill(int(spec)) if spec else str(value))
    return "".join(out)


def assign_client_number(conn, client_id: str) -> str:
    """Give a just-inserted client its number (its running number came from the column default)."""
    row = one(conn, "SELECT client_seq, client_number, date_part('year', coalesce(created_at, now()))::int AS year "
                    "FROM clients WHERE client_id = %s FOR UPDATE", (client_id,))
    if row["client_number"]:
        return row["client_number"]
    pattern = firm_settings.get(conn, "numbering.client_format")
    seq = row["client_seq"]
    for _ in range(MAX_TRIES):
        number = render(pattern, seq=seq, year=row["year"])
        taken = one(conn, "SELECT 1 AS ok FROM clients WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) "
                        "AND lower(client_number) = lower(%s) AND client_id <> %s", (number, client_id))
        if not taken:
            conn.execute("UPDATE clients SET client_number = %s WHERE client_id = %s", (number, client_id))
            return number
        # A format change can collide with numbers given under the old format: skip ahead.
        seq = one(conn, "SELECT next_firm_number('client') AS n")["n"]
        conn.execute("UPDATE clients SET client_seq = %s WHERE client_id = %s", (seq, client_id))
    raise FirmError(409, "Could not find a free client number; check the client number format")


def next_matter_number(conn, client_id: str, year: int) -> tuple[int, str]:
    """The next running number for this client and the matter number it makes.

    Locks the client row, so two matters opened for one client at the same moment cannot
    get the same number.
    """
    client = one(conn, "SELECT client_number, client_seq FROM clients WHERE client_id = %s FOR UPDATE", (client_id,))
    if client is None:
        raise FirmError(422, "Unknown client")
    client_number = client["client_number"] or str(client["client_seq"] or "").zfill(5)
    pattern = firm_settings.get(conn, "numbering.matter_format")
    # Deleted matters count too (matter_tombstones): a deleted matter's number is never given to another.
    seq = one(conn, """SELECT greatest(
                           (SELECT coalesce(max(client_matter_seq), 0) FROM matters WHERE client_id = %(c)s),
                           (SELECT coalesce(max(client_matter_seq), 0) FROM matter_tombstones WHERE client_id = %(c)s)) AS n""",
              {"c": client_id})["n"] + 1
    for _ in range(MAX_TRIES):
        number = render(pattern, client=client_number, seq=seq, year=year)
        # Numbers are the firm's own: another firm's 00001-0003 does not take this one (explicit, so an owner login that
        # bypasses row-level security behaves the same).
        if not one(conn, """SELECT 1 AS ok FROM matters WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND lower(matter_number) = lower(%(n)s)
                            UNION ALL SELECT 1 FROM matter_tombstones WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND lower(matter_number) = lower(%(n)s) LIMIT 1""", {"n": number}):
            return seq, number
        seq += 1
    raise FirmError(409, "Could not find a free matter number; check the matter number format")
