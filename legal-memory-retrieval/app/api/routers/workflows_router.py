"""
Workflow API Router: Endpoints for Legal Playbooks and Declarative AI Execution.
Clean-room independent implementation.
"""

import asyncio
import logging
from typing import Any
from uuid import uuid4

from psycopg.types.json import Jsonb

from app import access
from app.audit import events as audit
from app.db.connection import connect
from app.db.firm_context import firm_scope
from app.llm.approved import check_writer, models_for
from app.observability.request_id import current_request_id
from fastapi import APIRouter, Depends, HTTPException

from app.auth.deps import resolve_member
from pydantic import BaseModel, Field

from app.workflows.catalog_loader import get_catalog_loader
from app.workflows.engine import WorkflowError, get_workflow_engine, validate_inputs

router = APIRouter(tags=["Legal Workflows"])

logger = logging.getLogger(__name__)


class RunWorkflowRequest(BaseModel):
    workflow_id: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    provider: str | None = None
    model: str | None = None


@router.get("/health")
async def health():
    return {"status": "ok", "service": "legal_workflows"}


@router.get("/")
async def list_workflows():
    """Lists all available legal workflow playbooks."""
    loader = get_catalog_loader()
    wfs = loader.list_workflows()
    return [
        {
            "id": w.id,
            "title": w.title,
            "description": w.description,
            "category": w.category,
            "inputs": w.inputs,
            "step_count": len(w.steps),
            "digest": w.digest,
        }
        for w in wfs
    ]


@router.get("/{workflow_id}")
async def get_workflow_details(workflow_id: str):
    """Retrieves full definition and step schema for a playbook."""
    loader = get_catalog_loader()
    wf = loader.get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return {
        "id": wf.id,
        "title": wf.title,
        "description": wf.description,
        "category": wf.category,
        "digest": wf.digest,
        "inputs": wf.inputs,
        "steps": [
            {
                "id": s.id,
                "type": s.type,
                "title": s.title,
                "query": s.query,
                "prompt": s.prompt,
            }
            for s in wf.steps
        ],
    }



@router.get("/runs/recent")
def recent_runs(member_id: str | None = Depends(resolve_member)):
    """A member's recent runs, including failed and interrupted runs."""
    with connect() as conn:
        _mark_interrupted(conn, member_id)
        return conn.execute(
            f"""SELECT run_id, workflow_id, status, created_at, updated_at, error_code, request_id
                FROM workflow_runs WHERE member_id = %s AND {firm_scope()} ORDER BY created_at DESC LIMIT 50""",
            (member_id,),
        ).fetchall()


def _mark_interrupted(conn, member_id: str | None) -> None:
    # An HTTP worker may have stopped between checkpoints. Treat an overdue run as interrupted.
    conn.execute(
        f"""UPDATE workflow_runs SET status = 'error', error_code = 'interrupted', updated_at = now()
            WHERE status = 'running' AND updated_at < now() - interval '10 minutes'
              AND member_id = %s AND {firm_scope()}""",
        (member_id,),
    )


def _save_progress(run_id: str, member_id: str, outputs: dict, final_output: str | None = None,
                   status: str | None = None) -> None:
    with connect() as conn:
        conn.execute(
            f"""UPDATE workflow_runs SET step_outputs = %s, updated_at = now(),
                    status = %s, final_output = %s WHERE run_id = %s AND member_id = %s
                      AND status = 'running' AND {firm_scope()}""",
            (Jsonb(outputs), status or ("running" if final_output is None else "completed"), final_output or "",
             run_id, member_id),
        )


def _definition(conn, member_id: str, workflow_id: str):
    """A shipped catalog workflow, or one built in the Library (PBK-…) that the member may read."""
    if workflow_id.upper().startswith("PBK-"):
        from app.workflows.library_runner import definition

        try:
            wf, pb = definition(conn, member_id, workflow_id)
        except WorkflowError as exc:
            if exc.code == "not_found":
                raise HTTPException(status_code=404, detail="Workflow not found") from exc
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return wf, pb["version"]
    wf = get_catalog_loader().get_workflow(workflow_id.removeprefix("WF:"))
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return wf, None


def _execute(wf, inputs: dict, run_id: str, member_id: str, model: str | None, request_id: str,
             prior_outputs: dict | None = None) -> None:
    try:
        engine = get_workflow_engine()
        result = asyncio.run(asyncio.wait_for(
            engine.run_workflow(wf, inputs, member_id, model=model, run_id=run_id, prior_outputs=prior_outputs,
                                checkpoint=lambda outputs: _save_progress(run_id, member_id, outputs)),
            timeout=300,
        ))
        _save_progress(run_id, member_id, result.step_outputs, result.final_output,
                       status="waiting" if result.status == "waiting" else None)
    except Exception as exc:
        code = exc.code if isinstance(exc, WorkflowError) else "timeout" if isinstance(exc, TimeoutError) else "step_failed"
        with connect() as conn:
            conn.execute(
                f"""UPDATE workflow_runs SET status = 'error', error_code = %s, updated_at = now()
                    WHERE run_id = %s AND member_id = %s AND {firm_scope()}""",
                (code, run_id, member_id),
            )
        audit.record("workflow.finish", member_id=member_id, object_type="workflow_run", object_id=run_id,
                     detail={"workflow_id": wf.id, "request_id": request_id, "status": "error", "error_code": code})
        logger.warning("Workflow %s failed: %s (%s)", run_id, code, type(exc).__name__)
        document_error = code in ("document_unresolved", "document_unreadable", "skill_unavailable")
        raise HTTPException(status_code=422 if document_error else 502, detail={
            "run_id": run_id, "code": code,
            "message": str(exc) if document_error else "A workflow step failed. Open the run to see completed steps.",
        }) from exc
    audit.record("workflow.finish", member_id=member_id, object_type="workflow_run", object_id=run_id,
                 detail={"workflow_id": wf.id, "request_id": request_id, "status": result.status})


@router.post("/run")
def run_workflow(req: RunWorkflowRequest, member_id: str | None = Depends(resolve_member)):
    """Run an approved workflow and persist its progress and outcome."""
    if not member_id:
        raise HTTPException(status_code=401, detail="Sign in to run a workflow.")
    with connect() as conn:
        wf, pb_version = _definition(conn, member_id, req.workflow_id)
    try:
        inputs = validate_inputs(wf, req.inputs)
    except WorkflowError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if req.provider and req.provider.lower() not in {"azure", "azure_openai", "azure-openai"}:
        raise HTTPException(status_code=422, detail="Use the firm's approved writer model.")

    run_id = f"RUN-{uuid4().hex.upper()}"
    request_id = current_request_id()
    with connect() as conn:
        model, problem = check_writer(conn, req.model)
        if problem:
            raise HTTPException(status_code=422, detail=problem)
        if model and any(m["model_id"] == model and m["provider"] != "azure" for m in models_for(conn, "writer")):
            raise HTTPException(status_code=422, detail="Workflows require an approved Azure writer model.")
        conn.execute(
            """INSERT INTO workflow_runs (run_id, member_id, workflow_id, workflow_digest, request_id, status, inputs,
                                          playbook_version)
               VALUES (%s, %s, %s, %s, %s, 'running', %s, %s)""",
            (run_id, member_id, wf.id, wf.digest, request_id, Jsonb(inputs), pb_version),
        )
        if pb_version is not None:
            conn.execute("INSERT INTO playbook_uses (playbook_id, version, member_id, surface) VALUES (%s, %s, %s, 'workflow')",
                         (wf.id, pb_version, member_id))
    audit.record("workflow.start", member_id=member_id, object_type="workflow_run", object_id=run_id,
                 detail={"workflow_id": wf.id, "request_id": request_id, "workflow_digest": wf.digest})
    _execute(wf, inputs, run_id, member_id, model, request_id)
    return get_workflow_run(run_id, member_id)


@router.get("/runs/{run_id}")
def get_workflow_run(run_id: str, member_id: str | None = Depends(resolve_member)):
    """Recheck access before serving a member's saved output."""
    with connect() as conn:
        _mark_interrupted(conn, member_id)
        run = conn.execute(
            f"SELECT * FROM workflow_runs WHERE run_id = %s AND member_id = %s AND {firm_scope()}",
            (run_id, member_id),
        ).fetchone()
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        for step in run["step_outputs"].values():
            for document_id in step.get("document_ids", ()):
                try:
                    access.require_document_level(conn, member_id, document_id, "read", via="workflow")
                except access.AccessError as exc:
                    raise HTTPException(status_code=404, detail="Run not found") from exc
            versions = [version for version in step.get("version_ids", ()) if version]
            if versions:
                found = conn.execute(
                    "SELECT count(*) AS visible FROM document_versions WHERE version_id = ANY(%s) AND deleted_at IS NULL",
                    (versions,),
                ).fetchone()["visible"]
                if found != len(set(versions)):
                    raise HTTPException(status_code=404, detail="Run not found")
    run.pop("firm_id")
    if run["workflow_id"].startswith("PBK-"):
        with connect() as conn:
            row = conn.execute("SELECT title FROM playbooks WHERE playbook_id = %s", (run["workflow_id"],)).fetchone()
        run["title"] = row["title"] if row else run["workflow_id"]
    else:
        wf = get_catalog_loader().get_workflow(run["workflow_id"])
        run["title"] = wf.title if wf else run["workflow_id"]
    return run


class ContinueRequest(BaseModel):
    decision: str = Field(default="approve", pattern="^(approve|retry)$")
    note: str = Field(default="", max_length=2000)


@router.post("/runs/{run_id}/continue")
def continue_run(run_id: str, req: ContinueRequest, member_id: str | None = Depends(resolve_member)):
    """Continue a run: past a lawyer review checkpoint (approve, with an optional note), or from the step that failed
    or was interrupted (retry). Finished steps are kept and not run again. A Library workflow that changed since the
    run started is not silently switched: the run keeps the version it started with or stops."""
    if not member_id:
        raise HTTPException(status_code=401, detail="Sign in to run a workflow.")
    with connect() as conn:
        _mark_interrupted(conn, member_id)
        run = conn.execute(f"SELECT * FROM workflow_runs WHERE run_id = %s AND member_id = %s AND {firm_scope()}",
                           (run_id, member_id)).fetchone()
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        wf, pb_version = _definition(conn, member_id, run["workflow_id"])
        if wf.digest != run["workflow_digest"]:
            raise HTTPException(status_code=409, detail="The workflow changed since this run started; start a new run "
                                                        "to use the new version.")
        outputs = dict(run["step_outputs"] or {})
        if req.decision == "approve":
            if run["status"] != "waiting":
                raise HTTPException(status_code=409, detail="This run is not waiting for a review.")
            waiting = [k for k, v in outputs.items() if v.get("status") == "waiting"]
            for k in waiting:
                outputs[k] = {**outputs[k], "status": "completed", "approved_by": member_id, "note": req.note.strip()}
        else:
            if run["status"] != "error":
                raise HTTPException(status_code=409, detail="Only a failed or interrupted run can be retried.")
            outputs = {k: v for k, v in outputs.items() if v.get("status", "completed") == "completed"}
        model, _ = check_writer(conn, None)
        conn.execute(f"""UPDATE workflow_runs SET status = 'running', error_code = NULL, updated_at = now(),
                             step_outputs = %s WHERE run_id = %s AND member_id = %s AND {firm_scope()}""",
                     (Jsonb(outputs), run_id, member_id))
    audit.record("workflow.continue", member_id=member_id, object_type="workflow_run", object_id=run_id,
                 detail={"decision": req.decision, "workflow_id": wf.id})
    _execute(wf, run["inputs"], run_id, member_id, model, run["request_id"], prior_outputs=outputs)
    return get_workflow_run(run_id, member_id)
