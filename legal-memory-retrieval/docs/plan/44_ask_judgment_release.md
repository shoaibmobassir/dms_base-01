# Plan 44: ship the Ask judgment path for the weekend demo

Branch `release/2026-11-27-ask-judgment`, cut from the deployed line `precentis/mvp-v1` (3d18140d). Status log at the bottom.

## Why a new branch

The deployed line had no judgment path at all: no `decisions.py`, no `decision_quotes.py`, no Ask flags. Everything measured in the 23–26 November benchmark rounds lived on `experiment/ask-the-firm`, which is missing 11 commits that are live. `deploy/release.sh` rsyncs the checked-out tree with `--delete`, so shipping from the experiment worktree could overwrite live changes. This branch is the only one `release.sh` may run from.

## What ships

1. The nine experiment-only commits, merged (one conflict in `answer.py` and one in `keyword.py`, both resolved by keeping both sides).
2. The uncommitted Ask work from the eval worktree (closing-passage pin, widened disposition wording, model passage selection behind `ASK_PASSAGE_SELECT_ENABLED`, executed-field lookup).
3. Migration `20261122a_ask_opinion_roles.sql`: adds opinion-role columns to `chunks`. Judgments already in a firm's library must be re-chunked before the role labels exist. Without labels the guarded path falls back to the legacy deciding-passage search.

Every new behavior is behind a flag that defaults to off: `ASK_DECIDING_PASSAGES_ENABLED`, `ASK_DOCUMENT_NAVIGATION_ENABLED`, `ASK_PASSAGE_SELECT_ENABLED`. Shipping the code changes nothing a user sees until a flag is set in the server environment.

## Gates before any flag is turned on in production

| # | Gate | Pass |
| --- | --- | --- |
| G1 | Unit tests for Ask, panel, answers and exact lookup | all pass |
| G2 | Full suite on a private database clone, never the frozen bench DB | no new failures against the deployed line |
| G3 | Browser run of Ask over all 90 judgment questions | highlighted text is a verbatim quote on the cited page for every answer; no answer highlights another opinion's text; panel lists only cited documents |
| G4 | Other frozen sets through the same path: Harbour, Aster, purpose, absence, access | Aster ≥179/181, access 41/41 with 0 exposures, absence ≥9/10, purpose ≥39/40, Harbour top five ≥303/322 |
| G5 | Off-gold highlights adjudicated by hand | each is either a label gap or fixed; none is a wrong-opinion or wrong-case highlight |
| G6 | Production smoke after deploy with flags still off | `release.sh` e2e check passes (20/20 on 11 Nov) |
| G7 | Flags on in production, then the demo script run end to end | no withheld or wrong answer on the demo questions |

## Rollback

Flags: unset them and restart the api (seconds). Code: redeploy the previous revision `3d18140d` with `release.sh` from the deployed-line checkout. The migration only adds columns, so it needs no rollback.

## Not in this release

- The OpenRouter key is not added to production. Cohere Rerank 5 Pro returns 402 (the account has no credits). The free Nemotron reranker would send firm passages to a free third-party service, which this product does not do with client documents.
- The Kimi blind judge and the eval harness stay evaluation tooling.
- The quote-backed claim writer (`evals/ask_opinion_claims.py`, 73/90 against 55/90 for the current path) is still an eval variant. Porting it into `app/` is the next item, behind its own flag, and only if G3–G5 show the current path is not enough for the demo.

## Log

- 27 Nov: branch cut, merge `85fdd82e`, uncommitted work applied, G1 passed (36 passed, 8 skipped).
