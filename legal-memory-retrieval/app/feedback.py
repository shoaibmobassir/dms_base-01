"""The in-app feedback form (plan 38, R8.5): a person tells the firm's support what went wrong, from the page they
are on. Kept per firm, readable by administrators, and emailed to ``FEEDBACK_EMAIL`` when one is configured.

A screenshot is optional: a PNG or JPEG of at most 2 MB, kept in the object store, never shown to anyone but the
firm's administrators.
"""
from __future__ import annotations

import base64
import binascii
import uuid
from typing import Any

from app import access
from app.audit import events as audit
from app.auth import throttle
from app.config import settings

MAX_SCREENSHOT = 2 * 1024 * 1024
_IMAGE = {"image/png": (b"\x89PNG\r\n\x1a\n", "png"), "image/jpeg": (b"\xff\xd8\xff", "jpg")}


class FeedbackError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _screenshot(data_url: str | None) -> tuple[bytes, str, str] | None:
    """(bytes, content type, extension) from a ``data:image/png;base64,…`` address, or None."""
    if not data_url:
        return None
    head, _, b64 = data_url.partition(",")
    kind = head.removeprefix("data:").removesuffix(";base64")
    if kind not in _IMAGE or not head.endswith(";base64"):
        raise FeedbackError(422, "A screenshot must be a PNG or JPEG image")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise FeedbackError(422, "The screenshot could not be read") from exc
    if len(raw) > MAX_SCREENSHOT:
        raise FeedbackError(413, "The screenshot is larger than 2 MB")
    magic, ext = _IMAGE[kind]
    if not raw.startswith(magic):
        raise FeedbackError(422, "The screenshot is not the image it says it is")
    return raw, kind, ext


def submit(conn, member_id: str | None, *, subject: str, message: str, page: str = "", screenshot: str | None = None,
           user_agent: str = "") -> dict[str, Any]:
    subject, message = (subject or "").strip(), (message or "").strip()
    if not subject or not message:
        raise FeedbackError(422, "Write a subject and a message")
    if not throttle.hit(f"feedback:{member_id}", limit=10, window_seconds=3600):
        raise FeedbackError(429, "You have sent a lot of feedback this hour; try again later")
    shot = _screenshot(screenshot)
    feedback_id = f"FB-{uuid.uuid4().hex[:12]}"
    uri = None
    if shot:
        from app.storage.object_store import get_object_store

        firm = conn.execute("SELECT current_firm_id() AS f").fetchone()["f"] or "nofirm"
        uri = get_object_store().put(f"feedback/{firm}/{feedback_id}.{shot[2]}", shot[0], content_type=shot[1])
    who = conn.execute("SELECT name, email FROM members WHERE member_id = %s", (member_id,)).fetchone() if member_id else None
    conn.execute("""INSERT INTO feedback_messages (feedback_id, member_id, subject, message, page, screenshot_uri, user_agent)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                 (feedback_id, member_id, subject[:200], message[:5000], (page or "")[:500], uri, (user_agent or "")[:300]))
    conn.commit()
    emailed = False
    if settings.feedback_email:
        from app.auth import mailer

        body = (f"From: {who['name'] if who else member_id} <{(who or {}).get('email') or 'no email'}>\n"
                f"Page: {page or '(not given)'}\nReference: {feedback_id}\n"
                f"Screenshot: {'attached in Precentis (Admin → Feedback)' if uri else 'none'}\n\n{message}\n")
        emailed = mailer.send(settings.feedback_email, f"[Precentis feedback] {subject[:150]}", body)
        if emailed:
            conn.execute("UPDATE feedback_messages SET emailed = true WHERE feedback_id = %s", (feedback_id,))
            conn.commit()
    audit.record("feedback.submit", member_id=member_id, object_type="feedback", object_id=feedback_id,
                 detail={"emailed": emailed, "screenshot": bool(uri)})
    return {"feedback_id": feedback_id, "emailed": emailed,
            "message": "Thank you. Your message reached the firm's support" + (" by email." if emailed else ".")}


def listing(conn, member_id: str | None, limit: int = 100) -> list[dict[str, Any]]:
    access.require_permission(conn, member_id, "users.manage")
    rows = conn.execute("""SELECT f.feedback_id, f.subject, f.message, f.page, f.screenshot_uri IS NOT NULL AS has_screenshot,
                                  f.emailed, f.created_at, f.member_id, m.name AS member_name
                           FROM feedback_messages f LEFT JOIN members m USING (member_id)
                           ORDER BY f.created_at DESC LIMIT %s""", (limit,)).fetchall()
    return [dict(r) for r in rows]
