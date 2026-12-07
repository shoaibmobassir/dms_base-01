# 10 Product and UX audit: My library, Projects, Workbench and the flows around them

Date: 2026-10-09. Branch: `new_frontend_v2` (plan 22 work staged, not committed).
Follows `08_FRONTEND_AUDIT_AND_CHANGE_PLAN.md` (shell, Home, Ask, Assistant, Matters, and so on). This report does not repeat
08. It covers what plan 22 added (projects, personal library, firm templates, the workbench, tabular reviews and playbooks)
and every place where those meet the rest of the product.

Severity: **P0** loses work, breaks a screen or misleads about access · **P1** blocks or derails a core job ·
**P2** real friction or inconsistency · **P3** polish.
Evidence: **[LIVE]** reproduced in the running app or API · **[CODE]** read in the source, with file and line ·
**[REQ]** a written requirement that is not met.

---

## 0. Method and what was not covered

1. **Requirements read first.** `PRODUCT.md`, plan 22 (`docs/plan/22_document_workbench.md`, W-R1 to W-R29, decisions
   D1 to D5, and the "done" evidence on every item), plan 09 (library requirements, superseded but still standing),
   `docs/WORKBENCH_ARCHITECTURE.md`, and audit 08 with its delivery status.
2. **Code read in full:** `WorkbenchPage`, `ProjectsPage`, `Sidebar`, `App` routes, and in `components/workbench/`
   `Explorer`, `panels`, `state`, `EditorGroup`, `dialogs`, `ProjectDialogs`, `DocumentPlacesPanel` and
   `useWorkspaceUpload`; also `api/workspaces.ts`. Read in part: `ReviewDialogs`, `ReviewTable`, `Playbooks`,
   `AssistantView`, `FullWordEditor`, `DocumentsPage`, `MatterDetailPage`, `CommandPalette`, `Topbar`, and `firm.ts`
   (live events).
3. **Live walk-through** with Playwright (Chrome) against the dev app on `:5173` (API `:8000`, shared Postgres), as three
   people:
   - Owen Blake, Junior, `MEM-00010`: created a project, uploaded files, opened documents, tried every side view,
     and used phone (390 px) and tablet (1024 px) widths.
   - Amina El-Sayed, Associate, `MEM-00007`: a matter page and matter workspace where she has read-only access.
   - Clara Dufour, Knowledge Manager, `MEM-00011`: Templates as their curator.
4. **API probes** with curl to confirm root causes.
5. **Screenshots** are in `10_audit_shots/`.

**Not covered:**
- The Word editor (Folio) could not run in either dev stack (see P0-1). Findings on it are from code only.
- No screen-reader listening pass.
- Ask, the Assistant page, Calendar, Admin, Clients and People were only re-checked where they touch workspaces. Their
  findings are in audit 08, and its "Not done yet" list still stands.

**Test data:** the two "UXAUDIT test project" projects (PRJ-00490, PRJ-00491) are archived. Projects cannot be deleted
(see C-7). The one uploaded test file (`DOC-DC767158A2`) is archived. The link was removed, and the saved layouts were
deleted. Note: another session was creating "Acme acquisition — due diligence" projects during this audit
(PRJ-00487/488). Those were left alone.

---

## 1. Requirements analysis: what was promised against what a user gets

### 1.1 The product promise (PRODUCT.md)

| Promise | Status in projects, library and workbench |
|---|---|
| "Reading, matters and deadlines must work on tablet and phone" | **Not met.** On a phone the workbench side bar is `hidden md:block`, so My library and projects show no files at all. [LIVE] (`library_phone.png`) |
| "Full keyboard use and screen-reader support" | Partly met. The explorer tree has no arrow-key navigation and no `tree` roles. The resize handle cannot be moved by keyboard. Row menus appear only on hover. [CODE] |
| "Hindi and other IME input … must work in every field" | **Regressed** in the workbench Assistant: Enter sends without checking `isComposing` (`AssistantView.tsx:274`). Audit 08 D7 fixed this elsewhere. [CODE] |
| "Every state is designed: loading, empty, error, restricted, read-only" | Partly met. The empty library is a dead end. "Restricted document" gives no next step. Loading states are bare "Loading…" text. One render error blanks the whole app (Q-1). [LIVE] |
| "Never default a matter, client or privilege on the person's behalf" | Met in the dialogs. But the duplicate dialog preselects "Use the existing document" (link), and **dragging a document across explorer roots links it with no question asked**. [CODE] |
| "One record, two doors" (Ask and Assistant) | Library and project documents are left out of Ask by design (D3), and **also out of Documents and the ⌘K search, even for their owner** [LIVE]. A file put in My library can only be found by opening My library. |

### 1.2 Plan 22 requirements: actual state (plan marks almost all of them done)

| Req | Plan says | What a user actually gets | Gap |
|---|---|---|---|
| W-R1 matter as workspace | Done | Works on desktop. The Assistant shares the single side slot with the explorer, so files and Assistant cannot be seen together. | P2 |
| W-R2 find anything by keyboard | Done | ⌘P covers only the current workspace (not My library or Templates, which the explorer shows). Global ⌘K finds no project or library documents [LIVE]. | P1 |
| W-R3 remember layout (tabs, split, sizes, **scroll position**) | Done | **Firm templates layout never saves: every save is a 500** [LIVE] (Q-2). Scroll position is not kept; only page and version are. | P1 |
| W-R4 status shows version, **who is editing, autosave state, privacy, page and word count, open findings and comments** | Done | The status bar shows the workspace, title, version, home, link count and tags. None of the bold items. [CODE] `panels.tsx:210-243` | P2 |
| W1.2 **dirty dot** and close-with-unsaved guard | Done | No dirty dot. Closing or **switching away from** a Word editor tab unmounts it, with no save and no prompt (H-1). | **P0** |
| W1.3 explorer **live updates** via `/api/events/stream` | Done | The event stream refreshes only matters, clients, conflicts and people (`firm.ts:137-145`). The explorer does not refresh until you click its refresh icon. [CODE] | P2 |
| W0.5 Projects list with **"My projects" and "Shared with me"**; project page with **Documents · Sheets · Notes · Chats** | Done | Only Active and Archived. No Sheets, Notes or Chats views. A project is just a workbench. `.xlsx` cannot even be uploaded (`uploads.ts:15` accepts `.pdf,.docx,.txt`). [CODE] | P1 |
| W-R25 project "holding documents, spreadsheets, tabular reviews, notes and chats" | Done | Documents and reviews only. No notes. One hidden "latest" Assistant thread per workspace, with no list of earlier ones (`AssistantView.tsx:58-70`). | P1 |
| W-R27 tags set from upload context; **"people can … filter by them"** | Done | Tags can be added in a dialog. **There is no tag filter anywhere.** The API supports `tag=` and `/api/workspaces/tags` suggestions, but no UI uses either. Only the first user tag shows in the explorer. | P1 |
| W-R28 linking never widens access | Done | Held in testing. The duplicate check named only a document the uploader could read (verified: Owen can read `DOC-F5E089EA53`). | OK |
| W-R23 private library plus a curated firm template library | Done | **Firm templates is empty** (0 documents in the database), so "New from template" is a dead end for every user [LIVE]. Nothing tells a curator how to seed it. | P1 |
| W-R24 new from template, with "optional fill of named fields" | Partly done | Works mechanically. No preview of a template before using it, and no practice-area filter (D5 and W6.2 promise "practice area"). | P2 |
| W-R16 durable reviews | Done | Works, but reviews cannot be renamed, archived or deleted from the UI. Removing a column or row discards answers and lawyer overrides with no confirmation (`ReviewTable.tsx:166,175`). | P1 |
| W-R21 playbooks: shipped, firm, personal | Done | Works. **The shipped catalog does not match this firm**: cease-and-desist, lease review and MSA review, for a disputes and Indian-electricity practice (PRODUCT.md). | P2 |
| Plan 09 R8 "Ask scoped to a library folder" | Superseded | No folder-scoped Ask or Assistant anywhere. | P2 |

**Bottom line:** the backend model (single-copy documents, homes, links, ACL compile) is sound and well tested. The
**product surface on top of it is a developer-tool shell** (activity bar, command palette, preview tabs, a typed-path
folder move) that leaves out the everyday file-management verbs a lawyer expects: rename, delete, sort, filter, see
details, select several. Several "done" items in plan 22 are done only in the API.

---

## 2. User journeys walked, and where they break

### J1 "Keep my own working files" (My library), by an Associate
1. Sidebar → **My library** opens a full IDE-style workbench (`library_empty.png`). Five layers of chrome stand before
   any content: app sidebar, top bar, workbench header, activity bar, explorer. The page title "My library" appears
   three times (breadcrumb, header, explorer label).
2. Empty state: "Nothing here yet. Upload files or drop them here." It does not say what the library is for, who can
   see it (only you, plus people you share with) or that it is not in firm search. The big centre card says "No
   document open … press ⌘P", which means nothing on an empty library.
3. The upload control is one of **three near-identical 17 px icons** with no labels (upload, new folder, new from
   template).
4. After upload there is no list view: no size, date, version, owner or type columns. There is also no rename, delete
   or download in the row menu (`explorer_row_menu.png`).
5. Later the person searches Documents or ⌘K for the file: **not found** [LIVE]. The only way back is through My library.
6. Sharing: the library model supports explicit shares (D3), but **there is no "Share" action for library documents**
   in the UI.
7. On a phone: My library shows an activity bar and an empty card. The files are unreachable (`library_phone.png`).

### J2 "Start a due-diligence project with two colleagues", by a Junior
1. Projects → New project: name, purpose, optional matter (`new_project.png`). Fine, but there is no step to add
   people and no starter folders.
2. **The same name can be created twice** with no warning [LIVE]: "UXAUDIT test project" ×2, and another session made
   "Acme acquisition — due diligence" ×2.
3. You land in an empty workbench. People are behind a small "👤 1" button in the header.
4. In the People dialog you can add **people only, not teams**, although the model and roles support teams. Role
   changes and removals apply **at once with no confirmation**, including demoting yourself from owner
   (`ProjectDialogs.tsx:149-171`).
5. Uploading a file the firm already has opens "Some files are already here" (`duplicates_dialog.png`). The title is
   wrong: the file is not "here", it is in another matter. The dialog shows only the first match, preselects linking,
   and gives no "skip this file" choice for files that are not already here.
6. Projects list: no owner shown (the API returns `owner_name`), no "Shared with me", no sort, no "last opened". The
   linked matter shows as a code chip only (`CORP/BLR/0901/2026`), not its name.
7. Ending the project: **archive only, no delete** (the API has no delete route). Junk projects such as "no name" /
   "assjas" stay in Archived forever.

### J3 "Work a matter in the workspace", by an Associate with read-only access
1. The matter page has **four header actions** that overlap: "Ask about this matter", "Open workspace", "Work on it in
   Assistant", "Pin" (`matter_page.png`). A first-time user cannot tell "Open workspace" from "Work on it in
   Assistant".
2. The matter **Documents tab is a flat table with no folders** (`MatterDetailPage.tsx:325-378`). The workspace shows
   the same documents in folders, with links, tags, copy, file and tag actions. Two views of the same set with different
   abilities.
3. Projects linked to a matter **are not shown on the matter page**. The link is one-way (project → matter).
4. The Overview shows a **"Manage"** link on Team to a read-only user (`MatterDetailPage.tsx:291`); it just switches tab.
5. Upload rules disagree: plan 22's log says "uploading into a matter still needs only read access", but the workspace
   hides upload unless the level is edit or manage. Same matter, two answers.

### J4 "Edit a Word document in the workspace" (code only, since the editor would not load; see P0-1)
1. The document tab offers **both "Edit" (the paragraph editor) and "Word editor"** side by side (`doc_in_tab.png`),
   plus "Edit in the Word editor" in the explorer menu. Nothing explains the difference.
2. The Word editor opens as a **second tab for the same document** ("… (editing)"). The read tab beside it can show a
   stale version.
3. **⌘B (bold) is taken by the workbench** to hide the side bar. The listener is on `window`, does not check focus, and
   does not check `defaultPrevented` (`WorkbenchPage.tsx:172`). Typing ⌘B in the Word editor either does both or only
   hides the panel. ⇧⌘A and ⇧⌘H also clash with browser shortcuts.
4. Switching tabs or closing the editor tab loses up to 30 s of typing and releases the lock (H-1).

### J5 "Run a tabular review"
1. Reviews side view → "New review" (`reviews_empty.png`). The questions are generic commercial presets.
2. No time or cost estimate before running hundreds of document × question cells.
3. A wrong click on "Remove column" deletes every answer in it, including lawyer overrides, with no confirmation.

### J6 "Curate firm templates", by a Knowledge Manager
1. Templates is empty. There is no guidance and no bulk import or "promote from a matter" action.
2. The status bar calls the curator **"owner"** of firm templates.
3. **Every layout save fails with a 500** (Q-2), so their tabs and panels reset on every visit.

---

## 3. Findings by area

### P0: fix before anyone relies on this

| ID | Finding | Evidence | Impact | Fix |
|---|---|---|---|---|
| P0-1 | **Word editor crashes the app on the main checkout.** `@stll/folio-react` is in the staged `package.json` but not installed in `frontend/node_modules`. Opening "Edit in the Word editor" shows Vite's failed-import overlay. On the `:5174` worktree the same action gives a **blank white page** ("Cannot read properties of null (reading 'useContext')", most likely two copies of React). | [LIVE] `word_editor_crash.png`; `ls node_modules/@stll` → missing | Feature unusable in both dev stacks. A production build would fail outright. | `npm install` in `frontend/`; check that only one copy of React is installed (`npm ls react`); add the build to CI. |
| P0-2 | **A crashing tab bricks its workspace.** There is no React error boundary anywhere (`grep ErrorBoundary` → none). The layout is saved with the tab open, so every reopen of the workspace crashes again. Users have no way to clear it. | [LIVE] PRJ-00491 crashed on every load until the saved layout was deleted by SQL | One bad document or a failed chunk load locks a lawyer out of a matter workspace. | Error boundary per tab and per route ("This tab could not open. Close it / Retry"); drop a tab that fails twice on load; a "Reset layout" command. |
| H-1 | **Unsaved Word edits lost on tab switch or close.** Only the active tab renders (plan W7.1). Unmounting `FullWordEditor` releases the lock (`FullWordEditor.tsx:100-106`) and does not flush the draft. Autosave runs every 30 s (`:109-123`). `beforeunload` covers only closing the browser window. | [CODE] | Up to 30 s of drafting and the undo history are lost silently, and the lock is released mid-edit. Breaks W1.2. | Keep editor tabs mounted while hidden, or flush the draft on unmount and before any tab switch; dirty dot on the tab; confirm before closing a dirty tab. |
| E-1 | **Drag-and-drop replaces document content.** Dropping one explorer document onto another runs "Replace the content of …" (`Explorer.tsx:461-469`). There is a confirm, but a slightly-off drop while filing into a folder lands on a document row. **"Replace from…" in Changes has no confirm at all**: picking a list item, or pressing Enter, replaces at once (`panels.tsx:331-332`). It is also offered to read-only users (the server refuses). | [CODE] | A version can be overwritten by accident. Recoverable through history, but alarming and easy to miss. | Remove document-onto-document drop. Keep "Replace from…" in a menu behind a confirm, shown only to editors. |
| Q-2 | **Firm templates layout always fails to save (HTTP 500).** The database check `workbench_state_scope_key_check` allows only `matter\|project\|library`; the `firm` scope breaks it, and the error comes back as a 500. | [LIVE] `PUT /api/workspaces/firm/templates/state` → 500 | Every curator's layout resets; error logs fill on every change. | Add `firm` to the check (new migration); turn check violations into 422. |

### A. Information architecture and naming (P1)

| ID | Finding | Evidence | Fix |
|---|---|---|---|
| A-1 | **Five places a document can live, with no single list.** Matters (Documents tab), Documents (matter documents only), Projects, My library and Templates. A user cannot answer "where is my file?" The Documents subtitle still says "Every document is filed to its matter", which is no longer true. | [LIVE] `documents.png`; `DocumentsPage.tsx:83` | Make Documents the single list of everything the person can read, with a "Lives in" column and filters by home (matter / project / library / templates). Keep firm-wide search and Ask matter-only as D3 requires. |
| A-2 | **Three words for one idea:** "workspace" (header, toasts, status bar), "project" and "matter". The Projects subtitle explains the storage model ("Documents are stored once…") instead of the user benefit. | [LIVE] `projects_list.png` | Use "workspace" only in the UI's internals. Subtitle: "Shared working folders for anything that is not a matter." |
| A-3 | The sidebar now has **13 items in 3 groups plus pinned and recent lists**. "My library" sits under Work while "Templates" sits under Knowledge, though both open the same workbench. Recent conversations show **"Untitled conversation" ×3**. | [LIVE] | Group Projects, My library and Templates under one "Files" heading. Title conversations automatically after the first answer. |
| A-4 | The global ⌘K palette has **no projects, library or templates**: no "New project", no "Go to My library", and search kinds cover only matter, document, client and member (`CommandPalette.tsx:17-61`). Its "Add documents" goes to the matter-only upload. | [CODE] | Add the actions, the navigation entries and a project search kind. Search should cover the person's own library and project documents. |
| A-5 | The mobile bottom nav (Home, Matters, Assistant, Ask, Documents) has no Projects or Library (`AppShell.tsx:82-86`). | [CODE] | Put "Files" or "More" in the bottom nav. |
| A-6 | Matter page actions overlap: "Open workspace" and "Work on it in Assistant" both mean "start working". The workspace also contains an Assistant. | [LIVE] `matter_page.png` | One primary "Open workspace" (Assistant included) and one "Ask about this matter". Move Pin to an overflow menu. |
| A-7 | Projects linked to a matter are not listed on the matter. | [CODE] | "Projects" section on the matter Overview or Related tab. |

### B. My library (P1 unless marked)

| ID | Finding | Evidence | Fix |
|---|---|---|---|
| B-1 | Empty state is a dead end. It does not explain privacy ("only you and people you share with; not in firm search"), has no primary Upload button, and points to ⌘P. | [LIVE] `library_empty.png` | First-run panel: what the library is, who sees it, an Upload button, "Add from a matter", "New from template". |
| B-2 | **No sharing UI** for library documents, although D3 and the ACL model support "owner + explicit shares". | [CODE]: no share action in `Explorer.tsx` or `DocumentPlacesPanel.tsx` | "Share…" in the row menu and the document's "Where it lives" panel. |
| B-3 | **No delete, rename or download in the explorer.** Archiving exists only in the document page header. Users cannot remove a file from their own library where they see it. | [LIVE] `explorer_row_menu.png` | Rename, Download and Archive/Delete in the row menu, with keyboard (F2, Del). |
| B-4 | Library files are invisible in Documents and ⌘K search, even to their owner (see A-1, A-4). | [LIVE] `/api/documents?q=ISTS waiver` → 0 for the owner | — |
| B-5 | "Where it lives" links any library place to **`/work/library/me`** (`DocumentPlacesPanel.tsx:38`). A document from a colleague's shared library goes to *your* library, where it is not. | [CODE] | Link to the owner's library view (read-only) or to the document itself. |
| B-6 (P2) | No sort, no list or details view, no multi-select. The explorer is a bare tree. For a personal file store this is below the level of Finder or Explorer. | [LIVE] | Add a "Details" list view (name, type, modified, version, size, tags, lives in) with sort and multi-select. |

### C. Projects

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| C-1 | P1 | No "My projects" / "Shared with me" (W0.5). No owner, sort or last-opened shown. | [LIVE] [REQ] | Tabs or filters, owner column, sort by updated or name. |
| C-2 | P1 | No Sheets, Notes or Chats (W0.5, W-R25). `.xlsx` cannot be uploaded at all. | [CODE] [REQ] | Decide scope. If staying "documents + reviews", fix the plan and the copy. |
| C-3 | P2 | Duplicate project names allowed silently. | [LIVE] | Warn on an exact duplicate name among your projects. |
| C-4 | P2 | New project has no people step; people live behind a "👤 1" icon. | [LIVE] | Optional "Add people" in the create dialog; label the header button "People (1)". |
| C-5 | P1 | Members: people only (no teams, though the model and roles allow team principals); **role change and remove apply at once, no confirm**; an owner can demote themselves at once. | [CODE] `ProjectDialogs.tsx:149-171,180` | Team picker; confirm removals and self-demotion. |
| C-6 | P2 | Archived project: the explorer turns read-only, but the **command "Upload files" still shows** (`WorkbenchPage.tsx:151` checks `canEdit` but not `archived_at`). | [CODE] | Use one `writable` flag everywhere. |
| C-7 | P2 | No delete (the API has no route). Test and junk projects pile up. | [LIVE] | Owner can delete an empty project; otherwise archive. |
| C-8 | P2 | Linked matter shows as a code only, on the list and in the header. | [LIVE] | Show the matter title, with the code as secondary text. |
| C-9 | P3 | The project count reflects one page (API `limit=100`, default) with no paging. | [CODE] `workspaces.py:69` | Paging, or "100+". |

### D. Workbench shell

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| D-1 | P1 | **Phone: unusable.** `SidePanel` is `hidden md:block` (`WorkbenchPage.tsx:356`). The activity buttons toggle nothing visible, and the empty-state text says "press ⌘P". | [LIVE] `library_phone.png` | Below md, show the explorer as a full-screen list; documents open full screen with a back button. |
| D-2 | P1 | **Keyboard shortcuts clash or fail.** ⌘B (bold in editors) hides the side bar. ⌥W never fires on macOS, because `e.key` is "∑" there; use `e.code`. ⌘P replaces Print. ⇧⌘A is Chrome's tab search. All are window listeners with no check for the focused editor or `defaultPrevented` (`WorkbenchPage.tsx:159-194`). Shortcut hints show ⌘ on Windows (status bar, palette). | [CODE] | Skip shortcuts when focus is in a text field or editor (except the palette); use `e.code`; show the platform's modifier; register one shortcut map (audit 08 asked for this). |
| D-3 | P2 | **The Assistant replaces the explorer** (one side slot). You cannot see files and chat together, and a streaming answer unmounts when you switch views. | [LIVE] `assistant_panel.png` | Put the Assistant in a right-hand panel (W3.2 allowed "the right group"). |
| D-4 | P2 | **Cramped document tab.** Inside the workbench the document page's toolbar wraps onto 2–3 rows, and a lone collapse button sits on its own line (`doc_in_tab.png`). With app sidebar, activity bar, explorer and the document's own outline, the page gets about 40% of the width. | [LIVE] | Collapse the app sidebar automatically in the workbench; a compact toolbar mode for the document page inside tabs; hide the outline rail by default there. |
| D-5 | P2 | Workbench state is not in the URL: back, forward and shared links do not carry the open document; `?doc=` is removed after load. | [CODE] `WorkbenchPage.tsx:96-110` | Keep the active document in the URL (`?doc=`), like the matter tab. |
| D-6 | P2 | Tabs: no dirty dot; no reordering; on inactive tabs the close button is hover-only (invisible on touch); middle-click only; tabs are not keyboard-focusable for close. The same document can be open as a read tab and an editing tab. | [CODE] `EditorGroup.tsx:110-141` | Mark dirty; a menu per tab; one tab per document with a Read/Edit switch. |
| D-7 | P2 | Status bar: shows "owner" for any manage level (matter managers and template curators too); W-R4 fields missing (see 1.2). | [LIVE] | "Can manage"; add lock holder, privacy and comment count. |
| D-8 | P3 | The side-panel resize handle cannot be used by keyboard (no `tabIndex` or arrow keys). | [CODE] `WorkbenchPage.tsx:358-363` | Focusable separator with arrow keys. |
| D-9 | P3 | Upload progress is a "Uploading…" pill with no file count or percent. Section-root uploads (library or templates inside another workspace) show nothing at all. | [CODE] `WorkbenchPage.tsx:309` | Per-file progress list; reuse `RecentUploads`. |

### E. Explorer

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| E-2 | P1 | **Dropping files from the desktop onto a non-empty explorer does nothing, or the browser opens the file.** The root region calls `preventDefault` on dragover only for in-app drags. Dropping works only on a folder row or in the empty-state box. | [LIVE] synthetic dragover → `defaultPrevented=false` | Accept OS files on the whole explorer and show a drop overlay. |
| E-3 | P1 | **Moving into a folder means typing a path.** A typo silently makes a new folder: moving to "Pleadngs" created it next to "Pleadings" [LIVE]. "Rename or move folder" also means editing a slash path. | [LIVE] API probe | Folder picker tree; drag; rename in place. |
| E-4 | P2 | Two folder models: an empty folder created on purpose persists, but a folder created by a move vanishes when emptied [LIVE]. Users will see folders disappear. | [LIVE] | Persist every folder that has been named. |
| E-5 | P2 | **Drag means different things in different places:** within a workspace it moves; across roots (library → project) it links silently with a toast; onto a document it replaces content (E-1). No modifier key, no visible cue. | [CODE] `Explorer.tsx:165-175` | A drop menu ("Add here as link / Make a copy / Cancel"), or a visible drag cue. |
| E-6 | P2 | Row actions are hover-only (`opacity-0 group-hover`), invisible on touch. No right-click menu. No keyboard tree navigation (up/down, left/right, Enter, F2) and no `role="tree"`. | [CODE] `Explorer.tsx:545` | Show actions on touch; right-click menu; tree keyboard model. |
| E-7 | P2 | **Silent truncation:** each folder load asks for at most 1,000 items (`workspaces.ts:162`) and ignores `total`. Matters with more than 1,000 documents in a folder (the UNSC matters have hundreds per year) silently miss the rest. | [CODE] | "Show more" or windowed paging using `total`. |
| E-8 | P2 | Explorer rows show only title, link icon, lock and the first user tag. No date, version or type. System tags (client, matter) are not shown. | [LIVE] | Optional details on hover, or the list view (B-6). |
| E-9 | P3 | **Icons squash next to long titles:** the icon span shrinks (no `shrink-0`), so long-named PDFs and DOCX show a sliver and the titles do not line up. The same happens in the tab strip. | [LIVE] `squashed_icons.png`; `Explorer.tsx:487`, `EditorGroup.tsx:127` | `shrink-0` on icons. |
| E-10 | P3 | "Restricted document — Ask the person who added it" does not say who added it. | [CODE] `Explorer.tsx:428` | Name the person if allowed; otherwise offer "Request access". |
| E-11 | P3 | The My library and Firm templates sections are pinned at the bottom of every workspace's explorer and take up to 45% of its height. They start collapsed, but cannot be hidden. | [LIVE] | Let users hide them; remember collapsed state. |
| E-12 | P3 | Titles include file extensions and auto-extracted junk metadata (doc header shows "in-the-matter-of — IN THE MATTER OF:"). | [LIVE] `doc_in_tab.png` | Remove the extension from the display title; do not show low-confidence auto-metadata. |

### F. Upload and duplicates

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| F-1 | P2 | Duplicate dialog: titled "Some files are already here" when they are elsewhere; shows only the first match; preselects "link"; no "skip" choice. Linking a document from another matter into a project changes its visibility for nobody, but the user is not told that colleagues without matter access will see "Restricted document". | [LIVE] `duplicates_dialog.png` | Title "Some files already exist in the firm"; list all readable matches; three choices (Use existing / Upload separately / Skip); explain what project members will see. |
| F-2 | P2 | File types: `.pdf, .docx, .txt` only. No `.doc`, `.xlsx`, `.msg` or `.eml`, which law firms use daily; spreadsheets are promised for projects. | [CODE] `uploads.ts:15` | Extend, or state the limit in the upload UI. |
| F-3 | P2 | Hashing reads every file fully into memory in the browser (`sha256Hex` → `arrayBuffer`), all files in parallel. A batch of large scans can freeze the tab. | [CODE] `workspaces.ts:207-210`; `useWorkspaceUpload.tsx:73` | Stream the hash (chunked) or hash on the server after upload; limit concurrency. |
| F-4 | P3 | The result toast ("1 uploaded · 1 linked") gives no failure reasons and no link to the files. | [CODE] | A results panel with per-file status. |

### G. Linking, copy, file-into, tags

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| G-1 | P1 | **No tag filter or tag search anywhere** (W-R27). The tag suggestion API is unused, so free-text tags drift ("NDA", "nda", "Nda"). | [CODE] | Tag chips in the explorer filter and Documents filters; autocomplete from `/api/workspaces/tags`. |
| G-2 | P2 | The target dialog's folder is free text (same typo problem as E-3). Projects use a native `<select>`, while matters use a searchable picker. | [CODE] `dialogs.tsx:111-128` | Folder picker; searchable project picker. |
| G-3 | P2 | "Copy" from the document panel navigates away from the workbench to `/documents/:id`, while copy from the explorer stays in the workbench. | [CODE] `DocumentPlacesPanel.tsx:105` vs `Explorer.tsx:310` | Stay in context; offer "Open copy". |
| G-4 | P2 | Several words for related actions: "Add to…", "Add to another workspace…", "File into a matter…", "Move to matter or project…", "File". The difference between link, move-home and copy is explained only in dialog descriptions. | [LIVE] | One "Share to…" menu: Show in another workspace (link) · Move its home · Make a copy, with a single explanatory diagram the first time. |
| G-5 | P3 | The Tags dialog shows home and link places as chips but does not let you remove a link from there. | [CODE] | Unlink from the places list. |

### H. Document in a tab and editing (code-level, see P0-1)

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| H-1 | P0 | See the P0 table. | | |
| H-2 | P1 | Two editors (Edit = paragraph editor, Word editor = Folio) are offered side by side with no explanation. | [LIVE] `doc_in_tab.png` | One "Edit" that picks the right engine; the other under "More". |
| H-3 | P2 | Version labels disagree: "v1.0 · draft" (header), "v1.0" (history), "v1" (status bar). "draft" on a freshly uploaded file is unexplained. | [LIVE] `changes.png` | One format; explain or drop "draft". |
| H-4 | P2 | A greyed "Matter" button shows on documents with no matter (library and project homes). | [LIVE] | Hide it, or show "Lives in: <project>". |

### I. Assistant in the workbench

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| I-1 | P1 | IME composition is not handled (Enter sends a half-typed Hindi word). | [CODE] `AssistantView.tsx:274` | Check `e.nativeEvent.isComposing`; reuse the main composer. |
| I-2 | P2 | Only the latest workspace conversation is reachable; there is no list of earlier ones and no link to the full Assistant page. | [CODE] `AssistantView.tsx:58-70` | History dropdown; "Open in Assistant". |
| I-3 | P2 | Composer is 2 rows inside a 400 px panel; starters are generic; "/ for a playbook" is the only hint that playbooks exist. | [LIVE] `assistant_panel.png` | Taller auto-grow composer; starters from the open document's type. |
| I-4 | P3 | "Open as table" from a chat review always creates the review in **My library**, even when the conversation was about a matter (`ReviewTableCard.tsx:53`). | [CODE] | Create it in the conversation's matter or workspace when there is one. |

### J. Tabular reviews

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| J-1 | P1 | Remove column and Remove row: no confirm. They discard answers and lawyer overrides. | [CODE] `ReviewTable.tsx:166,175,213,245` | Confirm with counts ("12 answers, 2 edited by you"); or undo. |
| J-2 | P1 | Reviews cannot be renamed, archived or deleted from the UI. | [CODE] | Row menu in the Reviews view. |
| J-3 | P2 | No estimate before running (cells × time); no stop or pause for a running review. | [CODE] | "~240 answers, about 4 min"; Stop. |
| J-4 | P2 | Column and row menus are hover-only (touch). | [CODE] | As E-6. |
| J-5 | P3 | Presets and column sets are commercial-contract oriented. | [LIVE] | Add pleading, order and judgment sets for this practice. |

### K. Playbooks and L. Templates

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| K-1 | P2 | The shipped catalog does not fit the firm (cease and desist, lease, MSA). There is no practice-area or jurisdiction filter in the list, although playbooks carry those fields. | [LIVE] `playbooks.png` | Firm-relevant shipped set; filters by practice area. |
| K-2 | P2 | "Remove" (archive) of a personal playbook has no confirm (`Playbooks.tsx:154`). | [CODE] | Confirm. |
| K-3 | P3 | Filter labels "Instructions / Review questions" do not match the "column set" wording in the plan and dialogs. | [LIVE] | One vocabulary. |
| L-1 | P1 | Templates is empty, so "New from template" leads nowhere for every user. No onboarding for curators (bulk import, "promote from a matter"). | [LIVE] DB: 0 firm-homed documents | Seed from the corpus; "Add to firm templates" action on matter documents for `km.publish` holders. |
| L-2 | P2 | No template preview and no practice-area filter in "New from template". | [CODE] `dialogs.tsx:361-439` | Preview pane; filters. |

### Q. Reliability and error handling (cross-cutting)

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| Q-1 | P0 | No error boundaries: one render error blanks the whole app (see P0-2). | [LIVE] | — |
| Q-3 | P2 | Explorer errors are a red line "Could not load this folder" with no retry; every failed write is a toast only. | [CODE] | Inline retry. |
| Q-4 | P2 | No live updates for workspaces or projects (see W1.3 in 1.2). | [CODE] | Add workspace topics to the event stream. |

### R. Copy and content

- Long explanatory subtitles about the storage model ("Documents are stored once…") appear on Projects, the New
  project dialog, People and the Target dialogs. Users need the outcome, not the architecture.
- "owner" (status bar), "workspace" (toasts) and "home" (place list) are system terms.
- Empty-state hints mention ⌘P on touch devices.

---

## 4. Priorities (recommended order)

1. **Stabilise (P0):** install Folio and make React single-copy; error boundary per tab and route plus "Reset layout";
   flush or keep-mounted Word editor tabs with dirty dot and close guard; remove document-onto-document drop and
   confirm "Replace from…"; fix the `firm` scope check (migration) and return 422s for check violations.
2. **Make files findable (A-1, A-4, B-4, G-1):** one Documents list across homes for the reader; ⌘K covers projects and
   the person's own files; tag filter and autocomplete.
3. **Basic file verbs (B-3, E-2, E-3, B-2, C-7, J-2):** rename, delete or archive, download, share, folder picker,
   desktop drop everywhere, delete project, archive review.
4. **Phone and tablet (D-1)** and **shortcut hygiene (D-2)**.
5. **Shape and words (A-2, A-3, A-6, G-4, H-2):** fewer entry points, one editor button, one vocabulary for
   link, move and copy.
6. **Fill the gaps the plan marks done (1.2):** project people and teams, "Shared with me", W-R4 status fields,
   live explorer updates, IME in the workbench Assistant, Templates seeding, firm-relevant playbooks.

---

## 5. Questions for the product owner (they change behaviour, not just UI)

1. Should **Documents** list every document the person can read (library and projects included), with firm search and
   Ask still matter-only? Recommended: yes.
2. Should a project owner be able to **delete** a project (and its home documents), or only archive it?
3. Do projects need **Notes** and **Sheets** (W-R25), or should the plan be cut to documents and reviews?
4. Upload into a matter: **read** access (current backend decision) or **edit** (current workbench UI)? They disagree
   today.
5. Should the workbench be the **only** document view inside a matter (retire the flat matter Documents tab), or stay
   an optional power-user view?

---

## 6. Delivery (2026-10-09)

Built in one pass, in the order of section 4. Product decisions taken where the owner had not answered (recorded so they
can be reversed):

| Question (section 5) | Decision | Why |
|---|---|---|
| 1. Documents lists everything the reader can open? | **Yes, as an explicit view.** `GET /api/documents?homes=all` (doc_read, home-aware) feeds the Documents page with a "Lives in" column and a home filter. The default `/api/documents` and `/api/search` stay matter-only, as decision D3 and `test_workspaces.py` require. ⌘K gets a separate "Your files" group (titles, from your library and projects). | Finds your own files without putting project or library documents into firm search or Ask. |
| 2. Delete a project? | Owners delete an **empty** project (`DELETE /api/projects/{id}`); anything still in it (documents, links, open reviews, or archived documents) blocks the delete with a message, and archive remains. | Nothing can be lost by a delete. |
| 3. Notes and Sheets in projects? | **Not built.** Projects hold documents and reviews. Upload states the accepted types (PDF, .docx, text) and explains .doc. | New content types need ingest work; the plan's W0.5/W-R25 should be cut or scheduled by the owner. |
| 4. Upload into a matter on read access? | UI unchanged: both the matter page and the workspace require edit. The backend still accepts read (plan 22 log); left for the owner. | The two UIs already agree; changing the backend rule is a permission decision. |
| 5. Workbench the only matter document view? | No. The matter Documents tab now shows folders and links to "Work with folders in the workspace". | Keeps the simple list for quick reads. |

### Done

**P0.** Folio installed in `frontend/node_modules` (one React). Error boundaries per route, per tab and per side
panel (`components/common/ErrorBoundary.tsx`), with "Close tab", "Try again" and, for a stale code chunk, "Reload";
"Reset this workspace's layout" command. Word editor tabs stay mounted when hidden; a dot marks unsaved edits; closing
one asks first; unmounting keeps the edits as the docx draft (`lib/dirtyDocs.ts`, `useGuardedClose`). Dropping a
document onto a document no longer replaces it; "Replace from…" is editors-only and confirms. Migration
`20261009a_workbench_state_firm.sql` (templates layout saves); `guard` turns check violations into 422.

**Shell and navigation.** Sidebar groups Work · Files (Documents, Projects, My library, Templates) · Knowledge ·
Manage; mobile bottom nav "Files". Palette: New project, Upload to My library, Projects, My library, Firm templates,
"Your files". Conversations are named after their first question (`title_from` in `app/chat/store.py`; migration
`20261009b_chat_session_titles.sql` named 676 existing ones). The app sidebar collapses inside the workbench.

**Workbench.** One shortcut map driven by the command list, matched on `e.code` (⌥W works on a Mac), skipped while
typing (⌘B stays bold in the editor), shown with the platform's keys (`lib/keys.ts`); Assistant ⌥⌘A and Versions ⌥⌘Y
(clear of browser shortcuts). The Assistant has its own right-hand panel. On a phone the side panels cover the
editor with a close button. The active document is in the address bar (`?doc=`). Archived projects are read-only
everywhere (one `writable` flag). Resizable panels work from the keyboard. Upload progress shows files checked and
uploaded. Status bar: version, pages, unsaved edits, who is editing (`GET /api/editor/documents/{id}/lock`),
privacy, open comments, home, links, tags. Tabs reorder by drag, close with Delete, show the close button on touch;
splitting a Word editor tab moves it. Quick open also searches My library and Firm templates. Reviews are hidden in
Firm templates (reviews cannot live there).

**Explorer.** Labelled Upload and New menu; sort (name, newest, type) and section visibility remembered; name and
tag filter (flat results); multi-select (⌘/Ctrl-click, Space) with Move, Add to…, Tag, Archive; row menu with Open,
Open to the side, Edit in Word, Download, Rename (F2), Share (own library), Show in another workspace, Copy, File,
Move to folder, Tags, Copy into firm templates (curators), Remove or Archive (manage). Right-click opens the menu;
row actions show on touch; tree roles with arrow keys. Desktop files drop anywhere on the list. Folders are picked
from a tree (`FolderPicker.tsx`): no typed paths, and folders named by a move are kept (`_keep_folder`). Cross-root
drags ask first. "Show more" paging past 200 per folder. Dates on rows; icons no longer squash; titles drop the file
extension. Inline retry on errors. My library: a first-run panel (what it is, who sees it), and "Shared with me".

**Library sharing.** `GET/PUT /api/workspaces/documents/{id}/shares` (owner, own library only, people or teams, read or
edit), `GET /api/workspaces/shared-with-me`; share dialog from the explorer and the document's places panel. The ACL
compile already covered `document_shares` for library homes.

**Projects.** All · Mine · Shared with me, Active · Archived, sort, paging, owner shown, linked matter by name, filters
in the URL (`?scope`, `?archived`, `?sort`, `?q`, `?new=1`). New project: duplicate-name warning, people and teams
with roles at creation. People: teams, confirmation for removing, leaving and giving up ownership. Delete (empty).
Matter page lists its projects.

**Documents page.** Everything you can open, "Lives in" column linking to the workspace, home filter, bulk "Add to
project or library", shortcuts to Projects and My library.

**Matter page.** Primary "Open workspace", then "Ask about this matter", "Draft with the Assistant", Pin; Edit and
Close under "More". "Manage" shows only to managers. Documents tab shows folders.

**Upload and linking.** Duplicate dialog: correct title, every readable match, Use existing / Upload separately / Skip
with "for all", and what project members will see. Files hashed one at a time. Failures named in the toast.
Searchable project picker, folder tree in every target dialog, one vocabulary (Show in another workspace / Move its
home / Make a copy), copy from the places panel offers "Open copy" instead of leaving, unlink from the places list.

**Document page.** Word files get one Edit (the Word editor, opened as a workbench tab inside the workbench) with
"Quick text edit" in its menu; version shown as "v3" everywhere, no "draft"; privacy chip only on matter documents;
section label without internal slugs; archive for project, library and template documents by their managers; outline
starts closed inside a tab.

**Assistant panel.** IME-safe Enter; earlier conversations of the workspace; "Open in the Assistant page"; taller
auto-growing composer; starters that fit what is open. "Open as table" from a chat review is made in the documents'
matter when they share one.

**Reviews.** Removing a question or row confirms with the answers (and lawyer answers) it discards; rename; archive;
Stop (`POST /api/tabular/reviews/{id}/stop`: pending cells go back to open); size and time estimate before running;
menus visible on touch; dispute and regulatory preset questions.

**Playbooks and templates.** Five shipped playbooks for this practice (electricity petition review, written
submissions outline, appeal grounds, orders and judgments, regulatory filings); practice-area filter; remove confirms.
Firm templates seeded with four Word templates (`scripts/seed_templates.py`, idempotent, copies with provenance);
curators get "Copy into firm templates"; empty Templates explains how to add them; "New from template" has a preview
link and folder filter.

**Live updates.** Document, upload and project events refresh the explorer, lists and places.

### Tests

- pytest: full suite **1,120 passed, 1 skipped**, including the new `tests/test_workbench_ux.py` (7).
- Playwright `--project=app`: full run 101 passed, 4 skipped, 4 failed. The four were then fixed and re-run with
  `editor`, `safety`, `workbench` and `workbench-ux`: **58 passed**. The fixes: two expected an old error message; the
  editor spec raced the release of the edit lock and now polls; the drag spec now waits for the target tab. New
  `e2e/workbench-ux.spec.ts` (4): ⌘B stays in the Word editor, edits survive a tab switch, closing a tab with unsaved
  edits asks first, files open on a phone, sharing from the explorer, and the Documents home filter.
- The first run found a real bug: the share picker offered the owner, which the server refuses. Fixed.
- Two existing tests (`test_workspaces.py`) hold decision D3 (project and template documents never in
  `/api/search`). A first version of the ⌘K change broke them and was reverted in favour of the separate
  "Your files" group.

### Not done

- Spreadsheets and notes in projects (decision 3).
- Old `.doc`, `.xlsx`, `.msg` ingestion.
- A screen-reader listening pass.
