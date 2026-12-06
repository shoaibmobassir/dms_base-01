"""Shared fixtures for tests that run against the seeded demo database.

Seed first:  python scripts/migrate.py && python scripts/seed_demo.py
"""
from __future__ import annotations

import os

# The suite covers every feature in the code base, including the ones the MVP build
# switches off (plan 21). tests/test_mvp_surface.py checks the MVP defaults separately.
for _flag in ("ASSISTANT", "AI_REVIEW", "RESEARCH", "WORD_EDITOR", "PROJECTS", "KNOWLEDGE", "MCP", "MATTER_OPS", "OPS_AI", "OPS_ASSISTANT", "OPS_WHATSAPP"):
    os.environ.setdefault(f"FEATURE_{_flag}", "true")
# Every chat event the suite streams must be declared in app/chat/events.py (plan 38).
os.environ.setdefault("CHAT_EVENT_CONTRACT_STRICT", "true")
# The suite runs on the owner login with several firms on purpose (it checks the explicit firm filters, plan 29 W1).
os.environ.setdefault("ALLOW_SHARED_OWNER_DB", "1")

from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.db.connection import connect


@dataclass(frozen=True)
class Wall:
    """A restricted matter, one member inside its wall and one outside."""

    matter_id: str
    matter_code: str
    title: str
    client_id: str
    document_id: str
    insider: str
    outsider: str


# Development sign-in refuses a request that names nobody (plan 25 S1), so the shared client speaks as the
# seeded administrator unless a test passes its own X-Member-Id, which overrides this default.
DEFAULT_TEST_MEMBER = os.environ.get("TEST_DEFAULT_MEMBER", "MEM-00011")


class _VersionedClient(TestClient):
    """A matter save always says which version it was made from (the screen does). Tests that are not about that
    send the current version for them; ``test_matter_saves_say_their_version`` sends none and expects a refusal."""

    def patch(self, url, *args, **kwargs):  # noqa: D102
        import re

        body = kwargs.get("json")
        if (isinstance(url, str) and re.fullmatch(r"/api/matters/[^/]+", url) and isinstance(body, dict)
                and "changes" in body and "row_version" not in body and not kwargs.pop("no_version", False)):
            got = self.get(url, headers=kwargs.get("headers"))
            if got.status_code == 200:
                data = got.json()
                version = (data.get("matter") or data).get("row_version")
                if version is not None:
                    kwargs["json"] = {**body, "row_version": version}
        kwargs.pop("no_version", None)
        return super().patch(url, *args, **kwargs)


@pytest.fixture(scope="session")
def client() -> TestClient:
    return _VersionedClient(app, headers={"X-Member-Id": DEFAULT_TEST_MEMBER})


# The seeded firm. Requests learn their firm from the caller; test code that reads or writes the database
# directly acts for this one, as a request from its members would.
TEST_FIRM = os.environ.get("TEST_FIRM", "FIRM-00001")
from app.db.firm_context import set_firm  # noqa: E402

set_firm(TEST_FIRM)  # session-scoped fixtures run before the per-test one below


@pytest.fixture(autouse=True)
def _act_for_the_test_firm():
    from app.db.firm_context import use_firm

    with use_firm(TEST_FIRM):
        yield


@pytest.fixture(autouse=True)
def _fresh_limits(monkeypatch):
    """Each test starts with no attempts counted: the limits count in Redis, shared by the whole run, and one
    test's sign-ins must not use up the next one's. Tests of the limits themselves count from here too."""
    from app.auth import deps, throttle

    monkeypatch.setattr(throttle, "_client", lambda: None)
    throttle._local.clear()
    deps._anon_seen.clear()


@pytest.fixture()
def anonymous() -> TestClient:
    """A client that names nobody, for the tests that check a request needs an identity."""
    return TestClient(app)


@pytest.fixture(autouse=True)
def _no_default_identity_when_signing_in(request):
    """Tests that switch sign-in on bring their own credential (a key, a session); the shared client's
    default X-Member-Id would then clash with it, so it is set aside for the test."""
    if "auth_on" not in request.fixturenames or "client" not in request.fixturenames:
        yield
        return
    shared = request.getfixturevalue("client")
    kept = shared.headers.pop("X-Member-Id", None)
    yield
    if kept is not None:
        shared.headers["X-Member-Id"] = kept


# Firm settings the suite written before plan 21 assumes: a new matter opens at once. The
# MVP default (a conflict check first) is covered by tests/test_matter_numbers_and_opening.py, which
# sets it for itself. Whatever the firm had stored is put back when the run ends.
# Likewise it edits documents in seeded matters that are closed; the read-only rule is covered by
# tests/test_matter_rules.py, which switches it on for itself.
_PINNED_SETTINGS = {"matters.require_conflict_check": False, "matters.closed_read_only": False,
                    "documents.require_version_comment": False, "walls.two_person_removal": False}


@pytest.fixture(scope="session", autouse=True)
def _pinned_firm_settings():
    import json

    try:
        with connect() as conn:
            before = {r["key"]: r["value"] for r in conn.execute(
                "SELECT key, value FROM firm_settings WHERE key = ANY(%s)", (list(_PINNED_SETTINGS),)).fetchall()}
            for key, value in _PINNED_SETTINGS.items():
                conn.execute(
                    "INSERT INTO firm_settings (key, value) VALUES (%s, %s::jsonb) ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value",
                    (key, json.dumps(value)))
            conn.commit()
    except Exception:
        yield  # no database (pure unit runs) or migrations not applied: nothing to pin
        return
    yield
    with connect() as conn:
        conn.execute("DELETE FROM firm_settings WHERE key = ANY(%s)", (list(_PINNED_SETTINGS),))
        for key, value in before.items():
            conn.execute("INSERT INTO firm_settings (key, value) VALUES (%s, %s::jsonb)", (key, json.dumps(value)))
        conn.commit()


@pytest.fixture(scope="session")
def seeded() -> None:
    with connect() as conn:
        try:
            firm = conn.execute("SELECT 1 FROM firm_profile").fetchone()
        except Exception:
            firm = None
    if not firm:
        pytest.skip("demo data not seeded: run scripts/migrate.py && scripts/seed_demo.py")


@pytest.fixture(scope="session")
def walls(seeded) -> list[Wall]:
    """Every restricted matter that has at least one document."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT m.matter_id, m.matter_code, m.title, m.client_id, p.allowed_members,
                   (SELECT d.document_id FROM documents d WHERE d.matter_id = m.matter_id
                     ORDER BY d.document_id LIMIT 1) AS document_id
            FROM matters m JOIN permissions p ON p.matter_id = m.matter_id
            WHERE p.restricted
            ORDER BY m.matter_id
            """
        ).fetchall()
        members = [r["member_id"] for r in conn.execute("SELECT member_id FROM members ORDER BY member_id")]
    out = []
    for r in rows:
        outsiders = [m for m in members if m not in r["allowed_members"]]
        if r["document_id"] and outsiders and r["allowed_members"]:
            out.append(
                Wall(
                    matter_id=r["matter_id"],
                    matter_code=r["matter_code"],
                    title=r["title"],
                    client_id=r["client_id"],
                    document_id=r["document_id"],
                    insider=r["allowed_members"][0],
                    outsider=outsiders[0],
                )
            )
    if not out:
        pytest.skip("no restricted matters with documents — seed_demo.py restricts some")
    return out


def as_member(member_id: str) -> dict[str, str]:
    return {"X-Member-Id": member_id}


@pytest.fixture
def batch_cleanup():
    """Upload batches a test creates; their documents are deleted when the test ends."""
    from app.ingest.purge import purge_upload_batches

    batch_ids: list[str] = []
    yield batch_ids
    purge_upload_batches(batch_ids)


@pytest.fixture
def document_cleanup():
    """Document ids a test creates outside an upload batch; deleted when the test ends."""
    from app.ingest.purge import purge_documents

    ids: list[str] = []
    yield ids
    if ids:
        with connect() as conn, conn.transaction():
            purge_documents(conn, ids)


_GENERATED_TMP: str | None = None


def pytest_configure(config):
    """Files the Assistant generates during tests go to a temp folder, not data/object_store."""
    import tempfile

    from app.chat.tools import generation_tools

    global _GENERATED_TMP
    _GENERATED_TMP = str(Path(tempfile.mkdtemp(prefix="precentis-generated-")).resolve())
    generation_tools.generated_dir = lambda: Path(_GENERATED_TMP)


def pytest_unconfigure(config):
    if not _GENERATED_TMP:
        return
    import shutil

    try:
        with connect() as conn:
            conn.execute("DELETE FROM generated_artifacts WHERE storage_path LIKE %s", (f"{_GENERATED_TMP}%",))
            conn.commit()
    except Exception:
        pass  # no database in this run
    shutil.rmtree(_GENERATED_TMP, ignore_errors=True)
