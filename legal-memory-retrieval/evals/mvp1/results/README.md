# Assistant MVP1 measured results

Run on 18 November 2026. The release base was `db630f78`. The functional candidate at `10d37652` and the selected indexed variant at `d89d6fef` both passed all 360 checks on fresh databases. The table and candidate result file use the selected variant. Both arms used a local PostgreSQL 17/pgvector cluster, separate databases, the same synthetic demo corpus (3,081 documents and 36,191 initial chunks), and temporary object stores. The two arms ran during the same session on the same host. These figures reflect that local experiment.

## Mechanical suite

| Family | Release | Candidate |
| --- | ---: | ---: |
| Draft artifact | 30/30 | 30/30 |
| Edit placement | 12/30 | 30/30 |
| Document update | 18/30 | 30/30 |
| Version match | 18/30 | 30/30 |
| Version history | 30/30 | 30/30 |
| Tracked changes | 30/30 | 30/30 |
| Skill loading | 6/30 | 30/30 |
| Workflow execution | 0/30 | 30/30 |
| Workflow tracking | 6/30 | 30/30 |
| Retrieval | 24/30 | 30/30 |
| Evidence accuracy | 30/30 | 30/30 |
| Observability | 0/30 | 30/30 |
| **Total** | **204/360** | **360/360** |

The 120-case holdout passed 68/120 on release and 120/120 on the candidate. The 360 cases are engineering contracts and include checks for behavior added in the branch. The gain measures functional coverage. Both arms already passed local DOCX output, tracked-change and evidence-span checks.

A stale Word stamp, a stamp from another document and an unrelated assistant edit base are blocked before changing the current version. A workflow persists its steps for a later request, and the run disappears from the output endpoint if the member loses access to its source. The database and file operations ran through the application; the writer was stubbed.

[Release results and failures](release-mechanical.json) · [Candidate results](candidate-mechanical.json)

## Retrieval ablation

The three strategies ran against the same warmed database and the same 30 target/deny cases in rotated order. Each strategy ran three measured queries per case. Six exact-phrase target cases account for the recall gain. Peak throughput and cold start require a separate load test.

| Strategy | Cases passed | Query p50 | Query p95 |
| --- | ---: | ---: | ---: |
| Release OR-keyword rank | 24/30 | 0.19 ms | 116.53 ms |
| Sort OR hits by exact-phrase match | 30/30 | 0.21 ms | 129.48 ms |
| **Indexed phrase lookup, then OR fallback** | **30/30** | **0.21 ms** | **118.74 ms** |

The selected phrase-first strategy recovered all six cases, with p95 2.21 ms above release in this matched sample. [Raw observations](keyword-ablation.json) · [Reproduce the ablation](../keyword_ablation.py)

A full repeat on a database already populated by previous evaluation runs passed 359/360. The missed lease source shared the same exact clause with many synthetic copies. Finite result limits still require document or matter constraints when sources contain identical provisions. [Repeat on reused fixtures](candidate-mechanical-reused-corpus.json)

## Live writer

Both arms used DeepSeek-V4-Flash through the existing approved writer connection. Each task used a synthetic Word attachment and a common restricted tool subset. The tests preserve the real read, propose-edit and DOCX tools. Initial firm-wide retrieval and model-based grounding were disabled for this comparison. The initial exploratory attempt without usable document tools produced frequent requests to read absent files. The comparison below uses the corrected attached-document setup.

| Check | Release | Candidate |
| --- | ---: | ---: |
| Draft DOCX, exact approved value notation, parties and placeholder | 2/6 | 3/6 |
| Source-version edit cards and exact surrounding wording | 6/6 | 6/6 |
| Review labels and required values | 6/6 | 6/6 |
| Exact quoted value and missing-date answer | 6/6 | 6/6 |
| **Strict task all-pass** | **20/24** | **21/24** |
| Response p50 | 7.05 s | 7.19 s |
| Response p95 | 10.31 s | 11.49 s |

The revised draft skill v2 scored 2/6 on the original drafting cases, tied with the release rerun. On six new drafting cases it passed 3/6 versus 0/6 for release. The new-case p50/p95 was 8.90/10.66 s against 8.24/9.41 s for release. Parenthesized numbers and equivalent word forms count as misses under the exact-notation rubric. Lawyer review still needs to assess added terms, triggers and whether the draft can be used. These six-case comparisons have limited statistical power.

Candidate server-side first visible text measured 2.37 s p50 and 3.17 s p95 across the 24 attached-file tasks. First text can be progress narration. Server-side turn completion was 7.18 s p50 and 11.45 s p95. The query stage was stubbed in this live run, so the separate matched retrieval ablation supplies the query latency comparison. [Persisted stage timings](candidate-live-stages.json)

[Release live run](release-live.json) · [Candidate v1 live run](candidate-live-skill-v1.json) · [Release drafting rerun](release-draft-rerun.json) · [Candidate v2 drafting rerun](candidate-draft-skill-v2-rerun.json) · [Release drafting holdout](release-draft-holdout.json) · [Candidate v2 drafting holdout](candidate-draft-skill-v2-holdout.json)

One live candidate workflow completed in 7.70 s. The API recorded three steps, returned the named synthetic parties and reopened the saved result. Initial firm retrieval was stubbed for that smoke test. A separate Chrome test submitted the workflow, saw the output, reloaded and reopened it with a stubbed writer. The focused Python regression suite passed 225 tests with 10 skips, compared with 223 passes and 10 skips on release before adding two versioned-edit regressions. Both TypeScript checks and the frontend build passed. A PostgreSQL role check confirmed the workflow rows were visible under their firm's scope and invisible under a different firm scope. [Workflow smoke data](candidate-workflow-live.json)

## Architecture choice

Use the current FastAPI tool loop, existing PostgreSQL access and history, a versioned skill per task, indexed phrase-first retrieval and checkpointed workflows as the MVP1 candidate. Its decisive gains are document write integrity and workflow tracking. Live output quality remains provisional, and live response p95 increased in the small attached-document sample. Test structured drafting briefs and interruption recovery next. Use independently scored matter holdouts and rework time to choose a pilot model and runtime. [Architecture and experiment sequence](../../../docs/experiments/assistant_mvp1.md) · [Lawyer review rubric](../review-rubric.md)
