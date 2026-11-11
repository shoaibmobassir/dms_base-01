"""Security headers for every response, with a Content-Security-Policy per surface.

Inline scripts are allowed only by hash, computed from the HTML files that are
actually served, so a rebuilt SPA never needs a manual CSP edit.
"""
from __future__ import annotations

import base64
import hashlib
import re
from functools import lru_cache
from pathlib import Path

from app.config import settings

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S | re.I)

# Office hosts that embed add-in task panes.
OFFICE_FRAME_ANCESTORS = (
    "https://*.office.com https://*.office365.com https://*.officeapps.live.com "
    "https://*.microsoft.com https://*.sharepoint.com"
)

BASE_HEADERS = {
    b"x-content-type-options": b"nosniff",
    b"referrer-policy": b"strict-origin-when-cross-origin",
    b"cross-origin-opener-policy": b"same-origin",
    # microphone for voice input (UI roadmap Q5); everything else off
    b"permissions-policy": b"camera=(), geolocation=(), payment=(), usb=(), microphone=(self)",
}


@lru_cache(maxsize=8)
def _script_hashes(path: str, mtime: float) -> str:
    html = Path(path).read_text(encoding="utf-8")
    hashes = []
    for body in _INLINE_SCRIPT.findall(html):
        digest = base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode()
        hashes.append(f"'sha256-{digest}'")
    return " ".join(hashes)


def _hashes_for(filename: str) -> str:
    path = STATIC_DIR / filename
    if not path.is_file():
        return ""
    return _script_hashes(str(path), path.stat().st_mtime)


ADDIN_PREFIX = "/ui/addin/"
EDITOR_PREFIX = "/ui/editor/"


def _supabase_origin() -> str:
    """The Supabase project the sign-in approval page talks to (plan 36), as a CSP source; empty when not configured."""
    from urllib.parse import urlsplit

    raw = (settings.supabase_url or "").strip()
    if not raw:
        return ""
    p = urlsplit(raw)
    return f" {p.scheme}://{p.netloc}" if p.scheme == "https" and p.netloc else ""


def csp_for(path: str) -> str:
    if path.startswith(ADDIN_PREFIX):
        # The Outlook / Word task panes and their sign-in dialog (plan 25 C): Office's own script, framed by Office only.
        return (
            "default-src 'self'; script-src 'self' https://appsforoffice.microsoft.com; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; "
            f"base-uri 'self'; form-action 'self'; frame-ancestors 'self' {OFFICE_FRAME_ANCESTORS}"
        )
    if path.startswith("/ui/word-taskpane.html"):
        return (
            "default-src 'self'; "
            f"script-src 'self' https://appsforoffice.microsoft.com {_hashes_for('word-taskpane.html')}; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'self'; "
            f"frame-ancestors 'self' {OFFICE_FRAME_ANCESTORS}"
        )
    if path.startswith("/ui/word-signin.html"):
        # The sign-in dialog the Word pane opens: a top-level window, never framed.
        return (
            "default-src 'self'; "
            f"script-src 'self' https://appsforoffice.microsoft.com {_hashes_for('word-signin.html')}; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        )
    if path.startswith(EDITOR_PREFIX):
        # The Word editor (GenOffice's Docs editor): framed by Precentis's own pages only. It reads the document and its
        # pictures through blob: URLs, lays out text in workers, and loads fonts it builds in memory.
        return (
            "default-src 'self'; "
            f"script-src 'self' {_hashes_for('editor/word.html')}; "
            "style-src 'self' 'unsafe-inline'; font-src 'self' data: blob:; img-src 'self' data: blob:; "
            "media-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self' blob: data:; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'"
        )
    if path == "/ui" or path.startswith("/ui/"):
        # style 'unsafe-inline': React/Radix set style attributes; scripts stay hash-only.
        return (
            "default-src 'self'; "
            f"script-src 'self' {_hashes_for('index.html')}; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob:; "
            f"connect-src 'self'{_supabase_origin()}; object-src 'none'; base-uri 'self'; form-action 'self'; "
            "frame-ancestors 'none'"
        )
    if path.startswith(("/docs", "/redoc")):
        return ""  # dev-only Swagger UI loads from a CDN; disabled in production
    if path.startswith("/s/"):
        # The page a share link opens sets its own, stricter policy (a nonce per response). Two policies apply
        # together, and this file's default would block that page's one script.
        return ""
    if path.startswith("/api/share/") and path.endswith("/view"):
        # A shared document shown in the browser's own viewer: nothing to restrict but framing.
        return "frame-ancestors 'none'"
    return "default-src 'none'; frame-ancestors 'none'"


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in BASE_HEADERS]
                headers += list(BASE_HEADERS.items())
                if path.startswith(ADDIN_PREFIX):
                    # Office's dialog answers its opener (messageParent); same-origin isolation would cut that line.
                    headers = [(k, b"unsafe-none" if k == b"cross-origin-opener-policy" else v) for k, v in headers]
                csp = csp_for(path)
                # A response that sets its own policy keeps it alone (the supervision record, the desktop-client door's
                # pages): two policies are both enforced, and the default would block what that page allows.
                if csp and not any(k.lower() == b"content-security-policy" for k, _ in headers):
                    headers.append((b"content-security-policy", csp.encode()))
                if settings.env == "production":
                    headers.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)
