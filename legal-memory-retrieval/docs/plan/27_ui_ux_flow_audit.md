# 27 — Whole-product UI/UX flow audit and fix plan

Status date: 17 October 2026. Branch `ui-audit` (worktree `.claude/worktrees/ui-audit`), cut from `auth-orgs` at
`8a380e9`, which is what `precentis/mvp-v1` points to. Companion to plan 24 (demo readiness, which this re-checks) and
plan 22 (workbench: matters, projects, My library, templates, which this tests against its requirements).

The owner asked for every flow to be walked as a user and as a product person, with My library and Projects
looked at hardest. Everything had to be logged here first, then fixed.

Contents: §1 how it was done · §2 requirements and whether they hold · §3 the flows, step by step · §4 findings
(F-01 … F-85) · §5 scores · §6 the target shape (decisions) · §7 fix plan · §8 owner questions · §9 log.

---

## 1. How the audit was done

- **Build.** The built app (`npm run build`, served at `/ui`) ran from this worktree on its own API (`:8040`) against
  the shared database. Real sign-in was on (`AUTH_ENABLED=true`) with row-level security
  (`APP_DATABASE_URL`/`AUTH_DATABASE_URL`). **Every feature was switched on** (`FEATURE_ASK/ASSISTANT/AI_REVIEW/
  RESEARCH/WORD_EDITOR/PROJECTS/KNOWLEDGE/MAIL_SYNC/MCP=true`), because My library, Projects and Templates only exist
  with `FEATURE_PROJECTS`. With the defaults (the MVP build), those screens and the Assistant are hidden.
- **People.** Each pass signed in through the real email → password → authenticator page as the plan-26 test
  accounts: **Test Manager** (every person role), **Test Employee** (fee earner, staffed on GMR Warora) and **Test
  Read-only** (read-only role).
- **Coverage.** 52 addresses per person: every sidebar page, all 10 matter tabs, all 17 Admin sections, the document
  page, both editors, the matter workspace, My library, Templates, Projects, search, three not-found cases. Each was
  captured on desktop (1440×900) as all three people, and on phone (390×844) as the manager. Then came hands-on flows:
  sign-in with wrong inputs; upload to My library; open, row menu and commands; create a project; members; the New
  menu; uploading a duplicate into a project; a staffed matter as the employee; the palette; notifications; the
  New matter and upload dialogs; dark mode; and one Ask the Firm question.
- **Method.** Two independent assessments, per the Impeccable critique playbook. (A) A design-director review in a
  separate agent that never saw detector output. (B) The `impeccable detect` scanner plus mechanical greps. Then my
  own walkthrough, with every claim from A checked against the running app or the code before it was kept.
- **Evidence.** Screenshots and per-page JSON (headings, buttons, failed requests, console errors) are in the
  session scratchpad `tour/out/` (`01-*` sign-in, `03-<who>-<desk|phone>-<page>`, `04-*` library/projects flows,
  `05-*` interactions). Detector JSON is in `detector/`.
- **Clean-up.** The audit made one project (`PRJ-02296`, deleted) and one library file (`DOC-4220CDAA7D`, moved to
  trash). Nothing else was written.
- **Not covered.** The Nango "connected systems" screens (commit `1675c20`, only on `mvp-v1-impl`, whose merge with
  `auth-orgs` conflicts in `connectors.py`/`connectors.ts`). The Word and Outlook add-ins. A screen-reader listening
  pass.

---

## 2. Requirements, and whether the product meets them

Sources: `PRODUCT.md`, `frontend/DESIGN.md`, plan 21 (MVP DMS), 21c (decisions), plan 22 (W-R1…W-R29), plan 24
(demo readiness D1–D9), plan 26 (sign-in, admin, employee access).

### 2.1 What the product promises (product principles)

| # | Promise (PRODUCT.md) | Holds? | Where it breaks |
|---|---|---|---|
| P1 | **Trust is visible**: every claim shows its source; what could not be supported is said plainly. | Partly | Ask says "the firm's records you can access don't support an answer" when the real cause is that the answer checker is down (F-50). That is an untrue statement about the records. |
| P2 | **The person decides**: matter, client, privilege and deletion are explicit. | Mostly | Records offers "Propose destroying" 155 times, one per row, with no review step (F-61). Native `window.confirm`/`prompt` for destroy and audit reasons (F-63). |
| P3 | **Work first**: dense, scannable, keyboard-friendly. | Partly | The Documents page has about 17 controls before the first row (F-30). On phone, the first document is below about 830 px of controls (F-66). |
| P4 | **One record, two doors** (Ask the Firm and the Assistant). | Partly | Home, Ask and Assistant show the same three suggestions. The Assistant says "Ask the firm's records…", so the two doors overlap (F-52). |
| P5 | **Every state is designed**: loading, empty, error, restricted, read-only. | No | Read-only people get Edit, Upload, New project and From a template (F-40…F-44). The read-only state is a grey word in a status bar. An unknown address silently goes Home (F-70). |
| A11y | Keyboard throughout, visible focus, landmarks, contrast in both themes. | Partly | No skip link (F-67). Two different tree keyboard models (F-04). 51 uses of text below 12 px (F-68). |
| Terms | "matter", "Ask the Firm", "Assistant"; never "Chat". | Mostly | The workbench says "Commands", "workspace", "explorer" and shows `⌘P open · ⇧⌘P commands`: developer words (F-12). |

### 2.2 Plan 22 requirements for Projects, My library and Templates (the owner's focus)

| Req | Requirement (short) | Built? | UX verdict |
|---|---|---|---|
| W-R23 | Each person has a private library; the firm has a curated template library. | Yes | **Fails as a place.** It opens straight into a code-editor layout with an empty "No document open" pane over 70 % of the screen and the file list squeezed into a 280 px panel (F-10, F-11). |
| W-R24 | "New from template" copies into a matter or project as v1 with a link to its source. | Yes | Hard to find. It sits under "New ▸ From a template" in the explorer and is not on the Templates page itself as "Use this template" (F-20). |
| W-R25 | Two workspaces: matter (organised, permissioned) and project (free, any number, own members). | Yes | Projects are a list page, but opening one drops you into the editor layout, so the two halves of one feature look like two products (F-01, F-15). |
| W-R26 | Stored once; the same document appears in several places through links. | Yes | The links exist, but the language for them is inconsistent: "Show in another workspace…", "Add to…", "Lives in", "Where it lives", "also filed", "link" icon (F-13). |
| W-R27 | Links show as tags; people add tags and filter by them. | Partly | The tag filter appears only in the explorer, and only after typing. Tags are not shown in the Documents list (F-33). |
| W-R28 | Linking never widens access; a duplicate offers "use existing" only among readable documents. | Yes | The duplicate dialog is correct, but its copy uses "restricted document" and "governed" (F-17). |
| W-R29 | A divergent draft is an explicit "Make a copy". | Yes | Fine. |
| W-R1–R4 | Matter as a workspace with tabs, split, quick open, status bar. | Yes | It duplicates Matter → Documents (plan 24 D4). There are three doors into it, it collapses the app's navigation, and its status bar is the only place that says "read only" (F-02, F-03, F-41). |

### 2.3 Plan 24 (demo readiness) re-checked

| Item | Plan 24 said | Now |
|---|---|---|
| A1/A2 document page bars, Details-first panel | done | Holds. But the reader gets only about 590 of 1440 px at 1440 wide (F-34). |
| A3 matter folder browser | done | Holds, and is the best browsing screen in the product. It now competes with the workspace (F-02). |
| A4 demo data | script written, **not run on the shared DB** | Still broken: 4 × "Employment Agreement - CTO (test copy)" with no folder on Acme, "share-mv0811gk" in a library, 0 projects, 0 follows, no email on Acme (F-71). |
| A5 admin grouped, section in the address | done | Holds. Admin is now 17 sections (F-60). |
| A6 search page | done | Holds. |
| A7 hide switched-off scopes | done | Holds with features off. With them on, the scopes add a third filter row (F-30). |
| "walled matter takes seconds to say not found" | open | Still open: three requests for one 404 (retries) (F-70). |

### 2.4 Plan 26 (sign-in, employee access) re-checked

| Item | Holds? | Note |
|---|---|---|
| Email-first sign-in; unknown domain names no firm | Yes | Copy is good. |
| Firm's methods only | Partly | "Continue with your organization's sign-in" is the primary button even when the firm signs in by password (F-81). |
| "My access" in Settings | Yes | It is the clearest screen about access in the product. But the rest of the UI contradicts it for read-only people (F-40). |
| Hide create/upload from people whose roles do not allow them | Partly | Done for New matter and New client. Not done for library upload, From a template, New project, document Edit, or "Draft with the Assistant" (F-40…F-44). |
| Manager "lead on two open matters" | No | The script staffs the manager as **Associate** on both, so Home says "Associate" (data, not UI; F-72). |

---

## 3. The flows, step by step

Each step lists what a person sees and what goes wrong. Findings are numbered in §4.

### 3.1 Sign in (employee; desktop and phone)
1. `/ui/` → "Sign in · Use your work email". The page also shows "Sign in with your firm account" and "or, for
   development · Sign in with API key" (dev only).
2. Unknown domain → "We don't recognise that organization…" ✓ Clear.
3. Known domain → firm card "Harbour International Cham…" (truncated in 384 px), then a primary **"Continue with
   your organization's sign-in"** button above the password box, although this firm signs in by password (F-81).
4. Wrong password → "Wrong email, password or code. After several wrong tries the account waits a few minutes." ✓
5. Code step: the heading "Enter your code" is followed by "Precentis" as a sub-heading (repeats the logo; F-82).
6. A re-used code (the same 30-second window) is reported as "Wrong email, password or code". That is true but
   unhelpful: "That code was already used; wait for the next one" (F-83).
7. Lands on Home. For about a second the sidebar and breadcrumb say "Precentis" where the firm's name will appear
   (F-84).

### 3.2 Home
- The title is **"Firm Intelligence"**, generic analytics language. Above it is the eyebrow "Good afternoon, Test" (F-21).
- Two header buttons (New Assistant conversation, Browse matters), then the Ask box, then "Try asking": three ways in
  before any of the person's own work (F-22).
- **"Due in the next two weeks"** lists items marked "overdue 30 Sept 2026". **"Coming up"** lists hearings from
  "17 days ago". The same hearing appears twice (two matters with the same title, no matter shown in the line) (F-23).
- "My matters (2) … Associate" for the manager (data, F-72).
- The "Try asking" suggestions name matters the person is not on (the employee sees "Acme…"). They are firm-open, so
  this is not a leak, but they are not "yours". The Assistant labels the same list "From your open matters" (F-52).

### 3.3 Matters → a matter
- Matters list: fine; dense, numbered. 56 targets under 24 px (sort icons, row stars) (F-68).
- Matter header: a two-line 52 px title, then **6 actions in two rows**: Open workspace (primary), Ask about this
  matter, Draft with the Assistant, Follow, Pin, ⋯. Then 10 tabs. The primary action takes you **away** from the
  matter to the workspace (F-24).
- The person's **access level is not shown** on the matter page. The manager (not staffed on Acme) reads it as
  "read only" only in the workspace status bar (F-41).
- Overview "Coming up" shows past dates in the same wine colour as future ones (F-23).
- Documents tab: the folder browser (tree · list · numbers · padlocks) is good. Above it sits **"Work with folders in
  the workspace"**, a second door to a second browser of the same folders (F-02). The four loose "(test copy)"
  files show folder "—" (F-71).
- Breadcrumb "Harbour International Chambers" wraps onto two lines in the top bar (F-85).

### 3.4 Documents (the firm-wide list)
- The heading says "3100 documents". Then three header buttons (**Projects**, **My library**, **Add to a matter**),
  two of which repeat the sidebar. Then a 5-way scope switch (Everything · Matters · Projects · **Libraries** ·
  Templates), a 4-way view switch (All · Recently opened · Favourites · Added by me), then search, a "?" button and
  three dropdowns. That is **17 controls before the first row** (F-30).
- "Everything" mixes firm **templates** (No. 3109 Board resolution · Firm templates) and **another person's library
  file** ("share-mv0811gk · Library of Amina El-Sayed", shared) with matter documents, sorted by date. A matter copy
  made from a template ("6765 Board resolution") looks the same as the template (F-31).
- Tags are not shown or filterable here (F-33). There are 206 targets under 24 px (row stars and checkboxes) (F-68).

### 3.5 A document
- The identity bar and reader bar (plan 24) are good. Panel: Details · History · Comments · Assistant.
- At 1440 px, the app sidebar (256) + outline (256) + panel (320) leave the **page about 590 px wide** (F-34).
- **Edit** is offered to people who can only read. It opens the paragraph editor, which then says "You can read this
  document but not edit it" **and** "editing v1 · draft saved" **and** a warning "New text above the first paragraph
  cannot be placed". Three contradictory states at once (F-42).
- Two editors: `/edit` (paragraph editor, with tabs Edit · Exact view · Review) and `/write` (Word editor). They have
  different headers and different read-only messages. The breadcrumb shows the raw id "DOC-0BFA7A0DE1" on both (F-35, F-36).
- The version is written three ways: "No. 6765.1", "v1", "v1.0 · draft" (F-37).

### 3.6 My library (focus)
1. Sidebar "My library · Only you, and who you share wi…" → `/work/library/me`.
2. **The app's navigation collapses to a bare icon rail, and a second icon rail (Files · Search · Tabular reviews ·
   Playbooks · Versions · Assistant) appears beside it.** That is about 20 unlabelled glyphs in two columns (F-11).
3. A header bar with "**Commands**" and a terminal icon. A status bar reads `⌘P open · ⇧⌘P commands` (F-12).
4. The file list is a 280 px side panel. The rest of the screen is a dashed card: **"No document open — press ⌘P
   to find one by name"** (F-10).
5. The empty-library card is well written ("Your own files… never in firm search or Ask the Firm"). ✓
6. "Firm templates" sits collapsed at the bottom of *My library*, and "My library" collapsed at the bottom of
   *Firm templates*. Each is a root inside the other (F-14).
7. Upload a note → it opens in a tab. The tab says "UI audit research note"; the heading says "…note.txt" (F-16).
8. The document header for a **personal research note** shows Download · Check out · New version · ★ · Follow ·
   **Declare record** · **Archive** · Edit: firm records-management actions on a private draft (F-18).
9. Row menu: Open · Open to the side · Download · Rename · Share with people… · **Show in another workspace…** ·
   Make a copy… · **Move to a matter or project…** · Move to folder… · Tags… · **Archive** (in red). "Workspace"
   is jargon. "Archive" in red reads as delete, and it does not say where the file goes (trash, restorable) (F-13, F-19).
10. There is no list view: no columns for type, size, modified, shared with or tags, and no sort beyond the ⋮ menu.
    There is no "Shared with me" until something is shared (F-10).

### 3.7 Projects (focus)
1. `/projects`: a normal list page. Its empty state is good. On an empty list it still shows search, All/Mine/Shared,
   Active/Archived and a sort select; the select is styled differently from the segmented controls (F-15).
2. **New project** dialog: Name · What is it for? · Related matter · add people/teams with roles. Good.
3. **Create** → the same editor layout as the library (collapsed nav, two icon rails, "Commands", "No document
   open"). The project's purpose, people and related matter are not shown as a page. "People (1)" is a small
   ghost button in the bar (F-01, F-15).
4. For a new empty project, the rail still offers Tabular reviews, Playbooks, Versions and Assistant (F-15).
5. Uploading a file that is already in My library → "This file is already in Precentis". There are three radio
   choices plus Cancel/Continue. The copy is accurate but heavy ("governed by where it lives… restricted
   document") (F-17).
6. Back on `/projects` the row reads "0 documents · 1 person · Yours · updated 17 Oct 2026". ✓
7. To delete a project you must first empty it. That is stated only in the confirm dialog (F-19).

### 3.8 Firm templates
- The same editor layout. No description of what a template is or how to use one. There is no "Use this template →
  choose matter" on a template. A manager sees Upload/New; an employee sees nothing to do (F-20).
- The sidebar label is "Templates"; the page says "Firm templates"; Admin has a different "Templates" (matter folder
  templates). One word, two meanings (F-62).

### 3.9 Matter workspace
- The same folders as Matter → Documents in a different tree (`role="tree"` with arrow keys here; a list of
  buttons there), with loose files at the root instead of "—" (F-02, F-04).
- The status bar "· read only" is the only signal of the person's access (F-41).
- The way back is "Matter page", a ghost button in the bar. The app nav is collapsed (F-03).

### 3.10 Search, palette, notifications
- ⌘K palette: "See all results" · "Ask the Firm: …" · matters · documents. ✓ Good.
- `/search`: tabs with counts, highlighted passages, "Ask the Firm instead". ✓ Good.
- Two command systems: ⌘K everywhere, ⌘P/⇧⌘P only inside the workbench (F-05).

### 3.11 Ask the Firm and the Assistant
- Ask, using the product's own suggestion "What relief has been sought before the Supreme Court of India in
  CI-OPEN-001?" → **"No grounded answer. The firm's records you can access don't support an answer."** The real
  cause is in the API log: `[grounding] judge failed: 401` (the Bedrock key is rejected; known since plan 24). The
  screen blames the records (F-50).
- The first ask says "**Saved answer — not re-run against the model**" (F-51). The console shows a 404 for
  `/api/answers/saved?q=…`.
- Assistant: "What would you like to work on? Ask the firm's records, review documents, research authorities or
  draft". Its suggestions are the same three as Home and Ask (F-52).

### 3.12 Calendar, Clients, People, Updates
- Calendar: List/Week/Month · Mine/My team/Matter/Firm · Open/Done/All. The default list starts with eight overdue
  items in red with no "Overdue" heading (F-23).
- Clients and People: fine. A client page with nothing recorded says "Nothing recorded yet" with 6 add-buttons. ✓
- Updates: "You are not following anything yet". ✓

### 3.13 Settings and Admin
- Settings = profile + **My access** + sign-in security + keys + mailboxes + theme. Admin has its own "Settings"
  (firm rules). Two "Settings" (F-62).
- Admin: 17 sections in 7 groups ✓ (plan 24). But **Records** lists 155 "due" matters, each with a "Propose
  destroying" button and a "Keep" link, and no bulk selection or filter (F-61). Users & roles has 341 targets under
  24 px (role chips) (F-68). Five destructive or audited actions use native `window.confirm` / `window.prompt`
  (F-63).
- At 900 px tall the sidebar's MANAGE group (Admin, Settings) is below the fold (F-06).

### 3.14 Read-only person
- "My access" says: "You cannot add or change anything." ✓
- Then the same person is offered: **New project**, **Upload files**, **From a template**, **Upload / New** in My
  library, **Edit** on documents, and **New Assistant conversation** / **Draft with the Assistant**. The server lets
  them create projects and upload to the library (no role check on `POST /api/projects` or library upload), so it is
  a product rule, not only a UI gap (F-40, §8 Q1).

### 3.15 Phone (390 px)
- Bottom bar: Home · Matters · Assistant · Clients · Ask. **Documents and Calendar are missing**, though PRODUCT.md
  says court dates and matters must work on a phone (F-65).
- Matter: title, then 5 stacked buttons, then numbers. The tab row is clipped after "Timeline" with no sign it scrolls (F-64).
- Documents: the first row starts below about 830 px of buttons, switches and selects (F-66).
- The search placeholder wraps onto two lines in the top bar (F-66).
- My library: the two icon rails plus the panel leave the file list about 300 px wide. Workable, but cramped.

---

## 4. Findings

Severity: **P0** blocks the task or misleads · **P1** major confusion · **P2** annoyance with a workaround · **P3**
polish. "Fix" is what will be built (decisions in §6).

### A. Structure: where documents live (the root problem)

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-01 | **P0** | Two app styles. Documents, Matter → Documents and Projects (list) are list pages; My library, Templates, a project's contents and the matter workspace are a code-editor layout. Clicking a sidebar link switches between them without warning. | One browser for every container (§6 D1). The editor layout becomes an *optional* view you choose. |
| F-02 | **P0** | One matter, two document browsers (Matter → Documents and `/work/matter/:id`) with different trees, different loose-file display and three doors ("Open workspace", "Work with folders in the workspace", "Matter page"). | Matter → Documents is *the* browser. The workspace becomes "Open in tabs" from a document or a selection (§6 D2). |
| F-03 | P1 | Entering the workbench collapses the app navigation to icons, and the person stays collapsed after leaving. | Never change the app nav on navigation. The workbench gets its own full-width mode only when the person asks. |
| F-04 | P2 | Two tree keyboard models (`role="tree"` with arrows in the workbench; a list of buttons in Matter → Documents). | One folder-tree component with tree semantics, used everywhere. |
| F-05 | P2 | Two command systems: ⌘K (everywhere) and ⌘P/⇧⌘P (workbench only). | Workbench commands join the ⌘K palette under "In this workspace". ⌘P stays as a shortcut for "open a document by name". |
| F-06 | P2 | Sidebar: 14 items, two-line hints truncated ("Waiting on you, and what you f…"), Admin/Settings below the fold at 900 px. | Hints become tooltips; single-line items; Files group reads "Documents · Projects · My library · Templates"; Manage pinned at the bottom. |

### B. My library

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-10 | **P0** | The library is a 280 px tree beside an empty "No document open" pane. There is no list with type, modified, shared-with or tags, and no sort or bulk action in view. | The library opens as a list page (same browser as a matter: folders left, table right, row actions, bulk bar, drop zone). Clicking a file opens the document page; "Open in tabs" is optional. |
| F-11 | P1 | Two unlabelled icon rails side by side (about 20 glyphs). | Fixed by F-01/F-03: no activity bar on the browser page. |
| F-12 | P1 | Developer words: "Commands" with a terminal icon, "workspace", "explorer", `⌘P open · ⇧⌘P commands`. | "Commands" leaves the header (⌘K covers it). The status bar is removed from browser pages. "Workspace" → "matter / project / library" by name. |
| F-13 | P1 | Link language: "Show in another workspace…", "Add to…", "Lives in", "Where it lives", "also filed", link icon. | One vocabulary: **"Lives in"** (home) and **"Also in"** (links). Actions: **"Add to a matter or project…"** (link) and **"Move to a matter or project…"** (home). |
| F-14 | P2 | My library contains a collapsed "Firm templates" root, and Templates contains "My library". | Removed from the browser. "From a template" stays as an action. |
| F-16 | P3 | Tab label drops ".txt" but the heading keeps it. | Show the title as stored, with the type as a chip. |
| F-18 | P1 | A private note offers Check out, Declare record, Follow, Archive. | Library documents show Download, New version, Share, Move to a matter or project, ⋯. Records actions only on matter documents. |
| F-19 | P2 | "Archive" is red and says nothing of where the file goes. Deleting a project requires emptying it, which you learn only in the confirm dialog. | "Move to trash" with "You can restore it from Trash". The project's delete is disabled with a reason while it has contents. |

### C. Projects

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-15 | **P0** | A project opens straight into the editor layout. Its purpose, people, related matter and contents are not presented as a project page; an empty project offers Tabular reviews, Playbooks, Versions and Assistant. | Project page: header (title, purpose, related matter chip, people avatars + "Share", ⋯ for edit/archive/delete), then the same browser as a matter. Tools (Assistant, reviews) are reachable from the header once there are documents. |
| F-17 | P2 | The duplicate dialog uses "governed", "restricted document". | "This file is already in My library. **Add that copy here** (one file, one history) · **Upload a separate copy** · Skip". |
| F-33 | P2 | Tags (W-R27) are not visible in lists and not filterable outside the explorer. | Tags column and a tag filter in the shared browser and on Documents. |

### D. Templates

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-20 | P1 | The Templates page does not say what a template is or how to use one, and has no "Use this template". | Browser page with intro line "Approved starting points. Using one makes a copy in your matter or project; the template never changes." Row action **"Use in a matter or project…"** (the existing W-R24 copy). |
| F-62 | P2 | "Templates" means firm document templates (sidebar) and matter folder templates (Admin). "Settings" means personal (Settings) and firm rules (Admin → Settings). | Admin → "Matter templates" and Admin → "Firm rules". Settings stays personal. |

### E. Home, matter page, deadlines

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-21 | P3 | "Firm Intelligence" is generic. | Title: the greeting ("Good afternoon, Test"), with the firm name as the eyebrow. |
| F-22 | P2 | Three doors (Assistant, Browse matters, Ask box + suggestions) before the person's own work. | Keep the Ask box (owner rule: Ask unchanged). Remove the two header buttons (both are in the sidebar). |
| F-23 | **P0** | Deadlines lie. "Due in the next two weeks" and "Coming up" include overdue items, styled like future ones. The calendar's default list starts with eight overdue items and no heading. In a law firm, a missed court date is the costliest error. | Split everywhere into **Overdue** (red icon + text, not colour alone, with count) and **Next 14 days**. The matter shows the matter code on each line. |
| F-24 | P1 | The matter header has 6 actions in two rows; the primary action ("Open workspace") leaves the matter. | Primary: **Add documents** (if allowed). Secondary: Ask about this matter. Follow/Pin as icon buttons. Draft with the Assistant, and Open in tabs, go under ⋯. |
| F-25 | P3 | A two-line 52 px matter title pushes the tabs down. | 40 px title, actions under the metadata line. |

### F. Documents list and document page

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-30 | P1 | 17 controls before the first row; two header buttons repeat the sidebar. | Remove the Projects / My library buttons. Merge the scope and view switches into one filter row (Scope ▾ · View ▾ · search · type ▾ · matter ▾ · checked-out ▾). |
| F-31 | P1 | "Everything" mixes templates and others' shared library files with matter documents. | Default scope **Matters**. Rows from templates/libraries carry a "Template" / "Library" chip. |
| F-34 | P2 | The page gets about 590 of 1440 px. | The outline is closed by default below 1600 px; remember the person's choice. |
| F-35 | P2 | Two editors with different chrome and messages. | Out of scope for this pass (owner rule: keep editors healthy). Unify only the read-only state (F-42). |
| F-36 | P3 | The breadcrumb shows "DOC-0BFA7A0DE1" on `/edit` and `/write`. | Breadcrumb shows the title. |
| F-37 | P3 | Version written three ways. | One form: `No. 6765 · v1`. |

### G. Permissions, roles and states

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-40 | **P0** | Read-only people are offered New project, Upload, From a template, New, Edit, and Draft with the Assistant. "My access" says they cannot add anything. | Gate every create, upload and edit action on the same `can()` rule as New matter. Server rule for projects and library: §8 Q1. |
| F-41 | P1 | The matter page never says "you can read this matter only"; the workbench says it in grey in the status bar. | A quiet access line under the matter title: "You can read this matter. Ask Helena Voss (lead) to be added." The same on project and document pages. |
| F-42 | P1 | `/edit` for a reader shows "You can read this document but not edit it" + "editing v1 · draft saved" + "New text above…". | A reader never gets **Edit**. A direct link shows one message and no draft state. |
| F-43 | P2 | The empty library/project cards tell read-only people to upload. | Read-only copy: "Files shared with you appear here." |
| F-44 | P2 | The Assistant entry points appear for read-only people. | Keep them (the Assistant can read). Hide only "Draft with…". |

### H. Ask the Firm and the Assistant

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-50 | **P0** | When the answer checker fails (Bedrock 401), Ask says the records don't support an answer. That is false, and it breaks principle P1. | The API reports *why* sentences were removed (checker unavailable vs not supported). Ask then says "Answers can't be checked right now, so none is shown. The sources below are what was found." Ask's layout otherwise unchanged (owner rule). |
| F-51 | P2 | A fresh question is labelled "Saved answer — not re-run against the model". A 404 on `/api/answers/saved` shows in the console on every ask. | Label only answers opened from history. Treat 404 as "none saved" quietly. |
| F-52 | P2 | Home, Ask and Assistant show the same three suggestions; the Assistant calls them "From your open matters". The Assistant's subtitle says "Ask the firm's records…". | Assistant subtitle: "Draft, review and edit documents." Suggestions labelled "From the firm's open matters". |

### I. Admin

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-60 | P3 | 17 sections. | Kept (grouped, addressable). Renames in F-62. |
| F-61 | P1 | Records lists 155 due matters, each with "Propose destroying". The "Schedule" and "Documents" headers run together ("Standard3"). | A selection column + a bulk "Propose destroying (n)" with one review dialog. "Keep" becomes a button. Column spacing fixed. |
| F-63 | P1 | Destroy, wall and audit-reason prompts use native `window.confirm` / `window.prompt` (12 places). | Use the app's confirm dialog with a reason field. |

### J. Phone, accessibility, consistency

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-64 | P2 | Matter header on phone: 5 stacked buttons; the tab row is clipped with no hint. | One primary + ⋯; scrollable tabs with fade edges. |
| F-65 | P1 | Phone bottom bar lacks Documents and Calendar. | Home · Matters · Documents · Calendar · Ask (Assistant and Clients in the menu). |
| F-66 | P1 | Documents on phone: about 830 px of controls before the first row. The search placeholder wraps. | Filters behind one "Filters" button on phone. Short placeholder "Search". |
| F-67 | P1 | No "Skip to content" link. | Add one to the shell. |
| F-68 | P2 | 51 uses of text below 12 px. Many targets under 24 px (sort icons, stars, role chips). | Minimum 12 px text; star/checkbox hit areas 32 px on lists. |
| F-69 | P3 | One icon-only close button without a label (`Inspector.tsx:77`). Hard-coded colours in `MatterDocumentBrowser.tsx:191,284`. | Label; token. |
| F-70 | P2 | An unknown address silently goes Home. A missing matter or document is requested three times (retries on 404) before "not found". | A not-found page with links. No retry on 403/404. |

### K. Data and environment (not UI code, but they wreck the experience)

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-71 | P1 | Test leftovers on the flagship matter: 4 × "Employment Agreement - CTO (test copy)" with no folder; "share-mv0811gk" in Amina's library. Plan 24's seed script was never run on the shared DB. | Owner's go-ahead to run `seed_demo_story.py` (it trashes, never deletes). §8 Q3. |
| F-72 | P3 | The plan-26 test manager is staffed as Associate, not lead. | Fix in `create_test_accounts.py` (owner of plan 26). |

### L. Sign-in

| # | Sev | Finding | Fix |
|---|---|---|---|
| F-81 | P2 | "Continue with your organization's sign-in" is primary even when the firm uses passwords. The firm name is truncated. | Show the SSO button only when the firm has SSO. Let the firm card wrap to two lines. |
| F-82 | P3 | The code step repeats "Precentis" under the heading. | Show the email instead. |
| F-83 | P3 | A re-used code gets the generic failure. | Keep it generic (security), but add "Codes change every 30 seconds". |
| F-84 | P3 | "Precentis" flashes where the firm name will be. | Show nothing until the profile loads. |
| F-85 | P3 | The top-bar breadcrumb wraps onto two lines on matter pages. | Truncate the firm crumb; never wrap. |

Mechanical detector (Assessment B): 3 findings, all judged false positives (blockquote rules, an active-tab
underline). 0 in `pages/`. 12 native dialogs, 51 sub-12 px text uses, 1 unlabelled icon button, 5 hard-coded
colours. Raw `<button>`: 294 against 336 `<Button>`; inconsistency is highest in MatterDetailPage, SignIn and chat.

---

## 5. Scores

Nielsen heuristics, synthesised from Assessment A (23/40) and the walkthrough (every A claim was re-checked; one
was corrected: the employee's own matter workspace is *not* read-only; the "read only" A saw was on Acme, which the
employee is not staffed on).

| # | Heuristic | Score | Key issue |
|---|---|---|---|
| 1 | Visibility of system status | 2 | Read-only only in a status bar; Ask hides that its checker is down. |
| 2 | Match with the real world | 2 | "Coming up" lists overdue court dates; developer words in the workbench. |
| 3 | User control and freedom | 3 | Addresses hold state, Back works; the workbench collapses the nav. |
| 4 | Consistency and standards | 1 | Two app styles, two trees, two command systems, two "Settings", two "Templates". |
| 5 | Error prevention | 2 | Actions offered that roles forbid; 155 destroy buttons; native prompts. |
| 6 | Recognition rather than recall | 2 | Two unlabelled icon rails; ⌘P/⇧⌘P hints. |
| 7 | Flexibility and efficiency | 3 | ⌘K, filters with operators, preview tabs, quick open. |
| 8 | Aesthetic and minimalist design | 2 | 17 controls before the first document; 6 matter actions; 10 document actions on a private note. |
| 9 | Error recovery | 3 | Sign-in and not-found copy is clear; unknown routes go Home silently. |
| 10 | Help and documentation | 3 | Empty states teach well; templates explain nothing. |
| | **Total** | **23 / 40** | **Acceptable**: significant improvements needed. |

Cognitive-load checklist: 5 of 8 fail (single focus, ≤4 options, one thing at a time, grouping on Documents,
progressive disclosure on Projects/Library) → **high**.

---

## 6. The target shape (decisions)

The owner delegated UI and UX forks ("decide like a PM and designer", memory `frontend-decisions-delegated`). Each
choice below is the most conventional one for a law-firm DMS, and keeps the existing look (Wine/Ink/Paper, DM Serif
Display, hairline borders: plan 24 D1).

| # | Decision | Reason |
|---|---|---|
| D1 | **One container browser.** Matter → Documents, a project, My library and Templates all use the same three-part browser (folder tree · table · row actions/bulk bar), built from the existing `MatterDocumentBrowser`. | Plan 24 D4 already chose this shape for matters, and it tested best. One shape means a lawyer learns it once. |
| D2 | **The editor layout (workbench) becomes an optional view.** It stays at `/work/:kind/:id` (deep links and saved layouts keep working), reached by "Open in tabs" from a browser selection or a document. It is no longer the landing view of any sidebar item. The app nav is never collapsed by it. | It is valuable for side-by-side work (W-R1–R4) but wrong as the front door. Keeping the route avoids breaking tests, links and saved state. |
| D3 | **Project page** = header (title, purpose, related matter, people, Share, ⋯) + the browser. **Library page** = header ("My library · Only you, and people you share a file with") + the browser + "Shared with me". **Templates page** = header with a one-line explanation + browser + "Use in a matter or project…". | Each container says what it is and who sees it, before showing its files. |
| D4 | **Access is stated, not discovered.** One access line on matter, project and document pages for anyone below edit. Every create, upload and edit control uses `can()`. A reader never gets an action that ends in "you can't". | Principle P5; plan 26 §3. |
| D5 | **Deadlines: Overdue and Next 14 days, always separate**, with icon + text for overdue. | A missed court date is the costliest error a firm can make. |
| D6 | **Documents defaults to Matters**, with one filter row. Projects/My library buttons are removed from its header. | Fewer doors; the sidebar already has them. |
| D7 | **Ask says when checking failed.** A server field gives the reason sentences were removed; the page shows the honest message. No other change to Ask (owner rule). | Principle P1. |
| D8 | **Phone bottom bar: Home · Matters · Documents · Calendar · Ask.** | PRODUCT.md: matters, deadlines and reading on a phone. |
| D9 | **Words.** "Lives in" / "Also in"; "Add to a matter or project…" / "Move to a matter or project…"; "Move to trash"; Admin "Matter templates" and "Firm rules"; no "workspace", "explorer" or "commands" in visible copy. | One vocabulary. |

---

## 7. Fix plan

Order: what a lawyer meets first and what misleads first. Each phase ends with `npm run build`, the `mvp` and `app`
Playwright projects, and a screenshot pass as the three test people (desktop + phone). Existing `data-testid`s are
kept. The workbench is not deleted.

Status key: ✅ done · 🔄 in progress · ⬜ to do · ⏸ waits for the owner

| # | Task | Fixes | Status |
|---|---|---|---|
| T1 | Shared `ContainerBrowser` (generalise `MatterDocumentBrowser` to matter/project/library/firm; tree semantics; bulk bar; row menu with the D9 words; drop to upload; Tags column + filter) | F-01, F-02, F-04, F-10, F-13, F-14, F-33 | ✅ |
| T2 | Library, Templates and Project pages on T1 (D3); sidebar links point to them; "Open in tabs" goes to the workbench; remove "Work with folders in the workspace"; the workbench no longer collapses the nav | F-03, F-11, F-12, F-15, F-20 | ✅ |
| T3 | Permission gating + access line (D4); reader never gets Edit; read-only empty states | F-40…F-44 | ✅ |
| T4 | Deadlines split (Home, matter overview, calendar default) | F-23 | ✅ |
| T5 | Matter header (one primary, ⋯), Home header buttons, document actions per container | F-18, F-21, F-22, F-24, F-25 | ✅ |
| T6 | Documents page: one filter row, default Matters, chips for template/library rows | F-30, F-31 | ✅ |
| T7 | Ask: honest "could not check" state (needs a server field); fresh vs saved label; quiet 404 | F-50, F-51, F-52 | ✅ |
| T8 | Admin: Records bulk + review dialog; app dialogs instead of native; renames | F-61, F-62, F-63 | ✅ |
| T9 | Shell: skip link, sidebar hints → tooltips, pinned Manage, breadcrumb truncation, not-found page, no retry on 403/404, firm-name flash | F-05, F-06, F-36, F-67, F-70, F-84, F-85 | ✅ (F-05, F-84 left: see log) |
| T10 | Phone: bottom bar, matter header, Documents filters, tabs scroll | F-64…F-66 | ✅ |
| T11 | Small: sign-in (F-81…F-83), version format, text ≥ 12 px, hit areas, labels, tokens, delete-project reason, trash wording, duplicate dialog copy | F-16, F-17, F-19, F-37, F-68, F-69, F-81…F-83 | ✅ (F-16, F-37, F-81 left: see log) |
| T12 | Data: seed demo story on the shared DB; test-manager staffing | F-71, F-72 | ⏸ owner said not yet |

---

## 8. Questions for the owner (they change backend behaviour)

1. **Read-only people and Projects / My library.** "My access" says a read-only person "cannot add or change
   anything", but the server lets anyone create projects and upload to their own library (plan 22 D1: "anyone can
   create projects"). Which rule wins? (a) Read-only means read-only everywhere: the server refuses, the UI hides.
   (b) Projects and the personal library are everyone's: "My access" says so, and the UI keeps the buttons.
2. **Ask when the checker is down.** Today every answer is withheld while the Bedrock key is rejected. Should Ask
   (a) keep withholding and say so honestly (planned, T7), or also (b) offer the unchecked answer behind a clear
   "Not checked" label?
3. **Demo data.** Run `scripts/seed_demo_story.py` on the shared `legal_memory` DB (moves test leftovers to trash,
   adds the demo story)? Plan 24 left it waiting for your go-ahead.

---

**Answers (owner, 2026-10-17):** Q1 → **read-only everywhere**: the server refuses project creation and library
upload for people whose roles do not allow adding content; the UI hides those actions. Q2 → **withhold and say why**.
Q3 → **not yet**: fix code only; leave the shared database alone. Scope → **T1–T11**.

## 9. Log

| Date | Step | What happened |
|---|---|---|
| 2026-10-17 | setup | Worktree `ui-audit` from `auth-orgs` 8a380e9. Merging `mvp-v1-impl` (Nango connected systems) conflicts in `connectors.py`/`connectors.ts`/IP record: aborted; left to that branch's owner. Own API on :8040 with sign-in, row-level security and every feature on. |
| 2026-10-17 | walkthrough | Sign-in (6 states × desktop/phone); 52 addresses × manager/employee/read-only desktop + manager phone; library and project flows as the employee; palette, notifications, dialogs, dark mode, Ask, read-only pages. |
| 2026-10-17 | review | Assessment A (design review, separate agent): 23/40, 8 priority issues; every claim checked; one corrected (§5). Assessment B (detector): 3 findings, all false positives; mechanical counts in §4. |
| 2026-10-17 | report | Findings F-01…F-85 (numbering leaves gaps by theme), decisions D1–D9, tasks T1–T12, owner questions Q1–Q3. |
| 2026-10-17 | correction | F-32 withdrawn: the Documents filter's address key is `home` (`?home=library` works); the audit had tried `?scope=`. |
| 2026-10-17 | clean-up | `PRJ-02296` deleted; `DOC-4220CDAA7D` moved to trash. |
| 2026-10-17 | T1–T2 | `components/browser/ContainerBrowser.tsx`: one browser for matter, project, library and firm templates (tree with tree semantics and arrow keys, table with number, folder, type, modified, row menu, checkboxes and a bulk bar, tag filter, drop to upload, empty and read-only states, "Shared with you" under My library). `components/workbench/containerActions.tsx`: every document and folder action with its dialogs, shared by the browser and the workbench explorer, under one vocabulary (Add to a matter or project…, Move to a matter or project…, Remove from here, Move to trash). New pages `/library`, `/templates`, `/projects/:id`; a not-found page; switched-off features still land on Home. The workbench stays at `/work/:kind/:id` as "Open in tabs"; it no longer collapses the app sidebar, says "Actions" instead of "Commands", and links back to its page. Matter → Documents uses the same browser; "Work with folders in the workspace" is gone. |
| 2026-10-17 | T3 | Server: a person whose roles allow no content (read-only) is capped at read on projects and libraries (`access._read_only_cap`) and cannot start a project (403); test `test_a_read_only_person_starts_no_project_and_adds_nothing_to_a_library`. UI: New project, library upload, Edit, Edit details, Draft with the Assistant follow the same rule; matter and project pages state read access in one line naming who to ask; the paragraph editor shows one read-only state. |
| 2026-10-17 | T4 | Missed deadlines are never "coming up": Home (Overdue heading with count), the My work card (Missed group), the matter overview and the calendar list (icon + "Missed, n days ago", and a count line). |
| 2026-10-17 | T5 | Matter header: Add documents (editors) or Ask about this matter (readers) first, Follow, Pin, then ⋯ with Open documents in tabs, Draft with the Assistant (editors), and the managers' items; compact title; no "Matter" eyebrow. Home: greeting as the title, "Browse matters" removed. **Narrowed F-22:** the single Assistant/Ask button stays, because two browser tests encode the earlier "one way to ask" decision. Library documents no longer offer Follow, privacy or Declare record. |
| 2026-10-17 | T6 | Documents: Projects / My library buttons removed; one row with the view switch and a "Lives in" select defaulting to Matters (`?home=` keeps working; "Everywhere" is `home=all`). |
| 2026-10-17 | T7 | `grounding.report()` counts unverified statements; when nothing could be checked, Ask answers `reason: verifier_unavailable` and says the answer could not be checked, instead of blaming the records. An answer written in this tab is not labelled "Saved answer". Assistant subtitle and suggestion label no longer overlap Ask. |
| 2026-10-17 | T8 | Records: selection column, bulk "Propose destroying / keeping" with one confirmation, spaced columns. All 12 native `window.confirm` / `window.prompt` calls replaced by the app's dialog (`useConfirm`, new `useAskReason` with a recorded reason); four browser specs updated to fill the reason. Admin "Settings" → "Firm rules", "Templates" → "Matter templates". |
| 2026-10-17 | T9–T11 | Skip link; sidebar items on one line (hints become tooltips) so Admin and Settings fit at 900 px; breadcrumb never wraps and shows document titles on the editors; matter/document detail queries are not re-asked on remount after a 404 (3 → 2 requests). Phone: bottom bar Home · Matters · Documents · Calendar · Ask; scroll hint on matter tabs; Documents filters behind "Filters"; browser hides the number column and an empty folder tree; matter overview fits the screen (grid min-width fix). Sign-in: firm name wraps, the code step shows the email and says codes change every 30 seconds. Text below 12 px raised to 12 px (47 places); folder colour is a token; the Inspector close button has a label; the duplicate-upload dialog speaks plainly; the document outline opens by default only at 1600 px and wider, and remembers the choice. |
| 2026-10-17 | left | **F-05** (one command system): the workbench keeps ⌘P/⇧⌘P; joining them into ⌘K is a larger change for a later pass. **F-16/F-37** (title extension, three version spellings) and **F-84** ("Precentis" shown for a moment before the firm's name loads): cosmetic, not done. **F-81**: the SSO button follows the server's `oidc_enabled` for the firm; whether this deployment should report SSO is a configuration check for the auth owner, not a UI change. **F-71/F-72**: data, owner said not yet. |
| 2026-10-17 | verify | One batched pass as manager, employee and read-only on desktop and phone (screens and flows: library upload and menu, project create/upload, matter tabs, templates menu, records bulk, read-only document and editor, not-found pages), six defects found and fixed in one batch, one confirmation round. Detector over `pages/` and `components/`: the same 3 false positives as the audit, nothing new. Verification data (2 projects, 4 documents, 4 upload batches) purged. |
| 2026-10-17 | round 2 start | Seven review agents (playbook 27a, areas A–G) on the shared audit server as the three test people: 192 findings (33 P1, no P0), written to `var/ui-tour/<area>/findings.md` and merged into plan 27b. Their heuristic scores: A 22, B 25, C 24, D 24, E 25, F 24, G 26 of 40. Two agents were blocked at first: the backend suite's cleanup had deleted the test people's sign-in settings (`scripts/ui_tour/ensure_signin.py` puts them back); three browser-suite problems found (see 27a). |
| 2026-10-18 | round 2 fixes | W1–W4 done, W5–W12 mostly done (statuses in 27b). Main changes: deadlines are "missed" everywhere (and the calendar test for it was wrong for yesterday); ⌘K keeps pages and actions when typing; Home is the Ask box, "Needs your attention", recent items; captions are sentence case; folder browser sorts, selects all, keeps titles whole, has Esc, reader gating, named dialogs and toasts, Undo on trash (the person who trashed a document can restore it: server rule + test); document page header is Download, check out, new version, Edit, who-can-see chip and a More menu, readers get one access line, one version format, Edit on a text file goes to the simple editor, readers are sent from the editors to the document page; Ask says "Answer not checked" with Try again and no longer logs a 404 per question; Documents defaults to Matters; roles, permissions and single-row destroy ask first; phone Admin is a section picker; dark-mode contrast fixed with a `wine-fill` token; dialogs return focus to the menu button; Settings folds engineering details and caps the sign-in list. |
