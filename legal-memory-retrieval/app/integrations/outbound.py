"""Calls from Precentis to an address someone typed in: webhooks, external tool servers, web pages (plan 38, R8.2).

An administrator or a model can name any address. Without care, "any address" includes the cloud metadata service,
the database on the private network and the server itself. Every such call goes through here:

* the name is looked up **once**, every address it gives is checked, and the connection is made to that checked
  address (TLS still verifies the certificate against the name), so a second lookup cannot swap in a private one;
* only public addresses pass: not private, loopback, link-local, carrier-grade NAT, documentation, multicast or
  reserved ranges, and not a private IPv4 address wrapped in IPv6 (mapped, 6to4, Teredo, NAT64);
* redirects are never followed (a 3xx is returned to the caller, who treats it as a failure);
* every call has a timeout and a cap on how much of the answer is read.

``allow_private`` exists for local development and tests only; callers take it from their own setting.
"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from dataclasses import dataclass, field
from urllib.parse import urlsplit

DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_BYTES = 2_000_000
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")


class OutboundRefused(Exception):
    """The address may not be called. ``detail`` is written for the person who typed it."""

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


def _embedded_v4(a: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if a.ipv4_mapped:
        return a.ipv4_mapped
    if a.sixtofour:
        return a.sixtofour
    if a.teredo:
        return a.teredo[1]           # the client's address
    if a in _NAT64 or a in _NAT64_LOCAL:
        return ipaddress.IPv4Address(int(a) & 0xFFFFFFFF)
    return None


def is_public(ip: str) -> bool:
    """True when ``ip`` is an ordinary address on the public internet."""
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if isinstance(a, ipaddress.IPv6Address):
        inner = _embedded_v4(a)
        if inner is not None:
            return is_public(str(inner))
    # is_global is False for private, loopback, link-local, shared (100.64/10), documentation, benchmarking,
    # reserved and unspecified ranges. Multicast can still be "global", so it is refused separately.
    return a.is_global and not a.is_multicast


@dataclass
class Target:
    """A checked address: connect to ``addresses[0]``, present ``host`` for TLS and the Host header."""
    url: str
    host: str
    port: int
    path: str
    secure: bool
    addresses: list[str] = field(default_factory=list)


def _lookup(host: str, port: int) -> list[str]:
    return sorted({info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})


def check_url(url: str, *, allow_http: bool = False, allow_private: bool = False) -> Target:
    """Parse, look up and check ``url``. Raises :class:`OutboundRefused` with a plain reason."""
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise OutboundRefused("The address must start with https://")
    if parts.username or parts.password:
        raise OutboundRefused("Do not put a user name or password in the address")
    secure = parts.scheme == "https"
    if not secure and not (allow_http or allow_private):
        raise OutboundRefused("The address must start with https://")
    try:
        port = parts.port or (443 if secure else 80)
    except ValueError as exc:
        raise OutboundRefused("The address has a port that is not a number") from exc
    try:
        found = _lookup(parts.hostname, port)
    except (socket.gaierror, UnicodeError) as exc:
        raise OutboundRefused(f"{parts.hostname} could not be found") from exc
    if not found:
        raise OutboundRefused(f"{parts.hostname} could not be found")
    if not allow_private:
        for ip in found:
            if not is_public(ip):
                raise OutboundRefused("That address is on a private network; only public addresses can be called")
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return Target(url=url, host=parts.hostname, port=port, path=path, secure=secure, addresses=found)


class PinnedHTTPS(http.client.HTTPSConnection):
    """HTTPS to an address already checked, still verified against the host's own certificate."""

    def __init__(self, host: str, ip: str, port: int, timeout: float):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self) -> None:
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host: str, ip: str, port: int, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


def connection(target: Target, timeout: float = DEFAULT_TIMEOUT) -> http.client.HTTPConnection:
    return (PinnedHTTPS if target.secure else PinnedHTTP)(target.host, target.addresses[0], target.port, timeout)


@dataclass
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes
    truncated: bool

    @property
    def redirect(self) -> bool:
        return 300 <= self.status < 400


def request(method: str, url: str, *, headers: dict[str, str] | None = None, body: bytes | None = None,
            timeout: float = DEFAULT_TIMEOUT, max_bytes: int = DEFAULT_MAX_BYTES, allow_http: bool = False,
            allow_private: bool = False) -> Reply:
    """One request to a checked address. Redirects come back as they are (``Reply.redirect``), never followed.
    At most ``max_bytes`` of the answer are read; ``truncated`` says when there was more."""
    target = check_url(url, allow_http=allow_http, allow_private=allow_private)
    conn = connection(target, timeout)
    try:
        conn.request(method, target.path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read(max_bytes + 1)
        return Reply(status=resp.status, headers={k.lower(): v for k, v in resp.getheaders()},
                     body=data[:max_bytes], truncated=len(data) > max_bytes)
    finally:
        conn.close()
