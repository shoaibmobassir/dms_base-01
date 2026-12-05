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
