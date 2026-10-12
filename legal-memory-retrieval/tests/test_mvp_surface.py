"""Plan 21 P0: the MVP build serves the DMS and Ask the Firm, and nothing else."""
from __future__ import annotations

import pytest
from fastapi import FastAPI

from app.api.surface import FEATURE_SERVICES, WORD_EDITOR_ONLY, register_routers, surface
from app.config import Settings

FLAGS = ("ask", "assistant", "ai_review", "research", "word_editor", "projects", "knowledge", "mail_sync")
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
    for flag in FLAGS:
        monkeypatch.delenv(f"FEATURE_{flag.upper()}", raising=False)
    s = Settings(_env_file=None)
    assert surface(s) == {
        "ask": True, "assistant": False, "ai_review": False, "research": False, "word_editor": False,
        "projects": False, "knowledge": False, "mail_sync": False, "workbench": True,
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
    assert set(body["surface"]) == {*FLAGS, "workbench"}
    assert body["surface"]["ask"] is True


def test_disabled_routes_answer_404_over_http():
    from fastapi.testclient import TestClient

    app = FastAPI()
    register_routers(app, Settings(**MVP))
    http = TestClient(app)
    for path in ("/api/chat/health", "/api/tabular/health", "/api/reviews/health", "/api/caselaw/health",
                 "/api/drafting/health", "/api/playbooks/health", "/api/projects/health", "/api/knowledge/health"):
        assert http.get(path).status_code == 404, path
    for path in ("/api/system/health", "/api/editor/health", "/api/answers/health", "/api/workspaces/health"):
        assert http.get(path).status_code == 200, path
