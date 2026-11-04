# Assistant turn plan (plan 38, phase 2)

The lawyer types a question; nothing has to be set first. Before the Assistant answers, `app/chat/turn_plan.py`
decides what the turn is about and streams that as the turn's first event. Plan: `docs/plan/38_beyond_mike/04` §3.

## What is decided

| Decision | Values | From |
|---|---|---|
| scope | one matter (or one case held as several matters), a client's matters, all matters, the attached files, the workbench workspace | the lawyer's chip, the conversation's matter, matter codes/numbers, document numbers, docket numbers, case names in the question, "which matters for X", the earlier turn |
| mode | cite · reason · research · review | wording (`classify_wording`); optional small model |
| forum | legal system and court | the law or court named in the question, else the scoped matters' jurisdiction and court |
| deliverable | answer · memo · table · edits · document | wording; optional small model |
| sources | firm records, authorities, attached files, web (off until phase 4) | the above |

Every choice has a `confidence` (high / medium / low), a plain `why`, and a `source`
(`lawyer`, `conversation`, `workspace`, `text`, `docket`, `resolver`, `earlier_turn`, `matter`, `model`, `default`).

## Scope stages, in order

1. Workspace conversation (workbench): the workspace.
2. The lawyer's scope chip (`chat_sessions.plan_choices.scope`, or a matter in `chat_sessions.matter_id`).
3. Codes in the text: matter id / code / number, document number, "CODE: question" (`app.km.scope.resolve_scope`).
4. The conversation's matter. If the question names another matter, the plan keeps the conversation's matter and
   says so (`scope.note`); it never widens on its own.
5. Docket numbers (`app.km.docket.pin_docket`).
6. Files attached to this message and a question about them ("this NDA", "the attached").
7. "Which matters have we handled for X?" with a named client.
8. Case names (`_named_case`): a quoted full or short title; a short name ("the Lotus judgment"); a capitalised word
   that starts one case's title and belongs to one client. Matters with the same short title, or a base title and its
   later phases ("Chorzow Factory", "... Indemnities"), are one case and scoped together. Several different cases
   sharing the name: **ask** (`plan.ask` with the accessible candidates and "All matters I can access").
   A proper name that matches nothing the member can open: firm-wide, never a looser match, and the same message
   whether or not a hidden matter has that name.
9. Resolver (`app.km.resolver.resolve_matter`): only when the question plainly means one matter ("the case where …");
   near-tied matches of one case are scoped together; ambiguous ones are asked about.
10. The earlier turn's inferred scope, for follow-ups (medium confidence).
11. Attached files; otherwise all matters.

Every lookup applies the ethical-wall ACL in SQL: a restricted matter never resolves, is never a candidate, and its
id, code and title never appear in a plan (`tests/test_turn_plan.py` checks every walled matter in the seed).

## The lawyer's choices

Composer chips (`frontend/src/components/chat/PlanChips.tsx`, `MatterScopePicker.tsx`): Scope · Mode · Forum.
Each shows "Auto · <what was chosen>" (dashed when assumed with medium confidence) or the lawyer's choice. A changed
chip is sent with the next message (`ChatMessageCreate.plan`) and saved on the conversation (`plan_choices`,
migration `20261104c`; a matter goes to `matter_id`); it stays until set back to Auto. The planner never overrides it.
`POST /api/chat/plan` previews the plan while typing (no side effects). The older per-message `mode` field still works
for that one turn.

## In the turn

`chat_router.send_message`: plan → `turn_plan` SSE event (saved first in the assistant message's events) → search
where the plan says (`_search_planned`) → agent with `mode`, the one scoped matter (`plan.matter`, with the forum when
the question named one) and a "THIS TURN" note (`turn_note`: client or multi-matter scope, attachments only, forum,
deliverable). When `plan.ask` is set the agent does not run: the answer is the question, and the UI shows the options
(`ScopeQuestion`); picking one re-sends the question with that scope.

## Measuring it

`evals/build_turn_plan_dataset.py` → `evals/turn_plan.jsonl` (209 rows: handwritten plus questions imported from
`km_live.jsonl` and `harbour_benchmark.jsonl`) and `evals/turn_plan_holdout.jsonl` (30 rows written after tuning, run
once). `evals/turn_plan_eval.py` reports scope precision/recall, ambiguous → asks, restricted leaks, mode, forum,
latency against the gates in plan doc 04 §3.4. Labels are `reviewed: false` until a lawyer reviews them.

Settings: `TURN_PLAN_ENABLED` (default true), `TURN_PLAN_MODEL` (small model for mode/deliverable when wording is
unclear; empty = off), `TURN_PLAN_MODEL_TIMEOUT` (1.5 s).

Not yet: tool assembly from the plan (step 2.4, waits for the doc 10 §3 similarity audit), Ask the Firm using the same
planner, the small-model stage measured with a real model.
