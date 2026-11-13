"""Which firm a request without a signed-in member is for (plan 25 S2).

A share link and a calendar feed are credentials in themselves; each belongs to one firm, and
that firm is looked up from the credential before anything else is read. The sign-in screen's branding is for
the firm named in the address (``?firm=<slug>``, or the first label of the host), else the deployment's default
firm. Lookups use the sign-in login, which may read only the columns that map a credential to its firm.
"""
from __future__ import annotations

import hashlib
import re

from fastapi import Request

from app.config import settings
from app.db.connection import connect
from app.db.firm_context import set_firm

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _lookup(sql: str, params: tuple) -> str | None:
    with connect("auth") as conn:
        row = conn.execute(sql, params).fetchone()
    return row["firm_id"] if row else None


def _act_for(request: Request, firm_id: str | None) -> None:
    set_firm(firm_id)
    request.state.firm_id = firm_id


async def share_link_firm(request: Request) -> None:
    from starlette.concurrency import run_in_threadpool

    token = request.path_params.get("token") or ""
    firm = await run_in_threadpool(_lookup, "SELECT firm_id FROM share_links WHERE token_hash = %s", (_sha(token),))
    _act_for(request, firm)  # an unknown link acts for no firm, so it finds nothing


async def calendar_feed_firm(request: Request) -> None:
    from starlette.concurrency import run_in_threadpool

    token = request.path_params.get("token") or ""
    firm = await run_in_threadpool(_lookup, "SELECT firm_id FROM calendar_feeds WHERE token_hash = %s", (_sha(token),))
    _act_for(request, firm)


def firm_by_slug(slug: str | None) -> str | None:
    slug = (slug or "").strip().lower()
    if not _SLUG.match(slug):
        return None
    return _lookup("SELECT firm_id FROM firms WHERE slug = %s AND status = 'active'", (slug,))


def _signed_in_firm(request: Request) -> str | None:
    """The firm of whoever is calling, if anyone: the browser session, or (sign-in off, development) the person
    named in X-Member-Id."""
    from app.auth import deps, sessions

    session = sessions.load(request.cookies.get(sessions.SESSION_COOKIE))
    if session:
        return deps.firm_of(session.member_id)
    if not settings.auth_enabled and request.headers.get("x-member-id"):
        return deps.firm_of(request.headers["x-member-id"])
    return None


async def branding_firm(request: Request) -> None:
    """For the public firm-identity routes: the signed-in member's firm, else the firm in the address, else the
    default firm."""
    from starlette.concurrency import run_in_threadpool

    firm = await run_in_threadpool(_signed_in_firm, request)
    if firm is None:
        asked = request.query_params.get("firm") or (request.url.hostname or "").split(".")[0]
        firm = await run_in_threadpool(firm_by_slug, asked)
    if firm is None:
        # Several firms and nothing in the address: no firm's name is shown (the sign-in fallback firm decides only
        # where a personal address signs in, never whose name is on the page).
        firm = await run_in_threadpool(single_active_firm)
    _act_for(request, firm)


def firm_for_sign_in(email: str | None = None, slug: str | None = None) -> str | None:
    """The firm a person signing in belongs to, or None.

    In order: the firm that owns the email's domain; the firm named in the address (``?firm=``); on a server with
    only one firm, that firm. With several firms and nothing to go on, there is no firm: guessing would show one
    firm's sign-in page (and name) to another firm's people."""
    domain = (email or "").rsplit("@", 1)[-1].strip().lower() if email and "@" in email else ""
    if domain:
        by_domain = _lookup("SELECT d.firm_id FROM firm_domains d JOIN firms f USING (firm_id)"
                            " WHERE d.domain = %s AND f.status = 'active'", (domain,))
        if by_domain:
            return by_domain
    named = firm_by_slug(slug)
    if named:
        return named
    return only_firm()


def single_active_firm() -> str | None:
    """The firm, when the server has exactly one active firm."""
    with connect("auth") as conn:
        rows = conn.execute("SELECT firm_id FROM firms WHERE status = 'active' LIMIT 2").fetchall()
    return rows[0]["firm_id"] if len(rows) == 1 else None


def only_firm() -> str | None:
    """The single active firm on a one-firm server. On a server with several, the firm named by
    SIGN_IN_FALLBACK_FIRM (the server's original firm, whose people sign in with personal addresses), else None.
    Other firms are reached by their email domain or their sign-in link (?firm=<slug>)."""
    from app.config import settings

    with connect("auth") as conn:
        rows = conn.execute("SELECT firm_id FROM firms WHERE status = 'active' LIMIT 2").fetchall()
        if len(rows) == 1:
            return rows[0]["firm_id"]
        fallback = settings.sign_in_fallback_firm
        if fallback and conn.execute("SELECT 1 FROM firms WHERE firm_id = %s AND status = 'active'", (fallback,)).fetchone():
            return fallback
    return None
