"""Sending the few emails sign-in needs (plan 25 S4): an invitation to set a password, a password reset.

SMTP with STARTTLS when SMTP_HOST is set; otherwise the message is logged (development), never dropped silently.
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
        log.info("mail not configured; would send to %s: %s\n%s", to, subject, body)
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
