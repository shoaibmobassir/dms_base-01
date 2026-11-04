"""Risk flags in reviews, always against a stated position; a lawyer can override one (plan 38, phase 5.2)."""
from __future__ import annotations

import io
import json
import re

import openpyxl
import pytest

from app.db.connection import connect
from app.tabular import runner
from tests.conftest import as_member
from tests.test_tabular import _review, reviews  # noqa: F401  (fixtures)
from tests.test_workspaces import _ok, _project, _upload, cast, made  # noqa: F401  (fixtures)


class FlaggingModel:
    """Answers with the first words of the first passage; for a question with a POSITION it also flags: "problem"
    when the passage mentions 'unlimited', else "standard"."""

    def __init__(self):
        self.prompts: list[str] = []

    def __call__(self, model):
        def call(messages):
            prompt = messages[-1]["content"]
            self.prompts.append(prompt)
            questions = re.findall(r"^(\d+)\. (.*)$", prompt.split("PASSAGES:")[0], re.M)
            first = re.search(r"^\[1\](?: \(page \d+\))? (.+)$", prompt, re.M)
            words = " ".join(first.group(1).split()[:8]) if first else ""
            answers = []
            for q, text in questions:
                a = {"q": int(q), "answer": words, "quote": words, "passage": 1, "not_found": not words}
                if "POSITION:" in text:
                    bad = "unlimited" in prompt.lower()
                    a.update(flag="problem" if bad else "standard",
                             flag_reason="Liability is unlimited, against a cap of fees." if bad else "Capped at fees, as required.")
                answers.append(a)
            return json.dumps({"answers": answers})
        return call


@pytest.fixture
def model(monkeypatch):
    fake = FlaggingModel()
    monkeypatch.setattr(runner, "llm_factory", fake)
    monkeypatch.setattr(runner, "start", lambda review_id, workers=None: runner.run_now(review_id))
    return fake


COLS = [{"label": "Cap", "question": "What is the limit of liability?", "assess": "risk",
         "risk_position": "Liability capped at 100% of annual fees"},
        {"label": "Law", "question": "Which law governs?"}]


def _setup(client, who, made, reviews):
    pid = _project(client, who, made)["project_id"]
    ok, _, _ = _upload(client, who, made, kind="project", cid=pid, body=b"E2E-TMP Liability is capped at the annual fees paid.")
    bad, _, _ = _upload(client, who, made, kind="project", cid=pid, body=b"E2E-TMP Liability of the supplier is unlimited.")
    view = _review(client, who, reviews, title="Caps", kind="project", id=pid, document_ids=[ok, bad], columns=COLS)
    return _ok(client.get(f"/api/tabular/reviews/{view['review_id']}", headers=as_member(who))), ok, bad


def test_flags_are_judged_against_the_stated_position_and_only_where_asked(client, cast, made, model, reviews):
    view, ok, bad = _setup(client, cast["outsider"], made, reviews)
    cap, law = view["columns"]
    assert cap["assess"] == "risk" and cap["risk_position"] == "Liability capped at 100% of annual fees"
    assert all("POSITION: Liability capped at 100% of annual fees" in p for p in model.prompts)
    rows = {r["document_id"]: r["row_id"] for r in view["rows"]}
    cells = {(c["row_id"], c["column_id"]): c for c in view["cells"]}
    assert cells[(rows[ok], cap["column_id"])]["flag"] == "standard"
    flagged = cells[(rows[bad], cap["column_id"])]
    assert flagged["flag"] == "problem" and flagged["flag_by"] == "model" and "unlimited" in flagged["flag_reason"]
    assert cells[(rows[ok], law["column_id"])]["flag"] is None  # a column that does not assess has no flag


def test_a_flag_needs_a_position(client, cast, made, model, reviews):
    pid = _project(client, cast["outsider"], made)["project_id"]
    r = client.post("/api/tabular/reviews", headers=as_member(cast["outsider"]),
                    json={"title": "x", "kind": "project", "id": pid, "document_ids": [],
                          "columns": [{"label": "Cap", "question": "Cap?", "assess": "risk"}]})
    assert r.status_code == 422 and "position" in r.text


def test_a_lawyer_overrides_a_flag_audited_and_the_export_says_who_judged(client, cast, made, model, reviews):
    who = cast["outsider"]
    view, ok, bad = _setup(client, who, made, reviews)
    rid, cap = view["review_id"], view["columns"][0]
    row_bad = next(r["row_id"] for r in view["rows"] if r["document_id"] == bad)
    url = f"/api/tabular/reviews/{rid}/cells/{row_bad}/{cap['column_id']}/flag"
    after = _ok(client.put(url, json={"flag": "attention", "reason": "Unlimited only for fraud — acceptable."},
                           headers=as_member(who)))
    cell = next(c for c in after["cells"] if c["row_id"] == row_bad and c["column_id"] == cap["column_id"])
    assert cell["flag"] == "attention" and cell["flag_by"] == "lawyer" and cell["model_flag"] == "problem"
    with connect() as conn:
        audit = conn.execute("SELECT detail FROM audit_events WHERE action = 'tabular.flag.override' AND object_id = %s "
                             "ORDER BY seq DESC LIMIT 1", (rid,)).fetchone()
    assert audit["detail"]["flag"] == "attention" and audit["detail"]["model_flag"] == "problem"
    xlsx = client.get(f"/api/tabular/reviews/{rid}/export.xlsx", headers=as_member(who))
    ws = openpyxl.load_workbook(io.BytesIO(xlsx.content))["Review"]
    head = [c.value for c in ws[1]]
    assert "Cap — flag" in head and head[head.index("Cap — flag") + 1].endswith("(against: Liability capped at 100% of annual fees)")
    values = {ws.cell(row=i, column=2).value: [c.value for c in ws[i]] for i in range(2, ws.max_row + 1)}
    assert values[bad][head.index("Cap — flag")] == "attention (lawyer)"
    assert values[ok][head.index("Cap — flag")] == "standard (AI assessment)"
    cleared = _ok(client.put(url, json={"flag": None}, headers=as_member(who)))
    back = next(c for c in cleared["cells"] if c["row_id"] == row_bad and c["column_id"] == cap["column_id"])
    assert back["flag"] == "problem" and back["flag_by"] == "model"


def test_changing_the_position_makes_the_columns_answers_stale(client, cast, made, model, reviews):
    who = cast["outsider"]
    view, _, _ = _setup(client, who, made, reviews)
    cap = view["columns"][0]
    after = _ok(client.patch(f"/api/tabular/reviews/{view['review_id']}/columns/{cap['column_id']}",
                             json={"risk_position": "Liability capped at 200% of annual fees"}, headers=as_member(who)))
    assert {c["status"] for c in after["cells"] if c["column_id"] == cap["column_id"]} == {"stale"}
    assert {c["status"] for c in after["cells"] if c["column_id"] != cap["column_id"]} == {"done"}
