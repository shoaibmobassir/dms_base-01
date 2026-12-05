"""One-time sign-in codes sent by email through Supabase Auth (plan 39).

A firm whose setting ``auth.second_factor`` is ``email`` confirms a correct password with a code emailed to the person,
instead of an authenticator app; "Forgot your password?" sends a code the same way. Supabase Auth only delivers and
checks the code: Precentis keeps its own accounts, passwords and sessions, and a Supabase user exists for the
address only so that Supabase may mail it.

The email Supabase sends is its "Magic Link" template (and "Confirm signup" for an address it has not seen). With
``{{ .Token }}`` in the template the person types the code; the link in it also works — it comes back to
``/ui/?email_sign_in=1`` with a Supabase access token, which the sign-in page hands to the server.
"""
from __future__ import annotations

import logging

import httpx

from app.config import settings

log = logging.getLogger(__name__)


class EmailCodeError(RuntimeError):
    pass


def configured() -> bool:
    return bool(settings.supabase_url and settings.supabase_secret_key)


def _base() -> str:
    return settings.supabase_url.rstrip("/") + "/auth/v1"


def _headers(bearer: str | None = None) -> dict[str, str]:
    key = settings.supabase_secret_key
    return {"apikey": key, "Authorization": f"Bearer {bearer or key}", "Content-Type": "application/json"}


def return_base(origin: str | None) -> str:
    """Where the emailed link brings the person back: the address they signed in at, when it is this service's own
    (its public address or a firm's subdomain of the same domain), else the public address."""
    from urllib.parse import urlparse

    public = settings.public_base_url.rstrip("/")
    home = urlparse(public).hostname or ""
    parent = home.split(".", 1)[1] if home.count(".") >= 2 else home
    o = urlparse(origin or "")
    if o.scheme == "https" and o.hostname and (o.hostname == home or o.hostname.endswith("." + parent)) and not o.port:
        return f"https://{o.hostname}"
    return public


def send(email: str, origin: str | None = None) -> None:
    """Ask Supabase to email a one-time code (and link) to ``email``; makes its Supabase user on first use."""
    redirect = return_base(origin) + "/ui/?email_sign_in=1"
    try:
        r = httpx.post(f"{_base()}/otp", params={"redirect_to": redirect}, headers=_headers(),
                       json={"email": email, "create_user": True}, timeout=20)
    except httpx.HTTPError as exc:
        raise EmailCodeError(f"the email service could not be reached ({type(exc).__name__})") from exc
    if r.status_code == 429:
        log.warning("Supabase /otp rate-limited (429): with its built-in sender Supabase mails only a few emails an hour; "
                    "set a custom SMTP sender in Supabase (Authentication → Emails → SMTP)")
        raise EmailCodeError("the email service has reached its sending limit for now; try again in a few minutes, "
                             "or ask your administrator")
    if r.status_code >= 400:
        log.warning("Supabase /otp refused: %s %s", r.status_code, r.text[:200])
        raise EmailCodeError("the email service refused to send the code")


def verify(email: str, code: str) -> bool:
    """True when ``code`` is the one Supabase sent to ``email`` (each code works once)."""
    token = "".join((code or "").split())
    if not token.isdigit() or not 6 <= len(token) <= 10:
        return False
    for kind in ("email", "signup"):  # an address Supabase had not seen gets a "confirm signup" code
        try:
            r = httpx.post(f"{_base()}/verify", headers=_headers(), json={"type": kind, "email": email, "token": token}, timeout=20)
        except httpx.HTTPError as exc:
            raise EmailCodeError(f"the email service could not be reached ({type(exc).__name__})") from exc
        if r.status_code == 200:
            user = (r.json() or {}).get("user") or {}
            return (user.get("email") or email).lower() == email.lower()
    return False


def email_of_access_token(access_token: str) -> str | None:
    """The email a Supabase access token (from the emailed link) was issued for, or None."""
    try:
        r = httpx.get(f"{_base()}/user", headers=_headers(bearer=access_token), timeout=20)
    except httpx.HTTPError as exc:
        raise EmailCodeError(f"the email service could not be reached ({type(exc).__name__})") from exc
    if r.status_code != 200:
        return None
    return ((r.json() or {}).get("email") or "").lower() or None


def masked(email: str) -> str:
    """a•••@precentis.com: enough for the person to recognise, not enough to read off a screen."""
    name, _, domain = (email or "").partition("@")
    return f"{name[:1]}{'•' * max(2, len(name) - 1)}@{domain}" if domain else email
