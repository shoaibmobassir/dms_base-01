from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.limits import BodySizeLimitMiddleware
from app.api.security_headers import SecurityHeadersMiddleware
from app.api.surface import register_routers
from app.config import settings
from app.db.connection import close_sync_pool, init_sync_pool
from app.db import loop as loop_workers
from app.observability import warmup
from app.db.pool import close_pool, init_pool
from app.observability.request_id import RequestIDMiddleware
from app.observability.tracing import setup_tracing
from app.sprint import CURRENT_SPRINT

logger = logging.getLogger(__name__)

from app.observability import redaction  # noqa: E402

redaction.install()

_problems = settings.production_problems()
if settings.env == "production" and _problems:
    raise RuntimeError("Refusing to start with unsafe production settings:\n  - " + "\n  - ".join(_problems))
if _problems and settings.auth_enabled:
    # Sign-in is on, so this server is meant for real people, yet ENV is not "production": say what is unsafe.
    logger.warning("This server would refuse to start with ENV=production:\n  - %s", "\n  - ".join(_problems))



# Tables every search reads. Row security on, with no policy for the request login, hides every row from it.
_SEARCHED_TABLES = ("matters", "documents", "chunks", "permissions", "members")


def _check_row_policies(rolname: str) -> list[str]:
    """Tables the request login can read no row of: row security is on but no policy names that login.

    A database copied without its policies looks healthy, but every firm-wide search returns nothing
    and Ask answers "no matching record" (found 6 Dec 2026 on two local copies)."""
    from app.db.connection import connect

    try:
        with connect("system") as conn:
            rows = conn.execute(
                """SELECT c.relname FROM pg_class c
                   WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY(%s) AND c.relrowsecurity
                     AND NOT EXISTS (SELECT 1 FROM pg_policies p WHERE p.schemaname = 'public' AND p.tablename = c.relname
                                     AND (p.roles && ARRAY[%s::name, 'public'::name]))
                   ORDER BY 1""", (list(_SEARCHED_TABLES), rolname)).fetchall()
    except Exception:  # noqa: BLE001
        return []
    blind = [r["relname"] for r in rows]
    if blind:
        logger.error("Requests run as '%s', but these tables have row security and no policy for it, so it reads none of "
                     "their rows and every search comes back empty: %s. Apply the migrations' CREATE POLICY statements "
                     "(scripts/migrate.py on a fresh database) before using this database.", rolname, ", ".join(blind))
    return blind


def _check_firm_isolation() -> None:
    """Fail closed (plan 29 W1): when several firms share the database, requests must run on a login that row-level
    security binds. A superuser, a BYPASSRLS role or the tables' owner is not bound, and one firm would see another's
    lists, matters and documents. Checks the request login itself, not only whether APP_DATABASE_URL is set."""
    try:
        from app.db.connection import connect

        with connect("system") as conn:
            n = conn.execute("SELECT count(*) AS n FROM firms WHERE status = 'active'").fetchone()["n"]
        if n <= 1:
            return
        with connect("firm") as conn:
            role = conn.execute(
                """SELECT r.rolname, r.rolsuper OR r.rolbypassrls AS bypass,
                          EXISTS (SELECT 1 FROM pg_tables t WHERE t.tableowner = r.rolname AND t.tablename = 'documents') AS owner
                   FROM pg_roles r WHERE r.rolname = current_user""").fetchone()
    except Exception:  # noqa: BLE001 - before migrations, or no database yet
        return
    if not (role["bypass"] or role["owner"]):
        _check_row_policies(role["rolname"])
        return
    message = (f"{n} firms share this database, but requests run as '{role['rolname']}', which row-level security does not "
               "bind: one firm's lists, matters and documents can show to another. Run scripts/provision_roles.py and set "
               "APP_DATABASE_URL and AUTH_DATABASE_URL to the precentis_app and precentis_auth logins.")
    # Refused wherever people sign in; a development server with sign-in off (one developer, seeded firms) is told
    # loudly instead, and ALLOW_SHARED_OWNER_DB=1 is the explicit way to run like this with sign-in on.
    if settings.auth_enabled and settings.env != "test" and os.environ.get("ALLOW_SHARED_OWNER_DB") != "1":
        raise RuntimeError(message + " To run like this anyway on a development machine, set ALLOW_SHARED_OWNER_DB=1.")
    logger.error(message)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    setup_tracing()
    try:
        init_sync_pool()
    except Exception as exc:
        logger.warning("Sync pool init failed (lazy connect will retry): %s", exc)
    try:
        await init_pool()
        logger.info("Async connection pool initialized")
    except Exception as exc:
        logger.warning("Async pool init failed (v1 engine will still work): %s", exc)
    if settings.env != "test" and os.environ.get("WARM_MODELS", "1") != "0":
        warmup.start_background()
    else:
        warmup.skip()
    _check_firm_isolation()
    # Several API workers or replicas must not each run the loops: a deployment runs them once, in `python -m app.workers.jobs`,
    # and starts the API with RUN_BACKGROUND_JOBS=false (plan 36). A single development server keeps them here.
    if settings.env != "test" and settings.run_background_jobs:
        from app.access import refresher as acl_refresher

        acl_refresher.start()  # staffing that ended / grants that expired lose access on time
        from app.integrations import webhooks

        webhooks.start()  # tells other systems what the audit trail records
        from app.storage import integrity

        integrity.start()  # a daily sample of stored version files re-hashed against their recorded hash
        if settings.feature_matter_ops:
            from app.ops import jobs as ops_jobs

            ops_jobs.start()  # payment reminders and escalation (plan 48)
    yield
    await close_pool()
    loop_workers.shutdown()
    close_sync_pool()
    logger.info("Connection pools closed")


app = FastAPI(
    title="LEXOS — Legal DMS & AI Institutional Memory API",
    version="1.0.0",
    description="Production-grade Legal Document Management & Institutional Memory Intelligence Engine",
    lifespan=lifespan,
    # Interactive docs expose the whole API surface and load scripts from a CDN.
    docs_url=None if settings.env == "production" else "/docs",
    redoc_url=None if settings.env == "production" else "/redoc",
    openapi_url=None if settings.env == "production" else "/openapi.json",
)

_cors_origins = settings.cors_origin_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    # Credentials may only be combined with an explicit origin allow-list.
    allow_credentials="*" not in _cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
# Added last so it is outermost and still echoes the id on streamed responses.
app.add_middleware(RequestIDMiddleware)

# Which services exist is decided by the feature switches (plan 21, P0).
SERVICE_CATALOG = register_routers(app, settings)


@app.exception_handler(StarletteHTTPException)
async def _http_errors(request: Request, exc: StarletteHTTPException):
    """Agent routes answer RFC 9457 problem documents to a client that asks for them (plan 35 C1), and a refusal for
    want of credentials on the agent and AI-client routes names the OAuth metadata (RFC 9728 §5.1, plan 35 C5)."""
    from app.agents import oauth, problems

    path = request.url.path
    headers = dict(exc.headers or {})
    if exc.status_code == 401 and oauth.challenged(path):
        headers.setdefault("WWW-Authenticate", oauth.challenge(path))
    if (path == "/api/agent" or path.startswith("/api/agent/")) and problems.wants_problem(request.headers.get("accept")):
        return JSONResponse(problems.document(exc.status_code, exc.detail), status_code=exc.status_code,
                            media_type=problems.MEDIA_TYPE, headers=headers or None)
    if headers != dict(exc.headers or {}):
        exc = StarletteHTTPException(exc.status_code, exc.detail, headers)
    return await http_exception_handler(request, exc)


_static_dir = Path(__file__).resolve().parents[2] / "static"


def _spa_index() -> FileResponse:
    return FileResponse(_static_dir / "index.html")


def _static_asset(rest: str) -> Path | None:
    """Return the file for ``rest`` only if it resolves inside ``static/``."""
    asset = (_static_dir / rest).resolve()
    if asset.is_relative_to(_static_dir) and asset.is_file():
        return asset
    return None


if _static_dir.is_dir():

    @app.get("/ui")
    @app.get("/ui/{rest:path}")
    def spa_ui(rest: str = "") -> FileResponse:
        """Serve static assets; all other /ui/* paths fall back to the SPA shell."""
        if rest:
            asset = _static_asset(rest)
            if asset is not None:
                return FileResponse(asset)
        return _spa_index()


@app.get("/")
def root(request: Request):
    # A person opening the bare address gets the app (with ?firm= and the like kept); programs get the service list.
    if "text/html" in request.headers.get("accept", ""):
        from fastapi.responses import RedirectResponse

        query = request.url.query
        return RedirectResponse("/ui/" + (f"?{query}" if query else ""), status_code=307)
    return {
        "service": "LEXOS Legal DMS",
        "version": "1.0.0",
        "sprint": CURRENT_SPRINT,
        "ui": "/ui",
        "docs": "/docs",
        "services": SERVICE_CATALOG,
    }
