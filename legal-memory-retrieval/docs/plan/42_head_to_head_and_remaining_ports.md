# Plan 42 — Assistant vs Codex vs Claude Code (vs Cursor), and the remaining ports (2026-11-21/22)

Follows plan 41. Owner: port what is not done (version matching, skill router), review and merge the related work,
and compare the Assistant with Codex, Claude Code and Cursor on the same benchmark; the competitors are the bar.

## 1. Benchmark and arms

Codex's e2e384 holdout (matters 16–23, 127 scored cases; 3 authority cases excluded by Codex).

| Arm | How it answered |
|---|---|
| Assistant | the installed product through the API (Codex's `evals/e2e400/product.py`), private DB `quality_e2e400_p41`, fresh document copies (cohort 8); composer, capacity scheduler, workflow fixes, T1, E3b, V6; skill router off |
| Codex | Codex's own recorded reference answers (`evals/p40/data/e2e384_codex/codex_reference.jsonl`) |
| Claude Code | `claude -p` with Opus 5.5, headless, in an empty directory with every tool disabled; same documents, skill, request and output format as the Assistant's writer gets (`evals/p40/agent_cli_arm.py`) |
| Cursor | not run: `cursor-agent` needs `cursor-agent login` (the account has no models until signed in) |

Scoring (`evals/p40/head_to_head.py`):
1. the frozen key (`e2e384.py::score`) with the live adjustment applied to every arm alike;
2. a blind judge in DeepSeek's family (DeepSeek-V4-Pro, the Assistant's own family);
3. a blind judge in Anthropic's family (Claude Opus 5.5, Claude Code's own family).

Each judge sees the whole matter record with real ids, the request, the key, and the answers shuffled under letters.

## 2. Result (holdout, final build)

| Holdout, 127 cases | Key pass | DeepSeek judge /10 | pass (≥8, no critical) | Claude judge /10 | pass | critical (D / C) |
|---|---:|---:|---:|---:|---:|---|
| **Assistant (live)** | **96.9%** | **9.58** | **125** | 9.17 | 112 | 0 / 4 |
| Codex | 95.3% | 9.54 | 121 | **9.47** | 118 | 0 / 2 |
| Claude Code (Opus 5.5) | 92.9% | 9.54 | 121 | 9.42 | **125** | 1 / 1 |

The Assistant leads on the key and under the DeepSeek judge, and trails under the Claude judge by 0.3. All four
Claude-judge criticals are drafts that add terms (a payer/payee, mutual duties, an extra trigger or notice step); the
largest per-family gap is precedent drafts (−3.6 vs the best competitor), then authority (−2.1) and fresh notices (−1.4).
Turn time: Assistant p50 ~5 s through the API.

## 3. What changed on the way (each checked on dev+val before the holdout re-run)

| Change | Why (judge evidence) | Dev+val A/B |
|---|---|---|
| Edits shown as labelled Before/After blocks naming the document (were dropped when edit cards existed) | empty "Revision" headings, bare sentences | judge +0.38 (D) / +0.39 (C), criticals 18→16 / 18→12 |
| Draft intents give only the draft; edit cards only for edit/review | precedent drafts proposed unrequested edits to the executed agreement | superseded figures in drafts 7→0 |
| Period and trigger kept as one brief element ("69 hours from joint authorization") | garbled release clause | — |
| Research: pinpoint exactly as the source gives it; quote only copied words; say when a position is not in the record | "p. 1" pinpoints, quoted summaries | authority 11/14→13/14 (key) |
| Single-page "[Page 1]" markers removed from the composer's copy | "[Page 1]" cited as a pinpoint | — |
| Chronology/handoff: undated stays undated; triggers in the document's words | invented dates and senders | — |
| Ask the Firm rule 9: name documents by title; cite the matter record only for what no document states | answers named documents by id; [1] opened the matter | — |
| Judge input: whole matter record, ordered citation cards, harness-appended edit text removed, review-copy title explained | v1 judges saw only the case packet: live answers' real ids and matter facts looked invented | Assistant 8.51→9.58 (D), 8.00→9.17 (C) with the same answers' failure modes fixed |

Rejected:
- **Skill router on by default.** On the holdout it scored 94.5% against 96.9% off, with invented figures 0→4 (auto-chosen procedures add content). Code, chip and switch are shipped; the router is off by default (`SKILL_ROUTER_ENABLED`).
- **Runtime check for added duties and roles in drafts.** Dev+val judge +0.21 (C) / −0.17 (D), key −1; within noise.

## 4. Ports completed

- **V6 version matching** (`app/documents/version_match.py`, `upload_batch._match_returning_file`, `POST /api/uploads/batches/{id}/files/version-of`, migration `20261121a_upload_version_match.sql`, upload results UI).
  - S1 fresh seeds 2001–2003: product 100% final, 0 false matches, 5/60 asked (plan-40 V6: 100%, 0, 4).
  - Live HTTP: a re-saved copy → "same text"; a light edit → added as v2; a 72%-kept rework → suggested, and confirming it made v3 and withdrew the separate copy; an unrelated file → new.
- **Skill router** (`app/playbooks/router.py`; the chat turn runs it in parallel with planning; `playbook_used.auto`; a chip with "Don't choose playbooks automatically" stored per browser). Off by default (see §3).
- **Earlier in plan 41:** composer, capacity, workflow, T1, E3b.

## 5. Caveats

- The holdout has now guided several rounds of fixes (each validated on dev+val first). It is no longer a clean test; a fresh sealed set (lawyer-authored, X18) is needed for a release claim.
- The judges are LLMs in the two families most likely to favour one arm; they disagree by up to 0.4 per arm.
- Claude Code and Codex answered from the case packet; the Assistant answered through the product with the whole matter. The judge input was made fair (whole record, real ids), but the inputs differ by design.
- Cursor is missing until the CLI is signed in.
- Regression: chat/agent/workflow/edit/docx/llm/answer tests fail identically on the pre-port commit (golden-DB fixtures; one retrieval timing test fails on both commits on the loaded private DB).

## 6. Log

- 2026-11-21 — Claude Code arm (Opus 5.5, $6.83 for 128 cases). Judges v1: Assistant last (8.51 D / 8.00 C); diagnosis: judge input mismatch + edit display + Ask citation cards.
- 2026-11-21 — V6 wired into uploads and tested live; skill router built; composer fixes; dev+val A/B (before 13d59b9e vs after).
- 2026-11-22 — Final holdout runs: router on 94.5% / off 96.9% → router off. Judges v4 on the final build (table §2).
- Next: sign in Cursor (`cursor-agent login`) and run `python -m evals.p40.agent_cli_arm --agent cursor`; close the
  draft-addition gap (precedent drafts) with a design that wins on dev+val; X18 lawyer review on a sealed set.
