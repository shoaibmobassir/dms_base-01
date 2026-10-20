# 24 — Demo readiness: audit, user flow, and the screens to finish

Status date: 15 October 2026. Branch `mvp-v1-impl`. Companion to `23_netdocuments_imanage_coverage.md` (what exists) and `21b` (the log).

The owner wants to show the product to a law firm on a call. Plan 23 says the record is right: matters, documents, versions, email, walls, records, sharing and audit are built and tested. This file asks a different question: **when a partner watches someone click through it for twenty minutes, does it look and behave like a document system they would replace iManage or NetDocuments with?**

---

## 1. How the audit was done

- Ran the MVP build (every optional feature at its default, off) from this worktree on its own port, against the shared database, and captured every page as three people: an associate (Amina El-Sayed), a partner who leads a matter (Helena Voss) and the firm administrator (Clara Dufour).
- Compared each page with the iManage Work web client and NetDocuments as their help pages describe them, and with the owner's feature guide (`NetDocs and iManage features guide.pdf`). Release notes checked on 15 Oct: iManage Work's 2026 releases centre on the three-pane workspace (tree, list, panel), a security panel, search suggestions, and a timeline; NetDocuments' on opening every matter "in full context" and ndMAX.
- Vendor names name a capability only. Screens are ours.

## 2. What the audit found

### 2.1 Breaks that a firm would notice in the first five minutes

| # | Where | What is wrong | Why it matters on a call |
|---|---|---|---|
| A1 | Document page | Fifteen controls share one wrapping row. The title shrinks to "Board res…", the matter name wraps over four lines, the action buttons spill to a second row. | The document is the screen a DMS is judged on. iManage's is title + number + one action bar + a panel. |
| A2 | Document page | The side panel opens on **Comments** (usually empty). Profile and versions are behind "Info" and "History". | iManage opens a document with its profile and versions in view. An empty comments list says "nothing here". |
| A3 | Matter → Documents | One flat list. No folder tree, no document number, no version, no sign that a document is checked out. Folders exist only in a separate "workspace" screen that looks like a code editor. | The folder tree inside a matter is the first thing a records manager or a partner looks for. |
| A4 | Demo data | The flagship matter (Acme Series B) holds four "Employment Agreement – CTO (test copy).docx" files left by browser tests; the Documents list shows "share-mv0811gk". No email is filed on it. Nobody follows anything, so Updates is empty. No opposing-team wall exists. | Empty and leftover data makes working features look broken. |
| A5 | Admin | Fourteen tabs wrap onto two lines. The open section is not in the address, so Back leaves Admin and a section cannot be linked. | Admin is where Risk and IT are sold. |
| A6 | Search | The search box in the top bar opens a quick-find list. There is no results page that gathers documents, email, matters and clients with filters. | "One search box for everything" is the first thing both vendors demo. |
| A7 | Documents page | Shows "Projects / Libraries / Templates" scopes and their files although the projects feature is off in this build. | Shows parts of the product that are switched off. |
| A8 | Updates | Breadcrumb reads "updates" (lower case). | Small, but visible. |

Not a bug: the icons render as words ("ho", "ga") on a Vite dev server started from this worktree, because Vite refuses to serve the fonts from `node_modules` there (403). The built app (`npm run build`, served at `/ui`) loads them. **Demo from the built app.**

### 2.2 What already demos well

Matters list (numbers, status, next deadline), matter overview, the PDF viewer with outline, check-out with a due date, version list and compare, Ask the Firm with citations, the ethical-walls screen, the audit trail with its integrity check, records (holds, disposal with two people), share links with expiry, the archive import plan. These stay as they are.

## 3. The demo flow (decided)

**Decision: tell one matter's story, end to end, as three people.** Reason: a firm judges a DMS on whether the life of a matter feels right, not on a feature list. One story also lets each screen hand over to the next without the presenter hunting.

| Step | Person | Screen | What it proves |
|---|---|---|---|
| 1 | Partner (Helena Voss) | Home | Recent work first: recent documents, recent matters, what is due, what waits on me. |
| 2 | Partner | Search "share purchase" → results page | One box finds documents, email, matters and clients; filters narrow it. |
| 3 | Partner | Matter → Documents | Folder tree, document numbers, versions, a checked-out document with its padlock. |
| 4 | Partner | Document | Profile and versions in the panel, preview, check out → new version with a note → compare. Permanent number `6765.2`. |
| 5 | Partner | Matter → Email | A filed conversation with its attachments filed beside it. Filing address of the matter. |
| 6 | Partner | Share | A link for outside counsel with expiry and passcode; withdraw. |
| 7 | Partner | Ask the Firm | A cited answer from the firm's own documents, restricted by access. |
| 8 | Associate (Arjun Nair) | same matter | Behind an opposing-team wall: the matter is absent from lists, search and Ask (404, not 403). |
| 9 | Administrator / Risk (Clara Dufour) | Admin → Security | Walls, access report, access requests. |
| 10 | Administrator | Admin → Governance | Audit trail with integrity check; retention, legal hold, disposal with two people. |
| 11 | Administrator | New matter | Intake → conflict check → Pending → Open, from a template with its folders. |

What is **not** shown, and what to say about it: Outlook / Office add-ins and mailbox sync need the firm's Microsoft tenant (plan 23 pile 2); the filing address and `.eml`/`.msg` upload cover email in the meantime. Co-authoring is not built; check-out is the concurrency model.

## 4. Decisions and reasons

| # | Decision | Reason |
|---|---|---|
| D1 | Keep the existing design language (Wine / Ink / Paper, DM Serif Display + Manrope, hairline borders). No font or colour change. | It already reads as a legal product and is consistent. Changing it now is risk without a visible gain; the problems are layout and flow. |
| D2 | Document page: two bars. The **identity bar** holds the title, number, version, matter and the actions (Download, Check out / New version, Share, then a quieter group). The **reader bar** holds page navigation, find, and Pages/Text. | The title gets the width it needs; actions are found in one place; reading controls sit above the page they control. |
| D3 | The document panel opens on **Details** (profile), then **History** (versions and activity), then **Comments**. A link with `?panel=versions` or `?panel=comments` still opens that tab. | Matches what a DMS user expects on opening a document; comments remain one click away. |
| D4 | Matter → Documents becomes a **three-part browser**: folder tree on the left, the list in the middle (number, name, version, type, author, modified, a padlock when checked out). Selecting a folder filters the list; "All documents" shows everything. The separate workspace stays for people who want tabs. | It is the iManage / NetDocuments shape that lawyers already know, built from data we already have (folders, numbers, check-outs). One place to browse a matter instead of two. |
| D5 | A **search results page** at `/search?q=`. Enter in the top-bar box goes there; the quick-find list stays for jumping straight to a known item. Groups: documents, email, matters, clients, each with its count; the document group takes the same operators as the Documents list. | One box for everything, without inventing a new search engine: it calls the existing list endpoints under the same access rules. |
| D6 | Admin sections grouped under a left-hand menu (People and roles · Security · Governance · Configuration · Data · Integrations), and the open section kept in the address (`/admin?section=walls`). | Fourteen tabs on two lines read as clutter; groups tell a buyer what each part is for. The address makes Back and links work. |
| D7 | Demo data is made by a script (`scripts/seed_demo_story.py`) that goes through the API as the right people, so walls, numbers, audit and versions are real. It is safe to run twice. Test leftovers are moved to trash (restorable), never deleted outright. | A hand-edited database cannot be rebuilt before the next call; data made through the API proves the API. Trash keeps the step reversible on a shared database. |
| D8 | Home keeps the Ask box and gains **Recent documents** and **Recent matters** above the attention cards. | iManage's home is recent work first. The Ask box is the product's difference and stays, unchanged. |
| D9 | Hide Projects / Libraries / Templates scopes and links on the Documents page when the projects feature is off. | The MVP shows only what is switched on (rule from S1). |

## 5. Tasks

Status key: ✅ done · 🔄 in progress · ⬜ to do

| # | Task | Fixes | Status |
|---|---|---|---|
| T1 | Document page: identity bar + reader bar; Details-first panel | A1, A2 | ✅ |
| T2 | Matter Documents browser: folder tree, numbers, versions, padlock | A3 | ✅ |
| T3 | Search results page and Enter-to-search in the top bar | A6 | ✅ |
| T4 | Admin: grouped menu, section in the address | A5 | ✅ |
| T5 | Home: recent documents and matters | — | ✅ |
| T6 | Documents page: hide switched-off scopes; Updates breadcrumb | A7, A8 | ✅ |
| T7 | Demo story script: trash test leftovers, file email, versions and a check-out, follows, an opposing-team wall, a share link, a pending matter | A4 | ✅ |
| T8 | Build, browser tests (`mvp` and `app` projects), screenshots of the demo flow, demo script for the presenter | — | ✅ |

## 6. Log

| Date | Task | What happened |
|---|---|---|
| 2026-10-15 | audit | Screens captured as three people; findings A1–A8; flow and decisions D1–D9 recorded. |
| 2026-10-15 | T1 | Document page: identity bar (title, number, version, matter, type; Download, Check out, Share first; star, follow, privacy, record, archive after a divider) and a reader bar (section, pages, find, Pages/Text). Panel opens on Details; starting or picking a comment brings Comments forward. Tests that pressed "Info" now press "Details". |
| 2026-10-15 | T2 | Matter → Documents is a folder browser: tree (lazy, counts, folder in the address), crumbs, filter, rows with number.version, type, author, modified, a padlock with the holder's name when checked out, "also filed" for a second placement, a placeholder for a placement the viewer cannot open. The workspace items endpoint now returns `doc_number`, `status` and the check-out holder. |
| 2026-10-15 | T3 | `/search`: tabs All / Documents / Email / Matters / Clients / People with counts, matching passages highlighted, links to the Documents filters and to Ask. `/api/search` gains `kind=email` (subject, sender, people, words in the message; document access applies) — only when asked for, so the palette is unchanged. The palette's first row is now "See all results". |
| 2026-10-15 | T5 | Home: "Recent documents" and "Recent matters" right under the Ask box (read through access); the old "Recently opened" list lower down is gone, so nothing shows twice. |
| 2026-10-15 | T6 | Documents page: with projects off it lists matter documents only and hides the Everything/Projects/Libraries/Templates switch; it takes `?q=` from the search page. "Updates" and "Search" have proper breadcrumb names. |
| 2026-10-15 | T7 | `scripts/seed_demo_story.py`: the story in §3 made through the API as the right people. Proved on a copy of the database (`legal_memory_demo`) behind its own server, three runs, one of everything. Found on the way: Risk cannot list a team matter it is not on, so the script looks the matter up as its lead. **Not yet run on the shared database: owner's go-ahead.** |
| 2026-10-15 | T8 | New API tests: email search respects matter access and stays out of `kind=all`; the folder listing carries number, version and the check-out holder. New browser spec `mvp-demo.spec.ts` (3 tests). |
| 2026-10-15 | T8 | Full runs: MVP browser suite 37 passed; older all-features suite 103 of 105, then both failures fixed and passing (a comments test written for the old Comments-first panel; a matter-overview test that passed alone). A document with open comments now opens on Comments, otherwise on Details. Backend 1,470 passed, the 2 known failures only. |
| 2026-10-15 | finding | **Ask the Firm abstains on every question** while the Bedrock key (`AWS_BEARER_TOKEN_BEDROCK`) is rejected (401): the verifier cannot confirm any sentence, so all are removed. The writer's answer was right. With `GROUNDING_VERIFIER_MODEL` set to the Azure deployment the same question is answered (6 of 7 sentences confirmed). Owner: refresh the key, or accept the verifier on the writer's backend for the demo. |
| 2026-10-15 | open | A walled matter's address takes a few seconds to say "Matter not found", and its breadcrumb shows the internal key (`MTR-…`). Small; next pass. |
| 2026-10-15 | T4 | Admin: a grouped menu (People, Security, Governance, Configuration, Data, Integrations), a heading and one-line purpose per section, the section in the address. "Archive" is labelled "Trash", which is what it holds. |
| 2026-10-20 | decision | **Bedrock removed; Azure only.** Deleted the Bedrock client, embedder and smoke script; chat, Ask and the grounding checker all go through Azure. DeepSeek-V4-Flash writes, DeepSeek-V4-Pro checks. Embeddings stay MiniLM 384-d. |
