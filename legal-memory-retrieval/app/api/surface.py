"""Which parts of the product a deployment serves (plan 21, P0).

A feature that is switched off has no routes: its router is never registered, so the
API answers 404 and the OpenAPI document does not mention it. The same flags are
published at ``/api/system/info`` (``surface``) so the SPA hides the matching screens.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI
from fastapi.routing import APIRoute

from app.auth.deps import resolve_member
from app.config import Settings

# Feature flag -> the service names (URL prefix /api/<name>) it owns outright.
FEATURE_SERVICES: dict[str, tuple[str, ...]] = {
    "ask": ("answers",),
    "assistant": ("chat", "drafting", "workflows", "playbooks", "web", "ai", "word", "tool-servers"),
    "ai_review": ("reviews", "tabular"),
    "research": ("caselaw",),
    "projects": ("projects",),
    "knowledge": ("knowledge",),
    "context_api": ("context",),
    "agent_protocol": ("agent", "agents", "approvals", "oauth"),
    "matter_ops": ("ops", "ops-hooks"),
}

# The editor service also carries check-out locks, version compare, restore and history,
# which the DMS needs. Only these routes belong to in-browser editing.
WORD_EDITOR_ONLY: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/documents/{document_id}"),
        ("PUT", "/documents/{document_id}/draft"),
        ("DELETE", "/documents/{document_id}/draft"),
        ("POST", "/documents/{document_id}/save"),
        ("POST", "/documents/{document_id}/save-docx"),
        ("PUT", "/documents/{document_id}/draft-docx"),
        ("GET", "/documents/{document_id}/draft-docx/info"),
        ("GET", "/documents/{document_id}/draft-docx"),
        ("DELETE", "/documents/{document_id}/draft-docx"),
        ("GET", "/documents/{document_id}/review"),
        ("POST", "/documents/{document_id}/review"),
    }
)


def surface(s: Settings) -> dict[str, bool]:
    """The feature switches, as published to the SPA."""
    return {
        "ask": s.feature_ask,
        "assistant": s.feature_assistant,
        "ai_review": s.feature_ai_review,
        "research": s.feature_research,
        "word_editor": s.feature_word_editor,
        "genoffice_editor": s.feature_word_editor,  # the Word editor is GenOffice's (Folio was removed); kept for older clients
        "projects": s.feature_projects and s.workbench_enabled,
        "knowledge": s.feature_knowledge,
        "mcp": s.feature_mcp,
        "context_api": s.feature_context_api,
        "matter_ops": s.feature_matter_ops,
        "ops_ai": s.feature_matter_ops and s.feature_ops_ai,
        "ops_assistant": s.feature_matter_ops and s.feature_ops_assistant,
        "ops_whatsapp": s.feature_matter_ops and s.feature_ops_whatsapp,
        "agent_protocol": s.feature_agent_protocol,
        "agent_oauth": s.feature_agent_protocol and s.feature_agent_oauth,
        "agent_oauth_desktop": s.feature_agent_protocol and s.feature_agent_oauth and s.feature_agent_oauth_desktop,
        "workbench": s.workbench_enabled,
    }


def disabled_services(s: Settings) -> set[str]:
    flags = surface(s)
    off = {name for feature, names in FEATURE_SERVICES.items() if not flags[feature] for name in names}
    if not s.workbench_enabled:
        off |= {"projects", "workspaces", "playbooks"}
    if not s.enable_legacy_projects:
        off.add("activity")
    return off


def without_routes(router: APIRouter, excluded: frozenset[tuple[str, str]]) -> APIRouter:
    """A copy of ``router`` that leaves out the (METHOD, path) pairs in ``excluded``."""
    kept = APIRouter(tags=list(router.tags))
    for route in router.routes:
        if isinstance(route, APIRoute) and any((m, route.path) in excluded for m in route.methods):
            continue
        kept.routes.append(route)
    return kept


def register_routers(app: FastAPI, s: Settings) -> dict[str, dict[str, str]]:
    """Register every enabled service on ``app`` and return the service catalog."""
    from app.api.routers import (
        access,
        activity,
        admin,
        answers,
        audit_router,
        auth_router,
        caselaw_router,
        chat_router,
        web_router,
        ai_models,
        clients,
        documents_router,
        drafting_router,
        editor,
        home,
        knowledge,
        matters,
        people,
        playbooks,
        retrieval,
        reviews,
        search,
        sources,
        system,
        tabular,
        tasks,
        teams,
        uploads,
        workflows_router,
        workspaces,
    )
    from app.api.routers import firm as firm_routes

    off = disabled_services(s)
    catalog: dict[str, dict[str, str]] = {}

    from app import usage

    def mount(name: str, router: APIRouter, *, authed: bool = True, listed: bool = True, extra: list | None = None) -> None:
        if name in off:
            return
        deps = ([Depends(resolve_member)] if authed else []) + (extra or [])
        if authed and name in usage.AI_SERVICES:
            deps.append(Depends(usage.ai_request_cap))      # a person's daily AI requests (plan 36)
        app.include_router(router, prefix=f"/api/{name}", dependencies=deps)
        if listed:
            catalog.setdefault(name, {"prefix": f"/api/{name}", "health": f"/api/{name}/health"})

    # System (health, info, firm branding) is public so probes and the sign-in screen work.
    from app.auth import public_firm as _public_firm

    mount("system", system.router, authed=False, extra=[Depends(_public_firm.branding_firm)])
    # Sign-in endpoints create identity, so they can't require it (revocation checks the caller itself).
    mount("auth", auth_router.router, authed=False, listed=False)
    # The Word pane trades its one-time ticket for a session here, before it has an identity (plan 38, phase 6).
    from app.api.routers import word_router

    mount("word", word_router.public_router, authed=False, listed=False)

    # Everything else requires an identity: with AUTH_ENABLED=true that means a valid API
    # key, even on routers whose handlers don't read the member themselves.
    editor_router = editor.router if s.feature_word_editor else without_routes(editor.router, WORD_EDITOR_ONLY)
    for name, router in (
        ("home", home.router),
        ("retrieval", retrieval.router),
        ("answers", answers.router),
        ("matters", matters.router),
        ("documents", documents_router.router),
        ("clients", clients.router),
        ("people", people.router),
        ("search", search.router),
        ("teams", teams.router),
        ("knowledge", knowledge.router),
        ("tasks", tasks.router),
        ("reviews", reviews.router),
        ("uploads", uploads.router),
        ("tabular", tabular.router),
        ("workflows", workflows_router.router),
        ("drafting", drafting_router.router),
        ("word", word_router.router),
        ("caselaw", caselaw_router.router),
        ("audit", audit_router.router),
        ("access", access.router),
        ("admin", admin.router),
        ("editor", editor_router),
        ("chat", chat_router.router),
        ("web", web_router.router),
        ("ai", ai_models.router),
        ("sources", sources.router),
        ("activity", activity.router),
    ):
        mount(name, router)
    if s.feature_word_editor:
        # The GenOffice Word editor's model calls (its agent edits the document in the browser).
        from app.api.routers import editor_ai

        mount("editor", editor_ai.router, listed=False)

    # Write layer (plan 17, P2), beside the read routers.
    for name, router in (
        ("matters", firm_routes.matters_router),
        ("clients", firm_routes.clients_router),
        ("conflicts", firm_routes.conflicts_router),
        ("people", firm_routes.people_router),
        ("events", firm_routes.events_router),
        ("home", firm_routes.home_router),
        ("calendar", firm_routes.calendar_router),
        ("imports", firm_routes.imports_router),
    ):
        mount(name, router, listed=False)

    # Firm configuration (plan 21 S2): settings and pick-lists.
    from app.api.routers import firm_config

    mount("settings", firm_config.settings_router)
    mount("lookups", firm_config.lookups_router)
    mount("profile-fields", firm_config.fields_router)
    mount("matter-templates", firm_config.templates_router)

    # A person's own lists (plan 21 S10): recently opened, favourites, saved searches.
    from app.api.routers import personal as personal_routes

    mount("me", personal_routes.router)

    # MatterOps (plan 48): open, record time, bill, get paid. Intake webhooks (email, WhatsApp) carry their own secret.
    from app.api.routers import ops as ops_routes

    mount("ops", ops_routes.router)
    mount("ops-hooks", ops_routes.hooks_router, authed=False, listed=False)

    # Records management (plan 21 S14): retention, legal holds, disposal, client-file export.
    from app.api.routers import records as records_routes

    mount("records", records_routes.router)

    # Sharing outside the firm (plan 21 S15). Making links needs an identity; using one does not (the link's
    # long random address is the credential), and neither does the page it opens.
    from app.api.routers import sharing as sharing_routes

    mount("sharing", sharing_routes.router)

    # Importing a firm's old documents (plan 21 S15b): plan, map, run.
    from app.api.routers import archive_import as archive_import_routes

    mount("archive-imports", archive_import_routes.router)

    # Reading the audit trail on screen (plan 21 S16), beside the export routes of the same service.
    from app.api.routers import audit_view

    mount("audit", audit_view.router)

    # Other systems (plan 23 pile 2): webhooks out, clients and matters in from a practice system.
    from app.api.routers import integrations as integration_routes

    mount("integrations", integration_routes.router)
    from app.api.routers import keys as key_routes

    mount("keys", key_routes.router)
    from app.api.routers import feedback as feedback_routes

    mount("feedback", feedback_routes.router)
    from app.api.routers import privacy as privacy_routes

    mount("privacy", privacy_routes.router)
    from app.api.routers import connectors as connector_routes

    # External tool servers for the Assistant (plan 38 R7.2): only with the Assistant. Not the mailbox/connector hub
    # the MVP removed (plan 32), hence its own name.
    mount("tool-servers", connector_routes.router)
    from app.agents import runtime as agent_runtime
    from app.api.routers import context as context_routes

    # Every request through these reads its agent afresh and is held to the agent's bounds (plan 34).
    agent_bounds = [Depends(agent_runtime.bind)]
    mount("context", context_routes.router, listed=False, extra=agent_bounds)
    if s.feature_mcp:  # a person's own AI client: search and fetch under that person's access (plan 23 pile 3)
        from app.api.routers import mcp as mcp_routes

        mount("mcp", mcp_routes.router, listed=False, extra=agent_bounds)
    # The agent protocol (plan 34): agents propose, people approve.
    from app.api.routers import agent_review, agent_runtime as agent_runtime_routes

    isolated = [Depends(agent_runtime.require_isolated)]      # plan 35 A1: never on a login that ignores RLS
    mount("agent", agent_runtime_routes.router, listed=False, extra=agent_bounds + isolated)
    mount("agents", agent_review.agents_router, extra=isolated)
    mount("approvals", agent_review.approvals_router, extra=isolated)
    # OAuth for agents (plan 35 C5, R3): token exchange, introspection, revocation, discovery. A client authenticates itself.
    from app.api.routers import agent_oauth

    mount("oauth", agent_oauth.router, authed=False, listed=False, extra=isolated)
    if "oauth" not in off:
        app.include_router(agent_oauth.well_known, prefix="/.well-known")
    from app.auth import public_firm

    # The link names its firm; it is looked up first, so the handlers read that firm's rows only.
    app.include_router(sharing_routes.public_router, prefix="/api/share", dependencies=[Depends(public_firm.share_link_firm)])
    app.include_router(sharing_routes.page_router, prefix="/s", dependencies=[Depends(public_firm.share_link_firm)])

    # Workspaces (plan 22, W0): single-copy documents shown in many workspaces. Matters
    # use the workspaces service for folders, links and moves even when projects are off.
    mount("projects", workspaces.projects_router)
    mount("workspaces", workspaces.workspaces_router)
    mount("playbooks", playbooks.router)

    # Calendar apps cannot send our headers: the feed's secret token is its only credential.
    app.include_router(firm_routes.calendar_feed_router, prefix="/api/calendar-feed",
                       dependencies=[Depends(public_firm.calendar_feed_firm)])
    return catalog
