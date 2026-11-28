"""Version-history evidence for Ask: routing, the off switch, and change-record passages."""
from datetime import datetime, timezone

from app.km import history
from app.retrieval.version_timeline import route

OLD = ("The aggregate liability of the Company under this Clause and under the Warranties shall not exceed "
       "an amount equal to thirty five per cent of the Subscription Price payable by the Subscriber at completion.")
NEW = ("The aggregate liability of the Company under this Clause and under the Warranties shall not exceed "
       "an amount equal to fifty per cent of the Subscription Price payable by the Subscriber at completion.")


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class _Conn:
    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    def execute(self, *_a, **_k):
        self.calls += 1
        return _Rows(self.rows)


def _row(v, text, h):
    return {"version_number": v, "version_status": "draft", "created_at": datetime(2026, 10, 30, 18, 0, v, tzinfo=timezone.utc),
            "section_id": "6.3", "text": text, "text_hash": h}


def test_router_covers_how_lawyers_ask():
    for q in ("What changed in the cap?", "What did the clause used to say?", "Show me the earlier draft wording",
              "How has the indemnity cap changed?", "version history of this agreement"):
        assert route(q) == "history", q
    assert route("In the first draft, what did section 6.3 say?") == "asof"
    assert route("What is the indemnity cap?") == "current"


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("ASK_VERSION_HISTORY", raising=False)
    conn = _Conn([])
    assert history.history_passages(conn, "What changed in the cap?", [{"document_id": "DOC-1"}]) == []
    assert conn.calls == 0


def test_change_record_passage(monkeypatch):
    monkeypatch.setenv("ASK_VERSION_HISTORY", "1")
    conn = _Conn([_row(1, OLD, "a"), _row(2, NEW, "b")])
    out = history.history_passages(conn, "What changed in the indemnity cap?", [{"document_id": "DOC-1", "title": "SSA", "score": 1.0}])
    assert len(out) == 1
    text = out[0]["text"]
    assert "thirty five" in text and "fifty per cent" in text and text.index("Version 1") < text.index("Version 2")
    assert out[0]["document_id"] == "DOC-1" and "version history" in out[0]["section_title"]


def test_current_question_reads_nothing(monkeypatch):
    monkeypatch.setenv("ASK_VERSION_HISTORY", "1")
    conn = _Conn([])
    assert history.history_passages(conn, "What is the indemnity cap?", [{"document_id": "DOC-1"}]) == []
    assert conn.calls == 0
