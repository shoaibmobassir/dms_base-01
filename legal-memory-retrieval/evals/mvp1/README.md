# Precentis Assistant MVP1 experiments

The evaluation starts from the issues lawyers raised in drafting, editing, version management, workflows and traceability. It compares the latest release base, `db630f78`, with `mvp1/assistant-quality`. It uses synthetic contract fixtures and a disposable copy of the synthetic demo corpus.

[Architecture and experiment plan](../../docs/experiments/assistant_mvp1.md) · [Measured results](results/README.md) · [360-case manifest](cases.jsonl) · [Lawyer scoring rubric](review-rubric.md)

## Suite

Each row runs an explicit assertion against a product component or authenticated HTTP entry point. The six deals vary parties, provision types, time periods and currency. Five scenarios per deal make 30 cases per family. The split holds out the licence and settlement deals as groups.

| Family | Cases | Assertions |
| --- | ---: | --- |
| Draft artifact | 30 | Editable DOCX opens with the intended wording, heading, list order, parties and schedule |
| Edit placement | 30 | Correct anchor, duplicate rejection and insertions on shifted paragraphs |
| Document update | 30 | Clean upload, current or stale stamp, wrong document and compare-and-swap base |
| Version match | 30 | Current, superseded, unknown, foreign and missing version identity |
| Version history | 30 | Parent and current pointers, immutable bytes, compare, restore and stale restore |
| Tracked changes | 30 | Original and accepted Word views, insertions, deletion, scoped replacement, untouched formatting |
| Skill loading | 30 | Four routes from actual chat requests, versions/content digests and ordinary lookup behavior |
| Workflow execution | 30 | Input validation, defaults, exact allowed document and missing target |
| Workflow tracking | 30 | Process state lost, ownership, failed stage, recent runs and archived source |
| Retrieval | 30 | Keyword/party/phrase recall and restricted or absent targets |
| Evidence accuracy | 30 | Exact spans, typography variance and materially incorrect quotations |
| Observability | 30 | Correlation ID, planning/search/first text/total and stored agent stages |

`run.py` uses a stubbed writer and leaves document, version, database, API, retrieval and DOCX operations active. Per-case `elapsed_ms` includes fixture setup. `query_ms` measures the keyword search only. The timings attached to chat events measure the server request from router entry. Stubbed results are useful for mechanical regression gates.

`live.py` uses the configured writer, actual Word attachments, document reads, edit proposal tools and artifact export. Both arms use the same tool subset, no initial firm retrieval, and the same grounding setting. The probes cover six contracts × drafting, editing, review and evidence. A separate drafting holdout uses six additional deals. Cases are strict all-pass under their explicit checks, including exact approved value notation for drafts and unchanged surrounding wording for edits. Lawyer judgment uses the rubric below.

## Reproduce

Use a new local PostgreSQL database with pgvector for each arm. Use the release commit in a separate worktree for the baseline. Run the following from each arm's `legal-memory-retrieval` directory with the repository's Python dependencies installed. Set `DATABASE_URL` to the newly created `quality_*` database and `OBJECT_STORE_ROOT` to a new temporary directory. Enable `FEATURE_ASSISTANT` and `FEATURE_WORD_EDITOR`. The suite signs in with the demo members, so use the local development identity settings.

```sh
export PYTHONPATH=.
export ALLOW_SHARED_OWNER_DB=1 FEATURE_ASSISTANT=true FEATURE_WORD_EDITOR=true
python scripts/ingest.py
python scripts/migrate.py
python - <<'PY'
from scripts.seed_demo import _seed_firm, connect
with connect() as conn, conn.cursor() as cursor:
    _seed_firm(cursor)
    cursor.execute(
        "INSERT INTO member_roles (member_id, role_key) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        ("MEM-00011", "firm_admin"),
    )
PY
```

Use the **same** candidate harness path from both worktrees so the expectations are identical.

```sh
python /path/to/candidate/legal-memory-retrieval/evals/mvp1/run.py --output /tmp/arm-mechanical.json
python /path/to/candidate/legal-memory-retrieval/evals/mvp1/live.py --workers 1 --output /tmp/arm-live.json
python /path/to/candidate/legal-memory-retrieval/evals/mvp1/live.py --workers 1 --kind draft --holdout --output /tmp/arm-draft-holdout.json
```

Only the two live commands need model credentials. Use the same approved writer, deployment and settings on both arms. For latency comparisons use warmed and cold runs separately, alternate arm order, keep concurrency fixed, and restart from a fresh corpus. The [results](results/README.md) record the actual conditions for the included runs.

The keyword ablation takes the release keyword module from the baseline checkout and the phrase-sort module from `10d37652`. Export the latter with `git show 10d37652:legal-memory-retrieval/app/retrieval/keyword.py` and pass both paths to `keyword_ablation.py`.

The Workbench workflow UI and Assistant run details are in the frontend source. The Docker build bundles them. For a local API serving its static frontend, run `npm ci` and `npm run build` from `frontend/`.
