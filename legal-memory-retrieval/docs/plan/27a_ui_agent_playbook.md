# 27a — Playbook for UI review and fix agents (round 2 onwards)

Status date: 17 October 2026. Companion to plan 27 (`27_ui_ux_flow_audit.md`), whose round 1 is done (findings F-01…F-85,
tasks T1–T11). The owner's goal: **40/40 on the ten usability heuristics, and every workflow sound**, by repeated rounds of
review → triage → fix → verify. This file is the brief every agent gets. An agent reads it whole before doing anything.

---

## 1. What "40/40" means here

A heuristic scores 4 only when the evidence below holds on **desktop (1440×900), tablet (820×1180) and phone (390×844)**,
**light and dark**, as **manager, employee and read-only**. One counter-example drops it to 3.

| # | Heuristic | 4/4 means, in this product |
|---|---|---|
| 1 | Visibility of status | Every save, upload, move, share and delete confirms in words (toast or inline). Every list says how many and what filter is on. Every page says the person's access when it is below edit. Long work (upload, Ask, review) shows progress. |
| 2 | Match with the real world | Lawyers' words only: matter, document, version, check out, file into, court date, missed. No "workspace", "explorer", "commands", "placement", "container", ids in visible copy. Dates in the firm's format; missed dates said as missed. |
| 3 | User control and freedom | Every dialog cancels with Esc and a Cancel button. Every destructive step is reversible or says it is not. Back always returns to the same list, folder, filter and scroll. Bulk selection can be cleared. |
| 4 | Consistency and standards | One browser for every place documents live; one menu vocabulary (containerActions); one button primitive per role; one dialog component; same column order and widths in every document table; same page header pattern (title, count, one primary action, ⋯). |
| 5 | Error prevention | Nothing offered that the server will refuse. Destructive actions confirm with the object's name and consequence. Forms validate inline before submit; duplicates are caught before upload. |
| 6 | Recognition over recall | Icons carry labels or tooltips; menus show shortcuts; recent items and pinned matters are one click away; filters show their current value. |
| 7 | Flexibility and efficiency | ⌘K reaches every page and action; lists sort and filter; bulk actions where people act on many; keyboard reaches everything (tree arrows, Enter opens, Esc closes). |
| 8 | Aesthetic and minimalist design | ≤ 4 visible choices per decision point before "More"; one primary action per screen; no eyebrow labels; no empty chrome (empty panes, unused rails); text ≥ 12 px; no clipped or truncated content without a tooltip. |
| 9 | Error recovery | Every error says what happened and what to do, in words, next to where it happened, without losing input. No raw HTTP codes or ids. Not-found pages offer a way on. |
| 10 | Help and documentation | Every page's subtitle says what it is for; empty states teach the first step; complex controls (search operators, access modes, retention) have one-line help in place. |

Score each round with the table in plan 27 §5 and record it in plan 27 §9 (Log). A round may not claim a 4 without naming
the screenshots that prove it.

---

## 2. Environment (every agent)

- **Checkout:** worktree `.claude/worktrees/ui-audit`, branch `ui-audit`. Never edit another worktree or the main checkout;
  other sessions work there (memory `parallel-sessions`).
- **Server:** `cd legal-memory-retrieval/frontend && npm run build`, then `scripts/ui_tour/start_audit_api.sh` (port 8040,
  real sign-in, row-level security, every feature on). Check `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8040/ui/`
  is 200. One server serves all agents; only the lead restarts it. The built UI is read from disk, so a rebuild needs no restart;
  a backend change does.
- **People:** `var/test-accounts.txt` (plan 26): `manager` (every role), `employee` (fee earner, staffed on
  `MTR-2018-00166` GMR Warora), `readonly`. Useful ids: Acme matter `MTR-2026-00901` (firm-open; the employee and manager are
  not on it), document `DOC-0BFA7A0DE1`, client `CLI-00901`, person `MEM-00007`.
- **Tools** (`scripts/ui_tour/`, Node with the frontend's Playwright and system Chrome):
  - `capture.cjs <who> <desk|tablet|phone> name=/route …` → screenshots + JSON outline under `var/ui-tour/` (set
    `TOUR_OUT=var/ui-tour/<area>` to keep an area's run apart; `THEME=dark` for dark mode).
  - `overflow.cjs <who> <vp> <route>` → anything wider than the screen.
  - `lib.cjs` exports `signIn`, `watch`, `settle`, `outline` for one-off flow scripts; put those in
    `var/ui-tour/<area>/scripts/`, never in the repo.
  - Sessions are shared (`var/ui-tour-state/`); a reused authenticator code is retried after 30 s automatically.
- **Look at screenshots** with the Read tool. A finding without a screenshot path or a file:line is not a finding.

### If nobody can sign in

The backend test suite deletes every firm-setting row with no recorded author when it finishes, which removes the two
settings the test people sign in with (round 2 lost its first ten minutes to this). Symptom: `/api/auth/config?email=
test.employee@harbourchambers.int` shows `"password_enabled":false`, and the sign-in page offers only the organization
button. Fix, from `legal-memory-retrieval/`: `.venv/bin/python scripts/ui_tour/ensure_signin.py` (changes nothing else).
Run it after every pytest run, before every tour. A review agent that finds sign-in broken reports it at once and stops;
it does not touch settings itself (the lead runs the script).

### The browser test suites (`mvp`, `app`) do not run on this branch

They make requests without a signed-in person, which the auth work refuses whenever two firms share a database (checked
on unchanged `auth-orgs`: the same failures). Until they run against a single-firm database, the regression gate is: the
backend suite (`pytest tests/`, known failures: 7 in test_firm_config / test_matter_numbers / test_records /
test_ui_contract and 3 webhook errors, all present before round 1), `npx tsc --noEmit -p .`, `npm run build`, and the
tours in `scripts/ui_tour/`. `scripts/e2e_cleanup.py` now runs in the default firm's context and removes `E2E-TMP` data.

### Data rules (shared database)

- Read-only review creates nothing. A flow that must create data (upload, project, share, folder) names everything
  **`UI-AUDIT <area> <short>`**, records every id it gets back, and removes it at the end: move documents to the trash and
  then purge with `app.ingest.purge` (`purge_upload_batches`, `purge_projects`) for ids it created only. Never touch other data.
- Never run pytest and Playwright at the same time; never run the Playwright suite while review agents are browsing.
- Never change firm settings, roles, walls, holds, retention or sign-in settings on the shared database.

---

## 3. Review protocol (review agents: read-only on the code)

1. Read this file, plan 27 §3–§6 (round 1 flows and decisions), `PRODUCT.md`, `frontend/DESIGN.md`, and
   `.claude/skills/impeccable/reference/critique.md` (heuristics, cognitive load, personas).
2. For your area (§5): capture every screen as **manager, employee and read-only**, on **desk and phone** (tablet for the
   pages marked T), and the key screens in **dark**. Then walk each listed flow by clicking, with screenshots after each step.
3. Check every screen against: the §1 table; states (loading, empty, error, read-only, restricted, archived, long text,
   many rows); keyboard (Tab order, visible focus, Esc, Enter, arrows in trees and menus); copy (§1 row 2); layout
   (overflow.cjs on phone, truncation without tooltip, alignment, spacing rhythm); the craft floor
   (`.claude/skills/impeccable/reference/craft-floor.md`).
4. Write findings to `var/ui-tour/<area>/findings.md` in this exact form, most severe first:

   ```
   ### R2-<AREA>-<nn> [P0|P1|P2|P3] <one-line problem>
   - Where: <route> as <who>, <desk|tablet|phone>, <light|dark>; screenshot <path>
   - What happens: <observed, in the person's words>
   - Why it matters: <heuristic number(s) + the person's task>
   - Code: <file:line> (the component or rule that causes it)
   - Fix: <concrete change, naming the component and the copy>
   - Check: <how the fixer proves it fixed: route + what must be seen>
   ```
5. End with a per-heuristic score for your area (0–4 with the one finding that keeps it below 4) and a list of what you
   could not test and why. Report back ≤ 600 words: counts by severity, the top five, and the path of findings.md.
   Do not edit code. Do not commit.

---

## 4. Fix protocol (the lead, or a fix agent given one task)

1. Fixes go **in sequence**, one task at a time, in the order of plan 27b (made by the lead from the findings). A fix agent
   gets one task and the files it may change; two agents never change the same file at the same time.
2. Before editing UI: read `.claude/skills/impeccable/reference/craft-floor.md`. Keep the Wine/Ink/Paper look, DM Serif
   Display titles, hairline borders (DESIGN.md; plan 24 D1). No eyebrows, no nested cards, no colour-only meaning, text ≥ 12 px.
3. Reuse before adding: `ContainerBrowser`, `containerActions` (`useContainerActions`, `DocumentMenuItems`), `useConfirm` /
   `useAskReason`, `PageHeader`, `EmptyState`, `Button`. Keep every existing `data-testid`; add new ones for new controls.
4. Permission gating uses `can(useMyAccess().data, "<permission>")` or the server's level (`my_level`, `can_edit`); the
   server must refuse anything the UI hides (add a backend test when you change a rule).
5. After each task: `npx tsc --noEmit -p .` and `npm run build` in `frontend/`; capture the affected screens again (before
   and after paths in the log); update any browser spec the change affects in the same task; run that spec alone
   (`npx playwright test e2e/<spec> --project=app`) when no review agent is browsing.
6. Log each task in plan 27 §9 (date, task, what changed, evidence paths) and tick it in plan 27b.
7. Commit on `ui-audit` per task or per small group, message `Plan 27 R<n> <task>: <what>`, ending with the Co-Authored-By
   line. Never push; never merge into other branches (the owner does).

---

## 5. Area briefs (round 2)

Each area lists its screens, flows and the round-1 findings to re-check. "T" = also capture on tablet.

**A. Shell, Home, Updates, Search, palette** — `/` (T), `/updates`, `/search?q=share purchase`, ⌘K palette, notifications
popover, user menu, keyboard-shortcuts dialog, not-found page, sign-in (all steps, wrong inputs). Flows: find a matter
from ⌘K; search → open a result → Back keeps the query; follow something → it shows in Updates. Re-check F-05, F-06, F-21,
F-22, F-67, F-70, F-81…F-85.

**B. Matters** — `/matters` (T), every matter tab as editor (`MTR-2018-00166` as employee) and as reader (Acme as
employee/readonly), new-matter dialog (open and cancel only), Open documents in tabs. Flows: filter and sort the list;
open a folder → open a document → Back returns to that folder; add documents dialog (cancel); deadlines tab: mark done
and undo on a deadline you create named `UI-AUDIT`. Re-check F-02, F-23…F-25, F-41, F-64.

**C. Documents and the document page** — `/documents` (T) in every "Lives in" scope and view, the document page as editor
and reader, History, Comments, Details, compare, check out/in on a `UI-AUDIT` upload in the employee's library, the Word
editor and the paragraph editor (open only), share link dialog (cancel). Re-check F-30, F-31, F-34…F-37, F-42.

**D. My library, Projects, Templates, the workbench** — `/library`, `/projects`, `/projects/:id`, `/templates`,
`/work/*`. Flows (data named `UI-AUDIT D`): upload two files, make a folder, move a file into it, rename, tag, filter by tag,
share a file with the manager and see it under "Shared with you" as the manager, move one to a project, add one to a
matter you can edit (employee → GMR Warora), make a copy, use a template into the library, move to trash; create a project,
add the manager as viewer, see read-only as the manager, archive and restore, delete; Open in tabs and back. Re-check
F-01, F-03, F-10…F-20, F-33, F-40, F-43.

**E. Ask the Firm and the Assistant** — `/ask`, one suggested question (expect "Answer not checked" while Bedrock is
rejected), history, `/chat` empty state, attach a document, scope picker. Do not send Assistant messages that write to
documents. Re-check F-50…F-52.

**F. Calendar, Clients, People, Settings, Admin** — `/calendar` (all views, T), `/clients`, a client, `/people`, a person,
`/settings` (every section, as all three), every Admin section as manager (look only; open dialogs and cancel). Flows:
create and delete a personal calendar event named `UI-AUDIT`; Records bulk select and clear (do not propose). Re-check
F-23, F-60…F-63.

**G. Accessibility and themes (cross-cutting)** — keyboard-only walk through one flow per area A–F; screen-reader names of
icon buttons (axe via `evals/a11y_audit.cjs` if it runs against :8040, else manual); dark mode on every page in
A–F; zoom 200 % on Home, a matter, the library; reduced motion. Re-check F-04, F-67…F-69.

## 5b. Round 3: on the dummy firm (from 18 October 2026)

Round 3 reviews run on the **dummy firm** (plan 28, `docs/plan/28_dummy_firm.md`): a realistic firm with 70 matters,
~1,800 documents, deadlines, email, libraries, projects, walls and access requests, so screens are judged with real
content instead of an empty or test-looking archive.

- **Server:** `DB=dummy scripts/ui_tour/start_audit_api.sh` → port **8041** on database `legal_memory_dummy`, firm
  `FIRM-00002`, reading the dummy worktree's object store (its files are recorded with absolute paths there). The vault
  key it needs is in `var/dummy/vault.env` (git-ignored, never printed). Sign-in settings for that firm:
  `DATABASE_URL=postgresql://legal:legal@localhost:55432/legal_memory_dummy DEFAULT_FIRM_ID=FIRM-00002 .venv/bin/python scripts/ui_tour/ensure_signin.py FIRM-00002`.
- **Tools:** the same, with `BASE=http://127.0.0.1:8041 TEST_ACCOUNTS=var/dummy/test-accounts.txt
  DUMMY_ACCOUNTS=var/dummy/dummy-firm-accounts.txt`. Sessions are kept per port (`var/ui-tour-state/8041/`).
- **People** (use first names with `capture.cjs`): `helena` partner, leads Acme Series B; `priya` associate on Acme (has the
  SPA checked out); `arjun` associate walled out of Acme (Acme must be "not found"), leads Northbridge; `sofia` and `owen`
  Risk & compliance (no matter access by role; read others' private library files under audit); `clara` and `marcus`
  firm administrators; `nina` records manager; `david` knowledge manager; `fatima` paralegal; `elena`, `isabella`,
  `noah` read-only; plus the plan-26 `manager`, `employee`, `readonly` of this firm.
- **Ids:** Acme Series B `MTR-2026-10001`, Northbridge `MTR-2026-10002`, ESOP intake (Pending) `MTR-2026-10071`, SPA
  `DOC-2B35154E90`, Helena's library file `DOC-0CA19FF343`, project `PRJ-00001` (Acme diligence room), client Acme `CLI-00002`,
  duplicate pair Meridian `CLI-00004`/`CLI-00005` (do not merge: it is the live demo). More in
  `../dummy-firm-dataset/legal-memory-retrieval/var/dummy-firm-ids.json`.
- **Data rules:** the dummy database is not shared with other people's work, but it is the demo: do not merge clients,
  decide access requests or conflict checks, release check-outs, change walls or delete anything you did not create. Name
  what you create `UI-AUDIT R3 <area>` and remove it at the end. Note test-looking **data** (titles such as
  "Deadline 1: …", "Library note 1 — helena.voss") as a separate list for plan 28, not as UI findings.

**Round 3 areas** (three agents at a time; each covers keyboard and dark mode for its own screens):

1. **Getting around and what needs me** — Home, the bell, Updates (the bell, the count beside Updates and the Updates
   page must always show the same number and the same things: check after opening the bell, after visiting Updates, and
   after marking a missed deadline done as `helena`), search, ⌘K, Ask the Firm, Assistant empty state, sign-in.
2. **Matters and documents** — matters list, every tab of Acme as `helena` (editor) and `elena` (reader), `arjun` on
   Acme (not found), the document page (check-out by someone else, versions, tracked changes, comments, share), the
   Documents list in each "Lives in" scope, Northbridge as `arjun`.
3. **Workspaces, governance and settings** — My library, Projects, a project, Templates, the workbench; Risk's view of
   others' private library files as `sofia` (the list marks them, the document says why and that it is recorded, nothing
   can be copied, shown elsewhere or tagged); Calendar, Clients (conflict queue, duplicate pair), People, Settings, Admin
   as `clara` and `sofia` (walls, requests, records as `nina`).

Findings use ids `R3-<1|2|3>-<nn>`; files `var/ui-tour/r3-<n>/findings.md`.

**Round 4 (19 October, re-score):** same areas and people, after the round-3 fixes (27c) and the plan-28 data polish
(human titles, test accounts on no matter team, Elena reads Acme by grant, SPA has real tracked changes and a Word
comment). Start the server with `scripts/ui_tour/run_dummy_api.sh` (foreground; run it as a background task). Review
agents cannot write report files: they return findings in their final reply and the lead saves them to
`var/ui-tour/r4-<n>/findings.md`. Ids `R4-<1|2|3>-<nn>`. First verify each 27c item for the area is fixed (say which
are not), then look for anything new.

---

## 6. Round log

| Round | Date | Reviews | Findings | Fixed | Score |
|---|---|---|---|---|---|
| 1 | 2026-10-17 | plan 27 (dual assessment + walkthrough) | F-01…F-85 | T1–T11 (see plan 27 §7) | 23/40 before fixes |
| 2 | 2026-10-17 | areas A–G per §5 | → plan 27b | → plan 27b | → plan 27 §9 |
| 3 | 2026-10-18 | areas 1–3 per §5b, on the dummy firm | → plan 27c | → plan 27c | → plan 27 §9 |
