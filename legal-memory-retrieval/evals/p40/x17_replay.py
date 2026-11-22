"""X17 — live replay of Codex's holdout (matters 16–23) through the installed API on a private database (plan 41).

Drives Codex's product driver (`evals/e2e400/product.py`, unchanged) with the manifest narrowed to the holdout
matters, then scores the rows with the frozen e2e384 key.

    # run (private DB whose name contains quality_e2e400; Azure key in the environment)
    python -m evals.p40.x17_replay run --arm composer --out evals/p40/results/x17_composer.jsonl --workers 6
    CHAT_COMPOSER_ENABLED=false AZURE_OPENAI_DEPLOYMENT=DeepSeek-V4-Pro \\
        python -m evals.p40.x17_replay run --arm agent_pro --out evals/p40/results/x17_agent_pro.jsonl --workers 6
    # score
    python -m evals.p40.x17_replay score evals/p40/results/x17_*.jsonl
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

E2E = Path(__file__).resolve().parents[1] / "e2e400"
HOLDOUT = range(16, 24)
MATTERS = range(*map(int, __import__("os").environ.get("X17_MATTERS", "16,24").split(",")))


def run(argv: list[str]) -> None:
    sys.path.insert(0, str(E2E))
    import product  # noqa: E402  (Codex's driver)
    import suite    # noqa: E402

    full = suite.manifest
    product.manifest = lambda: [c for c in full() if c["matter"] in MATTERS]
    # Keep what the lawyer sees with an Ask answer: its numbered citation cards in order (the driver keeps only the
    # set of cited roles), so a judge can read "[1]" as the document it points to.
    original_post = product.TestClient.post

    def post(self, url, *args, **kwargs):
        resp = original_post(self, url, *args, **kwargs)
        if url == "/api/answers" and resp.is_success:
            data = resp.json()
            product._last_cards = [{"ref": i + 1, "document_id": str(c)} if isinstance(c, str) else
                                   {"ref": i + 1, **{k: c.get(k) for k in ("document_id", "doc_id", "title", "quote", "page")}}
                                   for i, c in enumerate(data.get("citations") or [])]
        return resp

    product.TestClient.post = post
    run_ask = product.run_ask

    def run_ask_with_cards(client, case, fx, headers):
        row = run_ask(client, case, fx, headers)
        cards = getattr(product, "_last_cards", [])
        titles = {d["id"].upper(): d["title"] for d in fx["docs"].values()}
        row["cards"] = [{**c, "title": c.get("title") or titles.get(str(c.get("document_id") or c.get("doc_id") or "").upper())}
                        for c in cards]
        return row

    product.run_ask = run_ask_with_cards
    sys.argv = ["product.py", *argv]
    product.main()


def live_case(case: dict) -> dict:
    """The live product sees the whole matter and real identifiers, not only the case's packet: add every document of
    the matter, its document and matter IDs and the authority's URL as known text (no gold changes)."""
    sys.path.insert(0, str(E2E))
    import suite  # noqa: E402

    n = int(case["id"].split("-")[0]) - 1
    b = suite.bundle(n)
    known = " ".join(list(b["docs"].values()) + [a["url"] for a in suite.AUTHORITIES] +
                     [f"DOC-E400{n + 1 + 24 * k:02d}{j:02d}" for k in range(10) for j in range(1, 12)] +
                     [f"MTR-2025-76{n + 1 + 24 * k:03d}" for k in range(10)])
    return {**case, "evidence": case["evidence"] + [{"label": "matter", "title": "", "text": known}]}


def live_row(case: dict, row: dict) -> dict:
    """Verified citation cards name their documents: count them as citing the document's title."""
    titles = {e["label"]: e["title"] for e in case["evidence"]}
    cites = [titles[c] for c in row.get("citations") or [] if isinstance(c, str) and c in titles]
    return {**row, "citations": None, "text": (row.get("text") or "") + ("\n\nSources: " + "; ".join(cites) if cites else "")}


def score(paths: list[str]) -> None:
    from evals.p40.common import md_table
    from evals.p40.e2e384 import cases, summarise

    split = __import__("os").environ.get("X17_SPLIT", "holdout").split(",")
    items = [c for c in cases() if c["split"] in split]
    rows = []
    for p in paths:
        outs = {}
        for line in Path(p).read_text().splitlines():
            r = json.loads(line)
            outs[r["id"]] = r
        strict = summarise(Path(p).stem + " (strict key)", items, outs)
        strict.pop("_families", None)
        rows.append(strict)
        by_id = {c["id"]: c for c in items}
        adj_items = [live_case(c) for c in items]
        adj = {i: live_row(by_id[i], r) for i, r in outs.items() if i in by_id}
        s = summarise(Path(p).stem + " (live-adjusted)", adj_items, adj)
        lat = sorted(r.get("end_to_end_ms", 0) / 1000 for r in outs.values())
        s["errors"] = sum(1 for r in outs.values() if r.get("error") or r.get("model_error"))
        s["e2e p50 s"] = round(statistics.median(lat), 1) if lat else None
        s["e2e p95 s"] = round(lat[int(0.95 * (len(lat) - 1))], 1) if lat else None
        rows.append(s)
    cols = [k for k in rows[-1] if not k.startswith("_")]
    md = md_table(rows, cols)
    fam_rows = [r for r in rows if "_families" in r]
    fams = sorted(fam_rows[0]["_families"])
    md += "\n\n" + md_table([{"arm": r["arm"], **{f[:10]: r["_families"].get(f, "-") for f in fams}} for r in fam_rows],
                            ["arm"] + [f[:10] for f in fams])
    print(md)
    out = Path(__file__).with_name("results") / "x17_live_replay.md"
    out.write_text("# X17 live replay (holdout, through the API)\n\n" + md + "\n")


if __name__ == "__main__":
    cmd, *rest = sys.argv[1:]
    run(rest) if cmd == "run" else score(rest)
