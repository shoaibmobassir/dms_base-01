"""Sending the few emails sign-in needs (plan 25 S4): an invitation to set a password, a password reset.

SMTP with STARTTLS when SMTP_HOST is set. Without it, outside production, each message is written to the outbox
folder (MAIL_OUTBOX_DIR, default var/outbox) so a developer can open the link; logs never carry it (links hold
credentials and are masked). In production without SMTP nothing is sent and the API says so where it can.
Tests replace ``send``.
"""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from app.config import settings

log = logging.getLogger(__name__)


def send(to: str, subject: str, body: str) -> bool:
    """True if handed to the mail server. Never raises into the caller: a sign-in flow must answer the same way
    whether or not mail went out, so as not to tell anyone who has an account."""
    if not settings.smtp_host:
        if settings.env != "production":
            _to_outbox(to, subject, body)
        else:
            log.warning("mail not configured (SMTP_HOST): a sign-in email to %s was not sent", to)
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        return True
    except Exception:  # noqa: BLE001
        log.exception("sign-in mail to %s failed", to)
        return False


def _to_outbox(to: str, subject: str, body: str) -> None:
    import os
    import time
    from pathlib import Path

    folder = Path(os.environ.get("MAIL_OUTBOX_DIR") or Path(__file__).resolve().parents[2] / "var" / "outbox")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, to, subject
        msg.set_content(body)
        path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{abs(hash((to, subject, time.time_ns()))) % 10**6:06d}.eml"
        path.write_bytes(bytes(msg))
        log.info("mail not configured; message to %s written to %s", to, path)
    except OSError:
        log.exception("could not write to the mail outbox")
