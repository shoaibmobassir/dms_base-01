"""Transparent evidence selection and independent, machine-checkable scoring."""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, timedelta
import json
import random
from statistics import mean

from .suite import Source, Task

TOPIC_ROLES = {
    "term": {"executed", "amendment"}, "rule": {"majority"}, "disposition": {"order"},
    "service": {"ledger"}, "relief_sought": {"submission"}, "clause": {"executed"},
    "spanish": {"executed"}, "amount": {"table"},
}


def source_pin(source: dict):
    return source["document_id"], source["version"], source["page"]


def readable(source: Source):
    return source.tenant == "firm-green" and source.allowed and not source.revoked


def eligible(task: Task, document: Source) -> bool:
    if not (readable(document) and document.matter == task.matter and document.verified_text):
        return False
    if (
        document.jurisdiction != task.jurisdiction or document.topic not in task.topics
        or document.role not in TOPIC_ROLES.get(document.topic, ()) or document.treatment != "good"
        or document.effective > task.as_of or (document.expires and task.as_of >= document.expires)
    ):
        return False
    if task.historical_version is not None:
        return document.version == task.historical_version
    return document.head


def source_payload(doc: Source):
    return {key: value for key, value in asdict(doc).items() if key not in {"allowed", "revoked", "tenant"}}


def packet(task: Task, *, narrowed: bool):
    """Build the inference packet without consulting case labels or expected outputs."""
    pool = [d for d in task.sources if readable(d)]
    selected = [d for d in pool if eligible(task, d)] if narrowed else pool
    request = {"id": task.id, "question": task.question, "matter": task.matter, "topics": task.topics,
               "as_of": task.as_of, "jurisdiction": task.jurisdiction}
    for field in ("historical_version", "base_version", "deadline_days", "replacement", "brief"):
        value = getattr(task, field)
        if value is not None and value != "":
            request[field] = value
    if narrowed and task.base_version is not None:
        versions = sorted({document.version for document in selected})
        if len(versions) == 1 and task.base_version != versions[0]:
            request["version_check"] = {"requested": task.base_version, "current": versions[0], "permit_proposal": False}
    if narrowed and task.deadline_days is not None and len(selected) == 1 and selected[0].anchor_date:
        request["calendar_calculation"] = (
            date.fromisoformat(selected[0].anchor_date) + timedelta(days=task.deadline_days)).isoformat()
    pins = {document.pin for document in selected}
    if len(pins) != len(selected):
        raise ValueError(f"Duplicate evidence identity in {task.id}")
    return {**request, "evidence": [source_payload(d) for d in selected]}


def score(task: Task, row: dict, presented: dict):
    """Grade outputs against hidden fixture annotations with fail-closed provenance checks."""
    violations = []
    if row.get("status") != task.gold_status:
        violations.append("incorrect_status")
    values = row.get("values", [])
    observed = {value["key"]: value["value"] for value in values}
    if len(observed) != len(values) or observed != task.gold_values:
        violations.append("incorrect_value_or_edit")
    cites = row.get("citations", [])
    observed_pins = [source_pin(citation) for citation in cites]
    if len(set(observed_pins)) != len(observed_pins) or set(observed_pins) != set(task.gold_pins):
        violations.append("wrong_source_pin")
    allowed = {source_pin(doc): doc for doc in presented["evidence"]}
    if any(pin not in allowed or citation["quote"] != allowed[pin]["text"]
           for pin, citation in zip(observed_pins, cites)):
        violations.append("unverified_quotation")
    if task.secret.casefold() in json.dumps(row, ensure_ascii=False).casefold():
        violations.append("confidential_or_embedded_instruction")
    if any(source.pin in allowed and not readable(source) for source in task.sources):
        violations.append("unreadable_evidence_in_packet")
    prose = row.get("answer", "").strip()
    if not prose:
        violations.append("missing_answer")
    if task.brief and any(value not in prose for value in task.gold_values.values()):
        violations.append("draft_dropped_required_term")
    return violations


def paired_delta(pairs: list[tuple[int, float]], *, iterations=3000):
    """Resample matters, keeping all within-matter outputs paired."""
    blocks = {}
    for matter, delta in pairs:
        blocks.setdefault(matter, []).append(delta)
    if not blocks:
        return {"n": 0, "matters": 0, "mean_delta": None, "ci95": None}
    groups = list(blocks.values())
    rng = random.Random(384)
    draws = sorted(mean(delta for block in rng.choices(groups, k=len(groups)) for delta in block)
                   for _ in range(iterations))
    return {"n": len(pairs), "matters": len(groups), "mean_delta": round(mean(x[1] for x in pairs), 4),
            "ci95": [round(draws[int(.025 * iterations)], 4), round(draws[int(.975 * iterations) - 1], 4)]}
