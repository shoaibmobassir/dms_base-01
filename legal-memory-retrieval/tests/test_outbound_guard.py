"""The shared guard for calls to addresses people type (plan 38, R8.2): only public addresses, checked once and
connected to as checked, redirects never followed, answers capped."""
from __future__ import annotations

import http.server
import socket
import threading

import pytest

from app.integrations import outbound

BLOCKED = [
    "127.0.0.1", "10.1.2.3", "172.16.0.9", "192.168.1.1", "169.254.169.254",  # metadata service
    "100.64.0.1",                                                           # carrier-grade NAT
    "0.0.0.0", "224.0.0.1", "255.255.255.255", "192.0.2.10", "198.18.0.1",
    "::1", "fe80::1", "fc00::1", "::",
    "::ffff:127.0.0.1", "::ffff:169.254.169.254",                           # IPv4-mapped
    "2002:7f00:0001::1",                                                    # 6to4 of 127.0.0.1
    "64:ff9b::a9fe:a9fe",                                                   # NAT64 of 169.254.169.254
    "not-an-ip",
]
ALLOWED = ["93.184.216.34", "1.1.1.1", "2606:4700:4700::1111", "64:ff9b::5db8:d822"]  # last: NAT64 of a public v4


@pytest.mark.parametrize("ip", BLOCKED)
def test_private_and_special_addresses_are_refused(ip):
    assert outbound.is_public(ip) is False


@pytest.mark.parametrize("ip", ALLOWED)
def test_public_addresses_pass(ip):
    assert outbound.is_public(ip) is True


def _resolve_to(monkeypatch, *ips):
    monkeypatch.setattr(outbound, "_lookup", lambda host, port: list(ips))


def test_a_name_with_any_private_address_is_refused(monkeypatch):
    _resolve_to(monkeypatch, "93.184.216.34", "10.0.0.5")
    with pytest.raises(outbound.OutboundRefused, match="private network"):
        outbound.check_url("https://mixed.example/hook")


def test_only_https_and_no_credentials(monkeypatch):
    _resolve_to(monkeypatch, "93.184.216.34")
    for url in ("http://plain.example/", "ftp://x.example/", "file:///etc/passwd", "https://user:pw@x.example/", ""):
        with pytest.raises(outbound.OutboundRefused):
            outbound.check_url(url)
    t = outbound.check_url("https://ok.example:8443/a?b=1")
    assert (t.host, t.port, t.path, t.secure, t.addresses) == ("ok.example", 8443, "/a?b=1", True, ["93.184.216.34"])


def test_dns_rebinding_cannot_swap_the_address(monkeypatch):
    """The name is looked up once; the connection goes to the address that was checked, whatever a second lookup says."""
    answers = iter([["93.184.216.34"], ["127.0.0.1"]])
    monkeypatch.setattr(outbound, "_lookup", lambda host, port: next(answers))
    t = outbound.check_url("https://rebind.example/")
    dialled = []
    monkeypatch.setattr(socket, "create_connection", lambda addr, timeout=None: dialled.append(addr) or (_ for _ in ()).throw(OSError("stop")))
    conn = outbound.connection(t, timeout=1)
    with pytest.raises(OSError):
        conn.connect()
    assert dialled == [("93.184.216.34", 443)]


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"x" * 5000)

    def log_message(self, *a):
        pass


@pytest.fixture()
def local_server():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_loopback_server_is_refused_without_the_development_switch(local_server):
    with pytest.raises(outbound.OutboundRefused):
        outbound.request("GET", local_server + "/")


def test_redirects_are_returned_not_followed(local_server):
    reply = outbound.request("GET", local_server + "/redirect", allow_private=True)
    assert reply.status == 302 and reply.redirect
    assert reply.body == b""


def test_answers_are_capped(local_server):
    reply = outbound.request("GET", local_server + "/", allow_private=True, max_bytes=1000)
    assert len(reply.body) == 1000 and reply.truncated


def test_webhooks_use_the_shared_guard(monkeypatch):
    from app.integrations import webhooks

    monkeypatch.setattr(webhooks.settings, "webhooks_allow_private", False)
    _resolve_to(monkeypatch, "::ffff:10.0.0.1")
    with pytest.raises(webhooks.WebhookError, match="private network"):
        webhooks._addresses("https://wrapped.example/hook")
