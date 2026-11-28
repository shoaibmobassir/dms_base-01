# Plan 45 Codex experiments

Branch `p45/codex-chains`, starting from `a90ea5ea` on `p45/history`. The database is a private clone of `legal_memory_golden`. The HTTP checks use the application's Ask route on port `8031`.

## Numbers

| Task | Measurement |
| --- | --- |
| E5 | Coverage rose from 69/90 to 90/90 (76.7% to 100%). The manual audit passed 30/30, split into 15 repaired and 15 existing histories. |
| E2 | Link precision and recall were each 13/13 for Blackbaud and 6/6 for controlled links on seeded matters. The 10 existing pleading titles produced zero links. The live lease-family timeline cited the base and all 11 lease amendments. |
| E3 | Stated effective dates 14/14 and stated signing dates 14/14, with the one blank day withheld. Live value, effective date and source were correct on 24/24, versus 6/24 using SEC filing times alone. All 24 cited quotes appear verbatim in their versions. |

The 21 extra histories in E5 cover changed document dates and signatures. The underlying clone has substantive clause records for the same 69 documents, and the renumbering regression fixture tests changed numbering directly.

The public link gold contains 11 amendments to the headquarters lease and two amendments to the purchase agreement in the same filing family. The seeded precision and recall use six deliberately planted positive controls, ambiguous and cross-matter controls, and the existing amendment-named pleadings. Link scoring checks the exact amendment-to-base pair. [Blackbaud SEC filing and exhibit index](https://www.sec.gov/Archives/edgar/data/1280058/000128005820000042/blkb-20200813.htm) · [Public exhibit manifest](https://github.com/deeplethe/utopia/blob/04b5e2418d9b5e7370fc037c8c629b2e9c7cefa9/scripts/bench/corpora/contracts/edgar-manifest.json)

For E3, the checked-in gold was independently read from the exhibits. The Plan 45 E1a gold handoff was unavailable at the time of the run. These are 24 questions over three related Phase 2 terms at eight dates. The baseline uses only filing dates and resolves same-day ties by exhibit order. The effective dates are those stated in the exhibits, and filing day is a proxy for recorded time. Delivery and other contractual conditions were outside the measurement. An additional HTTP check abstained before the amendments were filed and showed six tied versions for the filing day. A separate Azure probe recovered an unusually phrased date and passed the exact quote gate.

## Run

From the branch's `legal-memory-retrieval` directory, use an environment with the repository's Python dependencies. For a fresh clone of the benchmark database, run:

```bash
docker exec legal-memory-golden-pg createdb -U legal -T legal_memory_golden legal_memory_p45_codex
export DATABASE_URL=postgresql://legal:legal@127.0.0.1:55432/legal_memory_p45_codex
export PYTHONPATH=.
export P45_PYTHON=python
```

The public-file replay uses a pinned Utopia checkout as a data fetcher. Run once if a checkout is unavailable:

```bash
git clone https://github.com/deeplethe/utopia /tmp/p45-utopia
git -C /tmp/p45-utopia checkout 04b5e2418d9b5e7370fc037c8c629b2e9c7cefa9
export UTOPIA=/tmp/p45-utopia
```

Start the private API in a separate terminal with the same `DATABASE_URL` and `P45_PYTHON`:

```bash
bash evals/run_p45_api.sh
```

Reproduce the measurements:

```bash
"$P45_PYTHON" evals/p45_alignment.py --dsn "$DATABASE_URL"
"$P45_PYTHON" evals/p45_chains.py e2 --dsn "$DATABASE_URL" --utopia "$UTOPIA" --fetch --http
"$P45_PYTHON" evals/p45_chains.py e3 --dsn "$DATABASE_URL" --utopia "$UTOPIA" --http
```

For the optional fallback probe, append `--azure-fallback --azure-env /path/to/.env` to the E3 command. The file supplies only the existing Azure model configuration. The measured Ask runs use deterministic extractive evidence. Embeddings were unnecessary.

```bash
test "$(psql "$DATABASE_URL" -Atqc 'select current_database()')" = legal_memory_p45_codex
TEST_FIRM=FIRM-00002 "$P45_PYTHON" -m pytest -q tests/test_version_timeline.py tests/test_km_history.py tests/test_agreement_history.py
```
