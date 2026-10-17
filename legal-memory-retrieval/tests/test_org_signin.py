"""Signing in starts from the work email: its domain says which organization (plan 26)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.auth import public_firm
from app.db.connection import connect


def _active_firms() -> int:
    with connect("system") as conn:
        return conn.execute("SELECT count(*) AS n FROM firms WHERE status = 'active'").fetchone()["n"]


def test_a_known_domain_finds_its_firm(seeded):
    with connect("system") as conn:
        conn.execute("INSERT INTO firm_domains (domain, firm_id, verified_at) VALUES ('harbourchambers.int', 'FIRM-00001', now())"
                     " ON CONFLICT (domain) DO NOTHING")
        conn.commit()
    cfg = TestClient(app).get("/api/auth/config", params={"email": "someone@harbourchambers.int"}).json()
    assert cfg["known"] is True and cfg["firm"]["slug"] == "harbour"


def test_an_unknown_domain_finds_no_firm_when_several_share_the_server(seeded):
    if _active_firms() < 2:
        pytest.skip("needs a second active firm (tests/test_firms_rls.py makes one under row-level security)")
    assert public_firm.firm_for_sign_in("someone@nowhere-known.example") is None
    web = TestClient(app)
    cfg = web.get("/api/auth/config", params={"email": "someone@nowhere-known.example"}).json()
    assert cfg["known"] is False and cfg["firm"] is None and not cfg["password_enabled"]
    # A password attempt for such an address gets the answer any failure gets, and SSO has nowhere to go.
    r = web.post("/api/auth/password", json={"email": "someone@nowhere-known.example", "password": "whatever it is here"})
    assert r.status_code == 401 and "Wrong email" in r.json()["detail"]
    assert web.get("/api/auth/login", params={"email": "someone@nowhere-known.example"}, follow_redirects=False).status_code == 404


def test_the_address_can_name_the_firm(seeded):
    assert public_firm.firm_for_sign_in(None, "harbour") == "FIRM-00001"


def test_a_one_firm_server_needs_no_domain(seeded, monkeypatch):
    monkeypatch.setattr(public_firm, "only_firm", lambda: "FIRM-00001")
    assert public_firm.firm_for_sign_in("someone@unlisted.example") == "FIRM-00001"
