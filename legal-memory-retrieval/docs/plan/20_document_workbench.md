# Plan 20 — Document Workbench: matter workspace, durable tabular reviews, playbooks, library

Started 2026-10-07. Status keys: `[ ]` open · `[~]` in progress · `[x]` done (with date + evidence).
Builds on plan 16 (viewer/editor, versions, locks, compare), plan 17 (privacy, tracked formatting, comments,
write layer), plan 18 (Word review) and plan 15 (Assistant multi-doc review, long-doc editing).
Supersedes the never-started PM gates of plans 06 (workflows), 07 (tabular), 08 (document review) and
09 (library) — their requirement sections still stand; their designs are replaced by the one below.

## Inputs (product research only)

- **Mike (AGPLv3)** — product-level notes pasted by the product owner on 2026-10-07. No Mike source, schema,
  API, UI or prose was opened or used for this plan. Every Mike observation below is restated as a
  technology-independent requirement first (see `docs/legal/IP_ORIGIN_RECORD.md`, entry "Document Workbench").
- **VS Code** — UX pattern reference only (activity bar, explorer, tabs, split editors, command palette,
  source-control view, problems panel, status bar). No VS Code code is used.
- **Folio by stella** (`github.com/stella/folio`, **Apache-2.0**, v0.x, ProseMirror-based .docx engine that
  keeps tables, headers/footers, footnotes and tracked changes on round-trip) — a *candidate dependency*,
  evaluated in Phase 0. Not a design source.

## What already exists (verified in code 2026-10-07)

| Area | State | Where |
|---|---|---|
| Exact view (PDF / Word rendition), comments on pages, carry-forward | Done | plan 16 E0/E6, plan 17 G2 |
| In-browser Word editing (paragraph model, TipTap), tracked text + formatting write-back | Done; tables/headers/footnotes **not editable** | `DocumentEditorPage.tsx`, `app/documents/editing.py`, `docx_format.py` |
| Versions, upload-as-version, locks + takeover, drafts, compare + compare.docx | Done | `/api/editor/*` |
| Word review import (revisions, authors, comments) | Code exists, plan 18 checkboxes not updated | `app/documents/docx_review.py`, `docx_comments.py` |
| Document privacy, matter ACL in every read | Done | plan 17 P1b |
| Matter folders | Done (project folders) | `app/api/routers/projects.py`, plan 09 delivery |
| Assistant: read/search/edit/comment/review tools, edit proposals | Done; one document per panel | `app/chat/tools/*`, `ChatPage.tsx` |
| Tabular review | **In-memory only** (`_REVIEWS_DB` dict — lost on restart, not shared, no lease) | `app/api/routers/tabular.py`, `app/review/tabular_service.py` |
| Workflows | 3 YAML step playbooks, run API, **no UI, no user-created, no sharing** | `app/workflows/*` |
| Library / templates | **Missing** (documents must belong to a matter) | — |
| Multi-document workspace (tabs, split, palette) | **Missing** — one document page at a time | — |

## Requirements (technology-independent)

Workbench
1. W-R1 A lawyer opens a **matter as a workspace**: one screen with the matter's folders and documents on the
   left, several documents open as tabs, two side by side, and the Assistant alongside.
2. W-R2 Find and open anything fast by keyboard: quick open by name, a command list for every action, search
   across the matter's documents with results that open at the hit.
3. W-R3 The workspace remembers what was open (tabs, split, panel sizes, scroll position) per person per matter.
4. W-R4 Every open document shows, without a click: version, who is editing, autosave state, privacy, page and
   word count, and open review findings and comments.

Document "source control"
5. W-R5 Unsaved work is a visible **working draft** against a base version; saving is an explicit step with a
   note, like committing; the draft can be discarded.
6. W-R6 History shows every version with author, kind (human save, upload, Assistant edit, accepted review,
   restore) and note; any two versions can be compared side by side and as a redline.
7. W-R7 An old version can be **restored as a new version**; history is never rewritten.
8. W-R8 A version can be deleted (bytes purged, e.g. on a client instruction) but stays in history as
   "deleted — cannot be restored"; who deleted it and why is audited.
9. W-R9 All Assistant edits to one document in **one Assistant turn** become one version, not one per edit.
10. W-R10 Replacing a document's content with another document's content makes a new version of the target;
    the user is told what happens to the source.

Full-fidelity editing
11. W-R11 Tables, headers/footers, footnotes, numbering and existing tracked changes survive editing, and tables
    are editable in the browser (today's v1 limit), decided by a measured experiment (Phase 0).

Assistant in the workspace
12. W-R12 The Assistant knows the workspace scope: the matter, the open documents, the active document and the
    current selection; it only ever sees what the member may read.
13. W-R13 Assistant edits appear **inside the editor** as suggested changes, accepted or rejected one by one or
    all at once; accepting saves one version (W-R9).
14. W-R14 Selection actions: ask about it, redraft it, explain it, compare it with firm precedent.

Tabular review
15. W-R15 Run many questions over many documents as a **table** (rows = documents or folders, columns = named
    questions with an answer format: text, date, yes/no, list, choice); each cell has an answer, a short reason,
    citations to the source passages and a status.
16. W-R16 Reviews are durable, belong to a matter (or to the person), are shared by the matter's access rules,
    survive restarts, and two runs never fill the same cell at once.
17. W-R17 Cells fill live; a cell or a whole column can be re-run; a column's question can be edited (its cells
    go stale); a lawyer can overwrite a cell (kept with their name).
18. W-R18 Clicking a citation opens the source document beside the table at the quoted passage.
19. W-R19 Ask the Assistant questions about the filled table; export to Excel with citations.

Playbooks
20. W-R20 Reusable **playbooks** of two kinds: *instructions* the Assistant follows (with practice area,
    jurisdiction, language, optional reference documents) and *column sets* that start a tabular review.
21. W-R21 Three sources: shipped with the product, published by the firm (KM), and personal; firm and shipped
    playbooks are read-only and are duplicated to edit; personal ones can be shared with people or teams.
22. W-R22 Start a playbook from the Assistant (`/` command), the command list, or a quick action on a document.

Library and templates
23. W-R23 Each person has a private library of files not tied to a matter; the firm has a curated template and
    precedent library.
24. W-R24 "New from template" copies the template into a matter as a new document (version 1 with a link to its
    source); the template itself is never edited by drafting.

Containers and shared documents (added 2026-10-07 from decision D1)
25. W-R25 Two kinds of workspace: a **matter** (organised, permissioned by the firm's access model) and a
    **project** (a free workspace anyone can create, any number, with its own members, holding documents,
    spreadsheets, tabular reviews, notes and chats). A project may optionally be linked to a matter.
26. W-R26 A document is stored **once**. The same document can appear in several matters, projects and the
    owner's library through **links**, not copies; an edit made from any of them is the same document and the
    same version history.
27. W-R27 Links show as **tags** on the document. Uploading sets them automatically from where the person
    uploads (matter / project / library, folder, client, uploader, detected document type); linking into
    another workspace or filing into a matter adds a tag; unlinking removes it. People can add their own tags
    and filter by them.
28. W-R28 Linking never widens access: a member sees a linked document only if they could already read it at its
    home. Uploading a file that already exists offers "use the existing document" only among documents the
    uploader can read; byte-level de-duplication in storage is always silent.
29. W-R29 A divergent draft is an explicit "Make a copy" (a new document that shares the stored bytes until
    edited), never a side effect of linking.

## Decisions (product owner, 2026-10-07)

| # | Question | Decision | Affects |
|---|---|---|---|
| D1 | Matter vs project | **Both.** Project is a separate entity anyone can create (any number); matter stays the organised, permissioned container. Documents are stored once and related to matters/projects/library by **links shown as tags**, set dynamically from the upload context. | W0 (new), W1, W4–W6 |
| D2 | Editor engine | Delegated → decided by the Phase 0 bake-off with the gate in X1. If no option clears the gate, keep the current TipTap model and add table-cell editing (W2b.1 fallback). | W2b |
| D3 | Personal library ACL | **Yes:** owner + explicit shares only; never in firm retrieval/Ask unless filed into a matter. | W0, W6 |
| D4 | Playbook format | **Yes:** Markdown instruction playbooks the Assistant follows; YAML step engine frozen (deterministic briefings only). | W5 |
| D5 | Publishing rights | Delegated → new permission `km.publish` granted to the `km`, `partner` and `admin` roles; personal playbooks and project templates need no permission; publishing and every share are audited. | W5, W6 |

## Phase 0 — Experiment and decide (no production code)

- [ ] X1 Editor engine bake-off on the real files in `../docs/` (the two tracked .docx, petition drafts) plus
      plan-15 long-doc fixtures and a **held-out** set not used while designing: (a) current TipTap paragraph
      model + server tracked write-back, (b) Folio (`@stll/folio-core` + `@stll/folio-react`) client-side
      .docx model with our server keeping versions/locks, (c) Collabora WOPI (plan 16 E7).
      Measures: round-trip fidelity (tables, headers/footers, footnotes, numbering, fields, existing tracked
      changes, comments) checked by our `editor_roundtrip_eval` signature; edit a table cell and a footnote;
      tracked-change authorship correct; open time and typing latency at 10/100/400 pages; save p95; bundle
      size; LibreOffice/Word render of the saved file. Gate to adopt Folio: ≥ current scores on every existing
      eval check **and** tables/footnotes editable with tracked authorship, 400-page open < 3 s.
      Output: `docs/experiments/editor_engine_2026-10.md` decision record.
- [ ] X2 Dependency audit for the winner (Folio and its transitive deps: yjs MIT, jszip MIT/GPL dual — choose
      MIT, prosemirror-* MIT, dompurify Apache/MPL, utif2 MIT, hyphen …) in `docs/legal/DEPENDENCY_AUDIT.md`;
      NOTICE handling for Apache-2.0. Pin exact versions (v0.x moves weekly).
- [ ] X3 Tabular accuracy baseline: the current in-memory extractor on a CUAD slice (plan 14 has CUAD) —
      per-format exact/F1 and citation validity — so W4 has a number to beat, not a feeling.
- [ ] X4 Workbench load test fixture: a matter with 10k documents / 300 folders to size the explorer API.

## Phase W0 — Containers, single-copy documents and tags (foundation for everything below)

Today: `projects.matter_id` is `NOT NULL`, and adding another matter's document to a project **inserts a copy
of the row** (`app/api/routers/projects.py` `assign_document_to_project`, new id from `COUNT(*)+1` — racy).
Both are replaced here.

Model (our names):
- `workspaces` are not a new table: the three container kinds are `matter`, `project`, `library` (one per member).
- `projects` becomes standalone: `matter_id` nullable (optional link), `owner_member_id`, `description`,
  `archived_at`, `row_version`; `project_members (project_id, member_id | team_id, role owner|editor|viewer)`.
  Any member may create projects (no permission needed); a project linked to a matter does **not** inherit the
  matter's members.
- `blobs (content_sha256 PK, object_key, byte_size, mime, created_at)` — stored bytes once; versions point to a
  blob; garbage-collected when nothing references it.
- `document_links (document_id, container_kind, container_id, folder_id, is_home, added_by, added_via
  upload|link|file_into|assistant|import, added_at)` — exactly one `is_home` per document. Home decides who
  governs the document (ACL baseline, retention, privacy); other links are views.
- `document_tags (document_id, tag, kind system|user, created_by)` + system tags derived from links and upload
  context (`matter:…`, `project:…`, `client:…`, `folder:…`, `type:…`, `uploaded-by:…`), kept in sync by the
  link/unlink/file-into service in the same transaction (W-R27). Tag filters in lists and the workbench search.

Access rules (W-R28) — compiled into the existing `visible_to` / `doc_acl` machinery, not checked in Python:
- matter-homed: matter ACL + document privacy, unchanged. Linking it into a project shows project members who
  lack matter access a "restricted" placeholder (title hidden unless they could see the title already).
- project-homed: project members (by role). Filing into a matter moves the home to the matter (the matter's rules
  now govern it); the project keeps a link.
- library-homed: owner + `document_shares`.
- Firm retrieval / Ask: only matter-homed documents and firm templates. Project and library documents are
  searchable only inside their workspace and by the Assistant when that workspace is in scope.

Tasks
- [ ] W0.1 Migration `2026100Xb_containers_links.sql`: tables above; backfill one `is_home` matter link per
      existing document; backfill `blobs` from version hashes (object keys unchanged); `projects.matter_id`
      nullable; backfill `project_members` from current project leads/matter team.
- [ ] W0.2 Storage: object store writes keyed by content hash (put-if-absent); version → blob; blob GC job
      (reference count over versions, grace period). Version purge (W2a.4) removes the version's reference and
      collects the blob only when unreferenced; the delete record says whether bytes were physically removed.
- [ ] W0.3 Link service + API: `POST/DELETE /api/documents/{id}/links` (needs read access at home + write on the
      target container), `POST /api/documents/{id}/file-into` (needs `matters.edit` on the target; audit),
      `POST /api/documents/{id}/copy` (W-R29, new document, same blob, provenance). Replace
      `assign_document_to_project` with a link; fix document id generation to the sequence
      (`20260924c_document_id_seq.sql`).
- [ ] W0.4 Upload context: ingest/upload/batch APIs take `container_kind/container_id/folder_id`; home link and
      system tags set from it; duplicate check by hash only among documents the uploader can read → response
      `existing_match` so the UI offers "Use existing (link)" vs "Upload as separate document".
- [ ] W0.5 Projects API + UI: create (anyone), edit, archive, members/teams with roles, optional matter link,
      Projects list page ("My projects", "Shared with me"), project page with Documents · Sheets (tabular reviews
      and uploaded spreadsheets) · Notes (in-app text documents, existing text versions) · Chats.
- [ ] W0.6 ACL compile + perf: extend `visible_to` triggers for project and library homes; `acl_epoch` bump on
      membership changes; retrieval SQL A/B (p95 within noise of today, as in plan 17 P1b).
- [ ] W0.7 Tests: wall matrix extended with project/library homes × (owner, project editor, project viewer,
      matter member, stranger, auditor) across every document read surface; linking a walled matter document
      into a project leaks nothing (title, chunks, search, Assistant, events); one edit visible in both
      containers; upload dedup never reveals an unreadable document; blob GC keeps shared bytes; projects with no
      matter work end to end. Playwright: upload into project → link into matter → tags shown in both.

## Phase W1 — Workbench shell (frontend + small backend)

Routes `/work/matter/:id`, `/work/project/:id`, `/work/library` (W-R25). Existing `/documents/:id` and
`/documents/:id/edit` stay as deep links and open inside the workbench when it is open.

- [ ] W1.1 Layout: activity bar (Explorer · Search · Changes · Review · Assistant · Playbooks), resizable side
      bar, editor area with tab strip and up to 2 editor groups (split right), bottom panel (Findings ·
      Comments · Jobs), status bar (W-R4). Our components on the existing Radix/Tailwind design system
      (`DESIGN.md`); no IDE look-alike chrome beyond the layout pattern.
- [ ] W1.2 Tabs: document tabs (exact view or editor by file type), table tabs (tabular review), diff tabs
      (compare), preview tabs (single-click opens a replaceable preview tab, double-click pins), dirty dot when
      a draft differs from base, close-with-unsaved guard (draft is server-side, so closing never loses work).
- [ ] W1.3 Explorer: lazy tree of the workspace's folders → documents (`GET /api/workbench/tree?kind=&id=&folder_id=`,
      paged, ACL + privacy in SQL, linked documents marked with a link badge and their tags), drag to move (existing folder API), new folder, upload into folder (existing
      upload flow), rename, archive, "Open to the side", privacy lock icons, live updates via `/api/events/stream`.
- [ ] W1.4 Quick open (Ctrl/Cmd-P) over the matter's documents by title/ID; command palette (Ctrl/Cmd-Shift-P)
      over a typed command registry (each command: id, title, keybinding, when-condition, handler) — `cmdk`
      is already a dependency. Keybindings shown in menus; one shortcut map, no per-page handlers.
- [ ] W1.5 Search view: matter-scoped full-text search reusing the hybrid retrieval channels with
      `matter_id` filter; results grouped by document, click opens tab at the passage (existing quote locator).
- [ ] W1.6 Persisted layout: `workbench_state (member_id, scope_key, state jsonb, updated_at)` + `GET/PUT
      /api/workbench/state` (debounced). State holds only ids; every id is re-checked on load.
- [ ] W1.7 Tests: pytest (tree ACL incl. private/restricted docs and walled matters, state isolation per member),
      Playwright (open 3 docs, split, reload restores layout, quick open, palette runs "Compare with
      previous"). Perf gate: tree first page < 300 ms on the X4 fixture.

## Phase W2 — Document source control and full-fidelity editing

W2a — version model (independent of engine choice)
- [ ] W2a.1 `document_versions.kind` (`human_save | upload | assistant_edit | review_accept | restore | copy`)
      and `source_turn_id` (Assistant message id). Migration `2026100Xa_version_kinds.sql`; backfill kinds.
- [ ] W2a.2 Turn coalescing (W-R9): an Assistant turn's accepted edits to one document write one version;
      a second batch in the same turn replaces that version's file while it is still the head and unpublished
      to anyone else's lock; otherwise a new version.
- [ ] W2a.3 Restore (W-R7): `POST /api/editor/documents/{id}/versions/{vid}/restore` → new `restore` version
      (lock + base checks as save). Copy-into (W-R10): `POST .../versions/copy-from` {source_document_id,
      source_version_id} with an explicit response describing the source's fate.
- [ ] W2a.4 Delete version (W-R8): `DELETE .../versions/{vid}` {reason} — manage right on the matter, never the
      current version, purges object-store bytes + rendition cache + chunks, keeps the row (`deleted_at`,
      `deleted_by`, `delete_reason`); audit `document.version.delete`; restore/compare refuse with a clear 410.
- [ ] W2a.5 Changes view in the workbench: working draft vs base (paragraph-level change list from the existing
      ops), "Save version" (note, tracked/clean), "Discard draft", history timeline with kind chips, compare any
      two in a diff tab (side by side, synced scroll) and download redline.
- [ ] W2a.6 Tests: coalescing (2 edit calls, 1 version; edit after another member's save → 2 versions),
      restore, delete-then-restore 410, purge removes bytes and chunks, audit rows, ACL on every new endpoint.

W2b — engine (after X1)
- [ ] W2b.1 If Folio wins: editor tab uses Folio's model for .docx; save sends the edited .docx (or a
      structured op log) to our versions API — authorship of tracked changes set from the session on the
      server, never trusted from the client; keep our lock/draft/version/compare contracts unchanged so the
      Word add-in and Collabora paths still fit. If TipTap stays: add table cell editing to the paragraph model
      and tracked write-back for table cells (plan 16 "Known v1 limits").
- [ ] W2b.2 Draft autosave stores the engine's native draft; recovery after crash tested.
- [ ] W2b.3 `editor_roundtrip_eval` extended: tables edited, footnote edited, headers untouched, existing
      tracked changes from others preserved (plan 18 R4); gate 100 % on all checks, 400-page save p95 < 3 s.

## Phase W3 — Assistant inside the workbench

- [ ] W3.1 Chat sessions gain a scope: `chat_sessions.scope jsonb` {matter_id, document_ids, active_document_id,
      selection {document_id, version_id, quote, pid range}}; set by the workbench on each message; the server
      re-checks access for every id each turn (existing reader re-check).
- [ ] W3.2 Assistant panel in the side bar / right group; "Ask about selection" and "Redraft selection" in the
      editor context menu and palette; open tabs offered as attachable context chips.
- [ ] W3.3 Inline suggestions (W-R13): edit proposals (`edit_proposals` part) render as suggested changes in the
      open editor tab with per-hunk accept/reject and "Accept all"; accepting goes through the normal save path
      with `kind=assistant_edit` and coalescing (W2a.2). Proposals against an old version are re-located by
      quote or marked stale.
- [ ] W3.4 "Compare with firm precedent" action: `ask_firm` restricted to precedent/template folders + the
      selection; answer cites firm documents that open in the split.
- [ ] W3.5 Tests: scope ACL (open a restricted doc, lose access mid-session → next turn cannot read it),
      inline accept creates one version, Playwright flow select → redraft → accept → v+1 kind assistant_edit.
      Grounding eval (plan GROUNDING_ROADMAP) does not regress.

## Phase W4 — Durable tabular review

Replace the in-memory store; keep the public routes where they fit, version the API where they do not.

- [ ] W4.1 Schema (our names): `tab_reviews` (id, title, container_kind matter|project|library, container_id, owner_member_id, model, playbook_id
      null, group_by `document|folder`, status, row_version, timestamps), `tab_columns` (id, review_id, position,
      label, question, answer_format, choices, revision), `tab_rows` (id, review_id, position, document_id or
      folder_id), `tab_cells` (row_id, column_id, column_revision, status `pending|running|done|failed|stale`,
      answer jsonb, reason, citations jsonb, edited_by, edited_at, lease_owner, lease_until, error).
- [ ] W4.2 Runner: worker claims cells with `FOR UPDATE SKIP LOCKED` + lease expiry (W-R16), bounded concurrency
      per review and per firm, retries with backoff; each cell = retrieval over that row's document(s) only
      (document_ids filter) → extraction in the column's format → citations validated against chunks (reuse
      grounding/citation filter); folder rows search all readable docs in the folder.
- [ ] W4.3 Live fill: cell updates as `domain_events` on the existing SSE stream (ACL-filtered); per-cell and
      per-column re-run; editing a column bumps `revision` → its cells go `stale`; manual overwrite keeps the
      model answer for audit.
- [ ] W4.4 Access: a review follows its container's rules (matter ACL, project members, or owner); rows whose document the viewer cannot read
      render as "restricted" with no answer (checked on every read, not at creation only); library reviews are
      owner + shares.
- [ ] W4.5 UI: review opens as a workbench table tab — sticky header/first column, virtualised grid (1000 rows ×
      30 columns), format-aware cells, status/filters, citation click opens the doc in the other group at the
      quote (W-R18), "New review" dialog (title, docs/folders picker from the explorer selection, columns from a
      column-set playbook or presets, group by folder).
- [ ] W4.6 Assistant over the table: tool `read_review_cells(review_id, rows?, columns?)` with ACL; side chat on
      the table tab; Excel export with citation sheet (existing exporter, moved to DB data).
- [ ] W4.7 Migrate the in-chat `ReviewTableCard` to create a durable review ("Open as table").
- [ ] W4.8 Tests + eval: lease (two workers, no double fill), restart mid-run resumes, stale on column edit, ACL
      row redaction, export; CUAD slice from X3 must match or beat baseline; 100 docs × 10 columns finishes
      within a set budget (measure first, then fix the number in this plan).

## Phase W5 — Playbooks

- [ ] W5.1 Schema: `playbooks` (id, kind `instructions|columns`, title, summary, practice_area, jurisdiction,
      language, body_md, columns jsonb, source `shipped|firm|personal`, owner_member_id, origin_playbook_id,
      version, archived_at), `playbook_files` (reference documents), `playbook_shares` (member/team, view|edit).
- [ ] W5.2 Shipped catalog: Markdown + front matter files in `app/playbooks/catalog/` synced into the table on
      startup by content hash (new version, never overwriting firm/personal copies). Convert the three current
      YAML workflows into this format.
- [ ] W5.3 API: list (filters, ACL), get, create, update (row_version), duplicate, share, publish to firm
      (`km.publish`, D5), archive. Audit every publish/share.
- [ ] W5.4 Assistant: tools `list_playbooks`, `read_playbook`; system prompt rule — when a playbook is chosen,
      read it first, open its reference files if needed, ask for missing inputs, then follow it. `/` command
      menu in the composer; "Run playbook…" in the palette; quick actions on a document (configurable per firm).
- [ ] W5.5 Column-set playbooks seed new tabular reviews (W4.5); "Save columns as playbook" from a review.
- [ ] W5.6 UI: Playbooks view in the workbench (browse/filter, preview, duplicate, edit in a Markdown editor
      tab, columns editor), sharing dialog.
- [ ] W5.7 Tests: shipped sync idempotent, firm read-only, duplicate keeps origin, share/ACL, Assistant follows
      a playbook in an LLM-gated e2e; playbook reference files respect document ACL.

## Phase W6 — Library and templates

- [ ] W6.1 Personal library (D3) on the W0 model: library-homed documents (owner + `document_shares`),
      excluded from firm retrieval/Ask; "File into matter" / "Link into project" from the library view.
- [ ] W6.2 Firm templates & precedents: a firm-level library (folders + tags + practice area), curated by
      `km.publish`; readable by all members unless restricted.
- [ ] W6.3 "New from template" (W-R24): copy bytes into a target matter or project folder as a new document (W0.3 copy: same blob,
      `derived_from (document_id, version_id)`); optional fill of named fields via the Assistant; the template is
      never opened for editing from drafting flows.
- [ ] W6.4 Explorer roots: current workspace · My library · Firm templates; the Assistant can attach library files.
- [ ] W6.5 Tests: library privacy across every read surface, template copy provenance, retrieval excludes
      personal docs.

## Phase W7 — Hardening and rollout

- [ ] W7.1 Performance: 20 open tabs, 400-page doc in one group + table in the other; memory and frame budget;
      lazy-load engine bundles per tab type.
- [ ] W7.2 Accessibility: full keyboard path (tabs, tree, grid), focus order, screen-reader labels on cells.
- [ ] W7.3 Audit coverage for every new write; metrics (tab open time, save p95, cell fill rate/failures).
- [ ] W7.4 Docs: `docs/ASSISTANT_ARCHITECTURE.md`, a new `docs/WORKBENCH_ARCHITECTURE.md`, CHANGELOG, IP record
      updated with what was actually built; mark plans 06–09 superseded; tick plan 18 items that are done.
- [ ] W7.5 Feature flag `WORKBENCH_ENABLED`; old document page stays as fallback until Playwright parity.

Later (not in this plan): Word add-in on the same APIs (plan 16 P4, after Entra); Collabora "open in full
editor"; real-time co-editing (Yjs — Folio already speaks it, so X1 should note the cost); a VS Code extension
for legal engineers; US case law.

## Build order and rough size

Phase 0 (≈1 week, gates W2b) ∥ W0 (≈2 weeks — the risky one: ACL compile + backfill) → W1 (≈1.5 weeks)
∥ W2a (≈1 week) → W4 (≈2 weeks, highest user
value after the shell) → W3 (≈1.5 weeks) → W2b (1–2 weeks, depends on X1) → W5 (≈1.5 weeks) → W6 (≈1.5 weeks)
→ W7 (≈1 week). Each phase ships behind the flag with its pytest + Playwright + eval gate green; `pytest tests/`
and the Playwright `app` project must stay green at every phase end.

## Log

- 2026-10-07 — Plan written from code survey (state table above) and the product owner's Mike product notes and
  doc-versioning notes (converted to W-R1…W-R24; no Mike source opened). Found: tabular reviews live in a process
  dict (`_REVIEWS_DB`); workflows have no UI; plans 06–09 still show PENDING gates though folders and partial
  backends shipped; plan 18 code exists but its checkboxes are open. Folio checked on npm/GitHub: Apache-2.0,
  v0.55 core / v0.25 react, ~29 stars, very active — adopt only through X1 + X2. Open decisions D1–D5 sent to
  the product owner.
- 2026-10-07 — Product owner decisions: D1 both containers — projects standalone (anyone, any number), matters
  stay permissioned; documents stored once, related by links shown as tags set from the upload context
  (W-R25…W-R29, new Phase W0); D3 and D4 accepted; D2 and D5 delegated and decided above. Found while planning
  W0: `projects.matter_id` is NOT NULL and cross-matter "assign" copies the document row with a `COUNT(*)+1` id
  (race) — both replaced in W0.3. Next: X1 editor bake-off and W0.1 migration design (with the ACL A/B).
