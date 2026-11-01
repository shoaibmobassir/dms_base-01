# 29 — Professional pass: permissions, matter people, documents that look like documents, real firm data

Status: approved with changes, 26 October 2026 (owner decisions §8; Goldfish reviews §10). Branch `plan-29-professional` (cut from `plan-27-round5` `535f9f0`).
Method: Elephant–Goldfish (github.com/google/elephant-goldfish-model). This document is the Elephant's spec; three
zero-context Goldfish reviewers (a litigation partner, a permissions auditor, a codebase auditor) stress-test it before
any code changes, and the owner decides the open questions in §8. Then it is built in the order of §7.

## 1. The brief, restated (enhanced prompt)

> Make Precentis behave like software a law firm would trust with client files. A mistake here is costly: a document
> shown to the wrong person, a deadline that looks handled when it is not, a client file that reads as garbled text,
> a team change made by accident. Fix the platform end to end, from the lawyer's point of view, not screen by screen.
>
> 1. **No duplicates, anywhere.** Every list, picker and form shows each choice once ("Litigation" once). Find the cause
>    and fix it at the root, not by de-duplicating in the browser.
> 2. **Ideal demo data.** No empty matters and no empty or stub documents. Use a coherent, realistic, licensed synthetic
>    firm (Harvey's open-source "Calderwood & Harkness", MIT) instead of generated filler.
> 3. **Who may do what follows one clear model.** Associates can open matters; whoever opens a matter leads it. Firm roles
>    say what a person may do anywhere; a person's place on a matter says what they may do there. Each person on a matter
>    has their own access (read, edit, manage), visible and changeable in one place.
> 4. **The matter's People section works like a professional tool.** A clean read-only list; "Edit" on a person opens one
>    form (role, access, dates); removing someone is a deliberate, named, confirmed action. No raw date inputs and remove
>    buttons sitting open in the table.
> 5. **Documents look like documents.** A Word file previews as pages, like Word or Google Docs. A text-only record (the
>    archive's extracted PDFs) reads as a typeset page: paragraphs reflowed, headings recognised, margins, no stray line
>    breaks. Emails read as emails; spreadsheets as tables.
> 6. **Related matters.** When a matter is opened, and any time after, find and link related matters (same client, same
>    parties, an appeal and the case below), within what the person may see and with the right permission.
> 7. **Adding documents inside a matter follows every path properly:** upload files or a folder, drop files, new from a
>    template, new blank document, file an email, bring in from My library — each says where it will go, asks only what
>    it needs, and confirms what happened.
> 8. **Shortcuts that work, without a separate page about them.** Keys are learned where they are used (menus, tooltips,
>    the command palette), not in a shortcuts dialog.
> 9. **Say permissions once.** Stop repeating access and permission sentences on every screen; show them where a person
>    acts or asks, and nowhere else.
> 10. Close what is still open from rounds 4–5 (27d, 27e).

## 2. Facts verified before planning (26 October)

| Claim | Evidence | Cause |
|---|---|---|
| Lists show every value twice | Shared DB `legal_memory`: `matter_type` values exist once per firm (two firms); the main app on :8000 connects as the database owner (`DATABASE_URL=legal@…`, no `APP_DATABASE_URL`), which bypasses row-level security. `app/firm/lookups.py:56` reads `lookup_values` with no firm filter. | **Firm isolation depends only on RLS.** Under the owner role every firm's rows mix. This is a data-separation bug, not only a display bug. |
| Practice area offers browser history | `practice_area` list is empty on the dummy firm; the field is a free-text `<datalist>`, so the browser adds past entries. | Missing list + free text. |
| Matters with nothing in them | 38 of the dummy firm's matters have no documents; 884 documents have under 400 characters of text. | Generated filler data. |
| Associates cannot open matters | `fee_earner` holds only `content.edit`. | Role default. |
| "Random text" previews | 3,084 of the shared DB's documents have no original file (text extracted from public PDFs); the Text view prints that text with its hard line breaks. Word files convert through Gotenberg (running) when `GOTENBERG_URL` is set. | Text view is not typeset. |
| Shortcuts page | `ShortcutsDialog` + sidebar link + `?` key. Keys listed there (G, /, ←/→) only work inside the document viewer. | Discoverability by a separate page. |
| Parallel work | `plan-27-round5` (uncommitted since 20 Oct) committed as `535f9f0`; the dummy-firm worktree has uncommitted "Aster Rowe" seed work since 23 Oct — **left untouched**. | — |

## 3. Principles for a law firm (what "professional" means here)

1. **Least surprise, most safety.** Nothing changes who can see a client file without a named, confirmed action, and the
   server enforces every rule the screen implies (the screen never hides a button the server would accept, or shows one
   it would refuse).
2. **Firm data never mixes.** Every query that reads firm data states its firm, even when RLS also does (defence in depth);
   the server refuses to start in production on a role that bypasses RLS.
3. **Show the document, not our model of it.** Pages for files, typeset text for text, real tables, real emails.
4. **One place for each fact.** Access is explained on the Access tab and in the edit-person form, not in banners on
   every page.
5. **Every action ends in a sentence**: what happened, where, and how to undo it if it can be undone.

## 4. The permission model (the "ideal path")

Two layers, as today, made explicit.

**Firm roles** (what a person may do anywhere): open matters, add and edit clients, manage people/roles/teams, Risk,
records, knowledge. **Matter access** (what a person may do on one matter), one of:

| Level | Who has it | May |
|---|---|---|
| **Lead** (manage) | The person who opened it, or whoever it was handed to; anyone given "manage" | Everything below, plus: edit the team and each person's access, link related matters, close/reopen, change who can see it |
| **Edit** | Team members by default | Add and change documents, notes, dates, arguments |
| **Read** | Team members set to read; grants; read-only roles (capped) | Open and download (unless view-only) |

Rules (server-enforced, tested):

- **Open a matter:** roles `fee_earner` (associate), `partner`, `firm_admin` hold `matters.create`. Paralegals and
  read-only do not (paralegals prepare intake but a fee earner opens it — see §8 Q2). The opener is **Lead**; naming another
  lead is allowed only for someone who may open matters.
- **Team and per-person access:** only the matter's Lead/managers. Each member row carries `role_on_matter` (Associate,
  Counsel, Paralegal, Trainee…) and `access` (read / edit / manage). Ending someone's time removes their access from that
  day (already true), now with a named confirmation in the edit form.
- **Related matters:** a person may link matter A to B when they **manage A** and can **read B**. The link is shown only to
  people who can open both; nobody learns a matter exists through a link. No approval step for links between matters
  the person can already open (§8 Q3 offers an approval step instead).
- **Read-only roles** stay read-only everywhere (owner decision, round 1).
- **Risk & compliance** keeps audited read of private files (owner decision Q4), no editing.

## 5. Workstreams

Each lists the user-facing outcome, the change, and how it is proved.

### W1 — Firm isolation (P0)
- Explicit `firm_id` filter on every query of per-firm tables that today relies on RLS alone, starting with lookups,
  profile fields, roles, settings, templates, matters/clients/documents lists; a shared helper `current_firm(conn)`.
- Startup guard: when more than one firm exists and the app connects as a role that bypasses RLS, refuse to serve
  (or, in dev, log loudly and still filter explicitly).
- **Proof:** a test that connects as the owner role with two firms and asserts each list returns one firm's values;
  the new-matter form shows each choice once on the shared DB.

### W2 — Lists and forms without repeats
- Practice area becomes a firm list (seeded, editable in Admin → Lists) and a select-with-search, not free text; matter
  type, court, office likewise; `autocomplete="off"` on list-backed fields so the browser does not add its history.
- **Proof:** every list-backed field shows each option once; a test that all seeded lists are non-empty and unique.

### W3 — Opening a matter and related matters
- `fee_earner` gets `matters.create` (role default for new firms + dummy firm; shared DB unchanged until the owner says).
- New-matter flow: step 1 the essentials (exists), step 2 **Related matters**: suggestions the person can see (same
  client, same opposing party or counsel, title similarity) with Link/Skip, plus search. After creation the same panel
  lives on the Related tab ("Find related matters").
- **Proof:** an associate opens a matter and is Lead; suggestions never include a matter they cannot open; linking a
  matter they cannot manage is refused (tests).

### W4 — The matter's People section
- Read-only table: person, role on the matter, access (Lead / Edit / Read), since. Row menu: **Edit…**, **Make lead…**,
  **End their time on the matter…**. "Add person" opens a form (person, role, access, from).
- Edit form: role, access level, from/until with the consequence spelled out, Save/Cancel; server checks managers only.
- **Proof:** no inputs or remove buttons in the table; only managers see Edit; tests for per-person access levels.

### W5 — Documents that look like documents
- Word, PDF, spreadsheets: pages via Gotenberg (document `GOTENBERG_URL` as required; start it with the API).
- Text-only records: a **typeset reader**: page-width sheet, serif body, reflowed paragraphs (join hard-wrapped lines,
  keep blank-line paragraphs), headings detected (numbered sections, all-caps lines, "Article 3"), page furniture
  (running headers, page numbers) removed, footnote markers kept.
- Emails: header block (from, to, date, subject), body, attachments. CSV/XLSX: a real table.
- **Proof:** screenshots of one archive judgment, one Word agreement, one email, one spreadsheet, desktop and phone; a
  unit test for the reflow rules on real archive text.

### W6 — Adding documents inside a matter (every path)
- One "Add" menu in the matter (and folder): Upload files, Upload a folder, New from a template, New blank document,
  File an email (.eml/.msg), Bring in from My library. Each names the destination folder, asks only class/status when
  the folder has no default, and ends with "N filed to Folder — Open / Undo".
- **Proof:** a browser flow per path on the dummy firm; pending/closed matters offer none (exists).

### W7 — Shortcuts, learned in place
- Remove the shortcuts dialog, sidebar link and the `?` handler. Show the key next to the action where it is used
  (menu items, tooltips, the palette footer on desktop). Make every advertised key work (fix the ones that do not).
- **Proof:** a key test per advertised shortcut.

### W8 — Say permissions once
- Remove the repeated reader/oversight/access sentences from matter, document and list headers; keep: the Access tab,
  the edit-person form, a single lock badge with a tooltip, and the moment an action is refused.
- **Proof:** screenshots as reader, Risk and editor: one access statement per page at most.

### W9 — Demo data: Calderwood & Harkness (Harvey LAB, MIT)
- New clone database `legal_memory_lab` (not `legal_memory`, not the dummy-firm session's `legal_memory_dummy`) and an
  importer that files a curated slice through the API: about 40 matters across 12 clients and 6 practice areas, every
  matter with its folders and real Word/Excel work product (no empty matters, no stubs), people and roles derived from
  the engagement letters, deadlines from the documents' dates, and the dataset's tasks as Ask-the-Firm gold questions.
- Attribution in `docs/plan/29b_lab_data.md` and a `NOTICE` entry (MIT).
- **Proof:** a check script — zero empty matters, zero documents under 1,000 characters, unique titles per folder, every
  person has a role, gold questions answerable.

### W10 — Open items from 27d/27e
Search counts vs page size; tooltips on cut titles; one audit row per look; long-title menu; calendar "Mine" and
phone week/month; folder-tree arrow keys; empty tag matches; mailboxes in the Settings index; sign-in sessions list.

## 6. What we will not do in this pass
Change the shared `legal_memory` database's roles or data (only code, plus the clones); merge into `mvp-v1`; push.

## 7. Order and gates
1. Goldfish review of this spec → owner decisions (§8). 2. W1 (P0) with tests. 3. W2, W3, W4 (people and permissions).
4. W5, W6 (documents). 5. W7, W8, W10. 6. W9 data on `legal_memory_lab`, then a full browser tour on it as each role,
desktop and phone, plus the backend suite (baseline: 7 failures + 3 webhook errors). Each step: `tsc`, build, tests,
screenshots, commit.

## 8. Decisions (owner, 26 October)

- **Q1** Calderwood & Harkness as-is, on its own database. **Q2** Associates and partners open matters (done in code
  defaults; paralegals prepare intake). **Q3** A matter's manager links any matter they can open; the link is shown only
  to people who can open both, and the other matter's lead is told (Goldfish: a link is a disclosure). **Q4** Shared
  database changed too: associates may open matters there (done 26 Oct through the role code, audited as
  `admin.role.permissions` by MEM-00017); an administrator can give or take it in Admin → Roles.

### Options as they were put
- **Q1 Demo firm identity.** Use the dataset as-is as **Calderwood & Harkness** on a new database (recommended: the
  documents name that firm throughout), or rename everything to Harbour.
- **Q2 Who opens matters.** Associates and partners (recommended), or also paralegals.
- **Q3 Linking related matters.** Managers of A may link any matter they can read (recommended), or links need the other
  matter's lead to approve.
- **Q4 Shared database.** Leave its roles as they are (recommended) or also grant associates `matters.create` there.

## 10. Goldfish reviews (26 October) and what changed in this spec

**Litigation partner.** Conflicts and walls before anything; a matter's existence is itself confidential; leavers and
expiring access; a responsible partner; renderings must be labelled with the original one click away; who had access on a
date. → Added to the spec:
- W3 order: the related-matter search runs **as part of intake**, before the matter opens (same client, same adverse
  party), next to the existing conflict check; suggestions exclude anything the person cannot open, any walled client and
  any matter that hides its existence. A pending matter (conflict not cleared) still files nothing (exists).
- W4: per-person access can **expire** (from/until); the edit form says the consequence; team changes notify the person
  and the lead; the Access tab gets "who could open it on a date" (from `matter_members` dates and grant history).
- W5: every typeset rendering carries "Shown as text from the record — the original file" (or "no original file is held")
  one click away; nothing is ever rewritten in storage.
- W1: fail closed — production refuses to start (exists, `config.py:277`); development refuses too unless
  `ALLOW_SHARED_OWNER_DB=1` is set on purpose, and in every mode the per-firm queries filter explicitly.

**Codebase auditor.** → Corrections:
- W4 needs a schema change: `matter_members.access` (read/edit/manage, default edit), honoured by `matter_level` and the
  compiled ACL. Additive migration; applied to the clones only (the shared DB is the owner's to migrate).
- W3: reuse `link/unlink` (`firm.py:301`), the permission-filtered related list and `relationships` rows
  (`matters.py:305-345`) and `LinkMatterDialog`. The current rule requires edit on both matters; it becomes manage-A +
  read-B (Q3) with display still requiring both (`matters.py:331`).
- W5: the broken look is `whitespace-pre-wrap` on blocks split only at blank lines (`DocumentWorkspace.tsx:1182`,
  `canonical.py:139`). Fix at display time with a pure, tested reflow function; never rewrite block text (anchors,
  comments and diffs hash it). Archive documents without blocks fall back to chunks: give them blocks.
- W6: dropping files on a matter list is disabled when `onAdd` is set (`ContainerBrowser.tsx:127`) — enable it.
- W1: reuse SQL `current_firm_id()`; ~378 raw reads of per-firm tables: do the reference lists, profile fields, roles,
  settings and templates first (what forms read), then lists of matters/clients/documents/people, then the rest.
- W9: reuse the archive import or `seed_dummy_firm.py` helpers with a database parameter; 40-matter slice; warm the
  render cache; seeder needs `AUTH_ENABLED=false` on its own port.
- Build order: W1 → W4 (schema) → W3 → W2 → W5 → W6 → W7/W8/W10 per file → W9.

## 9. Log
| Date | What |
|---|---|
| 2026-10-26 | Spec drafted from the owner's brief and verified facts; round 5 committed; branch cut. |
| 2026-10-26 | Goldfish: partner + codebase auditor (permissions auditor pending). Owner decisions Q1–Q4. Q4 applied to the shared DB (audited); `fee_earner` default gains `matters.create`. Shortcut check: ⌘K, G, /, ⌥H work; page keys untestable on one-page demo documents. |
| 2026-10-26 | W1 firm isolation (explicit firm filters, fail-closed start-up check, tests); W2–W4 lists without repeats, opening a matter with related-matter suggestions, People section with per-person access (migration `20261026a`, applied to clones only). |
| 2026-10-26 | W5 reader: text records typeset (paragraphs, numbered items, headings), emails with their header, CSV/XLSX as tables; every rendering labelled with the original one click away; text-like files open in Text. Checked desk + phone on the dummy clone (the shared DB cannot show a document: another branch dropped `emails`). |
| 2026-10-26 | W6 adding documents: one Add menu naming where things go (files, folder, emails, note, template, My library, folder); drop on a matter's list opens its filing dialog; result names the matter and folder and offers **Undo** — `POST /api/documents/{id}/withdraw`: only the adder, within 30 min, one version, nobody else has worked on it, not a record or on hold; archived, restorable, audited. Uploads now record who added the first version. Browser-checked desk + phone. |
| 2026-10-26 | W7 shortcuts: the dialog, its sidebar link and `?` removed; keys shown on the controls they drive. Page keys checked on a 16-part document (→, End, Home, G, /). W8: read-only sentences became a badge with its reason on hover/focus; the library's Risk notice kept once per place. |
| 2026-10-26 | W9 lab data: `legal_memory_lab`, Calderwood & Harkness from Harvey LAB (MIT, NOTICE, 29b). Changed from "about 40 matters" to **12 whole client relationships, 55 matters**: chosen so the most dataset questions are answerable (40 thin matters answered 8; this answers 29). Matters read from engagement letters, with mail as fallback; filed through the API as the firm's people. |
| 2026-10-26 | W10: search "All N+" and title tooltips; one audit row per privileged look; calendar "My dates"; folder rows keyboard-reachable with ↑/↓; tag filter shows only tags present (with counts); Settings index lists Mailboxes; sessions show browser/device and sign-in time. Time inputs keep the browser's locale (native control). |
| 2026-10-26 | Lab built and checked: 12 clients, 55 matters (11 closed), 1,959 documents, 86 people; `lab_firm_check.py` all seven checks ok (no empty matters, nothing under 1,000 characters, no two papers with one name in a folder, every person a role, every matter a lead, nothing failed to file, 29/29 gold questions answerable). Documents carry their own titles, dates, classes and status. Found and fixed on the way: `create_firm` could copy the shipped lists from the new firm itself (none). |
| 2026-10-26 | Tour on the lab (sign-in on, :8073) as partner, associate, Risk and administrator, desk and phone: 34 screens, no failed calls, console errors or sideways scroll. Long matter titles keep the header's actions on one row on a desk; starter questions fit the matter. Backend suite on the shared DB: 73 failed + 19 errors (was 84 + 19); none new except the audit test that needs the `emails` table the shared DB lost; the concurrency test passes once the machine is not seeding. |
| 2026-10-26 | **Owner report after the build:** every profile field twice on a matter ("Dummy matter", MTR-2026-20229), and editable controls all over. Reproduced on the shared DB: the main checkout's code returns 42 fields (each field × 2 firms), this branch returns 21 with the same login and database — the W1 fix, not yet in the app being run. Earlier audits ran on single-firm clones, which cannot show it. |
| 2026-10-26 | **W11 — change in steps, not on a click.** Rule: a screen shows what is true; a change is a separate act (Edit…) that opens a draft or a short sequence, shows what it will mean in plain words, and saves only on the last button. Applied to: matter Access (who can see: choose → options → review; give access: who → how much and until → why; screen someone; remove a grant, lift a screen, approve a request each ask first), Roles (read-only matrix, Edit permissions → draft → per-role review), Firm rules incl. sign-in (values, Edit → draft → review old→new). New `StepDialog` shared by all. Browser-checked on the lab as partner and administrator; specs updated, not run. Not yet done: profile-field "required" switch (Admin → Fields), Notes composer, calendar's two tick boxes. |
