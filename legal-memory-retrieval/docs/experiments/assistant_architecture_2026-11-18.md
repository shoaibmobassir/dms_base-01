# Assistant architecture — first decision record (plan 40), 2026-11-18

Lawyers rated the Assistant poor on drafting, editing, workflows, document update, version matching/management,
tracking and observability. Four of the nine benchmark suites are built and run; every decision below held on
holdout seeds the design never saw. Harness: `evals/p40/`. Results: `evals/p40/results/`.

## What was wrong (measured, not assumed)

| Complaint | Root cause found | Evidence |
|---|---|---|
| Version matching | A file is recognised only if it still carries the check-out properties or is byte-identical. Re-saves, email round trips, counterparty markups, PDFs, renamed files: all "new document". | S1: today 50% |
| Tracking / redlines | A tab after the clause number ("4.1⇥…") makes every numbered clause "complex" → a one-word change strikes the whole paragraph and retypes it, losing formatting and writing the tab as a character. Revision ids restart at 9001 on every save → duplicates in any file the Assistant edited before. Table cells cannot be edited at all. | S3: word-level 52%, 25× redline noise, 0/10 valid stacked edits, 0% table cells |
| Editing | The engine misses occurrences of plain renames and guesses on ambiguous clause numbers; every edit costs 2–3 model calls. | S4: 86% exact, 6 unintended (fresh holdout) |
| Workflows / skills | Nothing selects a procedure automatically; three procedures exist twice. | S6: 15.6% |

## Recommended architecture (winners per layer)

```
request ─┬─ turn plan (scope, matter, deliverable)          ┐ run in parallel
         └─ skill router: Pro over the skill index          ┘ (~2 s, hidden)
                │  chosen skill shown as a removable chip; body loaded only when chosen
                ▼
        agent loop (tools)
                │
   edit ────────┼── E3b: one small call → structured edit → code executes exactly
                │        (rename / replace-all with derived short names / in-clause / delete / insert);
                │        ambiguous clause number → ask; judgement edits → plan/verify engine (E0)
                ▼
   tracked .docx ── T1 writer: word-level redlines through tabs/breaks, real w:tab, ids above existing
                ▼
   file comes back ── V6: identity props → exact hash → text hash (tracked changes rejected/accepted)
                      → IDF shingles + "own text kept" → auto-attach | ask the lawyer | new document
```

| Layer | Today | Chosen | Holdout result |
|---|---|---|---|
| Version identification | props + SHA | V6 banded cascade | 50% → 100% final, 0 wrong auto-attach, 8% asked |
| Redline writer | T0 | T1 | word-level 52% → 100%, noise 25× → 1×, stacked ids 0 → 100% |
| Skill selection | none | Pro router over descriptions | 15.6% → 95.6%, 0 wrong skills |
| Editing (exact-gold kinds) | E0 engine | E3b deterministic-first + E0 fallback | 86% → 97% exact, p50 6.3 → 2.7 s, tokens ÷4 |

Rejected: one-call whole-document editing (54%, unintended changes in 14/35 tasks); lexical or embedding-only skill
selection (58–64%, 6–9 wrong skills); embedding shortlist before the router (drops the right skill).

## Not yet measured (next experiments, plan 40 §5)

X2b table-cell paragraph ids · X5b judgement edits (Pro-judged) · X6 Flash vs Pro per edit kind · X7 three-way merge ·
X8 workflows (one loop vs DAG vs per-rule workers) · X9 drafting from templates · X10 live end-to-end through the API
on a private DB · X11 observability (per-turn trace completeness) · X12 final holdout of the combined architecture.

## Caveats

- Corpus: generated matter packs (`scripts/legal_packs.py`), realistic in structure, not real client files.
- S4 kinds have code-computed gold, which suits a deterministic-first design; semantic edits are still open.
- Model quota (125k TPM on Flash) dominates p95 under parallel load in every arm.
- Clean-room: requirements came from public product material (Harvey blog, Legora, LQ.AI and Deep Agents READMEs);
  no third-party code was read or used; Mike was not opened.
