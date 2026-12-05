"""Chat over a review checks its citations twice (plan 38, phase 5.3): a cell's quote was verified against its
document when the review ran, and a citation of the cell in an answer is checked against that document again and
opens the document's passage, not only the cell."""
from __future__ import annotations

import json

from app.chat import agent
from tests.test_tabular import _review, model, reviews  # noqa: F401  (fixtures)
from tests.test_workspaces import _ok, _project, _upload, cast, made  # noqa: F401  (fixtures)
from tests.conftest import as_member


def test_a_cited_cell_is_checked_against_its_document_and_points_at_it(client, cast, made, model, reviews, monkeypatch):
    who = cast["outsider"]
    pid = _project(client, who, made)["project_id"]
    doc, _, _ = _upload(client, who, made, kind="project", cid=pid,
                        body=b"E2E-TMP The notice period is ninety days from the date of notice.")
    rid = _review(client, who, reviews, title="Notice", kind="project", id=pid, document_ids=[doc],
                  columns=[{"label": "Notice", "question": "What is the notice period?"}])["review_id"]
    view = _ok(client.get(f"/api/tabular/reviews/{rid}", headers=as_member(who)))
    quote = view["cells"][0]["citations"][0]["quote"]
    answer = view["cells"][0]["answer"]

    monkeypatch.setattr(agent.settings, "grounding_enabled", False)
    replies = iter([
        {"content": "", "tool_calls": [{"id": "c1", "function": {"name": "read_review_cells",
                                                                 "arguments": json.dumps({"review_id": rid})}}]},
        None,
    ])
    seen: dict = {}

    def model_reply(messages, tools, model=None):
        reply = next(replies)
        if reply is not None:
            return reply
        cells = json.loads([m for m in messages if m.get("role") == "tool"][-1]["content"])
        seen.update(cells)
        slug = cells["cells"][0]["doc_id"]
        cites = [{"ref": 1, "doc_id": slug, "quotes": [{"quote": quote}]},
                 {"ref": 2, "doc_id": slug, "quotes": [{"quote": answer}]}]
        return {"content": f"The notice period is ninety days [1]. The review says so [2].\n<CITATIONS>{json.dumps(cites)}"
                           f"</CITATIONS>", "tool_calls": []}

    monkeypatch.setattr(agent, "_call_llm", model_reply)
    out = agent.run_chat_agent_sync(None, "What does the review say about notice?", [], {}, member_id=who)
    assert seen["cells"][0]["source_document_id"] == doc and seen["cells"][0]["quote_verified"] is True
    by_ref = {c["ref"]: c for c in out["citations"]}
    good, bad = by_ref[1], by_ref[2]
    assert good["document_id"] == doc  # the panel opens the contract, at the passage
    assert good["quotes"][0]["verification"]["verified"] is True and good["verified"] is True
    assert bad["verified"] is False  # the cell's summary is not a quote of the document
