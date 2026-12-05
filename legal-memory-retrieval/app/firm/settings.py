"""Firm settings a firm admin changes in the app (plan 21 S2, Appendix H).

The registry below is the single list of settings: its type, default, limits and the
words shown on the settings screen. ``firm_settings`` stores only the ones a firm has
changed, so a new default reaches every firm that never touched it.

Nothing here is secret: any signed-in member may read settings (the UI needs captions
and limits); changing one needs the ``settings.manage`` permission.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from app import access
from app.audit import events as audit
from app.firm import FirmError, emit, guard

PERMISSION = "settings.manage"
# How people sign in is a security decision, held by its own permission (plan 25).
SIGN_IN_PERMISSION = "auth.manage"
SIGN_IN_GROUP = "Sign-in"


@dataclass(frozen=True)
class Setting:
    key: str
    kind: str  # bool | int | text | choice
    default: Any
    label: str
    help: str
    group: str
    choices: tuple[tuple[str, str], ...] = ()  # (value, label) for kind == "choice"
    minimum: int | None = None
    maximum: int | None = None
    max_length: int = 60
    pattern_tokens: tuple[str, ...] = field(default=())  # tokens a format string may use
    optional: bool = False  # text that may be left empty (a list nobody has filled in yet)


def _s(*args, **kwargs) -> Setting:
    return Setting(*args, **kwargs)


REGISTRY: tuple[Setting, ...] = (
    # ── Words on screen ──────────────────────────────────────────────────
    _s("captions.client", "text", "Client", "Word for a client", "Shown wherever the app says Client. In-house teams often use Department.", "Words on screen", max_length=30),
    _s("captions.clients", "text", "Clients", "Word for clients (plural)", "", "Words on screen", max_length=30),
    _s("captions.matter", "text", "Matter", "Word for a matter", "Shown wherever the app says Matter. Some teams use Project or File.", "Words on screen", max_length=30),
    _s("captions.matters", "text", "Matters", "Word for matters (plural)", "", "Words on screen", max_length=30),
    # ── Numbering ────────────────────────────────────────────────────────
    _s("numbering.client_format", "text", "{seq:05}", "Client number format",
       "How a new client's number is written. {seq} is the next client number; {seq:05} pads it to five digits.",
       "Numbering", max_length=40, pattern_tokens=("seq", "year")),
    _s("numbering.matter_format", "text", "{client}-{seq:04}", "Matter number format",
       "How a new matter's number is written. {client} is the client number, {seq} the matter's running number for that client, {year} the opening year. "
       "Also: {firm} the firm code, {client_code} the client's short code (ABC), {practice} the practice code (ENE), {office}, "
       "{fy} the financial year (2026-27) and {firm_seq} the firm's running number for that financial year. Example: {firm}/{client_code}/{practice}/{year}/{firm_seq:04}",
       "Numbering", max_length=60, pattern_tokens=("client", "seq", "year", "firm", "client_code", "practice", "office", "fy", "firm_seq")),
    _s("numbering.matter_code_format", "text", "{practice4}/{office}/{n:05}/{year}", "Matter code format",
       "The code people record time against, made the moment a matter is opened. Tokens: {firm}, {client_code}, {practice} (3 letters), "
       "{practice4} (4 letters), {office}, {year}, {fy}, {firm_seq} (the firm's running number for the financial year), {seq} (the client's running number), {n} (the firm's running matter number).",
       "Numbering", max_length=60, pattern_tokens=("firm", "client_code", "practice", "practice4", "office", "year", "fy", "firm_seq", "seq", "client", "n")),
    _s("numbering.firm_code", "text", "auto", "Firm code", "Short code used as {firm} in matter and invoice numbers, for example TRI. auto: the firm's initials.",
       "Numbering", max_length=8),
    _s("numbering.invoice_format", "text", "INV/{fy}/{seq:05}", "Invoice number format",
       "{seq} is the firm's running invoice number for the financial year; also {fy}, {year}, {firm}.",
       "Numbering", max_length=40, pattern_tokens=("seq", "year", "fy", "firm")),
    _s("numbering.fy_start_month", "int", 4, "Month the financial year starts", "4 = April (India). 1 = January.", "Numbering", minimum=1, maximum=12),
    _s("numbering.client_manual", "bool", False, "Let people type a client number", "Off: numbers are always assigned automatically.", "Numbering"),
    # ── Matters ──────────────────────────────────────────────────────────
    _s("matters.require_conflict_check", "bool", True, "A conflict check must be recorded before a matter opens",
       "A new matter stays Pending until a conflict check with a result is attached.", "Matters"),
    _s("matters.pending_accepts_documents", "bool", False, "Documents can be filed into a Pending matter",
       "Off: uploads and email wait until the matter is open.", "Matters"),
    _s("matters.closed_read_only", "bool", True, "A closed or archived matter is read-only",
       "Nothing can be added or changed until the matter is reopened. Its access list and team can still be updated.", "Matters"),
    _s("walls.two_person_removal", "bool", True, "Lifting a screen takes two people",
       "One person asks, another who manages walls approves. Putting a screen up always takes one.", "Matters"),
    _s("matters.default_access", "choice", "team", "Who can see a new matter",
       "The starting point; the responsible partner can change it per matter.", "Matters",
       choices=(("open", "Everyone in the firm"), ("team", "The matter team only"), ("restricted", "Named people only"))),
    _s("matters.who_can_create", "choice", "permission", "Who can create matters", "", "Matters",
       choices=(("permission", "People whose role allows it"), ("partners", "Partners and administrators only"))),
    # ── Time and billing (plan 48) ───────────────────────────────────────
    _s("ops.currency", "text", "INR", "Default billing currency", "Three-letter code, for example INR, USD, GBP.", "Time and billing", max_length=3),
    _s("ops.tax_bps", "int", 1800, "Default tax on fees (basis points)", "1800 = 18% GST. 0 for none.", "Time and billing", minimum=0, maximum=10000),
    _s("ops.payment_terms_days", "int", 30, "Days a client has to pay an invoice", "", "Time and billing", minimum=0, maximum=365),
    _s("ops.unbilled_alert_days", "int", 30, "Flag recorded time not invoiced after (days)",
       "Unbilled work older than this shows on the partner dashboard as revenue to recover.", "Time and billing", minimum=1, maximum=365),
    _s("ops.time_increment_minutes", "int", 6, "Time is recorded in steps of (minutes)", "6 = tenths of an hour. 1 = exact minutes.",
       "Time and billing", minimum=1, maximum=60),
    _s("ops.kyc_required", "text", "pan,gst,incorporation,signatory,address", "KYC items every client needs",
       "Comma-separated: pan, gst, incorporation, signatory, address, bank, beneficial_owner.", "Time and billing", max_length=200),
    _s("ops.partner_review", "bool", True, "Invoices go to the responsible partner before finance", "", "Time and billing"),
    _s("ops.finance_review", "bool", True, "Invoices go to finance before they are approved", "", "Time and billing"),
    # ── Documents ────────────────────────────────────────────────────────
    _s("documents.force_folder", "bool", True, "Every document must sit in a folder",
       "Off: documents may sit loose at the top of a matter.", "Documents"),
    _s("documents.allow_adhoc_folders", "bool", True, "People can add their own folders",
       "Off: only the folders from the matter's template exist.", "Documents"),
    _s("documents.max_upload_mb", "int", 100, "Largest file that can be uploaded (MB)", "", "Documents", minimum=1, maximum=2048),
    _s("documents.ocr_languages", "text", "eng+hin", "Languages to read in scanned documents",
       "Language codes joined with +, for example eng+hin.", "Documents", max_length=60),
    _s("documents.require_version_comment", "bool", True, "A note is required with every new version", "", "Documents"),
    # ── Web research (plan 38, phase 4) ──────────────────────────────────
    _s("web.mode", "choice", "off", "Web research for the Assistant",
       "Off: the Assistant never searches the web. Suggest: it offers to when a question needs current outside facts. "
       "Auto: it searches when needed. Only a guarded search query and public addresses ever leave the firm.",
       "Web research", choices=(("off", "Off"), ("suggest", "Suggest only"), ("auto", "Auto"))),
    _s("web.daily_budget", "int", 200, "Web searches per day for the whole firm", "", "Web research",
       minimum=0, maximum=100000),
    _s("web.official_domains", "text", "", "More official sources to prefer",
       "Web addresses joined with commas, for example sebi.gov.in, legislation.gov.uk. Courts, regulators and "
       "legislation sites for each legal system are preferred already.", "Web research", max_length=1000, optional=True),
    _s("web.blocked_domains", "text", "", "Sites never to read", "Web addresses joined with commas.", "Web research",
       max_length=1000, optional=True),
    _s("web.public_names", "text", "", "Names that may be searched",
       "The Assistant never sends a client's, party's or person's name in a web search. Names listed here (for example "
       "a state or regulator that is also a client) may be.", "Web research", max_length=1000, optional=True),
    # ── Check-out ────────────────────────────────────────────────────────
    _s("checkout.default_days", "int", 7, "Days a document stays checked out before a reminder", "", "Check-out", minimum=1, maximum=90),
    _s("checkout.reminder_every_days", "int", 3, "Days between reminders after that", "", "Check-out", minimum=1, maximum=30),
    # ── Email ────────────────────────────────────────────────────────────
    _s("email.filing_targets", "choice", "any", "Where email can be filed", "", "Email",
       choices=(("any", "Any folder"), ("email_folders", "Only folders marked for email"))),
    _s("email.default_access", "choice", "inherit", "Who can read a filed email", "The filer can choose differently per email if allowed below.", "Email",
       choices=(("inherit", "Whoever can read its folder"), ("participants", "Only the people on the email"), ("me", "Only the person who filed it"))),
    _s("email.access_override", "bool", True, "The filer can choose who reads each email", "", "Email"),
    _s("email.confirmation_default", "bool", False, "Send a confirmation when an email is filed", "Each person can change this for themselves.", "Email"),
    # ── Sharing outside the firm ─────────────────────────────────────────
    _s("sharing.enabled", "bool", True, "Documents can be shared outside the firm by link", "", "Sharing outside the firm"),
    _s("sharing.default_days", "int", 7, "Days a new link lasts", "", "Sharing outside the firm", minimum=1, maximum=90),
    _s("sharing.max_days", "int", 90, "Longest a link may last (days)", "", "Sharing outside the firm", minimum=1, maximum=365),
    _s("sharing.passcode_required", "bool", False, "Every link needs a passcode", "", "Sharing outside the firm"),
    _s("sharing.download_default", "bool", False, "New links allow download", "", "Sharing outside the firm"),
    _s("sharing.upload_request_max_files", "int", 10, "Most files one upload request accepts", "", "Sharing outside the firm", minimum=1, maximum=100),
    # ── Records ──────────────────────────────────────────────────────────
    _s("records.digest_days", "int", 30, "Days between retention summaries", "The records manager is emailed what has become due for review.", "Records", minimum=1, maximum=365),
    _s("records.export_link_days", "int", 7, "Days a client-file export stays downloadable", "", "Records", minimum=1, maximum=90),
    # ── Sign-in ──────────────────────────────────────────────────────────
    _s("session.idle_minutes", "int", 60, "Minutes of inactivity before sign-out",
       "A browser left alone this long is signed out. Shorter is safer on shared machines.", "Sign-in", minimum=5, maximum=1440),
    _s("auth.password_enabled", "bool", False, "People can sign in with an email and password",
       "For a firm without single sign-on, or for people outside it. Off: single sign-on only.", "Sign-in"),
    _s("auth.require_mfa", "bool", True, "A password sign-in also needs an authenticator code",
       "Each person sets up an authenticator app the first time they sign in with a password.", "Sign-in"),
    _s("auth.second_factor", "choice", "authenticator", "How a password sign-in is confirmed",
       "Authenticator app: a code from the person's app. Code by email: a one-time code sent to their email address "
       "(through the firm's Supabase Auth); \"Forgot your password?\" then sends a code too.", "Sign-in",
       choices=(("authenticator", "Authenticator app"), ("email", "Code sent by email"))),
    _s("auth.password_min_length", "int", 12, "Shortest password allowed", "Long passphrases are better than complicated short ones.",
       "Sign-in", minimum=10, maximum=64),
    _s("auth.step_up_minutes", "int", 10, "Minutes a confirmation lasts before a sensitive action",
       "Exports, purging a version, releasing a legal hold, keys, webhooks and sign-in settings ask the person to confirm it is "
       "them (authenticator code, password or single sign-on) unless they did so within this many minutes.",
       "Sign-in", minimum=1, maximum=240),
    _s("auth.personal_keys", "bool", True, "People can make keys for their own tools",
       "A key acts as its holder, never as more, and can be limited to reading or to the AI-client endpoint.", "Sign-in"),
    _s("auth.sso_creates_people", "bool", False, "Single sign-on adds people who are not yet listed",
       "Off: someone must be added (by hand or by directory provisioning) before they can sign in.", "Sign-in"),
    # ── AI agents (plan 35 R2) ───────────────────────────────────────────
    # Court deadlines and anything that would leave the firm need two lawyers and are not settings: they cannot be lowered.
    _s("limits.daily_ai_requests", "int", 0, "AI requests a person may make each day",
       "Ask, the assistant, AI review, drafting and workflows. 0 means no limit. A person's own limit (Admin → People) wins.",
       "Usage limits", minimum=0, maximum=100000),
    _s("limits.daily_uploads", "int", 0, "Files a person may upload each day", "0 means no limit.", "Usage limits", minimum=0, maximum=100000),
    _s("limits.daily_agent_calls", "int", 0, "Requests AI tools may make for a person each day",
       "Every request an agent or AI client makes with the person's access. 0 means no limit.", "Usage limits", minimum=0, maximum=1000000),
    _s("limits.daily_ai_tokens", "int", 0, "Model tokens a person may use each day",
       "Counted from the model's own report after each answer; the next request is refused once it is over. 0 means no limit.",
       "Usage limits", minimum=0, maximum=100000000),
    _s("agents.notes_review", "choice", "single", "Agents' notes and chronology entries",
       "Who approves a note or chronology entry an agent proposes. Automatic approval is recorded in the audit trail, is "
       "made in the name of the person the agent acts for, and never applies when a cited passage came from outside the firm.",
       "AI agents", choices=(("single", "One person with edit access"), ("auto", "Approved automatically"))),
    _s("agents.draft_review", "choice", "one_lawyer", "Agents' draft documents",
       "A draft an agent proposes is filed in the matter as a Draft and never sent. Court deadlines always need two lawyers.",
       "AI agents", choices=(("one_lawyer", "One lawyer"), ("two_lawyers", "Two lawyers"))),
    _s("agents.other_deadline_review", "choice", "two_lawyers", "Agents' deadlines that are not court dates",
       "Compliance and other non-court deadlines. Court dates (hearings, filings, limitation) always need two lawyers.",
       "AI agents", choices=(("two_lawyers", "Two lawyers"), ("one_lawyer", "One lawyer"))),
)

BY_KEY: dict[str, Setting] = {s.key: s for s in REGISTRY}
# Matter codes and invoice numbers are references, not file names: firms write them with slashes (TRI/ABC/ENE/2026/0145).
SLASH_FORMATS = frozenset({"numbering.matter_code_format", "numbering.invoice_format"})


def _coerce(setting: Setting, value: Any) -> Any:
    """Return ``value`` as the setting's type, or raise FirmError(422) saying what is wrong."""
    name = setting.label
    if setting.kind == "bool":
        if not isinstance(value, bool):
            raise FirmError(422, f"{name}: choose yes or no")
        return value
    if setting.kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise FirmError(422, f"{name}: enter a whole number")
        if setting.minimum is not None and value < setting.minimum:
            raise FirmError(422, f"{name}: the smallest allowed is {setting.minimum}")
        if setting.maximum is not None and value > setting.maximum:
            raise FirmError(422, f"{name}: the largest allowed is {setting.maximum}")
        return value
    if setting.kind == "choice":
        allowed = [c[0] for c in setting.choices]
        if value not in allowed:
            raise FirmError(422, f"{name}: choose one of {', '.join(allowed)}")
        return value
    if setting.optional and isinstance(value, str) and not value.strip():
        return ""
    if not isinstance(value, str) or not value.strip():
        raise FirmError(422, f"{name}: enter some text")
    text = value.strip()
    if len(text) > setting.max_length:
        raise FirmError(422, f"{name}: at most {setting.max_length} characters")
    if setting.pattern_tokens:
        check_format(text, setting.pattern_tokens, name, allow_slash=setting.key in SLASH_FORMATS)
    return text


def check_format(pattern: str, tokens: tuple[str, ...], name: str = "Format", allow_slash: bool = False) -> None:
    """A number format may use only its own {tokens} (optionally {token:05}) and must contain {seq}."""
    import string

    try:
        fields = [(f, spec) for _, f, spec, _ in string.Formatter().parse(pattern) if f is not None]
    except ValueError as exc:
        raise FirmError(422, f"{name}: unbalanced braces") from exc
    for f, spec in fields:
        if f not in tokens:
            raise FirmError(422, f"{name}: {{{f}}} is not available here; use {', '.join('{' + t + '}' for t in tokens)}")
        if spec and not (spec.isdigit() and len(spec) <= 3):
            raise FirmError(422, f"{name}: write padding as {{{f}:05}}")
    if not {"seq", "firm_seq", "n"} & {f for f, _ in fields}:
        raise FirmError(422, f"{name}: must contain {{seq}} so every number is different")
    literal = "".join(lit for lit, *_ in string.Formatter().parse(pattern))
    if any(ch in literal for ch in ("\\\n\t" if allow_slash else "/\\\n\t")):
        raise FirmError(422, f"{name}: use letters, digits, dashes and dots between the parts")


_deployment_defaults: dict[str, Any] | None = None


def deployment_defaults() -> dict[str, Any]:
    """Defaults this deployment sets over the product's own (FIRM_SETTING_DEFAULTS), validated once."""
    global _deployment_defaults
    if _deployment_defaults is None:
        import logging

        from app.config import settings as app_settings

        log = logging.getLogger(__name__)
        out: dict[str, Any] = {}
        raw = (app_settings.firm_setting_defaults or "").strip()
        if raw:
            try:
                given = json.loads(raw)
                if not isinstance(given, dict):
                    raise ValueError("not an object")
            except ValueError as exc:
                log.warning("FIRM_SETTING_DEFAULTS ignored: %s", exc)
                given = {}
            for key, value in given.items():
                try:
                    out[key] = _coerce(BY_KEY[key], value)
                except KeyError:
                    log.warning("FIRM_SETTING_DEFAULTS: unknown setting %s ignored", key)
                except FirmError as exc:
                    log.warning("FIRM_SETTING_DEFAULTS: %s ignored (%s)", key, exc.detail)
        _deployment_defaults = out
    return _deployment_defaults


def default_of(setting: Setting) -> Any:
    return deployment_defaults().get(setting.key, setting.default)


def _stored(conn) -> dict[str, Any]:
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM firm_settings WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id)").fetchall()}


def values(conn) -> dict[str, Any]:
    """Every setting's current value (the default unless the firm changed it)."""
    stored = _stored(conn)
    return {s.key: stored.get(s.key, default_of(s)) for s in REGISTRY}


def get(conn, key: str) -> Any:
    setting = BY_KEY[key]  # a KeyError here is a programming mistake, not a request error
    row = conn.execute("SELECT value FROM firm_settings WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND key = %s", (key,)).fetchone()
    return row["value"] if row else default_of(setting)


def describe(conn) -> list[dict]:
    """The settings screen: every setting with its value, default and the words to show."""
    stored = _stored(conn)
    return [
        {
            "key": s.key, "group": s.group, "kind": s.kind, "label": s.label, "help": s.help,
            "value": stored.get(s.key, default_of(s)), "default": default_of(s), "changed": s.key in stored,
            "choices": [{"value": v, "label": l} for v, l in s.choices],
            "minimum": s.minimum, "maximum": s.maximum,
            "max_length": s.max_length if s.kind == "text" else None,
        }
        for s in REGISTRY
    ]


def _setting(key: str) -> Setting:
    setting = BY_KEY.get(key)
    if setting is None:
        raise FirmError(404, "No such setting")
    return setting


def _permission_for(setting: Setting) -> str:
    return SIGN_IN_PERMISSION if setting.group == SIGN_IN_GROUP else PERMISSION


@guard
def set_value(conn, member_id: str | None, key: str, value: Any) -> dict:
    setting = _setting(key)
    access.require_permission(conn, member_id, _permission_for(setting))
    new = _coerce(setting, value)
    old = get(conn, key)
    if key == "sharing.default_days" and new > get(conn, "sharing.max_days"):
        raise FirmError(422, "A new link cannot last longer than the longest a link may last")
    if key == "sharing.max_days" and new < get(conn, "sharing.default_days"):
        raise FirmError(422, "The longest a link may last cannot be shorter than a new link's life")
    with conn.transaction():
        conn.execute(
            """INSERT INTO firm_settings (key, value, updated_by) VALUES (%s, %s::jsonb, %s)
               ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by, updated_at = now()""",
            (key, json.dumps(new), member_id),
        )
        emit(conn, "settings.changed", "setting", key, actor=member_id, payload={"value": new})
    conn.commit()
    audit.record("admin.setting_changed", member_id=member_id, object_type="setting", object_id=key, detail={"from": old, "to": new})
    return {"key": key, "value": new, "default": default_of(setting), "changed": True}


@guard
def reset(conn, member_id: str | None, key: str) -> dict:
    setting = _setting(key)
    access.require_permission(conn, member_id, _permission_for(setting))
    old = get(conn, key)
    with conn.transaction():
        conn.execute("DELETE FROM firm_settings WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND key = %s", (key,))
        emit(conn, "settings.changed", "setting", key, actor=member_id, payload={"value": default_of(setting), "reset": True})
    conn.commit()
    if old != default_of(setting):
        audit.record("admin.setting_changed", member_id=member_id, object_type="setting", object_id=key,
                     detail={"from": old, "to": default_of(setting), "reset": True})
    return {"key": key, "value": default_of(setting), "default": default_of(setting), "changed": False}


def captions(conn) -> dict[str, str]:
    """The renamable words, for the UI shell."""
    v = values(conn)
    return {k.split(".", 1)[1]: v[k] for k in v if k.startswith("captions.")}
