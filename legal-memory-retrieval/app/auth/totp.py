"""Time-based one-time codes (RFC 6238 over RFC 4226 HOTP), written on the standard library.

Six digits, 30-second steps, SHA-1 (what every authenticator app supports). A code is accepted for the step it
was made in and one step either side, to allow for a phone's clock being a little off; the caller records the
step used so the same code cannot be used twice.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

STEP_SECONDS = 30
DIGITS = 6
WINDOW = 1


def new_secret() -> str:
    """A fresh 160-bit secret, base32 as authenticator apps expect (no padding)."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret_b32: str) -> bytes:
    padded = secret_b32.upper() + "=" * (-len(secret_b32) % 8)
    return base64.b32decode(padded)


def hotp(secret_b32: str, counter: int) -> str:
    digest = hmac.new(_key(secret_b32), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10 ** DIGITS).zfill(DIGITS)


def step_at(moment: float | None = None) -> int:
    return int((time.time() if moment is None else moment) // STEP_SECONDS)


def code_at(secret_b32: str, moment: float | None = None) -> str:
    return hotp(secret_b32, step_at(moment))


def matching_step(secret_b32: str, code: str, *, after_step: int = 0, moment: float | None = None) -> int | None:
    """The step ``code`` belongs to, if it is current (± one step) and later than ``after_step``; else None."""
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(code) != DIGITS:
        return None
    now = step_at(moment)
    for step in range(now - WINDOW, now + WINDOW + 1):
        if step > after_step and hmac.compare_digest(hotp(secret_b32, step), code):
            return step
    return None


def provisioning_uri(secret_b32: str, *, account: str, issuer: str) -> str:
    """The otpauth:// address an authenticator app reads from a QR code."""
    label = quote(f"{issuer}:{account}")
    return f"otpauth://totp/{label}?" + urlencode({"secret": secret_b32, "issuer": issuer, "digits": DIGITS,
                                                   "period": STEP_SECONDS, "algorithm": "SHA1"})
