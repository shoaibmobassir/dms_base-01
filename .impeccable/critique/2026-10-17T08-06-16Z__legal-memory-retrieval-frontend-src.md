---
target: whole product flow (My library, Projects, matters, documents, Ask, admin)
total_score: 23
max_score: 40
na_heuristics: 
p0_count: 7
p1_count: 20
target_identity: "file:/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/ui-audit/legal-memory-retrieval/frontend/src"
timestamp: 2026-10-17T08-06-16Z
slug: legal-memory-retrieval-frontend-src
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
| F-32 | P3 | `?scope=` in the address is ignored. | Read the scope from the address. |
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
