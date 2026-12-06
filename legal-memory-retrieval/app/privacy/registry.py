"""Every place the database refers to a person, and what happens to it when they ask for their data or to be erased
(plan 38, R8.6/R8.7).

One entry per (table, column). ``tests/test_member_data_registry.py`` reads the database catalogue — every foreign
key to ``members`` and every column whose name says it holds a person — and fails when one is not listed here, so a
new table cannot quietly fall out of the export or survive an erasure.

What each entry says:

* ``export`` — the person's export includes the rows that name them (secrets never: see ``omit``).
* ``erase`` —
    ``delete``    the person's own content and settings: removed, except rows tied to a matter under legal hold
                  (``matter_sql``), which are kept and listed in the report;
    ``revoke``    a credential that other records point at (API keys): switched off, kept for the audit trail;
    ``keep``      the firm's records (documents, notes, deadlines, walls, the audit trail, administrators'
                  settings): they belong to the firm. They keep the person's id, which names nobody once the
                  person row is pseudonymised;
* ``where`` — an extra condition for which rows count as the person's own (a private playbook, a personal event).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Ref:
    table: str
    column: str
    export: bool
    erase: str                          # delete | revoke | keep
    why: str
    matter_sql: str | None = None       # SQL giving the row's matter (alias t), for the legal-hold check
    where: str | None = None            # extra condition on rows that count as the person's own (alias t)
    omit: tuple[str, ...] = field(default=())   # columns never exported (secrets, hashes, embeddings)
    array: bool = False                 # the column is an array of member ids


_DOC_MATTER = "(SELECT d.matter_id FROM documents d WHERE d.document_id = t.document_id)"
_ASK_MATTER = "(CASE WHEN t.scope_type = 'matter' THEN t.scope END)"

R = Ref
REGISTRY: tuple[Ref, ...] = (
    # ── the person's own content and settings: exported, erased (held matters excepted) ─────────────────────────
    R("chat_sessions", "member_id", True, "delete", "Assistant conversations", matter_sql="t.matter_id"),
    R("ask_answers", "member_id", True, "delete", "Ask the Firm answers", matter_sql=_ASK_MATTER),
    R("ask_history", "member_id", True, "delete", "Ask the Firm questions", matter_sql=_ASK_MATTER),
    R("document_drafts", "member_id", True, "delete", "unsaved editor drafts", matter_sql=_DOC_MATTER),
    R("document_docx_drafts", "member_id", True, "delete", "unsaved Word drafts", matter_sql=_DOC_MATTER),
    R("generated_artifacts", "owner_member_id", True, "delete", "files the Assistant made for the person"),
    R("feedback_messages", "member_id", True, "delete", "feedback the person sent"),
    R("member_favourites", "member_id", True, "delete", "favourites"),
    R("member_feed_state", "member_id", True, "delete", "what the person has seen in Updates"),
    R("member_follows", "member_id", True, "delete", "what the person follows"),
    R("member_pins", "member_id", True, "delete", "pinned matters"),
    R("member_recents", "member_id", True, "delete", "recently opened"),
    R("saved_searches", "member_id", True, "delete", "saved searches", where="NOT t.shared"),
    R("workbench_state", "member_id", True, "delete", "screen layout"),
    R("playbook_pins", "member_id", True, "delete", "the person's playbook tiles"),
    R("calendar_feeds", "member_id", True, "delete", "calendar subscription", omit=("token_hash", "token")),
    R("calendar_events", "owner_member_id", True, "delete", "personal calendar entries", where="t.matter_id IS NULL"),
    R("playbooks", "owner_member_id", True, "delete", "private playbooks",
      where="t.source <> 'shipped' AND NOT EXISTS (SELECT 1 FROM playbook_shares s WHERE s.playbook_id = t.playbook_id)"),
    R("member_limits", "member_id", True, "delete", "the person's usage limits"),
    R("member_usage", "member_id", True, "delete", "the person's daily usage counts"),
    R("review_delegates", "member_id", True, "delete", "who reviews on the person's behalf"),
    R("review_delegates", "delegate_member_id", True, "delete", "reviewing on someone's behalf"),
    R("document_checkouts", "member_id", True, "delete", "documents checked out (released)"),
    R("document_locks", "member_id", True, "delete", "editing locks (released)"),
    R("access_requests", "requester_id", True, "keep", "requests for access to a matter (a decision record)"),
    R("ops_notifications", "member_id", True, "delete", "the person's practice notifications"),
    R("playbook_uses", "member_id", True, "delete", "which Library prompts and workflows the person used"),
    # ── sign-in: never exported (only that it exists), always removed ─────────────────────────────────────────
    R("member_credentials", "member_id", False, "delete", "password"),
    R("member_totp", "member_id", False, "delete", "authenticator secret"),
    R("member_recovery_codes", "member_id", False, "delete", "recovery codes"),
    R("member_identities", "member_id", False, "delete", "single sign-on link"),
    R("identity_links", "member_id", False, "delete", "linked accounts"),
    R("password_tokens", "member_id", False, "delete", "password links"),
    R("auth_mfa_challenges", "member_id", False, "delete", "sign-in steps in progress"),
    R("auth_handoff_tickets", "member_id", False, "delete", "add-in sign-in tickets"),
    R("auth_sessions", "member_id", False, "delete", "browser sessions (ended first)"),
    R("agent_oauth_authz_requests", "member_id", False, "delete", "AI client sign-ins in progress"),
    R("agent_oauth_codes", "member_id", False, "delete", "AI client codes"),
    R("agent_oauth_families", "member_id", False, "delete", "AI client sign-ins"),
    R("agent_oauth_grants", "member_id", False, "delete", "AI client consents"),
    R("api_keys", "member_id", True, "revoke", "keys (switched off; the audit trail names them)",
      omit=("key_hash", "secret_hash", "hash", "prefix_hash")),
    # ── the firm's records: kept; the export lists the person's part where it is about them ──────────────────
    R("audit_events", "member_id", True, "keep", "the audit trail (the person's own actions are exported)",
      omit=("prev_hash", "hash")),
    R("matter_members", "member_id", True, "keep", "matter teams (history of who worked on what)"),
    R("team_members", "member_id", True, "keep", "teams"),
    R("member_roles", "member_id", True, "keep", "roles"),
    R("matter_screens", "member_id", True, "keep", "ethical screens (compliance record)"),
    R("client_screens", "member_id", True, "keep", "client screens (compliance record)"),
    R("opposing_wall_people", "member_id", True, "keep", "opposing walls (compliance record)"),
    R("screen_removals", "member_id", True, "keep", "requests to lift a screen (compliance record)"),
    R("source_file_permissions", "mapped_member_id", False, "keep", "permissions copied from a document source"),
    R("permissions", "allowed_members", False, "keep", "matter access lists", array=True),
    R("permissions", "denied_members", False, "keep", "matter access lists", array=True),
    R("documents", "author_id", False, "keep", "documents (the firm's)"),
    R("document_versions", "created_by_member_id", False, "keep", "document versions (the firm's)"),
    R("document_revision_authors", "member_id", False, "keep", "who wrote which revision"),
    R("document_events", "member_id", False, "keep", "document history"),
    R("annotations", "author_id", True, "keep", "comments on documents (the firm's record of the work)"),
    R("matter_notes", "author_member_id", True, "keep", "matter notes"),
    R("client_notes", "author_member_id", True, "keep", "client notes"),
    R("arguments", "author_member_id", True, "keep", "arguments"),
    R("court_deadlines", "owner_member_id", True, "keep", "deadlines the person owns"),
    R("calendar_events", "created_by", False, "keep", "matter calendar"),
    R("projects", "owner_member_id", True, "keep", "projects"),
    R("projects", "lead_member_id", True, "keep", "projects"),
    R("tab_reviews", "owner_member_id", True, "keep", "tabular reviews (matter work product)"),
    R("agents", "owner_member_id", True, "keep", "AI agents the person set up (they stop when the person is deactivated)"),
    R("agent_proposals", "on_behalf_of", False, "keep", "agent proposals"),
    R("member_erasures", "member_id", False, "keep", "the record that an erasure happened, and its report"),
    R("tool_connector_calls", "member_id", True, "keep", "calls to the firm's external tools made for the person"),
    R("web_queries", "member_id", True, "keep", "searches sent outside the firm for the person (the firm's record of what left it)",
      matter_sql="t.matter_id"),
    R("web_snapshots", "fetched_by_member", False, "keep", "copies of web pages cited in the firm's work"),
    R("time_entries", "member_id", True, "keep", "time the person recorded (the firm's billing record)", matter_sql="t.matter_id"),
    R("expenses", "member_id", True, "keep", "expenses the person recorded (the firm's billing record)", matter_sql="t.matter_id"),
    R("invoice_lines", "member_id", True, "keep", "bill lines for the person's work (the firm's billing record)"),
    R("billing_rates", "member_id", True, "keep", "the person's billing rates (the firm's pricing)"),
    # The request login may not delete workflow runs (the table is written once), so they stay as the firm's record.
    R("workflow_runs", "member_id", True, "keep", "workflows the person ran and what they produced"),
)

# Columns that look like a person but record who did something administrative or are not people at all. The firm
# keeps them as they are (they are records of the firm's own administration).
ACTOR_COLUMNS: frozenset[tuple[str, str]] = frozenset({
    ("access_requests", "decided_by"), ("agent_oauth_clients", "created_by"), ("agent_oauth_clients", "revoked_by"),
    ("agent_oauth_idp_apps", "created_by"), ("agent_proposals", "decided_by"), ("agent_proposals", "reviewer_member_id"),
    ("agents", "created_by"), ("ai_models", "updated_by"), ("annotations", "resolved_by_member_id"), ("api_keys", "created_by"), ("api_keys", "revoked_by"),
    ("archive_imports", "created_by"), ("calendar_events", "created_by"), ("client_contacts", "created_by"),
    ("client_screens", "created_by"), ("clients", "created_by_member_id"), ("clients", "merged_by"),
    ("conflict_checks", "decided_by"), ("conflict_checks", "requested_by"), ("court_deadlines", "confirmed_by_member_id"),
    ("court_deadlines", "created_by_member_id"), ("dispositions", "decided_by"), ("dispositions", "proposed_by"),
    ("document_access", "owner_member_id"), ("document_access", "updated_by"), ("document_links", "added_by"),
    ("document_relations", "created_by"), ("document_shares", "added_by"), ("document_tags", "created_by"),
    ("document_versions", "deleted_by"), ("document_versions", "locked_by"), ("documents", "archived_by"),
    ("documents", "record_by"), ("domain_events", "actor"), ("findings", "created_by"), ("firm_idp", "updated_by"),
    ("firm_settings", "updated_by"), ("legal_hold_matters", "added_by"), ("legal_holds", "created_by"),
    ("legal_holds", "released_by"), ("lookup_lists", "created_by"), ("lookup_values", "created_by"),
    ("matter_access", "updated_by"), ("member_erasures", "requested_by"), ("tool_connectors", "created_by"),
    ("playbook_reviews", "reviewer_member_id"), ("playbook_versions", "saved_by"), ("matter_events", "created_by"), ("matter_grants", "granted_by"),
    ("matter_links", "created_by"), ("matter_screens", "created_by"), ("matter_templates", "created_by"),
    ("matter_tombstones", "deleted_by"), ("matters", "conflict_recorded_by"), ("matters", "created_by_member_id"),
    ("member_limits", "updated_by"), ("member_roles", "granted_by"), ("members", "deactivated_by"),
    ("opposing_wall_people", "added_by"), ("opposing_wall_sides", "added_by"), ("opposing_walls", "created_by"),
    ("opposing_walls", "end_requested_by"), ("opposing_walls", "ended_by"), ("password_tokens", "created_by"),
    ("playbook_shares", "added_by"), ("profile_fields", "created_by"), ("project_activity", "actor_id"),
    ("project_folders", "created_by"), ("project_members", "added_by"), ("retention_schedules", "created_by"),
    ("review_jobs", "created_by"), ("screen_removals", "decided_by"), ("screen_removals", "requested_by"),
    ("share_links", "created_by"), ("share_links", "revoked_by"), ("source_connections", "created_by_member_id"),
    ("tab_cells", "edited_by"), ("tab_cells", "flag_override_by"), ("tab_reviews", "run_by"), ("team_members", "added_by"), ("team_role_grants", "created_by"),
    ("teams", "created_by"), ("upload_batches", "created_by"), ("upload_sessions", "created_by"),
    ("webhook_endpoints", "created_by"), ("workspace_folders", "created_by"),
    # Practice records (plan 48): who set a rate, raised, approved or was asked to move a bill, recorded a payment,
    # took or verified a KYC item, opened a pending matter, decided a client email or added a deadline.
    ("billing_rates", "updated_by"), ("matter_billing", "updated_by"), ("invoices", "created_by"),
    ("invoices", "stage_owner"), ("invoice_stage_log", "actor"), ("payments", "recorded_by"),
    ("client_kyc_items", "created_by"), ("client_kyc_items", "verified_by"), ("pending_matters", "created_by"),
    ("pending_matters", "converted_by"), ("client_email_drafts", "decided_by"), ("matter_drafts", "created_by"),
    ("matter_deadlines", "created_by"),
})

# Names typed into the firm's records as text, not ids. Kept with the record (a document says who wrote it).
NAME_TEXT_COLUMNS: frozenset[tuple[str, str]] = frozenset({
    ("annotations", "author_name"), ("document_revision_authors", "author_name"), ("document_versions", "author_name"),
    ("documents", "author_name"),
})

# Matched by the name pattern but hold no person: a review's grouping, a worker's lease, an email address.
NOT_A_PERSON: frozenset[tuple[str, str]] = frozenset({
    ("tab_reviews", "group_by"), ("tab_rows", "lease_owner"), ("share_links", "recipient"), ("authority_snapshots", "authority_id"),
    ("chunks", "opinion_author"),       # the judge who wrote an opinion in a judgment
    ("matter_drafts", "sender"),        # who sent an intake message from outside the firm (a client, not a member)
})

# Rows that belong to a row the person owns, removed with it (the database cascades; listed for the export).
CHILDREN: dict[str, tuple[str, str, str]] = {
    # child table: (its column, parent table, parent key)
    "chat_messages": ("session_id", "chat_sessions", "id"),
    "playbook_files": ("playbook_id", "playbooks", "playbook_id"),
    "playbook_shares": ("playbook_id", "playbooks", "playbook_id"),          # only private playbooks are erased: none
    "agent_oauth_refresh": ("family_id", "agent_oauth_families", "family_id"),
    "playbook_versions": ("playbook_id", "playbooks", "playbook_id"),           # a private playbook's history goes with it
    "playbook_pins": ("playbook_id", "playbooks", "playbook_id"),               # tiles of a private playbook go with it
    "playbook_reviews": ("playbook_id", "playbooks", "playbook_id"),            # and the lawyers' reviews of it
}


def entries() -> tuple[Ref, ...]:
    """The registry without duplicates (same table and column listed once)."""
    seen: set[tuple[str, str]] = set()
    out: list[Ref] = []
    for r in REGISTRY:
        if (r.table, r.column) not in seen:
            seen.add((r.table, r.column))
            out.append(r)
    return tuple(out)


def covered() -> set[tuple[str, str]]:
    return {(r.table, r.column) for r in entries()} | set(ACTOR_COLUMNS) | set(NAME_TEXT_COLUMNS) | set(NOT_A_PERSON)
