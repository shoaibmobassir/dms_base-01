# Plan 43: the draft gap and the Prompts, Skills & Workflows Library (2026-11-22/23)

Follows plan 42 (PR #41, merged into `mvp-v1` as bc74fe29). Owner's brief: close the draft gap against Codex and Claude
Code, build the UI/UX for reusable prompts, skills and workflows (the "Legora / Harvey" specification), and test it.

## 1. Draft gap: experiments (dev+val first, then holdout)

Live replay through the API on fresh document copies (cohorts). Both judges are blind, and each sees the whole matter
record.

| Round | Change | Dev+val (families) | Key | DeepSeek judge | Claude judge |
|---|---|---|---|---|---|
| A1 | Precedent anchor: code finds the executed sentence; the draft is that sentence with the change; repair if a clause draft adds wording the request and the precedent lack | precedent, fresh clause, fresh notice (48) | 44 → 43 | 8.94 → 8.96, crit 3 → 1 | 8.40 → 8.69, crit 6 → 3 |
| A2 | A1 + parties named in the provision + retry dropped Azure connections (4/48 turns fell back to the agent loop) | same (48) | 44 → **48** | 9.27 → **9.56**, crit 3 → 0 | 8.35 → **9.56**, crit 6 → 0 |
| B | Writing contracts v2: letters use the record's own verbs ("sent", never "dated"), no citations inside a draft, sign-off; precedent drafts get a heading, both parties in the sentence and the executed clause cited (never the superseded draft); chronologies keep "not decided" in the order's row and set request against decision | + litigation (64) | 64 → 64 | 9.56 → **9.70** | 8.81 → **9.69** |

The dropped-connection retry lives in the Azure client (`httpx.TransportError`, backoff, never on timeouts) and covers
every caller.

Rejected or fixed on the way:
- **B's first wording** made letters drop the invoice amount (fresh notices 16 → 9 of 16). Reworded to "identify a
  record by every detail the records give, including its number and amount", which brought it back to 16/16.
- **Scorer artefact.** Live-adjusted scoring only knew document IDs for cohorts 0–9. Widened to 30 cohorts; this
  applies to every arm.

## 2. Head-to-head on Codex's holdout (127 cases), final build (v6, cohort 20)

| Arm | Key pass | DeepSeek judge /10 | pass | Claude judge /10 | pass | critical (D / C) |
|---|---:|---:|---:|---:|---:|---|
| **Assistant (live)** | **96.9%** | **9.72** | **126** | 9.31 | 116 | 0 / 3 |
| Codex | 95.3% | 9.63 | 121 | **9.51** | 120 | 0 / 1 |
| Claude Code (Opus 5.5) | 92.9% | 9.60 | 122 | 9.33 | **123** | 0 / 2 |

Plan 42 for comparison: Assistant 9.58 (D) / 9.17 (C), with 4 Claude-judge criticals, all drafts adding terms. All four
are gone. The three that remain:
- two chronologies that name an invoice's sender when the ledger does not;
- one contract review whose turn timed out and fell back to the agent loop.

**Caveat.** The holdout has guided rounds A and B (each validated on dev+val first). It is no longer a clean test.
A release claim needs a fresh sealed set reviewed by lawyers (X18).

## 3. The Library (spec: Precentis Prompts, Skills & Workflows Library)

One page, `/skills` ("Prompts & skills" in the sidebar, the command palette and the breadcrumb). All three kinds live
in the existing `playbooks` table, so sharing, firm publishing, lawyer review and versions work the same for each.

| Spec item | Built |
|---|---|
| Unified Library with tabs All / Prompts / Skills / Workflows / My library / Shared with me / Firm library | `GET /api/playbooks/library`, with search plus practice area, jurisdiction and creator filters; sort by approved-and-favourites first, recently used, most used or name (never popularity alone by default) |
| Prompts with dynamic input fields | kind `prompt`; `{{field}}` filled from its questions (text, choice, documents); preview and edit before sending; "Open in Assistant" |
| Create with AI / Improve | `POST /assist/draft` and `/assist/improve`: proposals only, never saved silently; the improve view lists what changed, with "Use the improved version" or "Keep mine" |
| Run from the assistant | prompts in the composer's "/" list open their form and fill the box; skills come from the Library via `?skill=` |
| Save conversation as prompt | "Save as prompt" in the chat header → the create dialog drafts from the conversation (the conversation is unchanged) |
| Skills: when to use, instructions, supporting documents, inputs, positions | `when_to_use` column; supporting documents respect each reader's access |
| Create a skill from approved documents | patterns with the quotations they rest on, each checked word for word by code; the lawyer ticks which become rules |
| Test before sharing | "Try it" runs the Assistant's writer, contract and checks on an example and shows the output, documents read and checks |
| Versions: history, compare, restore | `GET /{id}/compare?a=&b=`, `POST /{id}/versions/{v}/restore` (restoring makes a new version) |
| Personal / team / firm, approval, archive | existing shares, publishing (`km.publish`), lawyer review (not by the person who saved that version) and archive |
| Workflows: describe in words or build step by step | kind `workflow`, steps search / analyze / skill / draft / review / output; editor with reorder |
| Run, see steps, review checkpoints, rerun failed steps | `POST /api/workflows/run` accepts Library ids; a review step stops the run (`waiting`); `POST /runs/{id}/continue` approves (with a note) or retries from the failed step; finished steps are kept; a workflow edited after a run started is never switched silently (409) |
| Workflows reuse saved skills | a skill step reads the skill with the runner's own access; a skill they cannot open stops the run |
| Usage traceability | `playbook_uses` (version, surface); runs record `playbook_version` |
| Starter content | shipped prompts: contract summary, legal research memo, case law analysis, find similar matters; shipped workflow: contract review |

Safety:
- Documents and conversations reach the model as fenced data (spotlighting), never as instructions.
- Workflow text is never run as template code: only declared `{{inputs}}` are filled and the rest stays literal (sandboxed Jinja).
- Prompts and workflows are kept out of the Assistant's playbook list.

Not built yet: team-scoped publishing (shares go to people and teams; no "team library" tab), combining several skills in
one answer with conflict rules, export/import, a drag-and-drop canvas, conditional branches, quality analytics.

## 4. Fixes found while testing

- **Catalog sync** never restored a shipped playbook that was archived while its content was unchanged (this happened
  when processes ran under different default firms). It now restores it.
- **Sign-in config.** `GET /api/auth/config` decrypted the firm's OIDC secret only to report whether one exists, so an
  unreadable secret returned a 500 and the whole UI failed to load. It now checks existence only (`oidc.has_config`).
- **Writer failures.** Library AI calls that time out now return 503 "The writer is busy" instead of a 500.

## 5. Tests

- `tests/test_library.py` (6) passes, along with the composer, capacity and router suites (25 in all).
- Playbook suites on the private DB: 4 failures, against 5 on the pre-change commit with the same DB. These come from
  the DB's state; nothing regressed.
- **Live HTTP (private DB):**
  - **Library:** listing and tabs, AI drafting of a prompt and a workflow, create, improve, compare and restore.
  - **Try it:** runs on a document; an unknown document returns 404.
  - **Usage:** recency.
  - **Sharing:** a colleague sees nothing (404), can use it after it is shared, and cannot edit with view access (403).
  - **Review:** self-review is refused (409).
  - **Workflow run:** waiting → approved → completed; a second approve returns 409.
- **Browser (Chrome, headless), each step passing:**
  - the library, tabs, search, detail sheet and versions;
  - prompt form → Assistant with the request filled in;
  - prompts in "/";
  - create dialog and editor;
  - workflow run dialog;
  - no horizontal scroll at 390 px.
- Frontend `tsc` passes.

## 6. To deploy

- Apply migration `20261122a_library.sql` (also widens the `workflow_runs.status` check) to the target DB only.
- Switches: `CHAT_COMPOSER_PRECEDENT_ANCHOR` and `CHAT_COMPOSER_CONTRACTS_V2` (both on by default).

## 7. Log

- 2026-11-22: PR #41 merged. Draft A/B rounds A1, A2 and B (§1). Library backend and UI. Holdout v5, then v6.
- 2026-11-23: UI walk-through, sign-in config fix, final judges.
- Next:
  - check the inferred sender in chronologies on dev+val;
  - the Cursor arm (needs `cursor-agent login`);
  - X18 sealed lawyer set;
  - team library tab and skill combinations.
