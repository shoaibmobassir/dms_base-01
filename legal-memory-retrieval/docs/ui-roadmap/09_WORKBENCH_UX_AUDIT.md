# 09 — Document Workbench: product and UX audit

Date: 2026-10-09 · Branch `feature/document-workbench` · Build served on :8021 (the built bundle).
Scope: everything plan 22 added — Projects, My library, Firm templates, the workbench (explorer, tabs, split,
side views), document view inside tabs, Word editor, Assistant side view, tabular reviews, playbooks, changes,
sharing — and where these meet the older pages (Documents, Matters, Home).

Screenshots referenced as `[shot: name]` are in `09_workbench_audit_shots/`.

---

## 1. How this audit was done

- **Walked every flow in a real browser** (Playwright + Chrome, 1440×900, 1024×768, 390×844, light and dark), as
  real people from the demo firm, and looked at every screen:
  - **Amina El-Sayed** (associate, Geneva) — creates a project, uploads, opens, splits, reviews, edits.
  - **Arjun Nair** (associate, Delhi) — added to Amina's project as an editor; sees it through his eyes.
  - **Helena Voss** (partner) — for comparison on matter documents.
- Recorded every failed request, console error and page error during the walks.
- Followed up each surprising screen in the code and the database to find the cause (not guessed).
- Checked each behaviour against plan 22's requirements (W-R1 … W-R29) and against what a lawyer expects.

What was **not** covered: a screen-reader listening pass, real Word files with complex numbering, and a large
real matter (more than ~3 documents per workspace in the walk; scale was measured earlier by evals).

---

## 2. The requirements, restated from the user's side

What the product owner asked for (plan 22 + the 2026-10-07 decisions), in plain terms:

| # | The user should be able to… | Plan ref |
|---|---|---|
| R1 | Open a matter **or** a project as one workspace: files on the left, several documents in tabs, two side by side, the Assistant alongside | W-R1, W-R25 |
| R2 | Start any number of projects, add people, and work there without a matter | W-R25 |
| R3 | Upload once; the same document can show in several matters/projects/my library **without copies**; tags show where it lives | W-R26, W-R27 |
| R4 | Never widen access by linking; colleagues see a linked document only if they could already | W-R28 |
| R5 | Keep a private **My library** (mine + people I share with), never in firm search | W-R23, decision |
| R6 | Start new documents from **firm templates**; templates curated by KM | W-R23, W-R24 |
| R7 | Find anything fast (quick open, commands, workspace search) and come back to the same layout | W-R2, W-R3 |
| R8 | See, on every open document: version, who is editing, privacy, autosave | W-R4 |
| R9 | Save versions with notes, see history, restore, compare, purge | W-R5 … W-R10 |
| R10 | Edit Word files fully (tables, footnotes, tracked changes) | W-R11 |
| R11 | Ask the Assistant about the workspace / a selection; its edits arrive as suggestions | W-R12 … W-R14 |
| R12 | Run a tabular review (documents × questions), with citations, durable and shared | W-R15 … W-R19 |
| R13 | Use playbooks (shipped, firm, personal), shareable | W-R20 … W-R22 |

**Requirement-level gaps found** (things the requirements need that nothing provides):

- **R5 sharing is not built.** The decision was "library = owner + shares". There is no way to share a library
  document with anyone: no share button, no API route. (Playbooks have sharing; the library does not.)
- **R3 "tags" are invisible in practice.** A link shows only as a small chain icon. Nowhere in the explorer can
  the user see *where else* a document lives or *whose access governs it* without opening a tab and reading the
  status bar.
- **R2 has no project settings surface.** Rename, description, linked matter and archive exist only as entries in
  the Commands palette. There is no delete at all (only archive).
- **R7 workspace live updates are missing.** The explorer never refreshes on its own (the event stream only
  refreshes matters, clients, conflicts and people). A colleague's upload appears only after the manual refresh
  icon or a reload.
- **Documents page contradicts R3.** Project and library documents never appear on the Documents page, and its
  subtitle still says "Every document is filed to its matter". A user who uploads into a project cannot find the
  file from the main Documents list.

---

## 3. Summary — the ten things that make it feel weird and buggy

| # | Severity | Finding | Why it hurts |
|---|---|---|---|
| 1 | **Critical** | Uploading into a project silently **links your private library copy** when the same file exists there (default choice in the duplicate dialog). Colleagues then see **"Restricted document"** for files you "uploaded" to the shared project. You (the uploader) see them normally and get no warning. [shot: 1-06, 3-04] | The core promise of a project — "put files here so the team can work on them" — breaks invisibly. This is the single biggest "it's buggy" moment. |
| 2 | **Critical** | A tabular review answered **"Not in the document"** for every question on the Master Services Agreement (parties, date, governing law), although the agreement plainly names both parties in clause 1. The matter PDF in the same review was answered correctly. [shot: 4-02, 4-03] | A wrong "not found" is worse than an error: lawyers will trust it. Needs investigation (passages are found and readable; the answer step returns not_found). |
| 3 | **High** | **Three overlapping homes for files** — Documents (matters only), Projects (workspaces), My library (a workspace too) — plus Templates and the matter page's own Documents tab. Each shows a different subset, with different UI. | Users don't know where a file "is" or where to look for it. |
| 4 | **High** | **The document page is pasted inside every tab.** Title, ID, version chip, pager, Go to, Pages/Text, Download, privacy, Word editor, Edit, Review changes, panel toggle, zoom row — 3–4 rows of chrome per tab, wrapping in split view. [shot: 1-12, 2-16] | In split view a third of the height is toolbars; the "editor" metaphor (tabs) is fighting a full page in each tab. |
| 5 | **High** | **App sidebar never collapses inside the workbench.** Main nav (255 px) + activity bar (44 px) + explorer (280 px) = ~580 px before any document. At 1024 px two documents get ~220 px each. [shot: 2-16] | Feels cramped and "app inside an app". |
| 6 | **High** | **Duplicate dialog blocks the whole batch.** One duplicate holds every other file hostage behind a modal; **Cancel drops all files** (including the non-duplicates) with no message. Title says "already **here**" when the match is in another matter or the library. [shot: 1-06] | Lost uploads with no feedback. |
| 7 | **High** | **Two editors, two "Edit" buttons.** "Word editor" (full Word, Folio) and "Edit" (paragraph editor) sit side by side on Word files; the PDF shows "Edit" too. Opening the Word editor creates a second tab of the same document beside the read view. [shot: 1-12, 4-05] | Users cannot tell which to use or which tab is "the" document. |
| 8 | **High** | **Locked out by yourself.** Closing a tab or browser with the Word editor open leaves a lock; reopening shows "Amina El-Sayed is editing this document. You can read it here." to Amina. [shot: 4-01 background] | Reads as a bug every time. |
| 9 | **High** | **Mobile/tablet layouts are not usable**: at 390 px the saved split shows two 150-px panes side by side; at 1024 px the breadcrumb wraps to three lines. Bottom nav has no Projects or Library. [shot: 2-14, 2-16] | Partners read on iPads and phones. |
| 10 | **High** | **Templates workspace returns HTTP 500** on every layout save (`workbench_state` check constraint has no `firm` scope). Non-admins see "Nothing here yet." with no explanation of who adds templates. [shot: 2-03] | Console errors on every interaction; empty feature with no guidance. |

---

## 4. Detailed findings by area

Severity: **C** critical · **H** high · **M** medium · **L** low. Each item: what the user sees → why it is a problem
→ suggested fix.

### 4.1 Information architecture and navigation

| ID | Sev | Finding | Fix |
|---|---|---|---|
| IA-1 | H | Files live in five places with different rules: **Documents** (matters only), **Matters › Documents tab**, **Open workspace** of a matter, **Projects**, **My library**, **Templates**. Each is a different UI (list page vs workbench). | Decide one mental model: *Documents* is "everything I can read", filterable by Home (matter / project / my library / templates). Workspaces are *views* of a home, not separate silos. |
| IA-2 | H | **Documents page hides project and library files** (search for "Board minutes" returns nothing for its owner). Subtitle "Every document is filed to its matter" is now false. [shot: 2-11] | Include them (they're readable by the viewer) with a "Home" column and filter. |
| IA-3 | M | Matter page has **three entry points that overlap**: "Ask about this matter", "Work on it in Assistant", "Open workspace". It also lists documents in its own Documents tab with a different UI from the workspace. [shot: 2-12] | One primary action "Open workspace"; Ask/Assistant become actions inside it. Matter Documents tab links into the workspace. |
| IA-4 | M | Matter page does not show **projects linked to the matter** (e.g. "Hemlo" is linked to CORP/BLR/0901/2026, invisible from the matter). | "Projects on this matter" section. |
| IA-5 | M | **Three command surfaces**: global ⌘K ("Search Precentis…"), workbench ⌘P (quick open), workbench ⇧⌘P (commands). The top-bar ⌘K is still shown inside the workbench. | In the workbench, ⌘K should open the workbench palette, or merge them with sections. |
| IA-6 | M | The **Word editor page** breadcrumb is "Documents › DOC-FFFBED9189 › Word editor" — an ID, not the title, and "Documents" even when the file is in a project/library; no way back to the workspace it came from. [shot: 2-10] | Breadcrumb: Workspace › Document title › Word editor; back returns to the tab. |
| IA-7 | L | Sidebar **"Recent conversations"** shows many "Untitled conversation" rows, pushing nav. | Name conversations or hide untitled ones. |
| IA-8 | L | Bottom mobile nav: Home, Matters, Assistant, Ask, Documents — **no Projects, no Library**. | Add or make it configurable. |

### 4.2 Projects (list, create, settings, people)

| ID | Sev | Finding | Fix |
|---|---|---|---|
| PR-1 | H | **No project settings surface.** Rename, description, linked matter, archive: only in ⇧⌘P Commands; clicking the title does nothing. **No delete.** [shot: 3-07] | A "⋯" menu next to the title: Rename, Edit details, Link to matter, Archive, Delete (owner). |
| PR-2 | M | Projects list rows show title, description, counts and date only — **no owner, no people avatars, no "my role" for owners, no last opened**, no sort. Hard to scan once there are many. [shot: 1-02] | Columns: Name · Matter · People (avatars) · Documents · Last activity; sort and "Shared with me / Mine". |
| PR-3 | M | Subtitle copy is jargon: "Documents are stored once: add a matter's document to a project and it stays the same document, with the matter's access." | Plain: "A shared space for any piece of work. Files you add stay in one place — no copies." |
| PR-4 | M | **New project lands in an empty workbench** with a tiny "Nothing here yet. Upload files or drop them here." and icon-only buttons. No checklist (Upload · Add people · From template · Link matter). [shot: 1-05] | A first-run empty state in the editor area with those four big actions. |
| PR-5 | M | **People dialog lets the sole owner "Leave" or demote themselves**; the server refuses (409) only after the click. Native `<select>`s next to custom pickers look inconsistent; owner select is autofocused with a red ring. [shot: 1-14] | Hide/disable Leave and role change for the last owner with a hint. Use the app's own select. |
| PR-6 | M | **No notification** when someone adds you to a project (Arjun's bell shows only deadlines). [shot: 3-06] | Notify on add, with a link. |
| PR-7 | L | Header shows the people count as a bare "👥 1" — unclear it is a button for members. | "Share" button with avatars (like Docs). |
| PR-8 | L | "What is it for?" + "Optional" below the field; matter picker label "Related matter (optional)". Fine, but the dialog does not explain that linking a matter does **not** give the team access to the matter's documents. | One line under the picker. |

### 4.3 Uploading, duplicates, links, copies (the core model)

| ID | Sev | Finding | Fix |
|---|---|---|---|
| UP-1 | **C** | **Default "Use the existing document" links a private or restricted copy into a shared project.** The uploader sees normal files; teammates see "Restricted document". Nothing tells the uploader. [shot: 1-06, 1-08, 3-04] | When the existing document's home is *narrower* than the target (library → project, matter → project with non-matter members), default to **upload a separate copy** or **move it here**, and say who will not see it. Show "Only you can see this" badges in the explorer. |
| UP-2 | H | **One duplicate blocks the whole batch**; **Cancel drops every file**, silently. [shot: 1-06] | Upload the non-duplicates immediately; ask only about duplicates; Cancel = skip duplicates only, with a toast. |
| UP-3 | H | Dialog title "Some files are already **here**" while the matches are in My library or another matter. | "Some of these files already exist" + per file "in My library / in CI-OPEN-001". |
| UP-4 | M | After Continue there is **no progress or result** for links ("3 linked" only flashes). Files appear only after a refetch. | Inline progress rows in the explorer; persistent result toast with Undo. |
| UP-5 | M | **Link vs copy vs move is invisible** in the explorer — a 12-px chain icon with no label, no tooltip text. The status bar holds the only clue ("My library", "CI-OPEN-001"). [shot: 1-08, 1-10] | Show the home as a small tag on each row ("My library", "CI-OPEN-001"); tooltip "Lives in … — access follows …". |
| UP-6 | M | Row menu has **no Rename, Download, Delete/Archive, History, Info/Places, Open in Word**; "Remove from this workspace" is the only removal, and does not say whether it deletes. [shot: 1-13] | Full menu grouped: Open · Rename · Download · Move/Copy/Link · Tags · Info & places · Remove (explain) · Archive (home owners). |
| UP-7 | M | The upload icon, new folder, new from template and refresh are **icon-only** in a crowded header next to a truncated, all-caps duplicate of the page title ("ACME ACQUISITION — …"). | One "＋ New" button (Upload files / Upload folder / New folder / From template); drop the duplicated title. |
| UP-8 | L | Refresh icon in the explorer header signals that the list does not update itself (it doesn't — see 2.R7). | Live updates; remove refresh. |

### 4.4 My library

| ID | Sev | Finding | Fix |
|---|---|---|---|
| LB-1 | **H** | **No sharing at all** (decision says owner + shares). | Share dialog per document and per folder (people/teams, view/edit), audited. |
| LB-2 | M | My library is **the same heavy workbench** (Assistant, Reviews, Playbooks, Changes icons) — for what users think of as "my files". No list view with size/date/where-used. [shot: 2-01] | A simple file list as the default view (name, type, modified, used in), with "Open in workbench" for heavy work. |
| LB-3 | M | My library contains **links to matter documents** (the Rejoinder PDF, via the duplicate dialog) — the library is supposed to be private files, but now holds firm documents whose access follows the matter. | Don't offer "link existing" into the library; offer "Pin/bookmark" instead, shown separately. |
| LB-4 | M | The library is also a collapsible section **inside every project's explorer**, showing the same files twice when they are linked (once in the project, once in My library), both highlighted when active. [shot: 2-05] | Show library as a picker/source ("Add from My library…") rather than a second tree. |
| LB-5 | L | No explanation anywhere that "only you can see this". | Header line + lock icon. |

### 4.5 Firm templates

| ID | Sev | Finding | Fix |
|---|---|---|---|
| TP-1 | H | **HTTP 500 on every layout save** in Templates (`workbench_state` check constraint rejects scope `firm`). | Allow the scope or don't save state for read-only workspaces. |
| TP-2 | H | Non-admins see "Nothing here yet." with no explanation of **who curates templates or how to suggest one**. [shot: 2-03] | Empty state: "Templates are published by Knowledge. Suggest a template →". |
| TP-3 | M | Templates open in the full workbench with Reviews/Playbooks/Changes icons that make no sense for read-only templates. | A gallery: cards with name, practice area, last updated, "Use template". |
| TP-4 | M | "New from template" is an icon in the explorer header; there is no "Use this template" from the Templates page itself into a chosen project/matter. | Primary action on each template. |

### 4.6 Workbench frame (explorer, tabs, split, side views, status bar)

| ID | Sev | Finding | Fix |
|---|---|---|---|
| WB-1 | H | App sidebar stays open in the workbench → ~580 px of chrome. [shot: 2-16] | Auto-collapse the app sidebar to icons when a workbench is open. |
| WB-2 | H | **Clicking the active activity icon hides the whole side bar** (VS Code behaviour). With a saved layout, a user clicks "Reviews" to go to reviews and the panel disappears. [walk 4: first attempt hid the side bar] | Only hide on a second click of the *same* icon after it was shown in this session, or add an explicit collapse button. |
| WB-3 | M | **Saved layout follows you across devices/viewports**: the 2-group split saved at 1440 px re-opens at 390 px and 1024 px. The side panel stays 400 px wide after leaving the Assistant. [shot: 2-14, 2-16] | Store layout per viewport class; reset side width per view. |
| WB-4 | M | Tabs: preview tabs are *italic* with no explanation; titles truncate early ("Master Services Agreement …"); the same document can be open twice (view + Word editor) with no visual link. | Tooltip on preview; widen tabs; when the Word editor opens, replace the view tab or group them. |
| WB-5 | M | Two editor-group icons per group (split / close group) are unlabeled glyphs. | Visible tooltips with the shortcut; standard icons. |
| WB-6 | M | Status bar is dense and lower-case ("owner", "can edit"), wraps at 1024 px into two lines. | Fewer items; capitalise; hide shortcuts hint on small screens. |
| WB-7 | L | "No document open" card sits mid-screen with only "press ⌘P" — no recent files, no actions. | Recent documents in this workspace + "Upload" + "New from template". |
| WB-8 | L | Header: workspace title shown twice (page header + explorer header in caps). | Keep one. |

### 4.7 Document view inside a tab

| ID | Sev | Finding | Fix |
|---|---|---|---|
| DV-1 | H | Full document page chrome in each tab (3–4 toolbar rows, wrapping). [shot: 1-12] | A compact tab toolbar: page x/y · zoom · find · "⋯" (Download, Text view, Privacy, History). Title/ID live in the tab and status bar. |
| DV-2 | M | **"Matter" privacy button on a library document** (and on project documents) — the label is wrong for non-matter homes. [shot: 1-10] | Label from the home: "Only me", "Project", "Matter team". |
| DV-3 | M | Document ID (DOC-…) shown prominently on every tab; version naming inconsistent ("v1.0 · draft", "v2.0 · draft", status bar "v1", Word editor "editing v1"). | One format ("Version 2"); ID in Info only. |
| DV-4 | M | **"Pages" rail with empty placeholder thumbnails** ("Page 1… Page 8", grey boxes) takes ~250 px even for a 1-page text note. [shot: 1-10, 3-05] | Real thumbnails or hide the rail by default; never for 1-page files. |
| DV-5 | M | Plain **.txt files render as a monospace PDF page** with hard-wrapped lines. [shot: 1-10] | Show text files in the Text view by default. |
| DV-6 | L | Unexplained drag handle (⋮⋮) next to the pager (drag a page to the Assistant). | Tooltip "Drag to the Assistant". |
| DV-7 | L | Comment badge "3" floats on the page edge with no legend. | Tooltip "3 comments on this page". |
| DV-8 | M | Arjun (associate) sees an **"Archive" button on a matter document** in the project; Amina doesn't — the toolbar changes by role with no explanation, and archiving a matter's document from a project is surprising. [shot: 3-05] | Hide destructive home actions when the document is shown in another workspace; act from its home. |

### 4.8 Word editor

| ID | Sev | Finding | Fix |
|---|---|---|---|
| WE-1 | H | **Two editors** ("Word editor" and "Edit"), both on Word files. [shot: 1-12] | One "Edit" that opens the Word editor for .docx; the paragraph editor only for plain text/PDF text. |
| WE-2 | H | **Stale self-lock** after closing a tab/browser: you are told *you* are editing. | Recognise your own lock (same member) → "Continue editing here" (take over silently); shorter lock TTL. |
| WE-3 | M | In a narrow group the Folio toolbar collapses to "Normal ⋯" and the page shows at 51 %. [shot: 4-05] | Open the Word editor full width (temporarily maximise the group). |
| WE-4 | M | Header has "Track changes / Edit directly" plus Folio's own "Tracking: On" — two controls for one thing. | Keep one. |
| WE-5 | L | Standalone `/write` page has no way back to the workspace. | Back link. |

### 4.9 Assistant side view

| ID | Sev | Finding | Fix |
|---|---|---|---|
| AS-1 | M | Starters are litigation-flavoured ("Compare the relief sought…") in a due-diligence project. | Starters from the workspace's documents/practice area. |
| AS-2 | M | 400 px side panel is cramped for long answers with citations; widening it squeezes documents. | Allow the Assistant to open as an editor group (full height, resizable), not only the side bar. |
| AS-3 | L | Attached-tab chips are the only signal of context; a restricted or unreadable linked doc isn't indicated. | Show "Will read: 2 documents" with a warning for any it cannot read. |

### 4.10 Tabular reviews

| ID | Sev | Finding | Fix |
|---|---|---|---|
| TR-1 | **C** | **Wrong "Not in the document"** for every column on the MSA (library-homed .docx) while the matter PDF is answered. Passages are found (7) and readable; the model step returns not_found. [shot: 4-02, 4-03] | Investigate the map step for this file (prompt / passage selection for definitions clauses); add this case to `tabular_review_eval.py`. Show "Not found — 7 passages read" with a "see passages" link so users can check. |
| TR-2 | H | **"Create and run" is disabled with no reason** until a Title is typed; documents start **unselected** ("0 selected"). [shot: 2-08, 4-01] | Default title ("Key terms — 9 Oct"); preselect all documents; show why the button is disabled. |
| TR-3 | M | In a split group the table shows **one column** ("Parties"); other columns are hidden off-screen with no visible scrollbar. [shot: 4-02] | Open reviews full width; sticky first column; visible horizontal scroll. |
| TR-4 | M | Review list says "3 rows × 3 questions · **9 open**" — "open" is unclear (unreviewed cells?). | "9 answers to check". |
| TR-5 | M | Cell dialog for "Not in the document" shows no reason or passages. [shot: 4-03] | Show what was read. |
| TR-6 | L | Column-set playbooks are not offered in the New review dialog (only from the Playbooks view). | "Start from a playbook" picker in the dialog. |

### 4.11 Playbooks

| ID | Sev | Finding | Fix |
|---|---|---|---|
| PB-1 | L | Good detail view; but list is all "BUILT IN" with no grouping by practice area; no "used recently". | Group and add search facets. |
| PB-2 | L | No preview of what an *instructions* playbook will do before running. | Show the steps/instructions text. |

### 4.12 Changes / versions

| ID | Sev | Finding | Fix |
|---|---|---|---|
| CH-1 | M | System versions read like user saves: "v2.0 — Text recovered from scanned pages — **upload**". | Label system-made versions ("OCR", "Converted") differently. |
| CH-2 | M | "Restore" on an older version of a **matter document from inside a project**, with no confirmation of who will be affected. | Confirm, naming the home and its team. |
| CH-3 | L | "Replace from…" sits top-right in tiny text. | Into the ⋯ menu with an explanation. |

### 4.13 Search, quick open, commands

| ID | Sev | Finding | Fix |
|---|---|---|---|
| SQ-1 | M | Commands list misses the things people do most: Upload, New folder, New from template, New review, Add people, Edit in Word, Compare versions, Download. [shot: 1-15] | Register them. |
| SQ-2 | L | Quick open shows no recents when empty and no folder/home per result; the dialog jumps vertically as results change. [shot: 1-16] | Recents; secondary line with folder/home; fixed top position. |

### 4.14 Collaboration and permissions

| ID | Sev | Finding | Fix |
|---|---|---|---|
| CO-1 | **C** | See UP-1: teammates see "Restricted document" for files the owner added; owner is never told. | As UP-1, plus an owner-side warning badge "2 people can't see this". |
| CO-2 | H | **No live updates** in workspaces (explorer, reviews list, members). | Publish workspace events and refresh the matching queries. |
| CO-3 | M | No presence ("Arjun is viewing"), no activity feed per project. | Lightweight activity panel. |
| CO-4 | M | Restricted rows say "Restricted document" with no next step. | "You don't have access — ask Amina" with a request button. |

### 4.15 Responsive, dark mode, accessibility

| ID | Sev | Finding | Fix |
|---|---|---|---|
| RS-1 | H | 390 px: the saved two-group split renders side by side (two ~150 px panes); toolbars wrap into 6 rows. [shot: 2-14] | One group on small screens; tabs as a dropdown; explorer as a drawer. |
| RS-2 | M | 1024 px: breadcrumb wraps to three lines; status bar to two. [shot: 2-16] | Truncate breadcrumb; collapse app sidebar. |
| RS-3 | L | Dark mode is consistent; PDF pages stay white (expected). | — |
| RS-4 | L | Axe: 0 serious/critical (from the earlier audit). Not checked: screen-reader pass. | Do a VoiceOver pass. |

### 4.16 Functional bugs logged during the walk

| ID | Sev | Bug | Evidence |
|---|---|---|---|
| BG-1 | H | `PUT /api/workspaces/firm/templates/state` → 500 (`workbench_state_scope_key_check`). | server log, every Templates visit |
| BG-2 | C | Tabular review returns not_found for all questions on a library .docx with readable passages. | review "Key terms", rows for DOC-FFFBED9189 |
| BG-3 | H | Own stale Word-editor lock → "You are editing" lockout; `POST …/lock` → 409. | walk 4 |
| BG-4 | M | Sole owner offered "Leave" and role change (server 409 afterwards). | people dialog |
| BG-5 | M | Cancel in the duplicate dialog drops non-duplicate files silently. | walk 1 |
| BG-6 | L | CSP blocks WebAssembly instantiation (console warning "#instantiateWasm … unsafe-eval") — PDF/Folio may fall back to slower paths. | console |

---

## 5. Why it feels "weird" — the root causes

1. **A developer metaphor for lawyers.** VS Code concepts (activity bar, preview tabs in italics, editor groups,
   toggling side bar, command palette as the only settings) are exposed directly. Lawyers expect a file browser
   plus a document, and obvious buttons.
2. **The storage model leaks into the UI.** "Stored once, linked, home governs access" is right technically, but
   the UI asks the user to make link/copy decisions without telling them the consequence (who will see it).
3. **Too many containers with different UIs.** Documents, Matter › Documents, Matter workspace, Projects,
   My library, Templates — six surfaces, three different UIs, each showing a different subset.
4. **The old document page was embedded, not redesigned.** Each tab carries a full page of chrome designed for a
   standalone page.
5. **No feedback loops.** No live updates, silent failures (dialog cancel, 500s, wrong not_found), no
   notifications on sharing — so things look broken even when they're working.

---

## 6. Proposed fix plan (in order)

**P0 — trust breakers (do first)**
1. UP-1/CO-1: duplicate handling that never links a narrower-access document into a shared workspace by default;
   visible "who can see this" on every row; owner warning.
2. TR-1/BG-2: fix the not_found failure; add a regression case to the review eval.
3. UP-2/BG-5: non-blocking duplicate handling; Cancel never drops other files.
4. BG-1: templates state 500.
5. WE-2/BG-3: recognise your own lock.

**P1 — make it feel like one product**
6. IA-1/IA-2: Documents shows everything readable with a Home filter; fix the subtitle.
7. WB-1 + DV-1: collapse app sidebar in the workbench; compact tab toolbar.
8. WE-1: one Edit action.
9. PR-1/PR-4: project ⋯ menu (rename, details, archive, delete) and a first-run empty state.
10. LB-1: library sharing; LB-2 simple list view.
11. CO-2: live updates in workspaces.

**P2 — polish**
12. Everything marked M/L above: copy, row menu, review defaults, responsive layout, notifications, templates
    gallery, quick-open recents, commands coverage.

Each fix should be verified the same way this audit was done: walk the flow in the browser as two people, and
add a Playwright test for the flow.

---

## 7. Evidence

- Walk scripts (scratchpad, not in repo): projects/upload/explorer/tabs (walk 1), library/templates/editor/
  responsive (walk 2), sharing as a second person (walk 3), reviews/Word tab/folders (walk 4).
- Screenshots: `09_workbench_audit_shots/` (26 images).
- Test data: projects named "Acme acquisition — due diligence" (PRJ-00492 and earlier PRJ-00487/88/89, renamed
  E2E-TMP and cleaned), Amina's library files "Board minutes notes.txt" and "Master Services Agreement -
  draft.docx" (created by the walk; remove after fixes are verified).

---

## 8. Status after the fixes (2026-10-09)

Commits on `feature/document-workbench`: P0 `fae3ed6`, P1 `c761a89`, P2 (this change). Each fix was checked in the
browser (Playwright, new specs in `frontend/e2e/workbench.spec.ts`) and with backend tests.

| ID | Status | What changed |
|---|---|---|
| UP-1 / CO-1 | **Fixed** | Duplicate dialog defaults to a separate copy whenever using the existing file would hide it from people here, with a warning naming them; explorer rows show where a linked file lives and how many people here can't open it; "Move into this workspace". |
| TR-1 / BG-2 | **Fixed** | Review screening always reads a document's first passages (chunk 0 was a parent section, so parties/dates were never read). Regression test added. |
| UP-2 / BG-5 | **Fixed** | Non-duplicates upload straight away; only duplicates wait; "Skip" skips only them, with a toast. |
| UP-3 | **Fixed** | "This file already exists … in My library / CI-OPEN-001". |
| BG-1 / TP-1 | **Fixed** | `workbench_state` accepts the firm scope (migration `20261009a`). |
| WE-2 / BG-3 | **Fixed** | Your own lock from another or closed window is taken over automatically. |
| IA-1 / IA-2 | **Fixed** | Documents lists everything you can open, with a "Where" column and filter; firm search unchanged. |
| WB-1 | **Fixed** | App sidebar starts as icons in workspaces (own remembered choice). |
| DV-1 / DV-8 | **Fixed** | One-row toolbar in tabs, More menu; archive is not offered from another workspace's tab. |
| WE-1 / WB-4 | **Fixed** | One Edit: Word editor for Word files (in place of the reading tab), "Edit the text only" secondary. Preview tabs explain themselves. |
| PR-1 / PR-4 / PR-7 | **Fixed** | Project menu (rename, people, archive, delete for empty projects), Share button, first-run empty state. |
| PR-5 / BG-4 | **Fixed** | The only owner is shown as such, without Leave or a role change. |
| PR-6 | **Fixed** | The bell lists projects you were added to and files shared with you (new until opened). |
| LB-1 / DV-2 | **Fixed** | Library files can be shared with named people; privacy words follow the home (Only me / Shared; Project / Specific people / Only me). |
| LB-2 / LB-5 | **Fixed** | My library lists your files when nothing is open, saying only you can see them. |
| CO-2 / UP-8 | **Fixed** | Uploads, links, moves and project changes refresh workspaces live; the refresh button is gone. |
| CO-4 | **Fixed** | "No access — added by Amina El-Sayed" with whom to ask. |
| UP-5 / UP-6 / UP-7 | **Fixed** | Home tag on rows; Rename, Download, Move here in the row menu; one "New" menu in the explorer header. |
| WB-2 | **Fixed** | Clicking a view's icon always shows it; a separate button hides the side bar. |
| WB-6 / WB-7 / WB-8 | **Fixed** | Status bar capitalised and fits; recent files when nothing is open; explorer says "Files", not the workspace name again. |
| RS-1 / WB-3 / IA-8 | **Fixed** | Below 900 px: one editor group, side bar as a drawer; bottom bar has Projects. |
| PR-2 / PR-3 / PR-8 | **Fixed** | Projects list: owner, people, files, last activity, Mine / Shared with me, sort; plain copy; hint that linking a matter grants nothing. |
| IA-3 / IA-4 | **Fixed** | Open workspace is the matter's main action; "Projects on this matter". |
| IA-6 / WE-5 | **Fixed** | Word editor page shows the title in the breadcrumb and has a Back link. |
| DV-3 | **Fixed** | "Version 3" everywhere (chip, history, editor). |
| DV-4 / DV-5 / DV-7 | **Fixed** | Page rail closed for short files and in tabs; text files open as text; comment badges have tooltips. |
| TR-2 / TR-4 / TR-5 / TR-6 | **Fixed** | All documents ticked, title optional (named automatically), the reason Create is disabled; "still to fill"; not-found answers explain what was read and open the document; start from a playbook. |
| TP-2 / TP-3 / TP-4 | **Fixed** | Templates gallery with "Use template" into a project, matter or your library; empty state says who publishes them. |
| CH-1 / CH-2 | **Fixed** | System-made versions read "Automatic"; restoring names the place everyone will see it. |
| SQ-1 / SQ-2 | **Fixed** | Commands for delete, from-template, new review; quick open shows recent files, where they live, and stays put. |
| AS-1 | **Fixed** | Assistant starters fit the workspace (matter vs project/library). |
| BG-6 | **Not changed — needs your decision** | Allowing WebAssembly needs `'wasm-unsafe-eval'` in the CSP; an existing security test forbids any `unsafe-eval`. PDFs still render (slower fallback for some scanned images). |
| WE-3 / WE-4 | Open | Word editor in a narrow split still small; Folio's own "Tracking" toggle duplicates ours (the e2e tests use it as the ready signal). |
| AS-2 / AS-3 / CO-3 | Open | Assistant as a full editor group, unreadable-context warning, presence/activity feed — larger features. |
| LB-3 / LB-4 / TR-3 / CH-3 / PB-1 / PB-2 / IA-5 / IA-7 / UP-4 | Open (low) | Library section duplication in project explorer, narrow review tables, "Replace from" placement, playbook grouping/preview, ⌘K inside the workbench, untitled conversations, per-file upload progress. |
