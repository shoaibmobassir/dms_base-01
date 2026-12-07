# 26 — Connecting the firm's other systems through Nango

Status date: 17 October 2026. Branch `mvp-v1-impl`. Follows plan 25 (mailboxes through Nango). The owner asked for Gmail
and "all types of connectors" — iManage, NetDocuments, Box, HighQ, Litera, LegalZoom and the legal-technology list in
Anthropic's `claude-for-legal` — through Nango wherever Nango offers them.

## What Nango offers (checked against the running Nango's provider list, 1,054 providers)

| Nango has it | Nango does not |
|---|---|
| iManage Work, NetDocuments, HighQ, SharePoint Online, Egnyte, Box, Google Drive, Dropbox, Gmail, Outlook, DocuSign, Ironclad, Agiloft, PandaDoc, Clio, Thomson Reuters *Legal Tracker* | Litera, LegalZoom, Definely, Datasite, Relativity, Everlaw, Consilio, Westlaw/CoCounsel, LexisNexis, CourtListener, Trellis, Midpage, Robin AI, Lawve, L Suite, BoardWise |

Nango is sign-in and token upkeep only. Reading the system and filing the result stay in Precentis, as for mailboxes.

## What is built

`app/connectors/catalog.py` lists every system with an honest `use`: `mail` (plan 25), `browse` (folders and files),
`by_id` (a document id or link), `soon` (Nango signs in; nothing reads it yet), `elsewhere` (no Nango integration; the
route is the vendor's API key or MCP server). `verified` is false for all: nothing has met a real tenant.

| Piece | What it does |
|---|---|
| `app/connectors/sources.py` | One adapter per system — Box, Google Drive (Docs/Sheets/Slides export as Word/Excel/PowerPoint), SharePoint + OneDrive, Dropbox, Egnyte, iManage (customer and library read from the connection), NetDocuments (by id or link). Same item shape for all. |
| `app/connectors/hub.py` | Connect (pending row, Nango's signed webhook completes it; a lost webhook is settled by asking Nango), browse as the person, bring files into a matter: edit access and open matter checked at that moment, the upload policy applies, one outcome per file, never twice into one matter, audited. Nothing is written back. |
| `/api/connectors/catalog`, `/apps`, `/apps/{id}/browse`, `/apps/{id}/import` | Behind `FEATURE_MAIL_SYNC`, with the mailbox routes. |
| `nango.integration_for` | Finds the Nango integration by its provider, so the firm may name it anything. A system not set up answers "ask your administrator". |
| `scripts/nango_setup.py list / add / remove` | Adds an integration to Nango from `CONNECTOR_<KEY>_CLIENT_ID/_SECRET` in the environment (secrets never printed); `list` prints the redirect address and scopes per system. |
| Migration `20261017a` | `connector_connections`, `connector_imports` (additive). |
| Screens | Settings → Connected systems (connect, browse, tick, choose matter, bring in); Admin → Integrations → Connected systems (what is set up, what to register, the command). |

Tests: `tests/test_connector_hub.py` (15, fake Nango, real database and upload path).

## Not done, and why

- **Nothing here has run against a real iManage, NetDocuments, Box, Google, Dropbox, Egnyte or SharePoint account.** The
  adapters follow each vendor's public API from memory and the fake agrees with them; a vendor's real answer may differ.
  Box, Drive and Dropbox are the surest; iManage's paths follow Nango's documented customer/library pattern;
  NetDocuments folders are not wired (id or link only) because its folder API was not confirmed.
- DocuSign, Ironclad, Agiloft, PandaDoc, Clio, HighQ: Nango signs in; no reading yet.
- Systems Nango lacks: they need the vendor's own API key (kept in the key vault) or the vendor's MCP server, with
  Precentis as the MCP client. That is a separate piece of work, one vendor at a time, each under the firm's licence.
- Sending a document *to* iManage/NetDocuments (export, send-and-file): not built.
- Gmail needs the firm's Google OAuth app (`CONNECTOR_GMAIL_CLIENT_ID/_SECRET`, then `nango_setup.py add gmail`); not tested live.

## Log

| Date | What happened |
|---|---|
| 2026-10-17 | Catalogue, adapters, hub, routes, screens, setup script, migration, 15 tests. Checked live: catalogue against the real Nango; a Box connect session through Nango (throwaway integration, removed). |
