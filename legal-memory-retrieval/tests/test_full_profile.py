"""PRODUCT_PROFILE=full: one deployment serves every feature in the code base (the investor and production build), while
the code defaults stay the MVP surface (tests/test_mvp_surface.py)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI

from app.api.surface import register_routers, surface
from app.config import FULL_PROFILE, Settings


def _prefixes(settings: Settings) -> set[str]:
    app = FastAPI()
    register_routers(app, settings)
    return {path.split("/")[2] for path in app.openapi()["paths"] if path.startswith("/api/")}


def test_full_turns_every_feature_on():
    s = Settings(_env_file=None, product_profile="full")
    assert all(getattr(s, name) is True for name in FULL_PROFILE)
    flags = surface(s)
    assert all(flags[k] for k in ("ask", "assistant", "ai_review", "research", "word_editor", "projects", "knowledge", "mcp",
                                  "context_api", "agent_protocol", "agent_oauth", "agent_oauth_desktop", "workbench"))


def test_full_serves_the_assistant_review_research_projects_knowledge_mcp_and_agents():
    served = _prefixes(Settings(_env_file=None, product_profile="full"))
    for name in ("answers", "chat", "drafting", "workflows", "playbooks", "reviews", "tabular", "caselaw", "projects", "knowledge",
                 "mcp", "context", "agent", "agents", "approvals", "oauth"):
        assert name in served, name


def test_a_switch_set_explicitly_wins_over_the_profile():
    s = Settings(_env_file=None, product_profile="full", feature_research=False, feature_agent_oauth_desktop=False)
    assert s.feature_research is False and s.feature_agent_oauth_desktop is False and s.feature_assistant is True
    assert "caselaw" not in _prefixes(s)


def test_the_default_is_still_the_mvp_and_an_unknown_profile_is_refused(monkeypatch):
    import os

    for key in [k for k in os.environ if k.startswith("FEATURE_") or k == "PRODUCT_PROFILE"]:
        monkeypatch.delenv(key)                          # the suite switches features on for itself (conftest)
    m = Settings(_env_file=None)
    assert m.product_profile == "mvp" and m.feature_assistant is False and m.feature_mcp is False
    with pytest.raises(ValueError):
        Settings(_env_file=None, product_profile="everything")
