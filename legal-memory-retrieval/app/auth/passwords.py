"""Password hashing (plan 25 S4): scrypt from the standard library, memory-hard, salted per password.

Stored as ``scrypt$<n>$<r>$<p>$<salt b64>$<hash b64>`` so the cost can be raised later without breaking old
hashes; a hash made with an older cost is re-made at the next successful sign-in.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

# OWASP's recommended scrypt parameters (2^17 · 8 · 128 B = 128 MiB would be stronger; 2^15 keeps a sign-in
# under ~100 ms and 32 MiB of memory on a small server).
N, R, P = 2 ** 15, 8, 1
_MAXMEM = 64 * 1024 * 1024


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, maxmem=_MAXMEM, dklen=32)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(digest)}"


def verify(password: str, stored: str | None) -> bool:
    if not stored:
        _burn(password)
        return False
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             maxmem=_MAXMEM, dklen=len(base64.b64decode(digest)))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, base64.b64decode(digest))


def needs_rehash(stored: str) -> bool:
    try:
        _scheme, n, r, p, *_ = stored.split("$")
        return (int(n), int(r), int(p)) != (N, R, P)
    except ValueError:
        return True


def _burn(password: str) -> None:
    """Spend the same time as a real check (for unknown people), so response time does not reveal who exists."""
    hashlib.scrypt(password.encode(), salt=b"\0" * 16, n=N, r=R, p=P, maxmem=_MAXMEM, dklen=32)


_COMMON = {"password", "passw0rd", "123456789012", "qwertyuiopas", "letmeinletmein", "iloveyouiloveyou",
           "welcome12345", "administrator", "changeme1234", "precentis123"}


def problems(password: str, *, min_length: int, email: str = "", name: str = "") -> list[str]:
    """What is wrong with a proposed password, in words for the person choosing it. Length over complexity."""
    out = []
    if len(password) < min_length:
        out.append(f"Use at least {min_length} characters; a few words make a good one")
    if len(password) > 256:
        out.append("Use at most 256 characters")
    low = password.lower()
    if low in _COMMON or len(set(low)) < 4:
        out.append("That password is too easy to guess")
    local = (email or "").split("@")[0].lower()
    if (local and len(local) >= 4 and local in low) or any(len(w) >= 4 and w in low for w in (name or "").lower().split()):
        out.append("Do not use your name or email in your password")
    return out
