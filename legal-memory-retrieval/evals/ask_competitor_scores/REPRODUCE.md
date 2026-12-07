# Reproducing the competitive scorecard

Run from the application root. Use the disposable `ask_bench` and `ask_bench_regression` databases described in the [reviewer audit](../ask_reviewer_report.md). The exporter reads only the audited public and synthetic fixtures using the app database role. The corpus builder filters Harbour files against the checked-in fixture manifest and creates a separate Aster workspace per caller. No reference answers or labels belong inside an agent workspace.

```sh
EVAL_PARENT=$(mktemp -d /tmp/ask-competitor.XXXXXX)
EVAL_RUN="$EVAL_PARENT/run"
python evals/ask_competitor_export.py --out "$EVAL_RUN"
python evals/ask_competitor_benchmark.py --out "$EVAL_RUN/scores"
python evals/ask_competitor_corpus.py \
  --manifest "$EVAL_RUN/scores/manifest.json" \
  --exports "$EVAL_RUN" \
  --harbour-source-manifest ../dummy-firm/data/documents.jsonl \
  --out "$EVAL_RUN/workspaces" \
  --runnable-manifest "$EVAL_RUN/scores/runnable.json"
```

To reproduce the file runs, use `codex`, `claude`, or `cursor` as the first argument. Keep the same tool model, prompt and batch size when comparing reruns. Successful batches are reused. The denominator for the two CLI stages is 308 plus 211. The 11 public questions run separately.

```sh
python evals/ask_competitor_cli.py codex \
  --manifest "$EVAL_RUN/scores/runnable.json" --corpus "$EVAL_RUN/workspaces" \
  --out "$EVAL_RUN/codex-pilot" --stage pilot
python evals/ask_competitor_cli.py codex \
  --manifest "$EVAL_RUN/scores/runnable.json" --corpus "$EVAL_RUN/workspaces" \
  --out "$EVAL_RUN/codex-remainder" --stage remainder --suites harbour
```

Configure Ask’s writer and verifier for the fixture-only run. Use the local application and auth database roles with fixture authentication. Point the database URL at `ask_bench_regression` for Harbour and `ask_bench` for Aster and the public judgments. The streaming runner bypasses fixture history, saved answers and rate limiting. It preserves the product’s authorization, retrieval, writer, parser and grounding.

```sh
PYTHONPATH=. python evals/ask_competitor_api.py \
  --manifest "$EVAL_RUN/scores/runnable.json" --suite harbour --stage full \
  --out "$EVAL_RUN/ask-harbour-pilot"
PYTHONPATH=. python evals/ask_competitor_api.py \
  --manifest "$EVAL_RUN/scores/runnable.json" --suite aster \
  --out "$EVAL_RUN/ask-aster-pilot"
python evals/ask_competitor_score.py \
  --run "$EVAL_RUN" --out "$EVAL_RUN/scores/live-comparison.json"
```

For the public track, use the 11 questions in `ask_public_rulings.py` and the two extracted, page-marked files in `$EVAL_RUN/public`. Ask the file agents for each answer, source ID, page and a short verbatim quote. Keep the agent output names as `codex-public-answer.json`, `claude-public-answer.json` and `cursor-public-answer.json`. Stream the current and bounded Ask variants with `ask_public_rulings.py --stream` and record `ask-public-live.json`.

Run `python evals/ask_competitor_public.py --run "$EVAL_RUN"` to create the deterministic score and anonymized judging packet. Give Codex only `blind-judge/cases.json`. Request a boolean judgment for correctness, completeness, attribution and citation support, with one short reason per answer. Keep the answer identity map outside the judge workspace. Use `--judgment` on the same command to unblind the results. Retain deterministic quote checks alongside judgment because Codex is also a competitor.

## First-pass comparison against Codex and Claude Code

Use `--first-pass` for scored API runs. Resuming fills unattempted IDs and preserves already recorded failures. Run diagnostics in a separate directory. The output records the manifest, application source digest, and retrieval flags. The board checks the pilot floors, the synthetic operations against both file agents, and the higher frozen peer targets. At a peer ceiling of 100%, parity is the highest available score.

```sh
python evals/ask_beat_board.py \
  --report evals/ask_competitor_scores/ordered_pilot_2026-11-22.json \
  --out evals/ask_competitor_scores/beat_board_2026-11-22
```

Use `SCORECARD.md` for the peer table and work queue. `beat_board.json` includes case-level passage misses and blind-review gaps. The operations score records rank, absence, and value-and-quote failures. Use `ask_pilot_holdout.py score-peer` to apply the same field matcher to Codex and Claude Code. It accepts equivalent spacing in numbers while checking the quoted words against the designated file.

To assemble a new report, keep the manifests and API output under `operations`, `independent`, `bulk`, `frozen/{harbour,aster,public}`, and `gate/{purpose,absent}` in a fresh run directory. Put peer replies beside their suite manifests and the unblinded judgment verdicts in `blind-verdicts.json` at the run root. Each verdict maps a case ID to four boolean axes for `candidate`, `codex`, `claude`, and optionally `previous`. Keep the separate writer-context scores under `independent/scores` and `bulk/scores` in the context run. The report assembler checks that their manifests match the answer replay.

```sh
PYTHONPATH=. python evals/ask_beat_replay.py +  --run "$FIRST_PASS_RUN" +  --context "$CONTEXT_RUN" +  --frozen-reference "$EVAL_RUN" +  --out "$FIRST_PASS_RUN/report.json"
python evals/ask_beat_board.py +  --report "$FIRST_PASS_RUN/report.json" +  --out "$FIRST_PASS_RUN/beat-board"
```

## Next experiments

| Experiment | Controlled comparison | Acceptance |
| --- | --- | --- |
| Passage selection | Compare the boundary-first shortlist with lexical, semantic, boundary and authorized hybrid candidates on the same current-version opinions and writer budget. Measure passage recall before and after the cross-encoder. | Reach 80/90 in writer context, including at least 8/11 separate opinions. Check the result on unseen judgments with judges named as authors and as people merely cited. |
| Claim verification | Run `excerpt-first` beside `current` on the guarded judgment route. It uses the existing exact-excerpt verifier without calling the writer. Blind-review both on the same packets and distinguish complete answers from responsive excerpts. | Reach or exceed both peers for labeled-page quotes and all four blind axes on all 90. Preserve the APTEL page 79 incident and explicit dissent attribution. |
| Relationship and purpose | Replay recorded links with paraphrases, direction changes, and screened targets. For file-purpose rank, inspect relevant siblings sharing the same subject before changing the reranker. | Match 40/40 first and top five for typed relationships and exact titles. Reach the peer purpose scores and keep frozen Harbour first and top-five targets at 312/322 and 316/322. |
| Scoped record facts | Compare guarded publishing with the earlier provisional stream. Check absence, partial answers, and exact executed values on the same archive, including missing facts with nearby numeric distractors. | Meet the best peer on individual and two-file values, 10/10 partial answers, and at least 18/20 clean absences. Keep both access suites clear. |
| Writer transport | Count a restart before the first token as a product recovery within one API request. Replay the transport-failure slice as a diagnostic, then run all 181 executed-value requests in the frozen suite on their first call. | Reach 181/181 value and exact quote. Track restarts, fallbacks and latency separately. |

For the judgment ablation, run `ask_phase2.py independent-judgment <output> excerpt-first --first-pass` with both pilot flags enabled and score the same directory with `ask_phase2_score.py independent-judgment <output>`. Keep the development replays separate from new judgment labels. Use the same sources, scopes, and anonymized rubric for every system, and require the full paired set for a release claim.

### Opinion and executed-field trials

Run the retrieval comparisons on both frozen judgment cohorts. The window and page-diversity trial uses the same authorized candidates for each variant. Run it again with `--disposition-trial` to compare the document cap and operative-order priority, or with `--lexical-coverage-trial` to compare shortlist coverage.

```sh
PYTHONPATH=. python evals/ask_opinion_trials.py bulk-judgment "$FIRST_PASS_RUN/bulk" \
  --out "$TRIAL_RUN/bulk-context.json"
PYTHONPATH=. python evals/ask_phase2.py bulk-judgment "$TRIAL_RUN/bulk" quote-backed-claims --first-pass
PYTHONPATH=. python evals/ask_phase2.py bulk-judgment "$TRIAL_RUN/bulk" provenance-checked-claims --first-pass
PYTHONPATH=. python evals/ask_phase2_score.py bulk-judgment "$TRIAL_RUN/bulk" --blind
```

The claim trials require a copied judgment manifest and source PDFs under the trial directory, as well as both pilot flags. Use the current-path outputs and peer replies from the same manifests in the blinded comparison. `ask_opinion_oracle.py` supplies a labeled indexed passage only to the writer-context misses for a retrieval diagnosis. Keep its output in a dedicated directory and exclude it from the release score.

Use `ask_executed_field_trial.py --reference "$EVAL_RUN" --out "$TRIAL_RUN/executed-fields.json"` to measure exact table-field coverage without the writer. Then replay the entire frozen Aster suite with `ask_competitor_api.py --suite aster --pilot-config --first-pass` and the frozen manifest to measure the actual path, including controls and cases that use ordinary retrieval.

### Guarded opinion shortlist and writer experiments

In the seeded local benchmark database, copy the two frozen manifests, their source PDFs, and both peer response files to a fresh run directory. Run the guarded product path, the concise writer, and the quote-backed writer with an excerpt fallback on the same cases.

```sh
export ASK_DOCUMENT_NAVIGATION_ENABLED=true ASK_DECIDING_PASSAGES_ENABLED=true
for cohort in independent bulk; do
  suite="$cohort-judgment"
  folder="$TRIAL_RUN/$cohort"
  PYTHONPATH=.:evals python evals/ask_phase2_score.py "$suite" "$folder" --context
  for mode in current concise-opinion quote-backed-with-excerpt; do
    PYTHONPATH=.:evals python evals/ask_phase2.py "$suite" "$folder" "$mode" --first-pass
  done
  PYTHONPATH=.:evals python evals/ask_phase2_score.py "$suite" "$folder" --blind
done
```

Record exact quotes from the labeled PDF pages and separately judge correctness, completeness, attribution, and whether the quote supports the outcome. The judge may accept another pinpoint that directly supports the claim. Keep timeout and provider-blocked replies in the first-pass totals. Track complete answers separately from excerpts and abstentions. Compare access and the two pilot flags on the frozen regression before interpreting an improvement as a release result.
