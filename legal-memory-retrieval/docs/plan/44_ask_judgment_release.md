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
- 27 Nov, local gates on private clone `ask_release_e2e` (migrations applied cleanly; role labels kept):
  - G3 browser run (`frontend/playwright.release.config.ts`, scorer `evals/ask_release_check.py`): all 90 questions complete; 0 hard failures. Every cited quote is verbatim on its cited page, the preview panel highlights the cited quote, only cited documents are listed, the opinion voice matches the question, and no answer cites a document that is not the labeled case. 88 verified excerpts, 2 withheld ("No verified answer").
  - Found and fixed: asked about a case the library does not hold, Ask showed an excerpt from a different case (5 of 90 questions across the two firms, e.g. a Kruk question answered from *Lozada*). Fix in `decision_quotes.py`: each option names its case, a separate model check asks whether the question names a case and whether this is it, and a deterministic backstop requires a title word in the question. Result: 0 of 90 (`evals/ask_absent_case_check.py`). The title-word guard blocks none of the 90 legitimate pairs.
  - Open, hand-read of the 24 cited-off-label pages: 1 wrong passage shown as verified (JH-13-2, p.147 instead of p.162) and 6 excerpts that stop mid-sentence at a chunk boundary (KR-01, KR-05, JH-14-2, JH-15-2, JH-13-3, SK-04). Next fix: finish the sentence from the neighbouring chunk, and prefer whole sentences.
  - Local only, not a defect: `/api/approvals/count` returns 503 because the local server connects as the database owner and the agent routes refuse that; production uses the restricted login.
  - Not yet run: G2 full suite, G4 (Harbour, Aster, purpose, absence, access), Vinvere rehearsal (needs a read-only test login and a flags-off deploy approval).
- 27 Nov, hosted reranker (Azure `Cohere-rerank-v5-pro` on resource `precentis-ai`, deployed by the owner): `app/retrieval/reranker.py` `_predict()` tries it first (`RERANK_PROVIDERS=azure_cohere,local`) and falls back to the local MiniLM cross-encoder on any error, timeout, bad reply, mixed queries, a missing Azure key, or an open breaker. The same Azure key and resource as the answer model, so the data stays in the firm's tenancy and there is no new secret. Breaker: opens after 2 failures in a row, 60 s cool-down, then one probe request; a failed probe reopens it at once. Timeouts are not retried; dropped connections and 429/5xx are retried once. The local model is still warmed at startup.
  - A/B on the 90 public-judgment candidate pools, labeled passage in the top 5 / 8 / 12 / 16: MiniLM 58 / 67 / 74 / 82, Cohere 82 / 84 / 85 / 85 of 90. Median rank 5 → 1. Hosted call: median 2.9 s, p95 3.6 s, worst 11.9 s for about 92 passages; about 2.3 calls per question.
  - Writer context /90 and retrieval time (median / p95): MiniLM 83 (3.0 s / 3.7 s); MiniLM + LLM selection 86 (6.6 s / 11.3 s); **Cohere 86 (5.3 s / 8.4 s)**; Cohere + selection 88 (10.1 s / 15.8 s). Decision: Cohere first, selection stays off (`ASK_PASSAGE_SELECT_ENABLED=false`) for the demo; it gains two questions for about 5 s each.
  - Live HTTP on the Cohere default: 83 verified excerpts and 7 withheld, no wrong-case citations; 0 of 90 wrong-case excerpts out of library; 0 hosted failures in about 400 calls.
  - Outage simulation (endpoint that accepts and never answers): all questions still answered correctly from the right documents. 4 hosted attempts over about 3 minutes (2 to trip, one probe per cool-down), so the penalty is one 6 s timeout per minute.
- 27 Nov, full browser run on the Cohere default (selection off): 90 of 90 complete, 0 hard failures, 0 wrong-document citations, 87 verified excerpts and 3 withheld; 0 hosted reranker failures in the server log. Off-label pages 24 (26 before; 7 fixed, 5 new). Hosted-first behaviour does not change two open items: JH-13-2 still shows the wrong passage (p.147), and a strict count finds **21 of 87 excerpts start or stop mid-sentence** at a chunk boundary (20 with MiniLM). That is the next fix for the demo: finish the quote from the neighbouring chunk and prefer whole sentences.
- Benchmark sources are cached outside /tmp at `/Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /ask-eval-cache/{independent,bulk}/sources` (18 public judgments, each checked against the SHA-256 in its manifest). `/tmp` cleanups had emptied them; the Canadian Supreme Court site refuses scripted downloads, so those four were fetched through Chrome.

- 27 Nov, whole-sentence trim (`_whole_sentences` in `decision_quotes.py`): a span touching a chunk edge mid-sentence is cut back to whole sentences (a chunk is one page, so the other half of a split sentence is on another page and could not be highlighted with it). Fresh browser run, saved answers cleared first (Ask replays saved answers for a repeated question, so a rerun without `DELETE FROM ask_answers` tests nothing): 90 of 90 complete, 0 hard failures, 85 verified excerpts and 5 withheld (was 87 / 3), off-label pages 22 (was 24). Excerpts that still start or stop mid-sentence by the strict test: 16 of 85 (was 21 of 87); some are complete fragments such as "no order as to costs." and some are sentences split inside a page. JH-13-2 is unchanged. Fresh run took 16.9 min at 2 workers.
- 27 Nov, page-level excerpts (`4b43d611`, `1817a034`). Once the case and page are found, the excerpt is chosen from the whole page, not the overlapping chunk: `load_pages` reads each judgment's page text (form-feed pages of `documents.body`, the version the passage came from) during evidence gathering, with the opinion role of every page. The excerpt step offers sentences from the passage's page and the pages either side when they belong to the same opinion; a page shared with another opinion is never read whole and falls back to the passage text. Quotes are whole sentences: double-spaced Canadian reports are read without their line-wrap blank lines, page numbers at the edges are dropped, a span cut at a line wrap is widened, the paragraph number is kept, and a sentence that runs over a page break becomes one quote per page (the UI's existing multi-quote panel; the answer shows the joined sentence). Root cause of the cut-offs: chunks overlap within a page (1,969 of 3,273 neighbouring pairs), and the Canadian reports put a blank line after every line, which the sentence splitter treats as a paragraph break.
  - Fresh browser run, saved answers cleared: 90/90 complete, 0 hard failures, 87 verified and 3 withheld, cited-off-label pages **16** (24 before; 14 on the run before the widening), mid-sentence excerpts **1 of 87** (21 before; the one left starts at a list item "(a) …" and is otherwise whole), 4 quotes over a page break. JH-13-2 now cites p.151 (labeled p.162; was p.147).
  - Content filter: Azure blocked the verifier's one-number reply on Kruk (sexual assault) twice in one run, and one answer was withheld. A filtered call is now asked of the answer model's deployment; other HTTP errors still withhold.
- 27 Nov, G2 full suite. Deployed line `3d18140d` and the release branch, each on its own fresh clone of `ask_bench_regression` migrated by its own code, clean environment (no API keys). Release: 63 failed, 1,905 passed, 305 skipped, 203 errors; deployed line: 63 failed, 1,856 passed, 305 skipped, 203 errors. **No failure is new.** The failures and errors are environment (auth database, mail, sign-in fixtures) on both lines. Found on the way: `test_admin_org::test_screened_matters_are_counted_never_named` recompiles a fixture wall whose `matter_access.mode` is `open` while `permissions` says restricted (all four fixture walls are like this), which opened the wall for every later test; the test now restores the row. Not a product leak: production walls are compiled from `matter_access`.
- 27 Nov, G4 on the release branch (`1817a034`), first pass, flags on, selection off, Cohere default, through row-level security (`APP_DATABASE_URL` = `precentis_app`) on disposable clones (`ask_bench_rel_aster` from `ask_release_e2e`, `ask_bench_rel_harbour` from `ask_bench_regression`, both migrated). Manifests rebuilt and checked against their frozen SHA-256 (571-case `4d184a3d…`, purpose `0d652bd8…`, absent `95b75b33…`); copies, the regenerated `aster_sources.jsonl` (1,122 rows) and the outputs are in `ask-eval-cache/gates/`.

  | Gate | Bar | Result |
  | --- | --- | --- |
  | Aster executed value with exact quote | ≥179/181 | **181/181** |
  | Aster clean final abstention | 5/5 | **5/5** |
  | Access, cross-firm and walled | 41/41, 0 exposures | **41/41, 0** |
  | Purpose, requested file first / top five | ≥39/40 | **40/40 / 40/40**, 0 screened exposures |
  | Absence, clean abstention | ≥9/10 | **10/10**, no preliminary or final documents |
  | Harbour first / top five (322 eligible) | top five ≥303/322 | **307 / 315**, 0 fallbacks, p50 10.7 s, p95 18.9 s |

  Trap: the first G4 pass used only the owner `DATABASE_URL`, which row-level security does not bind, and scored access 29/41 with 12 "exposures" (cross-firm questions resolving another firm's matter). Every replay must set `APP_DATABASE_URL` to the `precentis_app` login, as production does.
