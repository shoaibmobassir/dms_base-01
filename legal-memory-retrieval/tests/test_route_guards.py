"""Every API route requires an identity unless it is on the short list below (plan 25 S1).

With sign-in on, each route in the OpenAPI document is called with no credentials. A guarded route answers 401
before it looks at the path or the body; anything else is a router that forgot its guard and fails here
instead of shipping open.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.config import settings

# Routes that cannot ask for a member, and what stands in for the identity on each.
PUBLIC = {
    "/api/system/": "probes and the sign-in screen",
    "/api/auth/": "creates the identity; session, logout and revocation check the caller themselves",
    "/api/shared/": "the link's long random address is the credential",
    "/api/share/": "the link's long random address is the credential",
    "/api/oauth/": "an agent's OAuth client authenticates itself with its id and secret (RFC 6749 §2.3.1), checked first (plan 35 C5)",
    "/api/calendar-feed/": "the feed token is the credential",
    "/api/ops-hooks/": "intake relays (email, WhatsApp) send the firm's shared secret, checked before the body is read; "
                       "the sender must then be a member (plan 48)",
    "/api/word/handoff/exchange": "the Word pane's one-time ticket is the credential (five minutes, one use, throttled)",
}
HTTP = ("get", "post", "put", "patch", "delete")


def _public(path: str) -> bool:
    return any(path.startswith(p) for p in PUBLIC)


def _routes():
    paths = app.openapi()["paths"]
    return sorted(
        (m.upper(), re.sub(r"\{[^}]+\}", "x", p))
        for p, ops in paths.items()
        if p.startswith("/api/") and not _public(p)
        for m in ops
        if m in HTTP
    )


@pytest.fixture()
def auth_on(monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", True)


def test_openapi_lists_routes():
    assert len(_routes()) > 100  # guards the guard: an empty list would pass vacuously


def test_every_api_route_refuses_a_caller_with_no_credentials(auth_on):
    anonymous = TestClient(app)
    open_routes = []
    for method, path in _routes():
        r = anonymous.request(method, path)
        if r.status_code != 401:
            open_routes.append(f"{method} {path} -> {r.status_code}")
    assert not open_routes, "routes that answered without a credential:\n" + "\n".join(open_routes)
