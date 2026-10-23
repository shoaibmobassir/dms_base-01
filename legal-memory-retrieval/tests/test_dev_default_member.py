"""DEV_DEFAULT_MEMBER (plan 32): an opt-in for browser test runs whose API calls name nobody."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.config import Settings, settings


@pytest.fixture()
def bare():
    """A client that names nobody (the shared one always sends a member)."""
    return TestClient(app)


def test_it_is_off_by_default_so_nobody_named_still_means_nobody(bare):
    assert settings.dev_default_member == ""
    assert bare.get("/api/people/me").status_code == 401


def test_it_makes_a_production_configuration_unsafe():
    assert not any("DEV_DEFAULT_MEMBER" in p for p in Settings(auth_enabled=True, dev_default_member="").production_problems())
    assert any("DEV_DEFAULT_MEMBER" in p for p in Settings(auth_enabled=True, dev_default_member="MEM-00001").production_problems())


def test_when_set_an_unnamed_request_acts_as_that_member(bare, monkeypatch):
    monkeypatch.setattr(settings, "dev_default_member", "MEM-00001")
    r = bare.get("/api/people/me")
    assert r.status_code == 200 and r.json()["person"]["member_id"] == "MEM-00001"
    named = bare.get("/api/people/me", headers={"X-Member-Id": "MEM-00003"})
    assert named.json()["person"]["member_id"] == "MEM-00003"
