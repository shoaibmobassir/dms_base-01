"""Run a workflow built in the Library (plan 43) with the same engine as the shipped catalog.

A Library workflow is a playbook of kind ``workflow``: inputs (its asks) and plain-language steps. Each step becomes
an engine step:

  search   → retrieve (the firm's records the person may read, or one input document read whole)
  analyze  → ask (the Assistant's contract and checks), reading what earlier steps wrote
  draft    → ask, as above
  skill    → ask following a saved skill's instructions (read with the person's own access; a skill they cannot
             open stops the run)
  review   → a lawyer checkpoint: the run stops ("waiting") until someone continues it
  output   → the final document: an instruction is written like an ask step; no instruction assembles the steps

The person's words are never run as template code: only ``{{input_id}}`` of a declared input is filled in; any other
brace text is kept literally.
"""
from __future__ import annotations

import hashlib
import json
import re

from app.firm import FirmError
from app.workflows.engine import WorkflowDefinition, WorkflowError, WorkflowStep

_FIELD = re.compile(r"\{\{\s*([a-z][a-z0-9_]{0,39})\s*\}\}")


def _template(text: str, fields: set[str]) -> str:
    """Jinja text where only declared inputs are variables; everything else is literal."""
    out, last = [], 0
    for m in _FIELD.finditer(text or ""):
        out.append(_raw(text[last:m.start()]))
        out.append("{{ inputs.get('%s', '') }}" % m.group(1) if m.group(1) in fields else _raw(m.group(0)))
        last = m.end()
    out.append(_raw((text or "")[last:]))
    return "".join(out)


def _raw(chunk: str) -> str:
    if not chunk or not re.search(r"[{}%#]", chunk):
        return chunk
    return "{% raw %}" + chunk.replace("{% endraw %}", "") + "{% endraw %}"


def digest(pb: dict) -> str:
    body = json.dumps({"v": pb["version"], "asks": pb.get("asks"), "steps": pb.get("steps")}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()


def definition(conn, member_id: str, playbook_id: str) -> tuple[WorkflowDefinition, dict]:
    """The engine definition for a Library workflow the member can read (and the playbook row)."""
    from app import playbooks

    try:
        pb = playbooks.get_playbook(conn, member_id, playbook_id)
    except FirmError as exc:
        raise WorkflowError("not_found", "Workflow not found") from exc
    if pb["kind"] != "workflow":
        raise WorkflowError("not_found", "Workflow not found")
    fields = {a["id"] for a in pb["asks"]}
    inputs = [{"name": a["id"], "label": a["question"], "type": "string",
               "required": a.get("kind") == "documents" or bool(a.get("required", True))} for a in pb["asks"]]
    steps: list[WorkflowStep] = []
    for st in pb["steps"]:
        kind, title, text = st["type"], st.get("title"), st.get("instruction") or ""
        if kind == "search":
            steps.append(WorkflowStep(id=st["id"], type="retrieve", title=title,
                                      query=_template(text or title or pb["title"], fields),
                                      document_input=st.get("document_input"), k=8))
        elif kind in ("analyze", "draft", "skill") or (kind == "output" and text.strip()):
            skill = None
            if kind == "skill":
                try:
                    used = playbooks.get_playbook(conn, member_id, st["playbook_id"])
                except FirmError as exc:
                    raise WorkflowError("skill_unavailable",
                                        f"Step '{title}' uses a skill you cannot open; ask its owner to share it.") from exc
                skill = used["body_md"]
            steps.append(WorkflowStep(id=st["id"], type="ask", title=title, prompt=_template(text, fields),
                                      skill=skill, use_previous=True))
        elif kind == "review":
            steps.append(WorkflowStep(id=st["id"], type="review", title=title or "Lawyer review"))
        elif kind == "output":
            parts = [f"## {s.title or s.id}\n{{{{ steps['{s.id}'].get('answer', '') }}}}"
                     for s in steps if s.type == "ask"]
            steps.append(WorkflowStep(id=st["id"], type="compose", title=title,
                                      template=f"# {_raw(pb['title'])}\n\n" + "\n\n".join(parts)))
    if not steps:
        raise WorkflowError("invalid_definition", "The workflow has no steps.")
    wf = WorkflowDefinition(id=pb["playbook_id"], title=pb["title"], description=pb.get("summary") or "",
                            category=pb.get("practice_area") or "general", inputs=inputs, steps=steps,
                            digest=digest(pb))
    return wf, pb
