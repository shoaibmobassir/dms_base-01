"""Plan 23 pile 2: another system is told when something happens, by a signed message that is retried.

A small HTTP server on this machine stands in for the other system. Everything created is removed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import access
from app.config import settings
from app.db.connection import connect
from app.integrations import webhooks
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")
W = "/api/integrations/webhooks"


class _Receiver:
    """The other system: keeps what it is sent and answers as told."""

    def __init__(self):
        self.got: list[dict] = []
        self.answer = 200
        box = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - the name http.server calls
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                box.got.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                self.send_response(box.answer)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hooks/precentis"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def events(self) -> list[dict]:
        return [json.loads(g["body"]) for g in self.got]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _caught_up() -> None:
    """Read the audit trail to its end, so a test starts from now."""
    while True:
        webhooks.fan_out()
        with connect() as conn:
            row = conn.execute("SELECT (SELECT last_seq FROM webhook_cursor) AS at, (SELECT coalesce(max(seq), 0) FROM audit_events) AS top").fetchone()
        if row["at"] >= row["top"]:
            return


@pytest.fixture
def world(seeded, client, monkeypatch):
    from app.documents.editing import wait_for_indexing

    monkeypatch.setattr(settings, "webhooks_allow_private", True)
    with connect() as conn:
        admins = [r["member_id"] for r in conn.execute("SELECT member_id FROM members WHERE active ORDER BY 1").fetchall()
                  if access.has_permission(conn, r["member_id"], "integrations.manage")]
        partners = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'partner' AND m.active ORDER BY 1")
            if access.member_roles(conn, r["member_id"]) == ["partner"]]
    if not admins or not partners:
        pytest.skip("needs an administrator and a partner")
    receiver = _Receiver()
    box = {"admin": admins[0], "partner": partners[0], "receiver": receiver, "matters": [], "endpoints": []}

    def matter() -> str:
        r = client.post("/api/matters", headers=as_member(partners[0]), json={
            "title": f"Webhook test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "lead_member_id": partners[0]})
        assert r.status_code == 201, r.text
        box["matters"].append(r.json()["matter_id"])
        wait_for_indexing()
        return r.json()["matter_id"]

    def endpoint(**body) -> dict:
        r = client.post(W, json={"name": f"Billing {uuid.uuid4().hex[:6]}", "url": receiver.url, "events": ["matter.*"], **body}, headers=as_member(admins[0]))
        assert r.status_code == 201, r.text
        box["endpoints"].append(r.json()["endpoint_id"])
        return r.json()
    box["matter"], box["endpoint"] = matter, endpoint
    _caught_up()
    yield box
    wait_for_indexing()
    receiver.close()
    with connect() as conn:
        conn.execute("DELETE FROM webhook_endpoints WHERE endpoint_id = ANY(%s) OR url = %s", (box["endpoints"], receiver.url))
        for mid in box["matters"]:
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        conn.commit()


def test_an_endpoint_is_told_what_it_asked_for_in_a_signed_message(client, world):
    admin, receiver = as_member(world["admin"]), world["receiver"]
    before = world["matter"]()                      # happened before anyone was listening: never announced
    _caught_up()
    made = world["endpoint"]()
    assert made["secret"].startswith("whsec_") and made["events"] == ["matter.*"] and not made["include_detail"]
    listed = next(e for e in client.get(W, headers=admin).json()["items"] if e["endpoint_id"] == made["endpoint_id"])
    assert "secret" not in listed and listed["secret_hint"] == "…" + made["secret"][-4:]     # the secret is shown once

    mid = world["matter"]()
    assert client.get(f"/api/matters/{mid}", headers=as_member(world["partner"])).status_code == 200     # reading is not news
    assert client.post(f"/api/matters/{mid}/notes", json={"text": "Call the client on Friday"}, headers=as_member(world["partner"])).status_code == 201
    queued, sent = webhooks.run_once()
    assert sent == queued >= 2
    events = receiver.events()
    assert [e["type"] for e in events][:1] == ["matter.create"] and "matter.note.add" in [e["type"] for e in events]
    assert all(e["matter_id"] == mid for e in events) and before not in json.dumps(events)
    first = events[0]
    assert first["object"] == {"type": "matter", "id": mid} and first["actor"] == world["partner"] and first["id"].startswith("evt-") and "detail" not in first
    # The receiver can check the message is ours and whole.
    sent_as = receiver.got[0]
    stamp, signature = (part.split("=", 1)[1] for part in sent_as["headers"]["x-precentis-signature"].split(","))
    assert signature == hmac.new(made["secret"].encode(), f"{stamp}.".encode() + sent_as["body"], hashlib.sha256).hexdigest()
    assert sent_as["headers"]["x-precentis-event"] == "matter.create" and sent_as["path"] == "/hooks/precentis"
    # Nothing is sent twice.
    assert webhooks.run_once() == (0, 0) and len(receiver.got) == len(events)
    log = client.get(f"{W}/{made['endpoint_id']}/deliveries", headers=admin).json()["items"]
    assert {d["status"] for d in log} == {"delivered"} and log[-1]["event_type"] == "matter.create" and log[-1]["response_status"] == 200

    # An endpoint that asks for the detail gets what the audit trail noted.
    receiver.got.clear()
    detailed = world["endpoint"](events=["matter.note.add"], include_detail=True)
    assert client.post(f"/api/matters/{mid}/notes", json={"text": "Second note"}, headers=as_member(world["partner"])).status_code == 201
    webhooks.run_once()
    mine = [json.loads(g["body"]) for g in receiver.got if g["headers"]["x-precentis-delivery"] in
            {str(d["delivery_id"]) for d in client.get(f"{W}/{detailed['endpoint_id']}/deliveries", headers=admin).json()["items"]}]
    assert len(mine) == 1 and mine[0]["type"] == "matter.note.add" and isinstance(mine[0]["detail"], dict)


def test_who_may_register_an_endpoint_and_where_it_may_point(client, world, monkeypatch):
    admin = as_member(world["admin"])
    body = {"name": "Billing", "url": world["receiver"].url, "events": ["matter.*"]}
    assert client.get(W, headers=as_member(world["partner"])).status_code == 403
    assert client.post(W, json=body, headers=as_member(world["partner"])).status_code == 403
    for events, why in ((["document.view"], "never announced"), (["chat.*"], "no such group"), (["Matter Create"], "name such as"), ([" "], "at least one")):
        r = client.post(W, json={**body, "events": events}, headers=admin)
        assert r.status_code == 422 and why in r.text, r.text
    assert client.post(W, json={**body, "url": "https://billing:secret@example.com/hook"}, headers=admin).status_code == 422
    assert client.post(W, json={**body, "url": "ftp://example.com/hook"}, headers=admin).status_code == 422
    assert client.post(W, json={**body, "url": "https://no-such-host.invalid/hook"}, headers=admin).status_code == 422
    # In a real firm an endpoint cannot be pointed at the firm's own network, nor sent in the clear.
    monkeypatch.setattr(settings, "webhooks_allow_private", False)
    for url in (world["receiver"].url, "https://127.0.0.1/hook", "https://localhost/hook", "https://10.0.0.8/hook", "https://169.254.169.254/latest/meta-data"):
        r = client.post(W, json={**body, "url": url}, headers=admin)
        assert r.status_code == 422, (url, r.text)
    assert "events" not in [k for k in client.get(f"{W}/events", headers=admin).json() if k != "groups"]
    assert {"matter.*", "document.*", "email.*", "access.*"} <= {g["pattern"] for g in client.get(f"{W}/events", headers=admin).json()["groups"]}


def test_a_failed_delivery_is_tried_again_then_given_up_and_can_be_sent_by_hand(client, world, monkeypatch):
    admin, receiver = as_member(world["admin"]), world["receiver"]
    made = world["endpoint"](events=["matter.create"])
    log_url = f"{W}/{made['endpoint_id']}/deliveries"
    assert client.post(f"{W}/{made['endpoint_id']}/test", headers=admin).json() == {"ok": True, "response_status": 200, "error": None}
    assert receiver.events()[-1]["type"] == "webhook.test"
    receiver.got.clear()

    receiver.answer = 500
    assert client.post(f"{W}/{made['endpoint_id']}/test", headers=admin).json()["ok"] is False
    world["matter"]()
    assert webhooks.run_once() == (1, 0)
    row = client.get(log_url, headers=admin).json()["items"][0]
    assert row["status"] == "pending" and row["attempts"] == 1 and row["response_status"] == 500 and "500" in row["last_error"]
    assert webhooks.deliver_due() == 0                         # not due yet: the next try waits

    def due_now():
        with connect() as conn:
            conn.execute("UPDATE webhook_deliveries SET next_attempt_at = now() WHERE endpoint_id = %s AND status = 'pending'", (made["endpoint_id"],))
            conn.commit()
    for _ in range(len(webhooks.RETRY_AFTER)):
        due_now()
        webhooks.deliver_due()
    row = client.get(log_url, headers=admin).json()["items"][0]
    assert row["status"] == "dead" and row["attempts"] == len(webhooks.RETRY_AFTER) + 1
    listed = next(e for e in client.get(W, headers=admin).json()["items"] if e["endpoint_id"] == made["endpoint_id"])
    assert listed["dead"] == 1 and listed["consecutive_failures"] == row["attempts"] and listed["last_failure_at"]

    # The receiver is mended; the dead delivery is sent again by hand.
    receiver.answer = 200
    receiver.got.clear()
    assert client.post(f"{W}/deliveries/{row['delivery_id']}/redeliver", headers=admin).status_code == 200
    assert webhooks.deliver_due() == 1 and receiver.events()[0]["type"] == "matter.create"
    assert client.get(log_url, headers=admin).json()["items"][0]["status"] == "delivered"

    # An endpoint that keeps failing is paused and says why; a person switches it back on.
    monkeypatch.setattr(webhooks, "PAUSE_AFTER", 2)
    receiver.answer = 503
    world["matter"]()
    world["matter"]()
    webhooks.run_once()
    paused = next(e for e in client.get(W, headers=admin).json()["items"] if e["endpoint_id"] == made["endpoint_id"])
    assert paused["active"] is False and "failed deliveries in a row" in paused["paused_reason"]
    receiver.answer = 200
    world["matter"]()
    assert webhooks.run_once()[1] == 0                       # paused: nothing goes out, nothing is lost
    on = client.patch(f"{W}/{made['endpoint_id']}", json={"active": True}, headers=admin).json()
    assert on["active"] and on["paused_reason"] is None and on["consecutive_failures"] == 0
    due_now()
    assert webhooks.deliver_due() == 3

    # A new secret signs from then on; a deleted endpoint is gone with its log.
    replaced = client.post(f"{W}/{made['endpoint_id']}/secret", headers=admin).json()
    assert replaced["secret"].startswith("whsec_") and replaced["secret"] != made["secret"]
    assert client.delete(f"{W}/{made['endpoint_id']}", headers=admin).status_code == 204
    assert client.get(log_url, headers=admin).status_code == 404
