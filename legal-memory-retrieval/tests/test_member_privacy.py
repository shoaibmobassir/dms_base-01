"""A person's data export and erasure (plan 38, R8.6/R8.7, doc 08 §6): held content kept and reported, everything
else of theirs removed, the firm's records intact, sign-in gone, keys off, the person row no longer naming anyone."""
from __future__ import annotations

import io
import json
import zipfile

import pytest

from app.db.connection import connect

ADMIN = "MEM-00011"
WHO = "MEM-T-ERASE"
FIRM = "FIRM-00001"


def _two_matters(conn) -> tuple[str, str]:
    rows = conn.execute("SELECT matter_id FROM matters WHERE firm_id = %s AND archived_at IS NULL ORDER BY matter_id LIMIT 2", (FIRM,)).fetchall()
    return rows[0]["matter_id"], rows[1]["matter_id"]


def _wipe(conn) -> None:
    conn.execute("DELETE FROM legal_hold_matters WHERE hold_id = 'HOLD-T-ERASE'")
    conn.execute("DELETE FROM legal_holds WHERE hold_id = 'HOLD-T-ERASE'")
    for t, c in (("chat_sessions", "member_id"), ("ask_history", "member_id"), ("saved_searches", "member_id"),
                 ("member_favourites", "member_id"), ("member_credentials", "member_id"), ("member_totp", "member_id"),
                 ("api_keys", "member_id"), ("generated_artifacts", "owner_member_id"), ("matter_notes", "author_member_id"),
                 ("member_erasures", "member_id"), ("matter_members", "member_id")):
        conn.execute(f"DELETE FROM {t} WHERE {c} = %s", (WHO,))
    conn.execute("DELETE FROM members WHERE member_id = %s", (WHO,))


@pytest.fixture
def person(seeded):
    with connect("system") as conn:
        _wipe(conn)
        held, free = _two_matters(conn)
        conn.execute("""INSERT INTO members (member_id, name, role, email, firm_id, office, practice_areas)
                        VALUES (%s, 'Erin Ashby', 'Associate', 'erin.ashby@example.test', %s, 'Geneva', '{Disputes}')""", (WHO, FIRM))
        for sid, matter in (("CS-T-HELD", held), ("CS-T-FREE", free)):
            conn.execute("INSERT INTO chat_sessions (id, title, member_id, matter_id, firm_id) VALUES (%s, 'Draft chat', %s, %s, %s)",
                         (sid, WHO, matter, FIRM))
            conn.execute("INSERT INTO chat_messages (id, session_id, role, content, firm_id) VALUES (%s, %s, 'user', 'private question', %s)",
                         (sid + "-M1", sid, FIRM))
        conn.execute("INSERT INTO ask_history (id, member_id, query, firm_id) VALUES ('AH-T-1', %s, 'what did we argue', %s)", (WHO, FIRM))
        conn.execute("INSERT INTO saved_searches (search_id, member_id, name, kind, firm_id) VALUES ('SS-T-1', %s, 'mine', 'search', %s)", (WHO, FIRM))
        conn.execute("INSERT INTO member_favourites (member_id, object_type, object_id, firm_id) VALUES (%s, 'document', 'D-x', %s)", (WHO, FIRM))
        conn.execute("INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, 'scrypt$secret-hash')", (WHO, FIRM))
        conn.execute("INSERT INTO api_keys (member_id, key_hash, label, firm_id) VALUES (%s, 'hash-of-key-t-erase', 'Erin tool', %s)", (WHO, FIRM))
        conn.execute("INSERT INTO matter_notes (note_id, matter_id, text, author_member_id, firm_id) VALUES ('NOTE-T-1', %s, 'Firm note by Erin', %s, %s)",
                     (free, WHO, FIRM))
        conn.execute("INSERT INTO legal_holds (hold_id, name, reason, firm_id) VALUES ('HOLD-T-ERASE', 'Test hold', 'litigation', %s)", (FIRM,))
        conn.execute("INSERT INTO legal_hold_matters (hold_id, matter_id, firm_id) VALUES ('HOLD-T-ERASE', %s, %s)", (held, FIRM))
        conn.commit()
    yield {"held": held, "free": free}
    with connect("system") as conn:
        _wipe(conn)
        conn.commit()


def _zip(content: bytes) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(content))


def test_the_export_has_their_data_and_never_a_secret(client, person):
    r = client.get(f"/api/privacy/members/{WHO}/export.zip", headers={"X-Member-Id": ADMIN})
    assert r.status_code == 200, r.text
    z = _zip(r.content)
    names = set(z.namelist())
    assert {"manifest.json", "person.json", "data/chat_sessions.json", "data/chat_messages.json", "data/ask_history.json",
            "data/saved_searches.json", "data/api_keys.json", "data/matter_notes.json"} <= names
    assert len(json.loads(z.read("data/chat_messages.json"))) == 2
    manifest = json.loads(z.read("manifest.json"))
    assert any(n["table"] == "member_credentials" and n["rows"] == 1 and n["reason"] == "a sign-in secret" for n in manifest["not_included"])
    blob = b"".join(z.read(n) for n in names)
    assert b"secret-hash" not in blob and b"hash-of-key-t-erase" not in blob
    key = json.loads(z.read("data/api_keys.json"))[0]
    assert "key_hash" not in key and key["label"] == "Erin tool"


def test_only_they_or_a_people_manager_can_export(client, person):
    assert client.get(f"/api/privacy/members/{WHO}/export.zip", headers={"X-Member-Id": "MEM-00002"}).status_code == 403
    assert client.get(f"/api/privacy/members/{WHO}/export.zip", headers={"X-Member-Id": WHO}).status_code == 200


def test_erasure_keeps_what_is_held_removes_the_rest_and_keeps_firm_records(client, person):
    preview = client.get(f"/api/privacy/members/{WHO}/erasure-preview", headers={"X-Member-Id": ADMIN}).json()
    assert preview["removed"]["chat_sessions"] == 1
    assert preview["kept_under_legal_hold"]["chat_sessions"] == [{"matter_id": person["held"], "rows": 1}]
    with connect("system") as conn:   # the preview changed nothing
        assert conn.execute("SELECT count(*) AS n FROM chat_sessions WHERE member_id = %s", (WHO,)).fetchone()["n"] == 2

    r = client.post(f"/api/privacy/members/{WHO}/erasure", json={"reason": "Erin's request of 3 Nov 2026"}, headers={"X-Member-Id": ADMIN})
    assert r.status_code == 202, r.text
    job = client.get(f"/api/privacy/erasures/{r.json()['erasure_id']}", headers={"X-Member-Id": ADMIN}).json()
    assert job["status"] == "done", job
    report = job["report"]
    assert report["kept_under_legal_hold"]["chat_sessions"] == [{"matter_id": person["held"], "rows": 1}]
    assert report["revoked"] == {"api_keys": 1}
    assert report["kept_as_firm_records"]["matter_notes.author_member_id"] == 1

    with connect("system") as conn:
        one = lambda q: conn.execute(q, (WHO,)).fetchone()  # noqa: E731
        assert [r["id"] for r in conn.execute("SELECT id FROM chat_sessions WHERE member_id = %s", (WHO,))] == ["CS-T-HELD"]
        assert one("SELECT count(*) AS n FROM chat_messages WHERE session_id = 'CS-T-FREE' AND %s::text IS NOT NULL")["n"] == 0
        assert one("SELECT count(*) AS n FROM ask_history WHERE member_id = %s")["n"] == 0
        assert one("SELECT count(*) AS n FROM saved_searches WHERE member_id = %s")["n"] == 0
        assert one("SELECT count(*) AS n FROM member_favourites WHERE member_id = %s")["n"] == 0
        assert one("SELECT count(*) AS n FROM member_credentials WHERE member_id = %s")["n"] == 0
        assert one("SELECT revoked_at FROM api_keys WHERE member_id = %s")["revoked_at"] is not None
        assert one("SELECT text FROM matter_notes WHERE author_member_id = %s")["text"] == "Firm note by Erin"   # firm record intact
        m = one("SELECT name, email, office, practice_areas, active FROM members WHERE member_id = %s")
        assert m["name"] == f"Former member {WHO}" and m["email"] is None and m["office"] is None and not m["practice_areas"] and not m["active"]
        audit = conn.execute("SELECT detail FROM audit_events WHERE action = 'member.erase' AND object_id = %s ORDER BY seq DESC LIMIT 1",
                             (WHO,)).fetchone()
        assert audit and audit["detail"]["erasure_id"] == job["erasure_id"]

    # Done once: a second request is refused.
    again = client.post(f"/api/privacy/members/{WHO}/erasure", json={"reason": "again"}, headers={"X-Member-Id": ADMIN})
    assert again.status_code == 409


def test_a_failed_erasure_changes_nothing(client, person, monkeypatch):
    from app.audit import events

    def boom(*a, **k):
        raise RuntimeError("audit store unavailable")

    monkeypatch.setattr(events, "record_in", boom)
    r = client.post(f"/api/privacy/members/{WHO}/erasure", json={"reason": "test failure path"}, headers={"X-Member-Id": ADMIN})
    job = client.get(f"/api/privacy/erasures/{r.json()['erasure_id']}", headers={"X-Member-Id": ADMIN}).json()
    assert job["status"] == "failed" and "audit store unavailable" in job["error"]
    with connect("system") as conn:
        assert conn.execute("SELECT count(*) AS n FROM chat_sessions WHERE member_id = %s", (WHO,)).fetchone()["n"] == 2
        assert conn.execute("SELECT name FROM members WHERE member_id = %s", (WHO,)).fetchone()["name"] == "Erin Ashby"


def test_who_may_erase(client, person):
    assert client.post(f"/api/privacy/members/{WHO}/erasure", json={"reason": "not allowed"}, headers={"X-Member-Id": "MEM-00002"}).status_code == 403
    assert client.post(f"/api/privacy/members/{ADMIN}/erasure", json={"reason": "my own"}, headers={"X-Member-Id": ADMIN}).status_code == 409
