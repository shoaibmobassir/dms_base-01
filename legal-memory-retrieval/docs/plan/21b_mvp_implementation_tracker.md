# 21b — MVP implementation tracker

Companion to `21_mvp_dms_launch.md` (the plan) and `21a_mvp_owner_requirements.md` (what the owner supplies).
This file is the working record: what already exists on `mvp-v1`, what is missing, the order it gets built, and a log.

Branch: `mvp-v1-impl` (cut from `mvp-v1` at `c0198b2`, 2026-10-12). Merge back with `git merge --ff-only mvp-v1-impl`.

Status key: ✅ built and tested · 🟡 partly there · ⬜ missing · ➖ not in MVP

---

## 1. Baseline (before any MVP work)

- Backend suite on `mvp-v1`: **1,118 passed, 2 failed, 1 skipped** (2026-10-12).
  Failing before any change: `test_health::test_architecture_and_info` (the architecture doc is not on this branch)
  and `test_ingest_jobs_api::test_ingest_job_create_and_status` (400 from a path outside the allowed ingest roots in a worktree).
- Database: 82 tables, 40 migrations applied, 172 matters, 23 clients, 3,127 documents, 16 members.
- The plan (written against `main`) under-counted what exists: folders, single-copy links, tags, shares, locks, version
  upload/compare/restore, access modes, grants, screens (walls), access requests, a hash-chained audit log, conflict checks,
  CSV imports and OIDC sign-in are already on this branch.

## 2. Gap analysis by module (evidence from code and the live schema)

### M1 Firm and identity
| Item | Status | Evidence / gap |
|---|---|---|
| Firm profile (name, descriptor, office) | ✅ | `firm_profile`, `/api/system/firm` |
| Members, activate/deactivate | ✅ | `members.active`, `people_router` deactivate/reactivate |
| Roles and permissions | 🟡 | 6 roles, 13 permissions (`firm_roles`, `role_permissions`); no Records Manager, Paralegal, Read-only, Guest; no per-item level "Download" |
| Groups / teams | ✅ | `teams`, `team_members`, admin routes |
| SSO (OIDC + PKCE), sessions, API keys | ✅ | `app/auth/*`, `auth_sessions`, `api_keys` |
| MFA for local accounts | ➖ | no local passwords exist; SSO carries MFA |
| Service accounts | 🟡 | API keys exist; no "on behalf of" in audit |
| Lookup tables (classes, statuses, matter types, courts) | ✅ | `lookup_lists`, `lookup_values`, `/api/lookups`, Admin → Lists. Records still store the label text; S5/S7 move them to keys |
| Configurable captions | 🟡 | settings `captions.*`, served at `/api/system/firm`, used by the sidebar; page headings still say Client/Matter |
| Firm settings store | ✅ | `firm_settings` + registry in `app/firm/settings.py` (31 settings), `/api/settings`, Admin → Settings |

### M2 Clients and matters
| Item | Status | Evidence / gap |
|---|---|---|
| Create / edit client, notes, statuses | ✅ | `firm.clients_router`, `client_notes`, `clients.status` |
| Client number | ✅ | `clients.client_seq`, `client_number`, format setting |
| Client group, contacts, IDs, merge | ⬜ | |
| Create / edit matter, team, related matters, events | ✅ | `firm.matters_router`, `matter_members`, `matter_links`, `matter_events` |
| Matter number per client, configurable format | ✅ | `matters.client_matter_seq`, `matter_number`; `app/firm/numbering.py` |
| Lifecycle Pending → Open → On hold → Closed → Archived | ✅ | open / archive / unarchive routes; edits cannot jump the gates. Closed and archived are not yet read-only (S14) |
| Conflict record gate before Open | ✅ | a matter is Pending until a covering check is clear or waived; filing into a pending matter is refused |
| Appendix B.1 profile fields (forum, parties, key dates, custom) | 🟡 | court, jurisdiction, opposing_party, claim_amount exist; no case number, bench, opposing counsel, originating partner, custom fields |
| Matter templates (folders, defaults) and re-apply | ⬜ | |
| Matter home: latest documents / latest emails across folders | 🟡 | matter detail lists documents; no folder-agnostic latest stream for emails |
| My Matters, shared lists, categories | 🟡 | `member_pins` (pinned matters) only |
| Follow a matter / notifications | ⬜ | |
| Bulk matter import (CSV, dry run) | ✅ | `firm.imports_router` with templates |
| Matter notes | 🟡 | client notes exist; matter notes do not |
| Key dates / deadlines / calendar | ✅ | `court_deadlines`, `calendar_events`, ICS feed |

### M3 Document store
| Item | Status | Evidence / gap |
|---|---|---|
| Upload single / many / folder, policy by file bytes | ✅ | `upload_batches`, `upload_policy.py` (pdf, docx, xlsx, pptx, odt, doc, xls, ppt, msg, rtf, txt, md, csv, eml, png, jpg, tif) |
| Zip expansion | ✅ | `expand_zip`: unpacked under a folder named after the zip, folders kept; unsafe paths, nested zips, password-protected and unaccepted entries are left out and reported (`left_out`); entry count and unpacked size capped |
| Resumable upload | ⬜ | Wave 2 |
| Virus scan hook | 🟡 | ClamAV client present, off by default |
| Text extraction | 🟡 | PDF, DOCX, text, xlsx, pptx, rtf, eml read directly; doc/xls/ppt/odt read through the PDF renderer (Gotenberg); a file that cannot be read is still stored and findable by name and profile. `.msg` still has no text (S13) |
| OCR for scans and photos | ✅ | Scanned PDFs were already OCR'd (ocrmypdf/tesseract in the PDF reader; the first version of this tracker missed it). S8 adds pictures (png/jpg/tif) and the firm's OCR languages setting. Hindi needs the `hin` tessdata pack on the server (S16 runbook) |
| Permanent human document number (`85423.4`) | ✅ | `documents.doc_number` from a column default; `app/documents/numbers.py` |
| Profile on upload, inheritance, mass edit | ✅ | `app/documents/profile.py`: class, status, date, author, 13 seeded fields + firm-defined ones; starting values from the folder, then the matter; `/profile/bulk`. Profile templates per class: Wave 2 |
| Folders per matter | ✅ | `workspace_folders`, workspaces routes |
| Move / copy / also-file (single copy, many places) | ✅ | `document_links`, move-home, copy routes |
| Related documents | ✅ | `document_relations`: one row per pair, read from both sides with the inverse label; linked by document number |
| Tags | ✅ | `document_tags` |
| Duplicate detection | ✅ | `/api/workspaces/duplicates`, `content_sha256`, `blobs` |
| Preview (PDF, Office → PDF), find in document, outline | ✅ | Gotenberg rendition, blocks/search/outline routes |
| Download original / PDF | 🟡 | original yes; zip of folder/matter no |
| Trash and restore | ✅ | `documents.archived_at`, archive/restore routes |
| Favourites, recents, My Documents, checked-out list | ✅ | `app/personal.py`, `/api/me`; documents list filters `recent`, `favourite`, `mine`, `checked_out`; Home "Recently opened" |
| Saved filters / saved searches | ✅ | `saved_searches`: own and shared with the firm; on the documents list (matters list and search page: S12) |
| Activities panel (job progress, retry, undo) | 🟡 | upload batch status only |

### M4 Versions and check-out
| Item | Status | Evidence / gap |
|---|---|---|
| Upload new version, version list, compare, restore | ✅ | editor routes `versions`, `compare`, `restore`, `commits` |
| Version comment | 🟡 | `change_summary` exists; not required |
| Official version, lock a version | ⬜ | |
| Delete / purge a version | ✅ | `deleted_at`, purge route |
| Check-out (explicit, long-lived, with due date) | 🟡 | `document_locks` is a short editor session lock with heartbeat and takeover; no check-out/check-in workflow |
| Stale-base warning | ✅ | `base_version_id` on saves |
| Reminders for long check-outs | ⬜ | |

### M5 Email
| Item | Status | Evidence / gap |
|---|---|---|
| File a saved email (.eml) into a matter | ✅ | `app/mail/parse.py`, `app/mail/filing.py`; `emails` beside the document |
| The same message filed once per matter (by Message-ID) | ✅ | whoever files it and however it arrives |
| Attachments as documents of their own, linked to the email | ✅ | through the upload path (type checks, virus scan, text); signature pictures left out |
| Conversations | ✅ | by the first message's id, falling back to the subject; Email tab on the matter |
| Matter filing address | ✅ | `app/mail/inbound.py`: a token per matter; filed only when the sender is at the firm and may add documents |
| Filing inbox for what could not be filed | ✅ | `mail_inbox`, with the reason; file or discard |
| Mailbox folder sync, Outlook add-in | ⬜ | S13c |
| Outlook `.msg` files | 🟡 | stored and findable by name; text and conversation not read |

### M6 Security and walls
| Item | Status | Evidence / gap |
|---|---|---|
| Matter access modes, grants with expiry, screens, hide existence | ✅ | `matter_access`, `matter_grants`, `matter_screens`, ACL refresher |
| Access requests with decision | ✅ | `access_requests` |
| SQL-level enforcement | ✅ | `doc_acl_state`, `permissions` compiled table |
| Document privacy / shares | ✅ | `document_access`, `document_shares` |
| Wall policy objects (types, scope above matter, locked) | ✅ | `client_screens`: a person off every matter of a client, present and future; `matter_screens.via_client`. Opposing-team policies: Wave 2 |
| Two-person wall removal | ✅ | `screen_removals`, setting `walls.two_person_removal` (on by default); the approver is another walls manager, or a roles manager where the firm has one Risk officer |
| Apply security to contents, mass access change | ✅ | `app/access/bulk.py`: reset per-document access, `/api/access/bulk`, `/api/access/handover` (+ `/plan`, which changes nothing) |
| View-only switch (no download) | ✅ | `matter_access.readers_view_only`; the three download routes refuse and audit; the page hides Download |
| Access report between dates, blocked attempts | ✅ | `/api/access/matters/{id}/report` (JSON or CSV), on the matter's Access tab |
| Unusual-activity alerts | ⬜ | |

### M7 Search and Ask
| Item | Status | Evidence / gap |
|---|---|---|
| Full-text + vector + rerank retrieval with ACL | ✅ | `app/retrieval`, engine v2 |
| Ask the Firm with citations and grounding check | ✅ | `answers` router, `app/grounding` |
| Find-only shape (no follow-up drafting), matter facts card | ⏸ | The owner asked for Ask the Firm's screen to stay exactly as it was; not built. Ask does now resolve matter, client and document numbers (`app/km/scope.py`) |
| Classic search with profile filters, operators, saved searches | ✅ | `app/search_query.py`: words, "phrases", OR, -exclusions and `name:value` filters in the documents and matters search boxes; `/api/search/operators`; saved searches (S10). The quick-find palette still takes plain words |
| Go to document number | ✅ | `/api/documents/by-number/{ref}`, command palette, list search |

### M8 Records
| Item | Status | Evidence / gap |
|---|---|---|
| Close matter with checks, reopen | ✅ | close-check / close / reopen |
| Archive rule | 🟡 | `20261007c_archive_rule.sql` |
| Declare record, retention schedules, legal hold, disposition, client-file export | ✅ | `app/records.py`, `/api/records`, Admin → Records; `retention_schedules`, `legal_holds`, `dispositions` (certificate kept), `documents.record_at` |

### M9 Audit
| Item | Status | Evidence / gap |
|---|---|---|
| Append-only hash-chained audit, verify, export bundle | ✅ | `audit_events.prev_hash/hash`, `/events/verify`, `/export-bundle` |
| Per-document history | ✅ | `document_events`, `/history` |
| Audit viewer filters, CSV, usage report | ✅ | `app/api/routers/audit_view.py` (`/api/audit/log`, `/usage`, `/log/verify`), Admin → Audit |

### M10 External sharing · M11 Migration · M12 Admin
| Item | Status | Evidence / gap |
|---|---|---|
| External links, upload requests | ✅ | `app/sharing.py`: only a fingerprint of the link is stored; expiry, passcode with lock-out, read-only or download, withdraw; `/s/{token}` page needs no account; every use recorded |
| Guest accounts | ⬜ | Wave 2 |
| CSV imports for clients/matters/people | ✅ | |
| Document archive import wizard, mappings, dry run | ✅ | `app/firm/archive_import.py`, `/api/archive-imports`, Admin → Import: a folder is matched to its matter by number, reference or name; files keep their sub-folders and their dates; closed matters can be imported into |
| Admin console (users, roles, teams, walls) | ✅ | `admin` router + AdminPage |
| Lookups, templates, retention, settings screens | ⬜ | |
| Webhooks | ⬜ | `domain_events` table exists as a source |

## 3. Build order (series)

Each step ends with tests green, a live HTTP check, and a commit. The static bundle is rebuilt once per phase.

| # | Step | Plan phase | Status |
|---|---|---|---|
| S0 | Docs: plan on branch, owner requirements, this tracker, IP origin entry | P0 | ✅ |
| S1 | Feature switches, route removal, SPA gating | P0 | ✅ |
| S2 | Firm settings store + lookup tables (classes, statuses, matter types, practice areas, courts) + captions | P1 | ✅ |
| S3 | Document numbers (`number.version`), go-to by number, numbers in lists and downloads | P2 | ✅ |
| S4 | Client number, matter number format, lifecycle (Pending / On hold / Archived), conflict gate | P1 | ✅ (closed/archived read-only moves to S14) |
| S5 | Matter profile fields (Appendix B.1) + admin-defined custom fields | P1 | ✅ |
| S6 | Matter templates: folder tree, defaults, re-apply | P1 | ✅ |
| S7 | Document profile (Appendix B.2), profile on upload, inheritance, mass edit | P2 | ✅ |
| S8 | Text extraction for xlsx, pptx, rtf, doc; OCR for scans; zip upload | P2 | ✅ (`.msg` text and resumable upload carried to S13 / Wave 2) |
| S8b | Matter rules: who can do what (create, read, change, delete), closed and archived matters read-only, uploads need edit access | P1 | ✅ (matrix in 21c §5a) |
| S9 | Check-out / check-in workflow, official and locked versions, required version comment, reminders | P3 | ✅ |
| S10 | Recents, favourites, My Matters lists, My Documents, saved searches, related documents | P2 | ✅ |
| S11a | Roles and what they allow (nine shipped, firm-defined, editable matrix); read-only people; Risk manages access, not content | P4 | ✅ |
| S11b | View-only matters, documents back on the matter's access, the same change on many matters, hand one person's matters to another | P4 | ✅ |
| S11c | Walls above the matter (client-level), two-person wall removal, access report between dates | P4 | ✅ |
| S12 | Search operators and filters on the documents and matters lists; Ask the Firm understands matter, client and document numbers | P5 | ✅ (Ask's screen left as it was, on the owner's instruction: no facts card, follow-ups untouched) |
| S13a | Email as records: read, filed once per matter, attachments beside it, conversations, the Email tab | P6 | ✅ |
| S13b | A matter's own filing address, the hand-over point for the mail server, the filing inbox | P6 | ✅ (needs `MAIL_INBOUND_DOMAIN` and `MAIL_INBOUND_SECRET` and a mail route at the firm; see 21a) |
| S13c | Mailbox folder sync (Microsoft 365, Gmail), Outlook add-in, `.msg` files | P6 | ⬜ needs the firm's tenant credentials to build against; `.msg` needs a reader for Outlook's file format |
| S14 | Records: retention schedules, legal holds, declared records, two-person disposal with a certificate, client-file export | P7 | ✅ |
| S14b | Follow a matter or a document; Updates: what is new on what you follow, and what is waiting on you | P7 | ✅ (in the app; email delivery needs an outgoing mail account) |
| S15 | Sharing outside the firm: links to read documents, requests for files | P8 | ✅ |
| S15b | Import wizard for a document archive: plan (files nothing), map folders to matters, run | P8 | ✅ (a zip up to the upload limit; larger archives still come from a server folder) |
| S15c | Guest accounts for people outside the firm | P8 | ⬜ Wave 2 |
| S16 | Hardening: the audit trail on screen (filters, spreadsheet, usage, integrity check) | P9 | ✅ |
| S16b | Load test, runbooks, backup and restore drill, penetration test | P9 | ⬜ needs the pilot's cloud account and a vendor (owner requirements I4, I7) |

## 4. Log

| Date | Step | What happened |
|---|---|---|
| 2026-10-12 | setup | Branch `mvp-v1-impl` cut from `mvp-v1`; baseline 1,118 passed / 2 failed (both pre-existing). |
| 2026-10-12 | S1 | Feature switches in `app/config.py`; `app/api/surface.py` registers only enabled services and removes in-browser editing routes from the editor service; `/api/system/info` publishes `surface`; SPA hides navigation, routes, palette entries and buttons. 14 new tests. Live check on :8031: 10 disabled services answer 404, DMS services 200. |
| 2026-10-12 | S0 | Plan 21, owner requirements (21a), this tracker (21b) and the IP origin entry added to the branch. |
| 2026-10-12 | S2 | Firm settings (registry of 31, typed validation, only changed values stored) and pick-lists (8 system lists seeded, Indian courts, values in use imported; retire not delete; locked matter-status list). `/api/settings`, `/api/lookups`, Admin tabs. 28 API tests + browser test. Browser tests gain an `mvp` project. |
| 2026-10-12 | S3 | `documents.doc_number` (3,127 documents numbered in arrival order; sequence not owned by the column so numbers are never reused). Detail, list, by-number lookup, numbered download names, header chip, list column, palette go-to. 37 tests + 2 browser tests. |
| 2026-10-13 | S4 | Client numbers (23) and matter numbers (172) backfilled; formats are firm settings. Pending and Archived statuses; conflict-check gate using the existing conflict search (a check run *for* a matter skips that matter's own other side); filing into pending matters refused; archive / bring back. 16 tests + browser test of pending → check → open. |
| 2026-10-13 | build | Static bundle rebuilt and committed; the built app passes the 6 `mvp` browser tests on :8031. Backend suite: 1,213 passed, same 2 pre-existing failures. |
| 2026-10-13 | S4b | Internal keys are never shown: client keys are `CLI-00001`, people see the client and matter numbers everywhere; the old matter code stays as a searchable "reference". Ask the Firm's question ideas moved to its own endpoint (they had been served by the Assistant, which is off at launch), with a browser test that sweeps every page for calls to switched-off services. |
| 2026-10-13 | S5 | Profile fields for matters and clients: 19 field kinds of data in one JSONB column validated against `profile_fields`; firm-defined fields, required/optional, ordering, pick-lists, search inside values. Admin → Fields. 27 tests. |
| 2026-10-13 | S6 | Matter templates: folder tree, default document class per folder, default access mode, suggested by matter type; applied at creation, re-applied later (adds only); template folders can be fixed. 5 templates seeded. 22 tests. |
| 2026-10-13 | S7 | Document profile: details asked at upload, inherited from folder then matter, edited one at a time or in bulk, shown in lists, filterable and searchable. 29 tests. |
| 2026-10-13 | S8 | Readers for Excel, PowerPoint, RTF, email files, pictures (OCR) and old Office formats; zip uploads unpacked with guards; the browser accepts the same types as the server and reports each file inside a zip. 22 tests. Older browser suite with every feature on: 104 passed, 1 failed (New matter dialog taller than the window; fixed: dialogs now scroll inside the window). |
| 2026-10-13 | S8b | Matter rules after the owner asked who can do what. Found and closed three gaps: no way to delete a matter, administrators could not open one, and anyone who could read a matter could upload into it. Closed and archived matters are now read-only (life cycle, team and access list excepted). Delete: administrators and Risk, or the lead while Pending; only an empty matter; reason required; `matter_tombstones` keeps what happened and protects the number. Page controls come from `abilities`. 14 API tests + 3 browser tests. |
| 2026-10-13 | S9 | Check-out for days (not the minutes-long editor lock), check-in as the next version, cancel, release with a reason; official and locked versions; a note required with a new version (firm setting); a new version takes any accepted file type; a document's status is no longer rewritten by saving a version. The document page gets Check out / New version / Check in (the MVP build had no way to add a version without the Word editor). 13 API tests + 1 browser test. |
| 2026-10-13 | S10 | Recently opened (documents and matters), favourites, "Added by me", saved searches (own and shared), related documents. None of them grants access: each list is read through the access rules. 7 API tests + 1 browser test. |
| 2026-10-13 | S11a | Roles: `content.edit` is the permission that separates working people from read-only ones; records manager, paralegal and read-only roles added; a firm can add roles and edit the matrix (Admin, Roles), with a lock-out guard. Risk's `walls.manage` no longer counts as manage on every matter: it reaches the access list only. The Access tab stays available on a closed matter. 7 API tests + 1 browser test. |
| 2026-10-13 | S11b | View-only matters; putting restricted documents back on the matter's access (private ones only by Risk); bulk grant, revoke, screen, unscreen; handover of one person's matters with a plan shown first. 5 API tests + 2 browser tests. |
| 2026-10-13 | S11c | Client walls; lifting a screen with two people; access report. First full run of the MVP browser suite: 18 of 21 passed; the three failures were one real bug (the template suggestion stopped following the matter type once applied), one design slip (the document page uses the header-only fetch, so opening it did not count as recent) and one test that clicked a server-driven checkbox too eagerly. All fixed. 7 API tests + 1 browser test. |
| 2026-10-13 | S12 | The search box reads `type:` `status:` `author:` `matter:` `client:` `number:` `title:` `folder:` `ext:` `before:` `after:` `date:` `is:` (and their matter counterparts), shows the filters it found, says what it could not use, and offers help. Words now combine as all / any (`OR`) / not (`-`), with "phrases". Ask the Firm resolves matter numbers, client numbers and "document 85423" to the right matter; numbers behind a wall resolve to nothing. 23 API tests + 1 browser test. |
| 2026-10-13 | S13a | An email is read into who, when and which conversation; filed once per matter; its attachments filed beside it through the normal upload path and linked as related documents. Matter Email tab (conversations, newest first) and an email card on the document. 13 API tests + 1 browser test. |
| 2026-10-13 | S13b | Each matter has an address of its own. Mail the firm's server hands over is filed when the sender is someone at the firm who may add documents to that matter; otherwise it waits in the filing inbox with the reason (unknown sender, no access, unknown address, matter not open). 5 API tests. |
| 2026-10-13 | S14 | Records: schedules by matter type (a matter takes its schedule on closing), legal holds (nothing under one can be deleted, archived or destroyed), declared records (no new versions), disposal proposed by one person and approved by another with a certificate of what was destroyed, client-file export as a zip with an index. Admin → Records. 7 API tests + 1 browser test. Second full browser run: MVP 22 of 23 (the search help panel slid under the side navigation; fixed), older all-features suite 103 passed, 0 failed. |
| 2026-10-13 | S15 | Sharing outside the firm. A link to read chosen documents (read-only renders a copy; download is a choice), and a link to send files into a folder of a matter through the normal upload checks. Links expire, can carry a passcode (five wrong guesses lock it for fifteen minutes), and are withdrawn at once from the matter's Access tab. 8 API tests + 2 browser tests. Third full browser run: MVP 25 of 25. |
| 2026-10-13 | S14b | Follow and Updates. The news is read from what already happened (document history, matter events, filed email) rather than copied into inboxes, so it respects access as it stands now. "Waiting on you" counts overdue check-outs, email that could not be filed, and requests only this person can decide. 5 API tests + 1 browser test. |
| 2026-10-13 | S15b | Archive import: a zip of folders, one per matter. The plan proposes a matter for each folder (a number in the folder's name is trusted, a name match is offered as a guess, anything weaker is left for a person) and lists what cannot be imported; nothing is filed until it is run. Files go through the normal upload path, so duplicates are recognised and a second run files nothing twice. 4 API tests + 1 browser test. |
| 2026-10-13 | S16 | The audit trail had an export API and no screen. Admin → Audit now reads it newest first with names and matter numbers, filtered and paged, downloadable, with a per-person usage view and a check of the hash chain. Also: a screen for the same access change on several matters, and saved searches on the Matters list. 5 API tests + 1 browser test. |
| 2026-10-14 | P1a | Plan 23 pile 1, first half. Matter notes. A records manager files onto a closed matter without reopening it (audited). Folder or matter as a zip. A share link stops when its maker loses access. The filer chooses who reads a filed message when the firm allows it. Clients: parent group, contacts, look-alike warning, merge that keeps both numbers. 10 API tests. |
| 2026-10-14 | P1b | Outlook `.msg` files are read by our own reader of the published compound-file and message formats (no library added), with guards against damaged and looping files; they file like any email, attachments beside them, and the same message as `.eml` is recognised as already filed. 3 tests. |
| 2026-10-14 | P1c | Opposing-team walls: a standing rule with two sides. Database triggers put the screens up whenever a matter is staffed, a grant is made or a matter opens, so every path is covered. People found on both sides are given one first. Ending takes two people under the two-person rule. Clients on opposite sides cannot be merged. Admin screen. 3 API tests. |
| 2026-10-14 | P1d | Resumable upload: a session per large file, 8 MB parts kept in the object store, per-part and whole-file hashes, a day to finish, then the ordinary upload path. The browser sends files over 50 MB this way and carries on after a reload. 3 API tests. |
| 2026-10-14 | P2a | Webhooks. The audit trail is the source, read from a cursor, so nothing is announced twice or missed. Signed deliveries (HMAC-SHA256 over timestamp and body), retried further apart for about a day, then marked dead; an endpoint that keeps failing is paused and says why. The connection goes to the address that was checked, not a second lookup. Admin screen. 3 API tests against a local receiver. |
| 2026-10-14 | P2b | Practice-system sync. Two idempotent calls (client, matter) keyed by the other system's id; the matter takes that system's number; closing and reopening follow; a change of lead is reported, not applied. A service-account role whose key works only on these routes. 3 API tests. |
| 2026-10-14 | P3a | An MCP endpoint (`/api/mcp`, off unless `FEATURE_MCP` is on): a person's own AI client gets two tools, search and fetch, that run the Documents page's own queries under that person's key. A view-only reader can find a document and cannot fetch its text. Every fetch is audited. No session state; JSON answers only. 3 API tests. |

## 5. Things found along the way

- **The plan under-counted the code base.** A real conflict search (clients, aliases, subsidiaries, every matter's other side, with Risk decisions) already existed, so S4 wired it to the matter lifecycle instead of building a "record only" gate.
- **Cold-start hazard (pre-existing).** Creating a matter queues a background rebuild of its search profile, which loads the embedding model in a worker thread. If another request loads the same model on the request thread at that moment, both stall. A warmed server preloads the model, so production is unaffected; tests must call `wait_for_indexing()` after creating a matter. Worth a lock around first model load in S16.
- **A full corpus re-ingest drops tables (`schema.sql` has DROP statements)** while `schema_migrations` still says every migration ran, so columns added by migrations (`doc_number`, `client_number`, `matter_number`, and many older ones) would be lost. Pre-existing; needs a decision before any re-ingest (fold migrations into `schema.sql`, or have ingest stop dropping).
- **Older tests assume pre-MVP behaviour.** `tests/conftest.py` switches every feature on and pins "a matter opens at once" for the run, restoring the firm's own setting afterwards. New MVP behaviour is tested in its own files with the setting set explicitly.
- **Killing a test run skips its cleanup.** Twice a killed run left test matters and a stale setting in the shared database; both were removed by hand. Prefer letting runs finish.
- **FastAPI 0.141 registers routers lazily**, so route-absence checks read the OpenAPI document and real HTTP status codes, not `app.routes`.
- **A document's status was coupled to its version's status.** Saving a new version reset the document's status; S7 re-applies the status the uploader chose, and S9 separates the two properly.
- **The browser and the server disagreed about accepted files.** The server accepted 13 types while the upload dialog allowed three; S8 made the browser's list match.
- **Leftover browser-test data breaks other tests.** The cleanup script crashed on a foreign key, leaving test matters that changed Ask the Firm's answers. Cleanup now removes a matter's source rows, folders and upload batches first.
- **Reading was enough to upload.** The upload route only checked that the matter was visible. It now needs edit access, like every other change to a matter's contents.
- **Most seeded matters are Closed**, and the older suite edits their documents. It runs with the read-only rule pinned off (like the conflict-check rule); the rule is tested where it is switched on.
- **Risk's `walls.manage` counted as manage on every matter** (so Risk could change a matter's details and staff it). Narrowed in S11a; one older test that staffed a matter as the administrator now acts as the matter's lead.
- **A seeded person holds both administrator and Risk roles**, so tests that need one without the other create their own people and remove them.
- **An upload leaves `source_files` rows** that outlive a purged document and block deleting the matter by foreign key. Matter deletion removes them once it has checked the matter holds no documents.
- **A deleted person's id can be reused within 15 seconds** (only in tests, which delete people), and the "is this person active" cache then answered for the earlier holder. Creating a person now clears it.
- **Postgres reads `'yesterday'::date` happily.** Dates that come from people are checked in code before they reach SQL.
- **The audit trail outlives test people**, and their ids are reused, so tests count audit rows by matter, never by person.
- **Two content policies apply together.** The site-wide security layer added its default policy on top of the share page's own, and the pair blocked that page's script. API tests passed (they do not run scripts); the browser test caught it. The share page now carries one policy.
- **A matter chooser built on what a person can open is the wrong tool for an administrator's import**: it showed an internal key for a matter the administrator had no place on, and could not find such matters at all. The import has its own chooser over every matter of the firm, by number and name.
- **The coverage record (plan 23) called three things missing that were partly there.** Retry of failed uploads existed (Recent uploads); tax and registration numbers existed as client profile fields; `.msg` needed no library, only the published format.
- **A wall has to live below the application.** Five code paths staff a matter or grant access. Rather than teach each one about opposing-team walls, the database puts the screens up on insert, and the application only explains refusals.
- **A screen can be called for twice** (a client wall and an opposing-team wall, or two walls). Taking one down re-checks the others, so a person never slips through the gap.
- **The server counted days in UTC.** Between midnight and 05:30 in India, "today" in the audit screen was empty and a deadline due "today" was a day off. The firm now has a time zone (`FIRM_TIME_ZONE`, default Asia/Kolkata): every database session counts days in it and Python asks the same clock (`app/clock.py`). Moments are still stored and sent as UTC.
- **The embedding and rerank models stalled on a Mac's GPU** when the request thread and a background thread used it together (the "cold-start hazard" above, finally caught in the act). Models now run on CPU unless `MODEL_DEVICE` says otherwise, which is also what production has.
- **One browser test failed once and passed on every re-run** (withdrawing a share link, in the first full run after a rebuild). Not reproduced; noted in case it returns.
- **Browser tests kept sample documents in a seeded matter.** Three older specs each keep one sample in the Acme matter, and one archived (rather than removed) a document there on every run; 21 had piled up. With all three samples in view the matter's search profile shifted enough for one Ask the Firm test to fall just under its threshold (0.349 against 0.35). The cleanup now purges them after every browser run and rebuilds the matter's profile; the specs make their sample again when they need it.
- **The browser asked for "today" in UTC.** Closing a matter at 2 a.m. in India sent yesterday's date, which the server (now on the firm's day) rightly refused as before the opening date. The three places that did this now use the viewer's own calendar day.
- **A new listed service needs a health route**: two older tests walk the service catalog and call each one's `/health`.

