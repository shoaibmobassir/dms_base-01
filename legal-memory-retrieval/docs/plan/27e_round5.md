# 27e — Round 5: one matter number, and sign-in for both firms

Date: 20 October 2026. Branch `plan-27-round5`, cut from `ui-audit` (`ffa39b6`) with the uncommitted follow-up that 27d describes. Method: `27a_ui_agent_playbook.md`. Still open after this round is the list at the end of `27d_round4.md`.

## Decision (owner's, taken)

A matter is shown as its firm number (`00001-0001`) on lists, search, Ask, the calendar, pickers, toasts, breadcrumbs and the command palette. The external reference (`Ref …`) is only on the matter's own page, and only from the `sm` breakpoint up.

## What this round changes

1. Firm number everywhere a person reads a matter's identifier. `firmNumber()` in `frontend/src/lib/matterRef.ts` is the fallback when a row has no number yet.
2. An empty ⌘K lists pinned matters, then recent ones, each with the firm number.
3. The matter header on a phone is one row: smaller title, actions beside it, reference / practice / read-only sentence hidden until a wider screen.
4. Calendar list is the address with no `view`; week and month are `?view=week` and `?view=month`.
5. Audit rows use a sentence ("Opened a document"). The stored code stays in the tooltip.
6. Dummy-firm seed and `polish_existing_clone` (also `--polish-only`): deadline titles are the legal event; each working-note file keeps its own topic; facts, holds, outcomes and conflict notes lose "dummy firm" and "debug"; precedents have names; contacts use `@clients.harbourchambers.int`.

## Sign-in (two firms, two databases)

| | Firm 1 | Firm 2 |
|---|---|---|
| Database | `legal_memory` | `legal_memory_dummy` |
| Firm | `FIRM-00001` Harbour International Chambers | `FIRM-00002` Harbour International Chambers |
| Password | `brief-docket-clause-8192` | `harbour-ledger-brief-4821` |
| People | `test.manager@`, `test.employee@`, `test.readonly@` `harbourchambers.int` | same three addresses, plus the roster in `var/dummy-firm-accounts.txt` |
| Secrets | `var/test-accounts.txt` on this worktree | `var/test-accounts.txt` and `var/dummy-firm-accounts.txt` on the dummy-firm worktree |
| API | audit server, default port 8040 (`scripts/ui_tour/start_audit_api.sh`) | port 8041 (`DB=dummy` or `run_dummy_api.sh`) |

`FIRM-00001` on the clone is an empty "Default firm" from migrations. Harbour's dummy data lives on `FIRM-00002`. After pytest, restore password sign-in with `scripts/ui_tour/ensure_signin.py` (pass the firm id). It only writes `auth.password_enabled` and `auth.require_mfa`.

Checked 20 October 2026: firm 2's three test people sign in on `:8041` (manager `MEM-00027`, employee `MEM-00028`, read-only `MEM-00029`). Firm 1's stored password no longer matched `var/test-accounts.txt`; the three hashes were set back to that passphrase (authenticators unchanged) and sign-in completed for `MEM-00017`, `MEM-00018` and `MEM-00019`.

## Left for the next round

Unchanged from 27d: search counts versus the page size, tooltips on cut search titles, a privileged read and a view writing two audit rows, the long matter title's menu wrapping on a desk, calendar "Mine" / week-month on a phone / locale time inputs, folder arrow keys, empty tag matches, mailboxes in the Settings index, the sign-in sessions list.
