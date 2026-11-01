from __future__ import annotations

import pytest

from app import access
from app.config import settings
from app.db.connection import connect
from tests.conftest import as_member


@pytest.fixture
def source_api_members(seeded):
    with connect() as conn:
        members = [r["member_id"] for r in conn.execute(
            "SELECT member_id FROM members WHERE active ORDER BY member_id"
        ).fetchall()]
        managers = [member for member in members if access.has_permission(conn, member, "integrations.manage")]
        non_managers = [member for member in members if not access.has_permission(conn, member, "integrations.manage")]
    if not managers or not non_managers:
        pytest.skip("seed data needs both an integrations manager and a regular member")
    return managers[0], non_managers[0]


def test_source_connection_operations_require_integration_permission(client, source_api_members, monkeypatch):
    manager, member = source_api_members
    monkeypatch.setattr(settings, "sources_sync_enabled", True)
    denied = as_member(member)

    responses = [
        client.get("/api/sources/connections", headers=denied),
        client.post("/api/sources/connections/fake", headers=denied, json={"matter_id": "MTR-00001"}),
        client.post("/api/sources/connections/SRC-NOT-FOUND/sync", headers=denied, json={}),
        client.get("/api/sources/connections/SRC-NOT-FOUND/files", headers=denied),
        client.delete("/api/sources/connections/SRC-NOT-FOUND", headers=denied),
    ]
    assert [response.status_code for response in responses] == [403] * len(responses)

    allowed = client.get("/api/sources/connections", headers=as_member(manager))
    assert allowed.status_code == 200, allowed.text
