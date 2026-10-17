"""The four things Precentis asks of a self-hosted Nango, over its HTTP API. Nothing else talks to Nango.

- ``connect_session``: a short-lived link the person opens to sign in to Microsoft or Google;
- ``proxy``: call Graph or Gmail as that connection (Nango adds and refreshes the token);
- ``delete_connection``: forget the tokens when the person disconnects;
- ``verify_webhook``: Nango's notices are signed (HMAC-SHA256 of the raw body, ``X-Nango-Hmac-Sha256``).

The module-level ``_request`` is the only network call, so tests replace it with a fake Nango.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from typing import Any

import httpx

from app.config import settings
from app.connectors import ConnectorError


def configured() -> bool:
    return bool(settings.nango_url and settings.nango_secret_key)


def integration_for(provider: str) -> str:
    return {"microsoft": settings.nango_microsoft_integration, "google": settings.nango_google_integration}[provider]


def _request(method: str, path: str, *, headers: dict[str, str] | None = None, json: Any = None,
             params: dict[str, Any] | None = None, timeout: float = 60.0) -> httpx.Response:
    return httpx.request(method, settings.nango_url.rstrip("/") + path, headers=headers, json=json, params=params,
                         timeout=timeout)


def _auth() -> dict[str, str]:
    if not configured():
        raise ConnectorError(503, "Mailbox connections are not set up on this server (NANGO_URL, NANGO_SECRET_KEY)")
    return {"Authorization": f"Bearer {settings.nango_secret_key}"}


def connect_session(*, member_id: str, email: str | None, provider: str, connection_ref: str) -> dict[str, Any]:
    """A connect link for one person and one provider. Tags tie Nango's connection back to our row."""
    tags = {"end_user_id": member_id, "precentis_connection": connection_ref}
    if email and re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", email):
        tags["end_user_email"] = email  # Nango refuses an empty or malformed address, so it is sent only when real
    body: dict[str, Any] = {"tags": tags, "allowed_integrations": [integration_for(provider)]}
    if provider == "microsoft" and settings.nango_microsoft_tenant:
        body["integrations_config_defaults"] = {
            integration_for(provider): {"connection_config": {"tenant": settings.nango_microsoft_tenant}}}
    r = _request("POST", "/connect/sessions", headers={**_auth(), "Content-Type": "application/json"}, json=body, timeout=20)
    if r.status_code >= 400:
        raise ConnectorError(502, f"Nango refused the connect session ({r.status_code})")
    data = r.json().get("data", r.json())
    return {"token": data.get("token"), "connect_link": _self_hosted_link(data.get("connect_link")), "expires_at": data.get("expires_at")}


def _self_hosted_link(link: str | None) -> str | None:
    """Point Nango's Connect UI at this firm's Nango server. Without ``apiURL`` the UI calls Nango's cloud
    (api.nango.dev) with the session token: the sign-in fails there, and the token has left the firm's servers."""
    if not link:
        return link
    api = (settings.nango_public_url or settings.nango_url).rstrip("/")
    parts = urlparse(link)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "apiURL"] + [("apiURL", api)]
    return urlunparse(parts._replace(query=urlencode(query)))


def proxy(method: str, path: str, *, provider: str, nango_connection_id: str, params: dict[str, Any] | None = None,
          json: Any = None, raw: bool = False) -> Any:
    """Call the provider's API through Nango. ``raw`` returns bytes (a message's MIME source)."""
    headers = {**_auth(), "Connection-Id": nango_connection_id, "Provider-Config-Key": integration_for(provider)}
    if json is not None:
        headers["Content-Type"] = "application/json"
    r = _request(method, "/proxy" + path, headers=headers, params=params, json=json)
    nango_error = _nango_error(r)
    if nango_error:
        # Nango itself answered (not the mailbox): its record of the connection is gone or its token cannot be refreshed.
        raise ConnectorError(409, f"The mailbox connection needs to be made again ({nango_error})")
    if r.status_code == 401 or r.status_code == 403:
        raise ConnectorError(r.status_code, "The mailbox refused access; the person may need to connect again")
    if r.status_code == 404:
        raise ConnectorError(404, "Not found in the mailbox")
    if r.status_code == 429:
        raise ConnectorError(429, "The mailbox asked us to slow down")
    if r.status_code >= 400:
        raise ConnectorError(502, f"The mailbox answered {r.status_code}")
    if raw:
        return r.content
    return r.json() if r.content else {}


def _nango_error(r: httpx.Response) -> str | None:
    """Nango's own errors carry {"error": {"code", "message"}}; Graph and Gmail use other shapes."""
    if r.status_code < 400 or "json" not in r.headers.get("content-type", ""):
        return None
    try:
        err = r.json().get("error")
    except ValueError:
        return None
    if isinstance(err, dict) and isinstance(err.get("message"), str) and "connection" in err["message"].lower():
        return err["message"]
    return None


def find_connection(connection_ref: str) -> dict[str, Any] | None:
    """Nango's connection made for one of our pending rows, found by the tag we gave it, or None.
    Used when Nango's webhook has not (yet) arrived: a lost notice must not leave a mailbox stuck at "pending"."""
    r = _request("GET", "/connections", headers=_auth(), params={"tags[precentis_connection]": connection_ref}, timeout=20)
    if r.status_code >= 400:
        return None
    found = r.json().get("connections") or []
    return found[0] if found else None


def delete_connection(*, provider: str, nango_connection_id: str) -> None:
    r = _request("DELETE", f"/connection/{nango_connection_id}", headers=_auth(),
                 params={"provider_config_key": integration_for(provider)}, timeout=20)
    if r.status_code >= 400 and r.status_code != 404:
        raise ConnectorError(502, f"Nango could not delete the connection ({r.status_code})")


def verify_webhook(body: bytes, signature: str | None) -> bool:
    secret = settings.nango_webhook_secret
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())
