# 27c — Round 3 (dummy firm): findings and what was fixed

Status date: 18 October 2026. Reviews on the dummy firm (plan 28) at :8041, per 27a §5b. Findings files:
`var/ui-tour/r3-1/findings.md` (area 1, 21 findings), `r3-2` (32), `r3-3` (41). Scores before the round-3 fixes:
area 1 **27/40**, area 2 **24/40**, area 3 **25/40** (round 2 was 22–26). No P0. Not re-scored after the fixes below.

## Fixed in round 3 (all 14 P1s, plus these P2/P3s)

| Id | What changed |
|---|---|
| owner Q4 | Risk keeps read access to private library files; My library, workbench, share dialog, Documents rows, document page and places panel say so; oversight reads cannot copy, link, tag or comment (server refuses comments); one audit entry per look instead of 6–7 |
| bell/Updates | One server list for bell, sidebar count and Updates; comments are news; any change refreshes; admin links use ?section=; bell shows the same number; rows are menu items (arrow keys) |
| R3-1-01/02/05 | Updates lists every missed date; bell shows 3 + "See all N"; missed dates wait only on people who can mark them done; Home shows "Missed (N)" with See all; calendar ?missed=1 view |
| R3-1-03 | Ask no longer shows the unchecked draft: progress steps until checked |
| R3-1-04/15 | ⌘K: Enter takes the first row shown; synonyms (deadline → Calendar…) |
| R3-1-06/07/08 | Home names matters by title, tooltips on cut titles, phone Home puts what needs you first |
| R3-1-10/11/21 | Sign-in: any email (ø), error by the field with focus, password button primary once typed, developer key folded |
| R3-2-01 | Someone else's check-out: Edit shown locked with who/until; no Restore/Mark official/Rename/Move/Trash (server: can_edit_now) |
| R3-2-02 | Pending or closed-read-only matter: no Add documents / New / drop (server: filing_block) |
| R3-2-03 | Overview and Access list current team only; "N former members" |
| R3-2-04 | Phone folder list: names get the width, date under the title |
| R3-2-07/09 | Matters search kept in the URL (Back keeps it); "· missed" in words |
| R3-2-17 | Matter header one row on desk (Follow/Pin icons) and phone (Ask in bottom bar) |
| R3-3-02 | Conflict queue: who asked and when, labelled reason, "No conflict"/Waive/Conflict confirm by name, reason required, error by the item |
| R3-3-03 | Read-only: no New event/court date (server refuses personal events too; test) |
| R3-3-04/05 | Project breadcrumb uses the project's name; explorer titles keep a minimum width |
| R3-3-09/10/13 | see Q4; "Libraries" label; places panel names "X's library · shared with you" |
| R3-3-12/28/29/30/31 | "workspace/explorer/access scope" wording replaced; Trash empty; no caps captions; no eyebrow |
| R2 leftovers | new-matter dialog (essentials + More details, sticky footer, tick-list team), real status instead of red "Restricted", tab arrow keys, timeline/team dates, touch targets on coarse pointers, landmarks/labels/h2/reduced motion/boot error, document header two rows |

## Fixed on 19 October (second pass)

| Id | What changed |
|---|---|
| R3-2-05/06/15/16 | Document page: check-out is a sentence under the title (yours or someone else's, Release beside it); Compare versions in More; details panel says "This version, being worked on · author · date · pages", no "Original file Stored"/"revision v7.0"/duplicate matter; places named by matter title on two lines; version rows show "What changed" and a ⋯ menu (restore, official, lock, delete) |
| R3-2-08 | Access-needed page: no eyebrow, "You asked for read access on …", Withdraw (new server endpoint + test), way back to matters |
| R3-2-10/11/12/13/14/18/20/21 | Folder lists say "Class"; Documents shows the matter filter and "Add to a matter" only for matters (library/projects/templates get their own action; hidden filter ignored); saved-search remove has Undo; ending a team member asks first, team table scrolls on a phone; Add documents files into the open folder and names it; tablet matters list hides Lead/Opened below lg; phone opens documents as text; "Team only" vs "Named people only" from the real access mode |
| R3-2-22…31 | One not-found design everywhere; read-only reader line; closed banner full stop; note toasts; Esc clears matters selection; Related empty state teaches; People headers sentence case; panel tabs are tabs with arrow keys; Deadlines say missed once, "Done" not "Resolved" |
| R3-1-12…20 | Not-found unified; Ask: no eyebrows, "Searched in" matter names, "In short"; search rows plain, phone tabs scroll; Assistant: four starters, UK spelling, no Sources 0, no New on a new conversation; pinned matters under Work; no keyboard hints on touch; short palette placeholder; Mark done has Undo |
| R3-3-07/08/11/16/17/19/20/21/22/23/24/25/26/27/32/33/35/36/37/38/40/41 | "Open matters you can see"; workbench for a matter you can't open shows the access page; access requests confirm by name with words and date; calendar names matters; Settings dates formatted, index at the top, low recovery-code warning; audit actions in words; merge Cancel; Organization fields labelled, no firm id; walls tables fit a phone; roles read as words with a Change step; service accounts left out of People, attendees searchable; numbers in sans; read-only library copy; upload toast names the file; one New project button; Admin no-access page leads to Settings; Left in the tree goes to the folder; no server setting names; no caps badge |

## Still open

- R3-3-14 (owner row shows it is shared: needs a share count in the workspace list API), R3-3-15 is done (shared first).
- The full round-3 re-score (three reviewers again on the dummy firm) has not been run after these fixes.
- Data for plan 28 (unchanged): generated titles ("Deadline N", "Working notes — helena.voss"), duplicates, test people on real teams.

## Environment notes (18 Oct)

- 19 Oct, quiet database: exactly the 7 known failures + 3 webhook errors (1544 passed). The suite on the shared database is flaky when other sessions' servers hold connections ("too many clients",
  pool closed) and when Postgres is restarted by another session. On a quiet database: 10 failed = the 7 known + 3
  retrieval pool tests that pass alone (103/103). Base commit 2f967ed fails the same way under the same load.
- The dummy-firm server (:8041) needs the dummy worktree's object store and vault key (27a §5b); it was stopped twice by
  a Postgres restart from another session.
