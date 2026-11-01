"""Plan 35 C6 (owner decision R4): webhooks signed the Standard Webhooks way, with the older header for one release.

Design: docs/designs/agent-standards.md §C6 and §R S10. Uses the receiver and world of test_webhooks.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time

import pytest

from app.config import settings
from app.db.connection import connect
from app.integrations import webhooks
from tests.conftest import as_member
from tests.test_webhooks import W, world  # noqa: F401  (fixture)

SECRET = "whsec_" + base64.b64encode(b"k" * 32).decode()


def _expected(secret: str, mid: str, ts: int, body: bytes) -> str:
    key = base64.b64decode(secret.removeprefix("whsec_"))
    return "v1," + base64.b64encode(hmac.new(key, f"{mid}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()


def _headers(secret=SECRET, mid="msg_1", ts=None, body=b'{"a":1}'):
    ts = int(time.time()) if ts is None else ts
    return {"webhook-id": mid, "webhook-timestamp": str(ts), "webhook-signature": _expected(secret, mid, ts, body)}


def test_the_signature_is_hmac_sha256_of_id_timestamp_body_in_base64():
    key = webhooks.key_bytes(SECRET)
    assert key == b"k" * 32
    assert webhooks.standard_signature(key, "msg_1", 1700000000, b"{}") == _expected(SECRET, "msg_1", 1700000000, b"{}")
    fresh = webhooks.new_secret()
    assert fresh.startswith("whsec_") and len(base64.b64decode(fresh[6:], validate=True)) == 32


def test_a_receiver_accepts_a_good_delivery_once():
    seen: set[str] = set()
    h = _headers()
    assert webhooks.verify([SECRET], h, b'{"a":1}', seen=seen) == "msg_1"
    with pytest.raises(webhooks.VerifyError, match="repeated"):
        webhooks.verify([SECRET], h, b'{"a":1}', seen=seen)


@pytest.mark.parametrize("case", ["old", "future", "tampered", "wrong_secret", "missing", "bad_ts"])
def test_a_receiver_refuses(case):
    now = int(time.time())
    body = b'{"a":1}'
    h = _headers(ts=now - 301) if case == "old" else _headers(ts=now + 301) if case == "future" else _headers()
    secrets_ = [SECRET]
    if case == "tampered":
        body = b'{"a":2}'
    if case == "wrong_secret":
        secrets_ = [webhooks.new_secret()]
    if case == "missing":
        h.pop("webhook-signature")
    if case == "bad_ts":
        h["webhook-timestamp"] = "soon"
    with pytest.raises(webhooks.VerifyError):
        webhooks.verify(secrets_, h, body)


def test_during_rotation_either_secret_verifies():
    old, new = SECRET, webhooks.new_secret()
    ts, body = int(time.time()), b"{}"
    both = f"{_expected(new, 'msg_9', ts, body)} {_expected(old, 'msg_9', ts, body)}"
    h = {"webhook-id": "msg_9", "webhook-timestamp": str(ts), "webhook-signature": both}
    assert webhooks.verify([old], h, body) == webhooks.verify([new], h, body) == "msg_9"


def test_a_secret_made_before_this_release_is_read_with_the_url_safe_alphabet():
    raw = b"\xfb\xff" * 16
    legacy = "whsec_" + base64.urlsafe_b64encode(raw).decode().rstrip("=")
    assert webhooks.key_bytes(legacy, "legacy") == raw
    with pytest.raises(ValueError):
        webhooks.key_bytes(legacy, "standard")


def _delivered(world, client, made):
    world["receiver"].got.clear()
    mid = world["matter"]()
    client.post(f"/api/matters/{mid}/notes", json={"text": "Signed"}, headers=as_member(world["partner"]))
    webhooks.run_once()
    got = [g for g in world["receiver"].got if g["headers"].get("x-precentis-event") == "matter.create"]
    assert got, "nothing delivered"
    return got[0]


def test_deliveries_carry_both_signatures_and_a_random_id(client, world):
    made = world["endpoint"]()
    assert made["secret_format"] == "standard"
    sent = _delivered(world, client, made)
    h = sent["headers"]
    assert h["webhook-id"].startswith("msg_") and len(h["webhook-id"]) > 20 and not h["webhook-id"][4:].isdigit()
    assert webhooks.verify([made["secret"]], h, sent["body"]) == h["webhook-id"]
    stamp, signature = (p.split("=", 1)[1] for p in h["x-precentis-signature"].split(","))
    assert signature == hmac.new(made["secret"].encode(), f"{stamp}.".encode() + sent["body"], hashlib.sha256).hexdigest()


def test_a_retry_keeps_the_same_webhook_id(client, world):
    made = world["endpoint"](events=["matter.create"])
    world["receiver"].answer = 500
    world["matter"]()
    webhooks.run_once()
    first = world["receiver"].got[-1]["headers"]["webhook-id"]
    world["receiver"].answer = 200
    with connect() as conn:
        conn.execute("UPDATE webhook_deliveries SET next_attempt_at = now() WHERE endpoint_id = %s AND status = 'pending'", (made["endpoint_id"],))
        conn.commit()
    webhooks.deliver_due()
    assert world["receiver"].got[-1]["headers"]["webhook-id"] == first


def test_replacing_a_secret_signs_with_both_for_a_day_or_stops_the_old_at_once(client, world):
    admin = as_member(world["admin"])
    made = world["endpoint"]()
    replaced = client.post(f"{W}/{made['endpoint_id']}/secret", headers=admin).json()
    assert replaced["previous_secret_until"] and replaced["secret_format"] == "standard"
    sent = _delivered(world, client, made)
    assert len(sent["headers"]["webhook-signature"].split(" ")) == 2
    assert webhooks.verify([made["secret"]], sent["headers"], sent["body"]) and webhooks.verify([replaced["secret"]], sent["headers"], sent["body"])
    leaked = client.post(f"{W}/{made['endpoint_id']}/secret?overlap=false", headers=admin).json()
    assert leaked["previous_secret_until"] is None
    sent = _delivered(world, client, made)
    assert len(sent["headers"]["webhook-signature"].split(" ")) == 1
    with pytest.raises(webhooks.VerifyError):
        webhooks.verify([replaced["secret"]], sent["headers"], sent["body"])
    assert webhooks.verify([leaked["secret"]], sent["headers"], sent["body"])


def test_an_older_endpoints_secret_still_verifies_and_says_it_is_legacy(client, world):
    made = world["endpoint"]()
    legacy = "whsec_" + base64.urlsafe_b64encode(b"\xfb\xff" * 16).decode().rstrip("=")
    with connect() as conn:
        conn.execute("UPDATE webhook_endpoints SET secret = %s, secret_format = 'legacy' WHERE endpoint_id = %s", (legacy, made["endpoint_id"]))
        conn.commit()
    listed = next(e for e in client.get(W, headers=as_member(world["admin"])).json()["items"] if e["endpoint_id"] == made["endpoint_id"])
    assert listed["secret_format"] == "legacy"
    sent = _delivered(world, client, made)
    assert webhooks.verify([legacy], sent["headers"], sent["body"])


def test_the_older_header_can_be_switched_off(client, world, monkeypatch):
    monkeypatch.setattr(settings, "webhooks_legacy_signature", False)
    made = world["endpoint"]()
    sent = _delivered(world, client, made)
    assert "x-precentis-signature" not in sent["headers"] and webhooks.verify([made["secret"]], sent["headers"], sent["body"])


# ── F3: secrets at rest ──────────────────────────────────────────────────────

def test_a_secret_is_stored_encrypted_and_still_signs(client, world):
    made = world["endpoint"]()
    with connect() as conn:
        stored = conn.execute("SELECT secret FROM webhook_endpoints WHERE endpoint_id = %s", (made["endpoint_id"],)).fetchone()["secret"]
    assert stored.startswith(webhooks.SEALED) and made["secret"] not in stored
    assert webhooks.unseal(stored) == made["secret"]
    listed = next(e for e in client.get(W, headers=as_member(world["admin"])).json()["items"] if e["endpoint_id"] == made["endpoint_id"])
    assert listed["secret_hint"] == "…" + made["secret"][-4:] and "secret" not in listed
    sent = _delivered(world, client, made)
    assert webhooks.verify([made["secret"]], sent["headers"], sent["body"])


def test_secrets_saved_in_the_clear_are_sealed_without_breaking_delivery(client, world):
    made = world["endpoint"]()
    replaced = client.post(f"{W}/{made['endpoint_id']}/secret", headers=as_member(world["admin"])).json()   # previous kept 24 h
    with connect() as conn:       # as an endpoint made before encryption would look
        conn.execute("UPDATE webhook_endpoints SET secret = %s, previous_secret = %s WHERE endpoint_id = %s",
                     (replaced["secret"], made["secret"], made["endpoint_id"]))
        conn.commit()
    assert webhooks.seal_existing() >= 1
    assert webhooks.seal_existing() == 0                                     # idempotent
    with connect() as conn:
        row = conn.execute("SELECT secret, previous_secret FROM webhook_endpoints WHERE endpoint_id = %s", (made["endpoint_id"],)).fetchone()
    assert row["secret"].startswith(webhooks.SEALED) and row["previous_secret"].startswith(webhooks.SEALED)
    sent = _delivered(world, client, made)
    assert webhooks.verify([replaced["secret"]], sent["headers"], sent["body"]) and webhooks.verify([made["secret"]], sent["headers"], sent["body"])


def test_seal_and_unseal_round_trip():
    assert webhooks.unseal(webhooks.seal(SECRET)) == SECRET
    assert webhooks.seal(webhooks.seal(SECRET)) == webhooks.seal(SECRET) or webhooks.unseal(webhooks.seal(webhooks.seal(SECRET))) == SECRET
    assert webhooks.seal(None) is None and webhooks.unseal("whsec_plain") == "whsec_plain"
