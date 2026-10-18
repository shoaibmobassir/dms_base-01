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

## Still open (next round)

Area 1: R3-1-09 done; R3-1-12 (not-found designs), -13 (Ask eyebrows/ISO dates), -14 (search rows), -16 (Assistant empty), -17…-20.
Area 2: R3-2-05/06 (document header controls, "Review changes" naming), -08, -10…-16, -18…-21 ("Walled" vs "Team only" needs access_mode in the API), P3s.
Area 3: R3-3-07, -08, -11 (access requests confirm), -14…-27, -32…-41.
Data for plan 28: see each findings file (generated titles, duplicates, test people on real teams, nina's address).

## Environment notes (18 Oct)

- The backend suite on the shared database is flaky when other sessions' servers hold connections ("too many clients",
  pool closed) and when Postgres is restarted by another session. On a quiet database: 10 failed = the 7 known + 3
  retrieval pool tests that pass alone (103/103). Base commit 2f967ed fails the same way under the same load.
- The dummy-firm server (:8041) needs the dummy worktree's object store and vault key (27a §5b); it was stopped twice by
  a Postgres restart from another session.
