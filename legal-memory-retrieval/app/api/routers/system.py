from pathlib import Path

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from fastapi.responses import PlainTextResponse

from app.api.firm import firm_profile
from app.api.surface import surface
from app.cache.redis import cache_stats
from app.config import settings
from app.db.connection import connect
from app.observability.metrics import prometheus_response
from app.sprint import CURRENT_SPRINT, FEATURES, health_payload

router = APIRouter(tags=["system"])

_DOCS_DIR = Path(__file__).resolve().parents[3] / "docs"


@router.get("/health")
def health() -> dict:
    payload = health_payload()
    payload["service"] = "system"
    payload["gateway"] = "lexos"
    payload["cache"] = cache_stats()
    payload["use_engine_v2"] = settings.use_engine_v2
    return payload


@router.get("/ready")
def ready() -> JSONResponse:
    """Readiness: 200 only when Postgres and Redis answer, every migration is applied and
    the retrieval models are loaded. /health stays liveness-only."""
    from app.cache.redis import _get_client

    checks: dict[str, str] = {}
    try:
        with connect() as conn:
            conn.execute("SELECT 1 FROM firm_profile LIMIT 1")
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {type(exc).__name__}"
    try:
        client = _get_client()
        checks["redis"] = "ok" if client is not None and client.ping() else "unavailable"
    except Exception as exc:
        checks["redis"] = f"error: {type(exc).__name__}"
    checks["migrations"] = _migrations_check()
    from app.observability import warmup

    checks["models"] = "ok" if warmup.state() in {"ok", "skipped"} else warmup.state()
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse({"service": "system", "ready": ok, "checks": checks}, status_code=200 if ok else 503)


_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "db" / "migrations"


def _migrations_check() -> str:
    """"ok" when every migration file on disk is recorded as applied."""
    try:
        files = {p.name for p in _MIGRATIONS_DIR.glob("*.sql")}
        with connect() as conn:
            applied = {r["filename"] for r in conn.execute("SELECT filename FROM schema_migrations")}
        missing = sorted(files - applied)
        return "ok" if not missing else f"pending: {', '.join(missing[:3])}"
    except Exception as exc:
        return f"error: {type(exc).__name__}"


@router.get("/metrics")
def metrics() -> Response:
    data, content_type = prometheus_response()
    return Response(content=data, media_type=content_type)


def _published_surface() -> dict[str, bool]:
    """The switches as the SPA should see them: agent screens are off where the agent routes refuse to serve (a server
    connected as the database owner answers them 503), so no screen asks for what it cannot get."""
    published = surface(settings)
    if published.get("agent_protocol"):
        from app.agents.runtime import request_login_isolated

        try:
            isolated = request_login_isolated()
        except Exception:  # the database is unreachable: the agent routes could not serve either
            isolated = False
        if not isolated:
            published.update(agent_protocol=False, agent_oauth=False, agent_oauth_desktop=False)
    return published


@router.get("/info")
def system_info() -> dict:
    return {
        "service": "system",
        "sprint": CURRENT_SPRINT,
        "description": "LEXOS legal institutional memory — parallel retrieval fabric",
        "auth_enabled": settings.auth_enabled,
        "retrieval_engine": "v2" if settings.use_engine_v2 else "legacy",
        "use_engine_v2": settings.use_engine_v2,
        "features": FEATURES,
        # Product surface (plan 21): the SPA hides screens whose switch is off.
        "surface": _published_surface(),
        "endpoints": {
            "retrieve": "POST /api/retrieval",
            "retrieve_debug": "POST /api/retrieval/debug",
            "ask": "POST /api/answers",
            "architecture": "GET /api/system/architecture",
            "openapi": "/docs",
            "ui": "/ui",
            "ui_architecture": "/ui/architecture",
        },
        "index_version": settings.index_version,
        "embedding_version": settings.embedding_version,
        "knowledge_version": settings.knowledge_version,
    }


@router.get("/firm")
def firm() -> dict:
    """Firm identity for the UI shell (name, descriptor, office) and the firm's words for Client and Matter."""
    from app.firm import settings as firm_settings

    with connect() as conn:
        profile = dict(firm_profile(conn))
        try:
            profile["captions"] = firm_settings.captions(conn)
        except Exception:
            # Settings table missing (migrations not applied yet): the shell still needs a name.
            conn.rollback()
            profile["captions"] = {k.split(".", 1)[1]: s.default for k, s in firm_settings.BY_KEY.items() if k.startswith("captions.")}
        return profile


@router.get("/architecture")
def architecture_doc() -> PlainTextResponse:
    """Serve the retrieval-platform architecture markdown for the UI docs view."""
    path = _DOCS_DIR / "ARCHITECTURE.md"
    if not path.exists():
        return PlainTextResponse("Architecture documentation not found.", status_code=404)
    return PlainTextResponse(path.read_text(encoding="utf-8"), media_type="text/markdown; charset=utf-8")
