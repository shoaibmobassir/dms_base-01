"""Opt-in product-shaped experiments. No default production behavior changes."""
from __future__ import annotations

import re
import time
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from app.km import answer, decisions
from app.km.panel import _matter_rows
from app.km.scope import ACL_SQL, _fetch, resolve_scope
from ask_public_rulings import read_end_sections
from ask_scale_eval import author_first

# These intents ask for a recorded relationship to a named matter. Referencing
# precedent or a follow-up in a broad research question is not enough to route it.
RELATION_QUERIES = (
    (re.compile(r"^(?=.*\b(?:related|other|which)\b)(?=.*\bsame client\b)", re.I), "same_client", "same client"),
    (re.compile(r"^(?=.*\b(?:related|which|other)\b)(?=.*\bsimilar facts\b)", re.I), "similar_facts", "similar facts"),
    (re.compile(r"\bprecedents? for\b", re.I), "precedent_for", "precedent"),
    (re.compile(r"\bfollow[ -]up to\b", re.I), "follow_up_to", "follow-up"),
)
MODES = ("current", "relationships", "clean-abstention", "combined", "bounded", "judicial", "verbatim-fields")
LEGAL_REVIEW = """
For a court or tribunal question, identify the requested disposition or finding in one direct sentence, then cite
the deciding body's paragraph or operative order. A submission or a description of what a lower authority said
cannot establish what this body decided. Verify the speaker explicitly. Where helpful, give one short reason
from the deciding body. Keep distinct issues, forums and stages separate. If the question asks whether relief was
granted, denied, awarded, remitted or otherwise disposed of, read the operative order before answering; use the
order's actual language for negative relief. For questions asking for a measured amount against a benchmark,
give both figures and label each. Avoid unrelated history and tautological discussion about file names.
"""
COURT_OPINION = re.compile(r"^Opinion of the Court\s*$", re.IGNORECASE | re.MULTILINE)


def court_opinion_bounds(pages: list[str]) -> tuple[int, int] | None:
    numbers = [number for number, page in enumerate(pages, 1)
               if COURT_OPINION.search("\n".join(line.strip() for line in page.splitlines()[:10]))]
    if numbers and numbers == list(range(numbers[0], numbers[-1] + 1)):
        return numbers[0], numbers[-1]
    return None


VERBATIM_FIELDS = """
When a question asks for a value recorded in an executed document, reproduce the source value exactly in the
answer, including defined terms, dates, names, numbers, and punctuation. Put any explanation or qualification
outside the quoted value. For multiple requested values, identify each by its source and preserve each wording.
"""


def _linked(conn, anchor, member_id, relation):
    return _fetch(
        conn,
        f"""
        SELECT DISTINCT m.matter_id
        FROM relationships r
        JOIN matters m ON m.firm_id = r.firm_id AND m.matter_id = r.target_id
        JOIN permissions p ON p.firm_id = m.firm_id AND p.matter_id = m.matter_id
        WHERE r.source_id = %(anchor)s AND r.rel_type = %(relation)s AND r.target_id <> r.source_id
          AND r.firm_id = nullif(current_setting('app.firm_id', true), '')
          AND {ACL_SQL}
        ORDER BY m.matter_id
        LIMIT 12
        """,
        {"anchor": anchor, "relation": relation, "member_id": member_id},
    )


def related_navigation(conn, question, member_id, scope):
    text = (question or "").strip()
    relation = next(((kind, label) for pattern, kind, label in RELATION_QUERIES if pattern.search(text)), None)
    if not relation or len(text) > 250 or re.search(r"\b(?:and|then) (?:explain|summarize|compare|tell|describe)\b", text, re.I):
        return None
    started = time.perf_counter()
    resolved = resolve_scope(conn, text, scope, member_id)
    if resolved.unresolved or resolved.kind != "matter" or len(resolved.matter_ids) != 1:
        return None
    kind, label = relation
    anchor = resolved.matter_ids[0]
    ids = [x["matter_id"] for x in _linked(conn, anchor, member_id, kind)]
    visible = _matter_rows(conn, ids, member_id)
    rows = [{**visible[i], "relation": "related", "why": f"{label} link"} for i in ids if i in visible]
    elapsed = round((time.perf_counter() - started) * 1000, 2)
    timing = {"related_lookup_ms": elapsed, "total_ms": elapsed}
    base = answer._new_base(text, timing)
    panel = {"matters": rows, "documents": [], "people": []}
    base.update(
        status="answered" if rows else "not_found",
        reason="linked_matters" if rows else "no_linked_matters",
        provider="records", abstained=not rows, resolved_scope=resolved.to_dict(), panel=panel,
        answer=f"Found {len(rows)} linked matter{'s' if len(rows) != 1 else ''}." if rows
        else "No accessible matter has a recorded link of that type to this matter.",
    )
    return answer._Gathered(base, timing, started, text, resolved, answer.classify(text), done=True, panel=panel)


def clean_no_answer(result):
    """Replace explicitly withheld content with a clean, scoped explanation."""
    if not result.get("abstained") or result.get("reason") not in {"no_matching_matter", "no_evidence", "not_supported_by_sources"}:
        return result
    reason = result["reason"]
    result.update(
        answer=("I couldn’t find a match in the records you can open."
                if reason == "no_matching_matter" else "I couldn’t verify an answer from the available records."),
        key_finding="", citations=[], span_citations=[], hits=[], matter_cards=[], people=[], panel=None,
    )
    return result


@contextmanager
def use_variant(mode, *, opinion_bounds=None):
    if mode not in MODES:
        raise ValueError(mode)
    capture = answer.gather_evidence
    finish = answer._finish
    fetch = decisions._fetch
    graph = mode in {"relationships", "combined"}
    negative = mode in {"clean-abstention", "combined"}
    judicial = mode in {"bounded", "judicial"}

    def gather(conn, question, member_id, scope=None):
        if graph and (related := related_navigation(conn, question, member_id, scope)):
            return related
        g = capture(conn, question, member_id, scope)
        if judicial and not g.done:
            g.passages = read_end_sections(conn, member_id, g.passages, opinion_bounds=opinion_bounds)
            g.base["hits"] = g.passages
        if negative and g.done:
            clean_no_answer(g.base)
        return g

    def finalized(g, parsed, provider, model, conn=None):
        if parsed and parsed.get("status") == "not_found":
            g.timings["total_ms"] = round((time.perf_counter() - g.t0) * 1000, 1)
            g.base.update(status="not_found", provider=provider, model=model, reason="no_matching_matter", abstained=True)
            return clean_no_answer(g.base)
        return clean_no_answer(finish(g, parsed, provider, model, conn))

    with ExitStack() as stack:
        stack.enter_context(patch.object(answer, "gather_evidence", gather))
        if negative:
            stack.enter_context(patch.object(answer, "_finish", finalized))
        if judicial:
            stack.enter_context(patch.object(decisions, "_fetch",
                                            lambda conn, statement, params: fetch(conn, author_first(statement), params)))
        instructions = {"judicial": LEGAL_REVIEW, "verbatim-fields": VERBATIM_FIELDS}.get(mode)
        if instructions:
            system = answer.SYSTEM.replace("Return JSON only", instructions + "\nReturn JSON only", 1)
            stack.enter_context(patch.object(answer, "SYSTEM", system))
        yield
