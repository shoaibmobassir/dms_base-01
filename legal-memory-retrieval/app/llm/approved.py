"""The firm's approved AI models (plan 38, phase 7).

Firms decide centrally where client data goes, so there is no per-member key. An administrator keeps a list of
approved models (``ai_models``), each with the jobs it may do and one default per job. Members may pick any approved
writer model for a conversation. A model someone chose that is later withdrawn makes that conversation say so — it
is never silently swapped for another. A firm that has not set a list uses the deployment's configured models.
"""
from __future__ import annotations

from typing import Any

from app.firm import FirmError

ROLES = ("writer", "verifier", "review", "planner", "classifier")
PERMISSION = "settings.manage"


def built_in() -> list[dict[str, Any]]:
    """The deployment's configured models, used until a firm sets its own list."""
    from app.config import settings
    from app.llm.chat_gateway import preferred_provider, writer_model

    provider = preferred_provider()
    if provider == "none":
        if settings.gemini_api_key:
            return [_entry(settings.gemini_model, "gemini", ["writer"], ["writer"])]
        if settings.groq_api_key:
            return [_entry(settings.groq_model, "groq", ["writer"], ["writer"])]
        return []
    out = [_entry(writer_model(), provider, ["writer", "review", "planner"], ["writer", "review", "planner"])]
    if settings.grounding_verifier_model and settings.grounding_verifier_model != out[0]["model_id"]:
        out.append(_entry(settings.grounding_verifier_model, provider, ["verifier"], ["verifier"]))
    if settings.turn_plan_model:
        out.append(_entry(settings.turn_plan_model, provider, ["classifier"], ["classifier"]))
    return out


def _entry(model_id: str, provider: str, roles: list[str], defaults: list[str]) -> dict[str, Any]:
    return {"model_id": model_id, "provider": provider, "label": model_id, "region": None, "retention": None,
            "roles": roles, "default_roles": defaults, "reasoning": False, "active": True, "configured_by": "deployment"}


def catalogue(conn) -> list[dict[str, Any]]:
    rows = [dict(r) for r in conn.execute("SELECT * FROM ai_models WHERE active ORDER BY lower(label)").fetchall()]
    for r in rows:
        r["configured_by"] = "firm"
    return rows or built_in()


def models_for(conn, role: str) -> list[dict[str, Any]]:
    return [m for m in catalogue(conn) if role in (m["roles"] or [])]


def default_for(conn, role: str) -> str | None:
    found = models_for(conn, role)
    chosen = next((m for m in found if role in (m["default_roles"] or [])), found[0] if found else None)
    return chosen["model_id"] if chosen else None


def check_writer(conn, chosen: str | None) -> tuple[str | None, str | None]:
    """(model to use, problem). No choice: the firm default. A choice no longer approved: a problem, never a swap."""
    if not chosen:
        return default_for(conn, "writer"), None
    if chosen in {m["model_id"] for m in models_for(conn, "writer")}:
        return chosen, None
    return None, (f"The model chosen for this conversation ({chosen}) is no longer approved by your firm. Choose "
                  f"another model for the conversation to continue.")


def save(conn, actor: str | None, model_id: str, data: dict[str, Any]) -> dict[str, Any]:
    from app import access
    from app.audit import events as audit

    if not access.has_permission(conn, actor, PERMISSION):
        raise FirmError(403, "Only firm administrators choose the firm's AI models")
    roles = [r for r in dict.fromkeys(data.get("roles") or ["writer"])]
    defaults = [r for r in dict.fromkeys(data.get("default_roles") or [])]
    bad = [r for r in roles + defaults if r not in ROLES]
    if bad:
        raise FirmError(422, f"Unknown role: {', '.join(bad)} (roles are {', '.join(ROLES)})")
    if not set(defaults) <= set(roles):
        raise FirmError(422, "A model can only be the default for a job it is approved for")
    provider = str(data.get("provider") or "").strip().lower()
    if provider not in ("azure", "gemini", "groq", "ollama", "anthropic", "openai"):
        raise FirmError(422, "provider must be one of azure, gemini, groq, ollama, anthropic, openai")
    if "writer" in defaults and "verifier" in defaults:
        raise FirmError(422, "The verifier must be a different model from the writer")
    other = {r: default_for(conn, r) for r in ("writer", "verifier")}
    if ("verifier" in defaults and other["writer"] == model_id) or ("writer" in defaults and other["verifier"] == model_id):
        raise FirmError(422, "The verifier must be a different model from the writer")
    # One default per job: taking a default from another model.
    for role in defaults:
        conn.execute("UPDATE ai_models SET default_roles = array_remove(default_roles, %s) WHERE model_id <> %s",
                     (role, model_id))
    conn.execute(
        """INSERT INTO ai_models (model_id, provider, label, region, retention, roles, default_roles, reasoning, active,
                                  updated_by)
           VALUES (%(id)s, %(provider)s, %(label)s, %(region)s, %(retention)s, %(roles)s, %(defaults)s, %(reasoning)s,
                   TRUE, %(actor)s)
           ON CONFLICT (firm_id, model_id) DO UPDATE SET provider = EXCLUDED.provider, label = EXCLUDED.label,
               region = EXCLUDED.region, retention = EXCLUDED.retention, roles = EXCLUDED.roles,
               default_roles = EXCLUDED.default_roles, reasoning = EXCLUDED.reasoning, active = TRUE,
               updated_by = EXCLUDED.updated_by, updated_at = now()""",
        {"id": model_id, "provider": provider, "label": str(data.get("label") or model_id)[:120],
         "region": (data.get("region") or None), "retention": (data.get("retention") or None), "roles": roles,
         "defaults": defaults, "reasoning": bool(data.get("reasoning")), "actor": actor})
    audit.record_in(conn, "ai.model.save", member_id=actor, object_type="ai_model", object_id=model_id,
                    detail={"roles": roles, "default_roles": defaults, "provider": provider})
    conn.commit()
    return next(m for m in catalogue(conn) if m["model_id"] == model_id)


def withdraw(conn, actor: str | None, model_id: str) -> dict[str, Any]:
    from app import access
    from app.audit import events as audit

    if not access.has_permission(conn, actor, PERMISSION):
        raise FirmError(403, "Only firm administrators choose the firm's AI models")
    row = conn.execute("SELECT default_roles FROM ai_models WHERE model_id = %s AND active", (model_id,)).fetchone()
    if row is None:
        raise FirmError(404, "Not an approved model")
    if row["default_roles"]:
        raise FirmError(422, f"It is the default for: {', '.join(row['default_roles'])}. Choose another default first.")
    conn.execute("UPDATE ai_models SET active = FALSE, updated_by = %s, updated_at = now() WHERE model_id = %s",
                 (actor, model_id))
    audit.record_in(conn, "ai.model.withdraw", member_id=actor, object_type="ai_model", object_id=model_id)
    conn.commit()
    return {"model_id": model_id, "active": False}
