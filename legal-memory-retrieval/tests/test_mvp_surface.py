"""Plan 21 P0: the MVP build serves the DMS and Ask the Firm, and nothing else."""
from __future__ import annotations

import pytest
from fastapi import FastAPI

from app.api.surface import FEATURE_SERVICES, WORD_EDITOR_ONLY, register_routers, surface
from app.config import Settings

FLAGS = ("ask", "assistant", "ai_review", "research", "word_editor", "projects", "knowledge", "mcp", "context_api", "agent_protocol", "matter_ops")
MVP = dict.fromkeys((f"feature_{f}" for f in FLAGS), False) | {"feature_ask": True}


def _routes(**overrides) -> tuple[set[tuple[str, str]], dict]:
    app = FastAPI()
    catalog = register_routers(app, Settings(**(MVP | overrides)))
    # The OpenAPI document is what a caller can discover; a disabled feature is not in it.
    pairs = {(m.upper(), path) for path, ops in app.openapi()["paths"].items() for m in ops}
    return pairs, catalog


def _prefixes(pairs) -> set[str]:
    return {path.split("/")[2] for _, path in pairs if path.startswith("/api/")}


def test_settings_default_to_the_mvp_surface(monkeypatch):
    for flag in (*FLAGS, "ops_ai", "ops_assistant", "ops_whatsapp"):
        monkeypatch.delenv(f"FEATURE_{flag.upper()}", raising=False)
    s = Settings(_env_file=None)
    assert surface(s) == {
        "ask": True, "assistant": False, "ai_review": False, "research": False, "word_editor": False,
        "projects": False, "knowledge": False, "mcp": False, "context_api": True, "agent_protocol": True, "agent_oauth": False, "agent_oauth_desktop": False, "workbench": True,
        # plan 48: MatterOps is the free front door (on); its paid parts are off
        "matter_ops": True, "ops_ai": True, "ops_assistant": False, "ops_whatsapp": False,
        "genoffice_editor": False,
    }


def test_mvp_build_has_no_assistant_review_or_research_routes():
    pairs, catalog = _routes()
    served = _prefixes(pairs)
    for name in ("chat", "drafting", "workflows", "word", "playbooks", "reviews", "tabular", "caselaw",
                 "projects", "knowledge"):
        assert name not in served, f"/api/{name} must not exist in the MVP build"
        assert name not in catalog


def test_mvp_build_keeps_the_dms_and_ask():
    pairs, catalog = _routes()
    served = _prefixes(pairs)
    for name in ("system", "auth", "matters", "clients", "people", "documents", "uploads", "search", "answers",
                 "retrieval", "access", "audit", "admin", "editor", "workspaces", "calendar", "conflicts", "imports"):
        assert name in served, f"/api/{name} is part of the MVP"
    assert catalog["answers"]["health"] == "/api/answers/health"


def test_mvp_editor_keeps_checkout_and_versions_but_not_in_browser_editing():
    pairs, _ = _routes()
    for method, path in WORD_EDITOR_ONLY:
        assert (method, f"/api/editor{path}") not in pairs
    for method, path in (
        ("POST", "/documents/{document_id}/lock"),
        ("DELETE", "/documents/{document_id}/lock"),
        ("POST", "/documents/{document_id}/versions"),
        ("GET", "/documents/{document_id}/compare"),
        ("POST", "/documents/{document_id}/restore"),
        ("GET", "/documents/{document_id}/history"),
    ):
        assert (method, f"/api/editor{path}") in pairs


def test_word_editor_only_routes_all_exist_when_switched_on():
    pairs, _ = _routes(feature_word_editor=True)
    missing = {(m, p) for m, p in WORD_EDITOR_ONLY if (m, f"/api/editor{p}") not in pairs}
    assert not missing, f"WORD_EDITOR_ONLY names routes the editor no longer has: {missing}"


@pytest.mark.parametrize("feature", sorted(FEATURE_SERVICES))
def test_each_switch_adds_exactly_its_own_services(feature):
    base = _prefixes(_routes(feature_ask=False)[0])
    on = _prefixes(_routes(**{"feature_ask": False, f"feature_{feature}": True})[0])
    assert on - base == set(FEATURE_SERVICES[feature])


def test_ask_can_be_switched_off():
    assert "answers" not in _prefixes(_routes(feature_ask=False)[0])


def test_system_info_publishes_the_surface(client):
    body = client.get("/api/system/info").json()
    assert set(body["surface"]) == {*FLAGS, "workbench", "agent_oauth", "agent_oauth_desktop", "ops_ai", "ops_assistant", "ops_whatsapp", "genoffice_editor"}
    assert body["surface"]["ask"] is True


def test_disabled_routes_answer_404_over_http():
    from fastapi.testclient import TestClient

    app = FastAPI()
    register_routers(app, Settings(**MVP))
    http = TestClient(app, headers={"X-Member-Id": "MEM-00011"})
    for path in ("/api/chat/health", "/api/tabular/health", "/api/reviews/health", "/api/caselaw/health",
                 "/api/drafting/health", "/api/playbooks/health", "/api/projects/health", "/api/knowledge/health"):
        assert http.get(path).status_code == 404, path
    for path in ("/api/system/health", "/api/editor/health", "/api/answers/health", "/api/workspaces/health"):
        assert http.get(path).status_code == 200, path


def test_ask_the_firm_keeps_its_question_ideas_without_the_assistant(client, seeded):
    """The ideas on Ask the Firm come from the Ask service, not the Assistant's (which the MVP build removes)."""
    from app.db.connection import connect

    with connect() as conn:
        member = conn.execute(
            """SELECT mm.member_id FROM matter_members mm JOIN matters m USING (matter_id)
               WHERE m.status = 'Open' ORDER BY mm.member_id LIMIT 1"""
        ).fetchone()
    if member is None:
        pytest.skip("no member staffed on an open matter")
    headers = {"X-Member-Id": member["member_id"]}
    ideas = client.get("/api/answers/suggestions", headers=headers)
    assert ideas.status_code == 200 and ideas.json()["suggestions"], "a member with open matters gets question ideas"
    assert ideas.json()["suggestions"] == client.get("/api/chat/suggestions", headers=headers).json()["suggestions"]

    pairs, _ = _routes()
    assert ("GET", "/api/answers/suggestions") in pairs and ("GET", "/api/chat/suggestions") not in pairs
