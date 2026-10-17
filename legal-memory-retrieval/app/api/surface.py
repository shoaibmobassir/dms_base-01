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
    "assistant": ("chat", "drafting", "workflows", "word", "playbooks"),
    "ai_review": ("reviews", "tabular"),
    "research": ("caselaw",),
    "projects": ("projects",),
    "knowledge": ("knowledge",),
    "mail_sync": ("connectors",),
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
        "projects": s.feature_projects and s.workbench_enabled,
        "knowledge": s.feature_knowledge,
        "mail_sync": s.feature_mail_sync,
        "mcp": s.feature_mcp,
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
        word_router,
        workflows_router,
        workspaces,
    )
    from app.api.routers import firm as firm_routes

    off = disabled_services(s)
    catalog: dict[str, dict[str, str]] = {}

    def mount(name: str, router: APIRouter, *, authed: bool = True, listed: bool = True, extra: list | None = None) -> None:
        if name in off:
            return
        deps = ([Depends(resolve_member)] if authed else []) + (extra or [])
        app.include_router(router, prefix=f"/api/{name}", dependencies=deps)
        if listed:
            catalog.setdefault(name, {"prefix": f"/api/{name}", "health": f"/api/{name}/health"})

    # System (health, info, firm branding) is public so probes and the sign-in screen work.
    from app.auth import public_firm as _public_firm

    mount("system", system.router, authed=False, extra=[Depends(_public_firm.branding_firm)])
    # Sign-in endpoints create identity, so they can't require it (revocation checks the caller itself).
    mount("auth", auth_router.router, authed=False, listed=False)
    # The Word task pane trades its one-time ticket for a session here, before it has an identity.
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
        ("sources", sources.router),
        ("activity", activity.router),
    ):
        mount(name, router)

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

    # The Outlook and Word add-ins (plan 25): their one-time-ticket sessions reach these routes and no others.
    from app.api.routers import addin as addin_routes

    mount("addin", addin_routes.router, listed=False)

    # Email filing (plan 21 S13b). The hand-over point is called by the mail server with a shared secret, so it
    # is mounted without a member identity; everything else on the service needs one.
    from app.api.routers import mail as mail_routes

    mount("mail", mail_routes.router)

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
    # Directory provisioning speaks SCIM at its standard address, not under /api.
    from app.api.routers import scim as scim_routes

    if "scim" not in off:
        app.include_router(scim_routes.router, prefix="/scim/v2", dependencies=[Depends(resolve_member)])
    # Mailboxes through Nango and folders linked to matters (plan 25 B); only with FEATURE_MAIL_SYNC.
    from app.api.routers import connectors as connector_routes

    mount("connectors", connector_routes.router)
    if "connectors" not in off:
        app.include_router(connector_routes.public_router, prefix="/api/connectors")
    if s.feature_mcp:  # a person's own AI client: search and fetch under that person's access (plan 23 pile 3)
        from app.api.routers import mcp as mcp_routes

        mount("mcp", mcp_routes.router, listed=False)
    from app.auth import public_firm

    # The link names its firm; it is looked up first, so the handlers read that firm's rows only.
    app.include_router(sharing_routes.public_router, prefix="/api/share", dependencies=[Depends(public_firm.share_link_firm)])
    app.include_router(sharing_routes.page_router, prefix="/s", dependencies=[Depends(public_firm.share_link_firm)])
    app.include_router(mail_routes.inbound_router, prefix="/api/mail")

    # Workspaces (plan 22, W0): single-copy documents shown in many workspaces. Matters
    # use the workspaces service for folders, links and moves even when projects are off.
    mount("projects", workspaces.projects_router)
    mount("workspaces", workspaces.workspaces_router)
    mount("playbooks", playbooks.router)

    # Calendar apps cannot send our headers: the feed's secret token is its only credential.
    app.include_router(firm_routes.calendar_feed_router, prefix="/api/calendar-feed",
                       dependencies=[Depends(public_firm.calendar_feed_firm)])
    return catalog
