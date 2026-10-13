"""Plan 21 S15b: bringing an old archive in. A zip of folders is planned (nothing filed), each folder is mapped
to a matter, then run.

Through the HTTP API against the real database. Matters and documents made here are removed.
"""
from __future__ import annotations

import io
import uuid
import zipfile

import pytest

from app import access
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")
A = "/api/archive-imports"


@pytest.fixture(scope="module")
def world(seeded, client):
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    with connect() as conn:
        boss = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'firm_admin' AND m.active ORDER BY 1")
            if access.has_permission(conn, r["member_id"], "settings.manage")]
        partners = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'partner' AND m.active ORDER BY 1")
            if access.member_roles(conn, r["member_id"]) == ["partner"]]
    if not boss or not partners:
        pytest.skip("needs an administrator and a partner")
    tag = uuid.uuid4().hex[:8]
    matters = {}
    for key, title in (("by_number", f"Zorvex acquisition {tag}"), ("by_name", f"Quillfeather tenancy dispute {tag}"), ("spare", f"Unrelated advisory {tag}")):
        r = client.post("/api/matters", headers=as_member(partners[0]), json={
            "title": title, "client_id": CLIENT, "practice_area": "Corporate", "access_mode": "team", "lead_member_id": partners[0]})
        assert r.status_code == 201, r.text
        matters[key] = r.json()
        wait_for_indexing()
    imports: list[str] = []
    yield {"boss": boss[0], "lead": partners[0], "tag": tag, **matters, "imports": imports}
    wait_for_indexing()
    with connect() as conn:
        conn.execute("DELETE FROM archive_imports WHERE import_id = ANY(%s)", (imports,))
        for m in matters.values():
            mid = m["matter_id"]
            docs = [r["document_id"] for r in conn.execute("SELECT document_id FROM documents WHERE matter_id = %s", (mid,)).fetchall()]
            if docs:
                with conn.transaction():
                    purge_documents(conn, docs)
            conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (mid,))
            conn.execute("DELETE FROM source_files WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
            conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (mid,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        conn.commit()


def _zip(entries: dict[str, bytes], dated: dict[str, tuple] | None = None) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name, date_time=(dated or {}).get(name, (2021, 6, 15, 10, 0, 0)))
            z.writestr(info, data)
    return out.getvalue()


def _archive(world) -> bytes:
    tag, number = world["tag"], world["by_number"]["matter_number"]
    u = lambda: uuid.uuid4().hex  # noqa: E731
    return _zip({
        f"Old files/{number} Zorvex/Agreements/spa.txt": f"Share purchase agreement {u()}".encode(),
        f"Old files/{number} Zorvex/Agreements/disclosure.txt": f"Disclosure letter {u()}".encode(),
        f"Old files/{number} Zorvex/notes.txt": f"File note {u()}".encode(),
        f"Old files/{number} Zorvex/setup.exe": b"MZ\x90\x00binary",
        f"Old files/{number} Zorvex/.DS_Store": b"junk",
        f"Old files/Quillfeather tenancy dispute {tag}/Pleadings/plaint.txt": f"Plaint {u()}".encode(),
        f"Old files/Quillfeather tenancy dispute {tag}/empty.txt": b"",
        f"Old files/Misc scans 2019/scan.txt": f"A scan {u()}".encode(),
    }, dated={f"Old files/{number} Zorvex/notes.txt": (2019, 3, 4, 9, 30, 0)})


def _plan(client, world, data=None, who="boss", expect=201):
    r = client.post(A, files={"file": ("old files.zip", io.BytesIO(data if data is not None else _archive(world)), "application/zip")}, headers=as_member(world[who]))
    assert r.status_code == expect, r.text
    if r.status_code == 201:
        world["imports"].append(r.json()["import_id"])
    return r.json()


def test_the_plan_proposes_a_matter_for_each_folder_and_files_nothing(client, world):
    number, tag = world["by_number"]["matter_number"], world["tag"]
    assert client.post(A, files={"file": ("x.zip", io.BytesIO(_archive(world)), "application/zip")}, headers=as_member(world["lead"])).status_code == 403
    assert _plan(client, world, data=b"not a zip", expect=422)
    assert _plan(client, world, data=_zip({}), expect=422)
    plan = _plan(client, world)
    assert plan["status"] == "planned" and plan["report"] is None
    assert plan["totals"] == {"folders": 3, "files": 5, "left_out": 2, "matched": 2}
    folders = {f["folder"]: f for f in plan["folders"]}
    assert set(folders) == {f"{number} Zorvex", f"Quillfeather tenancy dispute {tag}", "Misc scans 2019"}          # read one level down, clutter ignored

    numbered = folders[f"{number} Zorvex"]
    assert numbered["matter_id"] == world["by_number"]["matter_id"] and numbered["confident"] and numbered["candidates"][0]["by"] == "number"
    assert numbered["matter"] == {"matter_number": number, "title": world["by_number"]["title"], "client_name": numbered["matter"]["client_name"], "status": "Open"}
    assert folders["Misc scans 2019"]["matter"] is None
    # The administrator maps to any matter of the firm, by number or name, without a place on it.
    assert client.get(f"/api/matters/{world['by_number']['matter_id']}", headers=as_member(world["boss"])).status_code in (200, 404)
    found = client.get(f"{A}/matters", params={"q": f"Quillfeather tenancy dispute {tag}"}, headers=as_member(world["boss"])).json()["items"]
    assert [m["matter_id"] for m in found] == [world["by_name"]["matter_id"]] and found[0]["matter_number"] == world["by_name"]["matter_number"]
    assert client.get(f"{A}/matters", params={"q": number}, headers=as_member(world["boss"])).json()["items"][0]["matter_id"] == world["by_number"]["matter_id"]
    assert client.get(f"{A}/matters", params={"q": "x"}, headers=as_member(world["boss"])).json()["items"] == []
    assert client.get(f"{A}/matters", params={"q": "Quillfeather"}, headers=as_member(world["lead"])).status_code == 403
    assert numbered["files"] == 3 and [(x["path"], x["reason"]) for x in numbered["left_out"]] == [("setup.exe", "file type .exe is not accepted")]
    named = folders[f"Quillfeather tenancy dispute {tag}"]
    assert named["matter_id"] == world["by_name"]["matter_id"] and named["candidates"][0]["by"] == "name" and named["candidates"][0]["score"] >= 0.8
    assert named["files"] == 1 and named["left_out"][0]["reason"] == "empty file"
    assert folders["Misc scans 2019"]["matter_id"] is None and folders["Misc scans 2019"]["files"] == 1                 # nobody's guess
    with connect() as conn:
        ids = [world[k]["matter_id"] for k in ("by_number", "by_name", "spare")]
        assert conn.execute("SELECT count(*) AS n FROM documents WHERE matter_id = ANY(%s)", (ids,)).fetchone()["n"] == 0
    assert client.get(f"{A}/{plan['import_id']}", headers=as_member(world["lead"])).status_code == 403
    assert plan["import_id"] in [i["import_id"] for i in client.get(A, headers=as_member(world["boss"])).json()["items"]]


def test_the_mapping_is_a_persons_to_confirm_or_correct(client, world):
    boss = as_member(world["boss"])
    plan = _plan(client, world)
    iid = plan["import_id"]
    assert client.put(f"{A}/{iid}/mapping", json={"folders": {"No such folder": world["spare"]["matter_id"]}}, headers=boss).status_code == 422
    assert client.put(f"{A}/{iid}/mapping", json={"folders": {"Misc scans 2019": "MTR-NOPE"}}, headers=boss).status_code == 404
    assert client.put(f"{A}/{iid}/mapping", json={"folders": {"Misc scans 2019": world["spare"]["matter_id"]}}, headers=as_member(world["lead"])).status_code == 403
    mapped = client.put(f"{A}/{iid}/mapping", headers=boss, json={"folders": {
        "Misc scans 2019": world["spare"]["matter_id"], f"Quillfeather tenancy dispute {world['tag']}": None}})
    assert mapped.status_code == 200, mapped.text
    folders = {f["folder"]: f["matter_id"] for f in mapped.json()["folders"]}
    assert folders["Misc scans 2019"] == world["spare"]["matter_id"] and folders[f"Quillfeather tenancy dispute {world['tag']}"] is None
    assert mapped.json()["totals"]["matched"] == 2


def test_running_files_each_folder_in_its_matter_with_folders_and_dates(client, world):
    from app.documents.editing import wait_for_indexing

    boss, lead = as_member(world["boss"]), as_member(world["lead"])
    plan = _plan(client, world)
    iid = plan["import_id"]
    assert client.post(f"{A}/{iid}/run?wait=true", headers=lead).status_code == 403
    done = client.post(f"{A}/{iid}/run?wait=true", headers=boss)
    wait_for_indexing()
    assert done.status_code == 200, done.text
    out = done.json()
    assert out["status"] == "done" and out["error"] is None
    report = {r["matter_id"]: r for r in out["report"]}
    a, b = report[world["by_number"]["matter_id"]], report[world["by_name"]["matter_id"]]
    assert (a["filed"], a["already_there"], a["failed"], a["left_out"]) == (3, 0, 0, 1) and (b["filed"], b["left_out"]) == (1, 1)
    assert world["spare"]["matter_id"] not in report                                              # the unmapped folder was left alone

    docs = client.get("/api/documents", params={"matter_id": world["by_number"]["matter_id"], "limit": 50}, headers=lead).json()["items"]
    assert sorted((d["title"], d["folder_path"]) for d in docs) == [("disclosure.txt", "Agreements"), ("notes.txt", ""), ("spa.txt", "Agreements")]
    dates = {d["title"]: str(d["doc_date"])[:10] for d in docs}
    assert dates == {"notes.txt": "2019-03-04", "spa.txt": "2021-06-15", "disclosure.txt": "2021-06-15"}   # the dates the files carried
    assert client.post(f"{A}/{iid}/run?wait=true", headers=boss).status_code == 409                # once
    assert client.put(f"{A}/{iid}/mapping", json={"folders": {}}, headers=boss).status_code == 409
    with connect() as conn:
        logged = conn.execute("SELECT detail FROM audit_events WHERE action = 'import.archive.filed' AND matter_id = %s AND detail->>'import_id' = %s",
                              (world["by_number"]["matter_id"], iid)).fetchone()
    assert logged and logged["detail"]["filed"] == 3


def test_an_import_reaches_closed_matters_and_does_not_file_the_same_document_twice(client, world):
    from app.documents.editing import wait_for_indexing

    boss, lead = as_member(world["boss"]), as_member(world["lead"])
    mid, number = world["spare"]["matter_id"], world["spare"]["matter_number"]
    on = client.put("/api/settings/matters.closed_read_only", json={"value": True}, headers=boss)
    assert on.status_code == 200, on.text
    try:
        assert client.post(f"/api/matters/{mid}/close", json={"outcome": "Completed long ago"}, headers=lead).status_code == 200
        data = _zip({f"{number}/advice.txt": b"Advice given in 2018, kept for the file.", f"{number}/Bills/invoice.txt": b"Invoice 114"})
        first = _plan(client, world, data=data)
        assert first["folders"][0]["matter_id"] == mid                                             # a zip whose top folders are the matters
        ran = client.post(f"{A}/{first['import_id']}/run?wait=true", headers=boss).json()
        wait_for_indexing()
        assert ran["status"] == "done" and ran["report"][0]["filed"] == 2
        again = _plan(client, world, data=data)
        rerun = client.post(f"{A}/{again['import_id']}/run?wait=true", headers=boss).json()
        assert rerun["report"][0]["filed"] == 0 and rerun["report"][0]["already_there"] == 2
        assert client.get("/api/documents", params={"matter_id": mid}, headers=lead).json()["total"] == 2
        empty = _plan(client, world, data=_zip({"Nothing we know/a.txt": b"orphan"}))
        nothing = client.post(f"{A}/{empty['import_id']}/run?wait=true", headers=boss)
        assert nothing.status_code == 422 and "mapped to a matter" in nothing.text
    finally:
        assert client.put("/api/settings/matters.closed_read_only", json={"value": False}, headers=boss).status_code == 200
