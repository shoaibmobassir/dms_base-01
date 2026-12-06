"""Plan 21 S2: firm settings and pick-lists, through the API against the live database."""
from __future__ import annotations

import uuid

import pytest

from app.db.connection import connect
from app.firm import FirmError, settings as firm_settings


def _member_with(permission: str | None) -> str:
    """A member who holds ``permission`` (or, for None, one who holds no settings permission)."""
    with connect() as conn:
        if permission:
            row = conn.execute(
                """SELECT mr.member_id FROM member_roles mr JOIN role_permissions rp USING (role_key)
                   JOIN members m ON m.member_id = mr.member_id
                   WHERE rp.permission = %s AND m.active ORDER BY mr.member_id LIMIT 1""",
                (permission,),
            ).fetchone()
        else:
            row = conn.execute(
                """SELECT m.member_id FROM members m WHERE m.active AND NOT EXISTS (
                       SELECT 1 FROM member_roles mr JOIN role_permissions rp USING (role_key)
                       WHERE mr.member_id = m.member_id AND rp.permission = 'settings.manage')
                   ORDER BY m.member_id LIMIT 1"""
            ).fetchone()
    if row is None:
        pytest.skip(f"no seeded member for permission={permission}")
    return row["member_id"]


@pytest.fixture(scope="module")
def admin(seeded) -> dict:
    return {"X-Member-Id": _member_with("settings.manage")}


@pytest.fixture(scope="module")
def lawyer(seeded) -> dict:
    return {"X-Member-Id": _member_with(None)}


@pytest.fixture()
def restore_settings():
    """Put back whatever the test changed, so the shared database is left as found."""
    with connect() as conn:
        before = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM firm_settings").fetchall()}
    yield
    import json

    with connect() as conn:
        conn.execute("DELETE FROM firm_settings")
        for key, value in before.items():
            conn.execute("INSERT INTO firm_settings (key, value) VALUES (%s, %s::jsonb)", (key, json.dumps(value)))
        conn.commit()


@pytest.fixture()
def scratch_list(client, admin):
    key = f"t_{uuid.uuid4().hex[:10]}"
    r = client.post("/api/lookups", json={"list_key": key, "name": f"Test list {key}"}, headers=admin)
    assert r.status_code == 201, r.text
    yield key
    with connect() as conn:
        conn.execute("DELETE FROM lookup_lists WHERE list_key = %s", (key,))
        conn.commit()


# ── settings ─────────────────────────────────────────────────────────────────

def test_every_setting_has_a_valid_default():
    for s in firm_settings.REGISTRY:
        assert firm_settings._coerce(s, s.default) == s.default, s.key
        assert s.label and s.group, s.key
    assert len({s.key for s in firm_settings.REGISTRY}) == len(firm_settings.REGISTRY)


def test_any_member_reads_settings(client, lawyer):
    r = client.get("/api/settings", headers=lawyer)
    assert r.status_code == 200
    items = {i["key"]: i for i in r.json()["items"]}
    assert set(items) == set(firm_settings.BY_KEY)
    assert items["matters.default_access"]["choices"]
    assert client.get("/api/settings/values", headers=lawyer).json()["captions.matter"]


def test_changing_a_setting_needs_the_permission(client, lawyer, restore_settings):
    r = client.put("/api/settings/captions.matter", json={"value": "Project"}, headers=lawyer)
    assert r.status_code == 403


def test_change_reset_and_audit(client, admin, restore_settings):
    r = client.put("/api/settings/captions.matter", json={"value": "  Project "}, headers=admin)
    assert r.status_code == 200 and r.json() == {"key": "captions.matter", "value": "Project", "default": "Matter", "changed": True}
    assert client.get("/api/settings/values", headers=admin).json()["captions.matter"] == "Project"
    assert client.get("/api/system/firm").json()["captions"]["matter"] == "Project"
    with connect() as conn:
        row = conn.execute(
            "SELECT detail FROM audit_events WHERE action = 'admin.setting_changed' AND object_id = 'captions.matter' ORDER BY seq DESC LIMIT 1"
        ).fetchone()
    assert row["detail"]["to"] == "Project"
    r = client.delete("/api/settings/captions.matter", headers=admin)
    assert r.status_code == 200 and r.json()["value"] == "Matter" and r.json()["changed"] is False
    assert client.get("/api/system/firm").json()["captions"]["matter"] == "Matter"


@pytest.mark.parametrize(
    "key,value",
    [
        ("matters.require_conflict_check", "yes"),      # not a boolean
        ("checkout.default_days", 0),                   # below minimum
        ("checkout.default_days", 91),                  # above maximum
        ("checkout.default_days", True),                # boolean is not a number
        ("matters.default_access", "everyone"),         # not a choice
        ("captions.matter", "   "),                     # empty text
        ("captions.matter", "x" * 31),                  # too long
        ("numbering.matter_format", "{client}-{nope}"), # unknown token
        ("numbering.matter_format", "{client}"),        # no {seq}: numbers would repeat
        ("numbering.matter_format", "{client}/{seq}"),  # slash in a number
        ("numbering.matter_format", "{client}-{seq:x}"),# bad padding
        ("numbering.matter_format", "{client-{seq}"),   # unbalanced
        ("sharing.default_days", 91),                   # longer than the maximum link life
    ],
)
def test_bad_values_are_refused(client, admin, restore_settings, key, value):
    r = client.put(f"/api/settings/{key}", json={"value": value}, headers=admin)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["message"]


def test_link_life_limits_stay_consistent(client, admin, restore_settings):
    assert client.put("/api/settings/sharing.max_days", json={"value": 5}, headers=admin).status_code == 422
    assert client.put("/api/settings/sharing.default_days", json={"value": 3}, headers=admin).status_code == 200
    assert client.put("/api/settings/sharing.max_days", json={"value": 5}, headers=admin).status_code == 200
    assert client.put("/api/settings/sharing.default_days", json={"value": 6}, headers=admin).status_code == 422


def test_unknown_setting_is_404(client, admin):
    assert client.put("/api/settings/no.such", json={"value": 1}, headers=admin).status_code == 404
    assert client.delete("/api/settings/no.such", headers=admin).status_code == 404


def test_number_format_checker():
    firm_settings.check_format("{client}-{seq:04}", ("client", "seq", "year"))
    firm_settings.check_format("{year}.{seq}", ("client", "seq", "year"))
    with pytest.raises(FirmError):
        firm_settings.check_format("{seq.__class__}", ("seq",))
    with pytest.raises(FirmError):
        firm_settings.check_format("{seq!r}", ("client",))


# ── pick-lists ───────────────────────────────────────────────────────────────

def test_system_lists_are_seeded(client, lawyer):
    lists = {l["list_key"]: l for l in client.get("/api/lookups", headers=lawyer).json()["items"]}
    for key in ("document_class", "document_status", "confidentiality", "matter_type", "practice_area",
                "matter_status", "client_type", "court"):
        assert lists[key]["is_system"], key
    assert [v["value_key"] for v in lists["matter_status"]["values"]] == ["pending", "open", "on_hold", "closed", "archived"]
    assert lists["matter_status"]["is_locked"]
    assert "pleading" in {v["value_key"] for v in lists["document_class"]["values"]}


def test_values_in_use_before_the_lists_existed_are_pickable(client, lawyer):
    with connect() as conn:
        # This firm's matters only: the owner login used here also sees other firms' matters.
        areas = {r["practice_area"] for r in conn.execute(
            "SELECT DISTINCT practice_area FROM matters WHERE firm_id = (SELECT firm_id FROM members WHERE member_id = %s)",
            (lawyer["X-Member-Id"],)).fetchall()}
    labels = {v["label"] for v in client.get("/api/lookups/practice_area", headers=lawyer).json()["values"]}
    assert areas <= labels


def test_only_settings_managers_change_lists(client, lawyer, scratch_list):
    assert client.post(f"/api/lookups/{scratch_list}/values", json={"label": "A"}, headers=lawyer).status_code == 403
    assert client.post("/api/lookups", json={"list_key": "nope_list", "name": "Nope"}, headers=lawyer).status_code == 403
    assert client.delete(f"/api/lookups/{scratch_list}", headers=lawyer).status_code == 403


def test_add_rename_retire_and_reorder(client, admin, lawyer, scratch_list):
    base = f"/api/lookups/{scratch_list}"
    a = client.post(f"{base}/values", json={"label": "  Share Purchase   Agreement "}, headers=admin)
    assert a.status_code == 201 and a.json()["value_key"] == "share_purchase_agreement" and a.json()["label"] == "Share Purchase Agreement"
    b = client.post(f"{base}/values", json={"label": "NDA", "value_key": "nda"}, headers=admin).json()
    c = client.post(f"{base}/values", json={"label": "Term sheet"}, headers=admin).json()
    assert [a.json()["sort_order"], b["sort_order"], c["sort_order"]] == [10, 20, 30]

    # same name (any case) or same key is refused
    assert client.post(f"{base}/values", json={"label": "nda"}, headers=admin).status_code == 409
    assert client.post(f"{base}/values", json={"label": "Other", "value_key": "nda"}, headers=admin).status_code == 409
    assert client.post(f"{base}/values", json={"label": "!!!"}, headers=admin).status_code == 422

    r = client.patch(f"{base}/values/nda", json={"label": "Non-disclosure agreement"}, headers=admin)
    assert r.status_code == 200 and r.json()["label"] == "Non-disclosure agreement" and r.json()["value_key"] == "nda"
    assert client.patch(f"{base}/values/term_sheet", json={"label": "non-disclosure AGREEMENT"}, headers=admin).status_code == 409

    # retired values leave the pickers but stay for old records
    assert client.patch(f"{base}/values/term_sheet", json={"active": False}, headers=admin).status_code == 200
    assert "term_sheet" not in {v["value_key"] for v in client.get(base, headers=lawyer).json()["values"]}
    assert "term_sheet" in {v["value_key"] for v in client.get(f"{base}?include_inactive=true", headers=lawyer).json()["values"]}

    r = client.put(f"{base}/order", json={"value_keys": ["nda", "share_purchase_agreement"]}, headers=admin)
    assert r.status_code == 200
    assert [v["value_key"] for v in r.json()["values"]] == ["nda", "share_purchase_agreement", "term_sheet"]
    assert client.put(f"{base}/order", json={"value_keys": ["nda", "nda"]}, headers=admin).status_code == 422
    assert client.put(f"{base}/order", json={"value_keys": ["ghost"]}, headers=admin).status_code == 422


def test_values_can_nest_but_not_in_a_loop(client, admin, scratch_list):
    base = f"/api/lookups/{scratch_list}"
    client.post(f"{base}/values", json={"label": "Contract"}, headers=admin)
    child = client.post(f"{base}/values", json={"label": "Lease", "parent_value_key": "contract"}, headers=admin)
    assert child.status_code == 201 and child.json()["parent_value_key"] == "contract"
    assert client.patch(f"{base}/values/contract", json={"parent_value_key": "lease"}, headers=admin).status_code == 422
    assert client.patch(f"{base}/values/lease", json={"parent_value_key": "lease"}, headers=admin).status_code == 422
    assert client.post(f"{base}/values", json={"label": "Orphan", "parent_value_key": "ghost"}, headers=admin).status_code == 404
    assert client.patch(f"{base}/values/lease", json={"parent_value_key": None}, headers=admin).json()["parent_value_key"] is None


def test_locked_list_can_be_reworded_only(client, admin):
    base = "/api/lookups/matter_status"
    assert client.post(f"{base}/values", json={"label": "Dormant"}, headers=admin).status_code == 409
    assert client.patch(f"{base}/values/on_hold", json={"active": False}, headers=admin).status_code == 409
    try:
        r = client.patch(f"{base}/values/on_hold", json={"label": "Paused"}, headers=admin)
        assert r.status_code == 200 and r.json()["label"] == "Paused"
    finally:
        client.patch(f"{base}/values/on_hold", json={"label": "On hold"}, headers=admin)


def test_system_list_cannot_be_deleted_and_custom_can(client, admin, scratch_list):
    assert client.delete("/api/lookups/document_class", headers=admin).status_code == 409
    assert client.delete(f"/api/lookups/{scratch_list}", headers=admin).status_code == 204
    assert client.get(f"/api/lookups/{scratch_list}", headers=admin).status_code == 404


def test_list_key_rules(client, admin):
    for bad in ("X", "1abc", "has space", "UPPER", "a"):
        r = client.post("/api/lookups", json={"list_key": bad, "name": "Bad"}, headers=admin)
        assert r.status_code == 422, bad
    assert client.post("/api/lookups", json={"list_key": "court", "name": "Dup"}, headers=admin).status_code == 409
    assert client.get("/api/lookups/ghost_list", headers=admin).status_code == 404


def test_a_deployment_can_set_its_own_defaults_and_the_firms_choice_still_wins(client, admin, restore_settings, monkeypatch):
    """FIRM_SETTING_DEFAULTS changes what 'default' means for one deployment; bad entries are ignored."""
    from app.config import settings as app_settings

    with connect() as conn:  # start from "the firm has not chosen"
        conn.execute("DELETE FROM firm_settings WHERE key IN ('checkout.default_days', 'captions.matter')")
        conn.commit()
    monkeypatch.setattr(app_settings, "firm_setting_defaults",
                        '{"checkout.default_days": 14, "captions.matter": "File", "no.such.setting": 1, "checkout.reminder_every_days": "soon"}')
    monkeypatch.setattr(firm_settings, "_deployment_defaults", None)
    try:
        values = client.get("/api/settings/values", headers=admin).json()
        assert values["checkout.default_days"] == 14 and values["captions.matter"] == "File"
        assert values["checkout.reminder_every_days"] == 3          # the bad value was ignored, the product default stands
        item = next(i for i in client.get("/api/settings", headers=admin).json()["items"] if i["key"] == "checkout.default_days")
        assert item["default"] == 14 and item["changed"] is False

        assert client.put("/api/settings/checkout.default_days", json={"value": 5}, headers=admin).status_code == 200
        assert client.get("/api/settings/values", headers=admin).json()["checkout.default_days"] == 5     # the firm's choice wins
        assert client.delete("/api/settings/checkout.default_days", headers=admin).json()["value"] == 14   # reset goes back to the deployment's default
    finally:
        monkeypatch.setattr(firm_settings, "_deployment_defaults", None)  # the next call re-reads the real configuration


def test_unreadable_deployment_defaults_are_ignored(monkeypatch):
    from app.config import settings as app_settings

    for raw in ("not json", "[1, 2]", ""):
        monkeypatch.setattr(app_settings, "firm_setting_defaults", raw)
        monkeypatch.setattr(firm_settings, "_deployment_defaults", None)
        assert firm_settings.deployment_defaults() == {}
    monkeypatch.setattr(firm_settings, "_deployment_defaults", None)
