"""Does Ask see a document's earlier wording, or only the version in force?

Read-only. Connects to an existing database, writes a scorecard, and does not
update the chunk index or the ask path.

Three policies, on documents whose stored versions actually differ:

  current_index   Search the latest version only. This is what the chunk index can do.
  all_versions    Search every version's blocks in one list.
  timeline        History questions search a change record (every wording, with the
                  version and the time it was stored). Questions about the text in
                  force search the latest version. Questions about the first draft
                  search that draft.

Usage (from legal-memory-retrieval/):

  python evals/version_timeline_experiment.py \\
    --dsn postgresql://legal:legal@localhost:55432/legal_memory_golden
"""
from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

from psycopg.rows import dict_row

from app.retrieval.version_timeline import (
    VersionBlock,
    block_text,
    build_change_records,
    contains_window,
    distinctive_window,
    rank_texts,
    record_text,
    route,
    topic_phrase,
)

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "evals" / "version_timeline_2026-11-28"
K = 5


def _connect(dsn: str):
    import psycopg

    return psycopg.connect(dsn, row_factory=dict_row)


def _load(conn) -> tuple[dict, list[dict]]:
    coverage = conn.execute(
        """
        SELECT
          count(*) FILTER (WHERE c.version_id = d.current_version_id) AS chunks_on_current,
          count(*) FILTER (WHERE c.version_id IS DISTINCT FROM d.current_version_id) AS chunks_on_other,
          count(DISTINCT d.document_id) AS multi_version_documents
        FROM documents d
        JOIN chunks c ON c.document_id = d.document_id
        WHERE d.document_id IN (
          SELECT document_id FROM document_versions
          WHERE deleted_at IS NULL
          GROUP BY document_id
          HAVING count(*) >= 2
        )
        """
    ).fetchone()
    same_day = conn.execute(
        """
        SELECT count(*) AS docs,
               count(*) FILTER (WHERE days = 1) AS same_calendar_day
        FROM (
          SELECT document_id, count(DISTINCT created_at::date) AS days
          FROM document_versions
          WHERE deleted_at IS NULL
          GROUP BY document_id
          HAVING count(*) >= 2
        ) s
        """
    ).fetchone()
    rows = conn.execute(
        """
        SELECT d.document_id, d.title,
               v.version_number, v.version_status, v.created_at,
               b.section_id, b.text, b.text_hash
        FROM documents d
        JOIN document_versions v ON v.document_id = d.document_id AND v.deleted_at IS NULL
        JOIN document_blocks b ON b.version_id = v.version_id
        WHERE d.document_id IN (
          SELECT document_id FROM document_versions
          WHERE deleted_at IS NULL
          GROUP BY document_id
          HAVING count(*) >= 2 AND count(DISTINCT content_sha256) >= 2
        )
          AND length(b.text) >= 80
          AND coalesce(b.block_type, '') NOT IN ('header', 'footer', 'page_number')
        """
    ).fetchall()
    return {"chunks": dict(coverage), "record_dates": dict(same_day), "block_rows": len(rows)}, rows


def _cases(rows: list[dict]) -> tuple[list[dict], dict]:
    grouped: dict[str, list[VersionBlock]] = defaultdict(list)
    titles: dict[str, str] = {}
    for row in rows:
        titles[row["document_id"]] = row["title"]
        grouped[row["document_id"]].append(
            VersionBlock(
                version_number=int(row["version_number"]),
                version_status=str(row["version_status"] or ""),
                recorded_at=row["created_at"].isoformat(),
                section_id=str(row["section_id"] or ""),
                text=row["text"],
                text_hash=row["text_hash"],
            )
        )
    cases = []
    skipped = defaultdict(int)
    for document_id, blocks in grouped.items():
        records = build_change_records(blocks)
        if not records:
            skipped["no_aligned_change"] += 1
            continue
        usable = []
        for record in records:
            old_window = distinctive_window(record.earliest.text, record.latest.text)
            new_window = distinctive_window(record.latest.text, record.earliest.text)
            phrase = topic_phrase(record.earliest.text, record.latest.text)
            if not old_window or not new_window or not phrase:
                continue
            usable.append((record, old_window, new_window, phrase))
        if not usable:
            skipped["no_distinctive_wording"] += 1
            continue
        # The longest rewritten section is the labelled case. The others stay in the ledger as distractors.
        record, old_window, new_window, phrase = max(usable, key=lambda item: len(item[0].earliest.text))
        title = titles[document_id]
        versions = sorted({b.version_number for b in blocks})
        cases.append(
            {
                "document_id": document_id,
                "title": title,
                "section_id": record.section_id,
                "old_window": old_window,
                "new_window": new_window,
                "phrase": phrase,
                "n_records": len(records),
                "n_versions": len(versions),
                "blocks": blocks,
                "records": records,
                "first_version": versions[0],
                "last_version": versions[-1],
            }
        )
    return cases, dict(skipped)


def _hit_at(texts: list[str], window: str, k: int = K) -> bool:
    return any(contains_window(text, window) for text in texts[:k])


def _joint_at(texts: list[str], old_window: str, new_window: str, k: int = K) -> bool:
    return any(contains_window(text, old_window) and contains_window(text, new_window) for text in texts[:k])


def _mrr(texts: list[str], predicate) -> float:
    for index, text in enumerate(texts, start=1):
        if predicate(text):
            return 1.0 / index
    return 0.0


def _latest_blocks(case: dict) -> list[VersionBlock]:
    return [b for b in case["blocks"] if b.version_number == case["last_version"]]


def _earliest_blocks(case: dict) -> list[VersionBlock]:
    return [b for b in case["blocks"] if b.version_number == case["first_version"]]


def _rank_blocks(query: str, title: str, blocks: list[VersionBlock]) -> list[str]:
    return rank_texts(query, [(b.text_hash, block_text(title, b)) for b in blocks])


def _rank_records(query: str, title: str, records) -> list[str]:
    return rank_texts(query, [(r.section_id, record_text(title, r)) for r in records])


def _score(cases: list[dict]) -> dict:
    """Each policy is scored on the same labelled sections."""
    buckets = {
        "history_by_section": defaultdict(list),
        "history_by_topic": defaultdict(list),
        "text_in_force": defaultdict(list),
        "first_draft": defaultdict(list),
    }
    examples = []
    for case in cases:
        title = case["title"]
        section = case["section_id"]
        by_section = (
            f'What changed in section {section} of "{title}" '
            "between the first draft and the current version?"
        )
        by_topic = (
            f'What changed between the first draft and the current version of "{title}" '
            f'about {case["phrase"]}?'
        )
        in_force = f'What does section {section} of "{title}" say in the version in force now?'
        first_draft = f'In the first draft of "{title}", what did section {section} say?'

        pools = {
            "current_index": {
                "history_by_section": _rank_blocks(by_section, title, _latest_blocks(case)),
                "history_by_topic": _rank_blocks(by_topic, title, _latest_blocks(case)),
                "text_in_force": _rank_blocks(in_force, title, _latest_blocks(case)),
                "first_draft": _rank_blocks(first_draft, title, _latest_blocks(case)),
            },
            "all_versions": {
                "history_by_section": _rank_blocks(by_section, title, case["blocks"]),
                "history_by_topic": _rank_blocks(by_topic, title, case["blocks"]),
                "text_in_force": _rank_blocks(in_force, title, case["blocks"]),
                "first_draft": _rank_blocks(first_draft, title, case["blocks"]),
            },
            "timeline": {
                "history_by_section": _rank_records(by_section, title, case["records"]),
                "history_by_topic": _rank_records(by_topic, title, case["records"]),
                "text_in_force": _rank_blocks(in_force, title, _latest_blocks(case)),
                "first_draft": _rank_blocks(first_draft, title, _earliest_blocks(case)),
            },
        }
        for kind in buckets:
            for policy, ranked in pools.items():
                texts = ranked[kind]
                old_w, new_w = case["old_window"], case["new_window"]
                buckets[kind][policy].append(
                    {
                        "split_hit": _hit_at(texts, old_w) and _hit_at(texts, new_w),
                        "joint_hit": _joint_at(texts, old_w, new_w),
                        "old_hit": _hit_at(texts, old_w, k=1) if kind == "first_draft" else _hit_at(texts, old_w),
                        "new_at_1": contains_window(texts[0], new_w) if texts else False,
                        "old_at_1": contains_window(texts[0], old_w) if texts else False,
                        "pollution_at_1": bool(texts) and contains_window(texts[0], old_w) and not contains_window(texts[0], new_w),
                        "joint_mrr": _mrr(texts, lambda text, o=old_w, n=new_w: contains_window(text, o) and contains_window(text, n)),
                    }
                )
        if len(examples) < 3:
            examples.append(
                {
                    "document_id": case["document_id"],
                    "title": title,
                    "section_id": section,
                    "versions": case["n_versions"],
                    "change_records_in_document": case["n_records"],
                    "topic": case["phrase"],
                    "earlier_phrase": case["old_window"],
                    "current_phrase": case["new_window"],
                    "timeline_joint_by_topic": buckets["history_by_topic"]["timeline"][-1]["joint_hit"],
                    "all_versions_split_by_topic": buckets["history_by_topic"]["all_versions"][-1]["split_hit"],
                    "in_force_pollution_if_all_versions_searched": buckets["text_in_force"]["all_versions"][-1]["pollution_at_1"],
                }
            )
    return {"metrics": {kind: _aggregate(rows) for kind, rows in buckets.items()}, "examples": examples}


def _rate(rows: list[dict], key: str) -> float:
    if not rows:
        return 0.0
    return sum(1 for row in rows if row[key]) / len(rows)


def _mean(rows: list[dict], key: str) -> float:
    if not rows:
        return 0.0
    return sum(row[key] for row in rows) / len(rows)


def _aggregate(by_policy: dict[str, list[dict]]) -> dict:
    out = {}
    for policy, rows in by_policy.items():
        out[policy] = {
            "n": len(rows),
            "split_hit@5": round(_rate(rows, "split_hit"), 4),
            "joint_hit@5": round(_rate(rows, "joint_hit"), 4),
            "joint_mrr": round(_mean(rows, "joint_mrr"), 4),
            "new_wording_at_1": round(_rate(rows, "new_at_1"), 4),
            "earlier_wording_at_1": round(_rate(rows, "old_at_1"), 4),
            "superseded_wording_at_1": round(_rate(rows, "pollution_at_1"), 4),
        }
    return out


def _router(dataset: Path) -> dict:
    counts = defaultdict(lambda: defaultdict(int))
    with dataset.open() as handle:
        for line in handle:
            row = json.loads(line)
            counts[row["type"]][route(row["question"])] += 1
            counts[row["type"]]["n"] += 1
    return {kind: dict(bucket) for kind, bucket in sorted(counts.items())}


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _write(summary: dict) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "results.json").write_text(json.dumps(summary, indent=2) + "\n")
    m = summary["metrics"]
    cov = summary["coverage"]
    n = summary["labelled_sections"]
    lines = [
        "# Version timeline experiment",
        "",
        "Read-only score on documents that have more than one stored wording.",
        "The chunk index and Ask the Firm were not changed.",
        "",
        "## What the index holds",
        "",
        f"On the {cov['chunks']['multi_version_documents']} documents with an earlier version, "
        f"{cov['chunks']['chunks_on_current']} chunks point at the current version and "
        f"{cov['chunks']['chunks_on_other']} point at an earlier one.",
        f"{cov['record_dates']['same_calendar_day']} of {cov['record_dates']['docs']} multi-version "
        "documents were recorded on a single calendar day, so a date filter cannot tell the drafts apart. "
        "The version number and the stored timestamp can.",
        "",
        f"Labelled rewritten sections: **{n}**. "
        f"Skipped: {summary['skipped'].get('no_aligned_change', 0)} documents whose sections could not be aligned, "
        f"{summary['skipped'].get('no_distinctive_wording', 0)} with no phrase unique to one version.",
        f"Change records per labelled document: median {summary['records_per_document']['median']}, "
        f"max {summary['records_per_document']['max']}.",
        "",
        "A split hit means the earlier phrase and the current phrase each appear somewhere in the top 5.",
        "A joint hit means one evidence item contains both phrases. That is what a writer needs in order to say what changed.",
        "",
        "## History: what changed",
        "",
        "Question names the section.",
        "",
        "| Policy | Split hit@5 | Joint hit@5 | Joint MRR |",
        "| --- | ---: | ---: | ---: |",
    ]
    for policy in ("current_index", "all_versions", "timeline"):
        row = m["history_by_section"][policy]
        lines.append(
            f"| {policy} | {_pct(row['split_hit@5'])} | {_pct(row['joint_hit@5'])} | {row['joint_mrr']:.3f} |"
        )
    lines += [
        "",
        "Question names a phrase shared by both wordings, not the section number.",
        "",
        "| Policy | Split hit@5 | Joint hit@5 | Joint MRR |",
        "| --- | ---: | ---: | ---: |",
    ]
    for policy in ("current_index", "all_versions", "timeline"):
        row = m["history_by_topic"][policy]
        lines.append(
            f"| {policy} | {_pct(row['split_hit@5'])} | {_pct(row['joint_hit@5'])} | {row['joint_mrr']:.3f} |"
        )
    lines += [
        "",
        "## Text in force, and the first draft",
        "",
        "The text-in-force question should return the current wording. "
        "Superseded-at-1 is the share of questions whose top result is the earlier wording.",
        "",
        "| Policy | Current wording at 1 | Superseded wording at 1 |",
        "| --- | ---: | ---: |",
    ]
    for policy in ("current_index", "all_versions", "timeline"):
        row = m["text_in_force"][policy]
        lines.append(
            f"| {policy} | {_pct(row['new_wording_at_1'])} | {_pct(row['superseded_wording_at_1'])} |"
        )
    lines += [
        "",
        "| Policy | First-draft wording at 1 | Current wording at 1 |",
        "| --- | ---: | ---: |",
    ]
    for policy in ("current_index", "all_versions", "timeline"):
        row = m["first_draft"][policy]
        lines.append(
            f"| {policy} | {_pct(row['earlier_wording_at_1'])} | {_pct(row['new_wording_at_1'])} |"
        )
    lines += [
        "",
        "## Router on the frozen 445 questions",
        "",
        "The history route is `what changed`, `why did we change`, and `between the first draft and the current`. "
        "It is not wired into Ask. This is how often it would fire.",
        "",
        "| Type | Questions | History | As-of | Current |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for kind, bucket in summary["router_on_dataset"].items():
        lines.append(
            f"| {kind} | {bucket.get('n', 0)} | {bucket.get('history', 0)} | {bucket.get('asof', 0)} | {bucket.get('current', 0)} |"
        )
    lines += [
        "",
        "## Examples",
        "",
    ]
    for example in summary["examples"]:
        lines.append(
            f"- `{example['document_id']}` {example['title']} section {example['section_id']} "
            f"({example['versions']} versions, {example['change_records_in_document']} change records). "
            f"Topic: {example['topic']}. "
            f"Timeline joint hit: {example['timeline_joint_by_topic']}. "
            f"All-versions split hit: {example['all_versions_split_by_topic']}. "
            f"In-force pollution if every version is searched: {example['in_force_pollution_if_all_versions_searched']}."
        )
    lines += [
        "",
        "The 445-question retrieval set was not rerun. Its versioning items ask which documents on a matter "
        "relate to an indemnity edit, and that recall is a different measurement from the wording of one section.",
        "",
    ]
    (OUT_DIR / "SCORECARD.md").write_text("\n".join(lines))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--dataset", default=str(ROOT / "evals" / "dataset.jsonl"))
    args = parser.parse_args()
    with _connect(args.dsn) as conn:
        coverage, rows = _load(conn)
    cases, skipped = _cases(rows)
    scored = _score(cases)
    record_counts = [case["n_records"] for case in cases]
    summary = {
        "coverage": coverage,
        "block_rows": coverage.pop("block_rows"),
        "documents_read": len({row["document_id"] for row in rows}),
        "labelled_sections": len(cases),
        "skipped": skipped,
        "records_per_document": {
            "median": statistics.median(record_counts) if record_counts else 0,
            "max": max(record_counts) if record_counts else 0,
        },
        "metrics": scored["metrics"],
        "examples": scored["examples"],
        "router_on_dataset": _router(Path(args.dataset)),
    }
    _write(summary)
    print(json.dumps({k: summary[k] for k in ("labelled_sections", "skipped", "metrics")}, indent=2))
    print(f"wrote {OUT_DIR}")


if __name__ == "__main__":
    main()
