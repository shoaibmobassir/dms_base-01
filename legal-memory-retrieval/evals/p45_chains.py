"""Reproduce the agreement-link and date experiments using public filings and the Codex clone."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import time
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row

from app.retrieval.agreement_dates import azure_date_fallback, extract_dates, select_clause, timeline
from app.retrieval.agreement_history import AgreementDocument, family_edits, link_amendments

OUT = Path(__file__).with_name("version_history_2026-11-28")
PUBLIC_CASE = "blackbaud-hq-lease"


def public_documents(upstream: Path, fetch: bool) -> list[AgreementDocument]:
    data = upstream / "scripts" / "bench" / "corpora" / "contracts"
    docs = next(c["docs"] for c in json.loads((data / "edgar-manifest.json").read_text())["chains"]
                if c["id"] == PUBLIC_CASE)
    folder = data / "edgar" / PUBLIC_CASE
    if fetch:
        os.environ.setdefault("SEC_USER_AGENT", "Agreement history research research@example.org")
        fetcher = runpy.run_path(str(data / "fetch.py"))
        folder.mkdir(parents=True, exist_ok=True)
    result = []
    for item in docs:
        path = folder / f"{item['seq']:02}-{item['role']}-{item['filed']}.txt"
        if fetch and not path.exists():
            raw = fetcher["fetch"](fetcher["url_of"](item))
            path.with_suffix(".html").write_bytes(raw)
            path.write_text(fetcher["to_text"](raw))
            time.sleep(0.35)
        text = path.read_text()
        # The export titles must not carry benchmark effective-date annotations.
        title = item["title"].split(" (", 1)[0]
        result.append(AgreementDocument(f"{item['seq']:02}", PUBLIC_CASE, title, text,
                                        datetime.fromisoformat(item["filed"]).replace(tzinfo=timezone.utc)))
    return result


def seed_documents(conn) -> tuple[list[AgreementDocument], set[tuple[str, str]], int]:
    names = conn.execute("""
        SELECT document_id, matter_id, title, left(body, 16000) AS body
        FROM documents WHERE archived_at IS NULL AND title ~* 'amendment|addendum'
          AND matter_id IS DISTINCT FROM %s
        ORDER BY document_id
    """, (_FIX_MATTER,)).fetchall()
    # Existing results in this clone are pleadings. Freeze the independently reviewed negative list.
    reviewed = json.loads((OUT / "e2_seed_negatives.json").read_text())
    actual = {row["document_id"] for row in names}
    if set(reviewed) != actual:
        raise ValueError(f"Seed amendment candidates changed: {sorted(actual ^ set(reviewed))}")
    matters = [r["matter_id"] for r in conn.execute(
        "SELECT matter_id FROM matters WHERE matter_id LIKE 'MTR-2026-10%' ORDER BY matter_id LIMIT 3").fetchall()]
    recorded = datetime(2026, 6, 1, tzinfo=timezone.utc)
    docs = [AgreementDocument(row["document_id"], row["matter_id"], row["title"], row["body"] or "", recorded)
            for row in names]
    m0, m1, m2 = matters
    fixtures = [
        ("l0", m0, "Office Lease Agreement", "This Agreement is dated January 10, 2024.\n4.1 Notice is thirty days."),
        ("l1", m0, "Office Lease Agreement", "This Agreement is dated January 10, 2025.\n4.1 Notice is forty days."),
        ("s0", m1, "Supply Agreement", "This Agreement is dated March 3, 2025.\n12.1 Liability limited to $10,000."),
        ("l2", m2, "Office Lease Agreement", "This Agreement is dated January 10, 2024.\n4.1 Notice is ten days."),
        ("a0", m0, "Amendment No. 1 to Office Lease Agreement",
         "Amendment amends Clause 4.1 of the Office Lease Agreement dated January 10, 2024. Notice is now 60 days."),
        ("a1", m0, "Second Amendment to Office Lease Agreement",
         "Office Lease Agreement dated January 10, 2025. Clause 4.1 is hereby amended to require 75 days."),
        ("a2", m1, "Vendor notice",
         "This instrument amends Clause 12.1 of the Agreement dated March 3, 2025. New liability limit is $20,000."),
        ("a3", m1, "Amendment No. 1 to Supply Agreement",
         "Section 12.1 is hereby amended to set a $22,000 cap."),
        ("a4", m2, "First Amendment to Office Lease Agreement",
         "Section 4.1 is hereby replaced with a 45 day notice requirement."),
        ("a5", m2, "Addendum to Office Lease Agreement",
         "Section 4.1 is hereby amended to require 90 days' notice."),
        ("a6", m0, "Third Amendment to Office Lease Agreement",
         "Two leases share this title and this copy gives no base agreement date."),
        ("a7", m0, "Amendment No. 1 to Supply Agreement",
         "Section 12.1 is hereby amended. The title only matches a document in another matter."),
        ("a8", m0, "Application for Amendment to Office Lease Agreement",
         "The motion amends Clause 4.1 of the Office Lease Agreement dated January 10, 2024."),
        ("a9", m0, "Amendment No. 4 to Office Lease Agreement",
         "Office Lease Agreement dated January 10, 2023. Section 4.1 is hereby amended."),
    ]
    docs.extend(AgreementDocument(doc, matter, title, text, recorded) for doc, matter, title, text in fixtures)
    return docs, {("a0", "l0"), ("a1", "l1"), ("a2", "s0"), ("a3", "s0"), ("a4", "l2"), ("a5", "l2")}, len(names)


def link_score(documents, expected):
    links = link_amendments(documents)
    selected = {(r.amendment.document_id, r.agreement.document_id) for r in links}
    return {
        "correct": len(expected & selected),
        "predicted": len(selected),
        "gold": len(expected),
        "false_links": sorted(selected - expected),
        "missed_links": sorted(expected - selected),
        "amendment_clause_edits": sum(
            edit.document.document_id != root.document_id
            for root in {r.agreement for r in links}
            for edit in family_edits(root, links)
        ),
    }


def run_links(conn, docs):
    expected = {(f"{i:02}", "00" if i not in (12, 13) else "10") for i in range(1, 15) if i != 10}
    seeds, seed_expected, real_controls = seed_documents(conn)
    return {"blackbaud": link_score(docs, expected),
            "seeded_matters": link_score(seeds, seed_expected) | {"existing_pleading_controls": real_controls}}


_FIX_MATTER = "MTR-2026-45031"
_FIX_CODE = "P45/COD/0031/2026"


def _doc_id(identifier: str) -> str:
    return f"DOC-45031000{identifier}"


def _version_id(identifier: str) -> str:
    return f"VER-45031000{identifier}"


def seed_public(conn, docs):
    """Install only public exhibits under the private clone's benchmark matter."""
    actor = conn.execute("""
        SELECT m.firm_id FROM members m JOIN firms f USING (firm_id)
        WHERE m.member_id = 'MEM-00011' AND f.status = 'active'
    """).fetchone()
    if not actor:
        raise ValueError("The benchmark member is absent or inactive")
    conn.execute("SELECT set_config('app.firm_id', %s, true)", (actor["firm_id"],))
    client = conn.execute("SELECT client_id FROM clients WHERE firm_id = %s ORDER BY client_id LIMIT 1",
                          (actor["firm_id"],)).fetchone()
    if not client:
        raise ValueError("The expected seeded firm is absent")
    conn.execute("""
        INSERT INTO matters (matter_id, matter_code, title, client_id, practice_area, matter_type, status)
        VALUES (%s, %s, 'Plan 45 public EDGAR contract family', %s, 'Commercial', 'Contract', 'Open')
        ON CONFLICT (matter_id) DO NOTHING
    """, (_FIX_MATTER, _FIX_CODE, client["client_id"]))
    conn.execute("""
        INSERT INTO permissions (matter_id, restricted, allowed_members)
        VALUES (%s, false, '{}') ON CONFLICT (matter_id) DO NOTHING
    """, (_FIX_MATTER,))
    for d in docs:
        doc_id, vid = _doc_id(d.document_id), _version_id(d.document_id)
        digest = hashlib.sha256(d.text.encode()).hexdigest()
        conn.execute("""
            INSERT INTO documents (document_id, matter_id, matter_code, client_id, title, document_type, status, body)
            VALUES (%s, %s, %s, %s, %s, 'Agreement', 'Executed', %s) ON CONFLICT (document_id) DO NOTHING
        """, (doc_id, _FIX_MATTER, _FIX_CODE, client["client_id"], d.title, d.text))
        exists = conn.execute("SELECT matter_id, body FROM documents WHERE document_id = %s", (doc_id,)).fetchone()
        if exists["matter_id"] != _FIX_MATTER or exists["body"] != d.text:
            raise ValueError(f"Public fixture ID is already occupied: {doc_id}")
        conn.execute("""
            INSERT INTO document_versions
                (version_id, document_id, version_number, title, body, content_sha256, version_status, created_at)
            VALUES (%s, %s, 1, %s, %s, %s, 'executed', %s) ON CONFLICT (version_id) DO NOTHING
        """, (vid, doc_id, d.title, d.text, digest, d.recorded_at))
        conn.execute("UPDATE documents SET current_version_id = %s WHERE document_id = %s", (vid, doc_id))


def http_ask(client, question):
    start = time.perf_counter()
    response = client.post("/api/answers", json={"query": question, "refresh": True})
    response.raise_for_status()
    body = response.json()
    if body.get("provider") != "version_temporal":
        raise RuntimeError("The API on port 8031 is not running the Plan 45 history path")
    return body, round(1000 * (time.perf_counter() - start), 1)


def run_dates(docs, client=None, *, azure=False):
    gold = json.loads((OUT / "e3_gold.json").read_text())
    expected = gold["date_evidence"]
    dates = {}
    recorded_checks = 0
    for doc in docs:
        observed = extract_dates(doc, fallback=azure_date_fallback if azure else None)
        recorded_checks += observed.recorded_at == doc.recorded_at
        dates[doc.document_id] = {
            field: getattr(observed, field).day.isoformat() if getattr(observed, field) else None
            for field in ("effective", "signed")
        } | {"expected": expected[doc.document_id], "recorded": observed.recorded_at.isoformat()}
        assert all(quote in doc.text for field in (observed.effective, observed.signed) if field for quote in field.quotes)
    edits = timeline(family_edits(docs[0], link_amendments(docs)))
    samples = []
    quote_total, quote_correct = 0, 0
    by_doc = {_doc_id(d.document_id): d.text for d in docs}
    for day_row in gold["as_of"]:
        day = date.fromisoformat(day_row["day"])
        source = day_row["source"]
        for clause, expected_value in zip(gold["clauses"], day_row["values"], strict=True):
            # The baseline has the same text and links. It sees only SEC timestamps and
            # uses exhibit order to break ties among amendments filed together.
            known = select_clause(edits, clause, known_at=day, recorded_only=True)
            baseline = max(known, key=lambda r: r.edit.document.document_id, default=None)
            selected = select_clause(edits, clause, effective_at=day)
            qualified = [(r.edit.document.document_id, r.edit.value, r.dates.effective.day.isoformat())
                         for r in selected]
            expected_effective = expected[source]
            entry = {
                "clause": clause, "as_of": day.isoformat(), "expected_value": expected_value,
                "expected_source": source, "expected_effective": expected_effective,
                "effective_correct": qualified == [(source, expected_value, expected_effective)],
                "recorded_only_correct": bool(baseline and baseline.edit.document.document_id == source
                                              and baseline.edit.value == expected_value),
            }
            if client:
                panel, elapsed = http_ask(client, f"What was the {clause} in {_doc_id('00')} as of {day}?")
                citations = panel.get("span_citations") or []
                exact = [bool(c.get("quote") and c["quote"] in by_doc[c["document_id"]]) for c in citations]
                quote_total += len(exact)
                quote_correct += sum(exact)
                entry["http_correct"] = (
                    len(citations) == 1 and all(exact) and citations[0]["version_id"] == _version_id(source)
                    and any(e["value"] == expected_value and e["effective_date"] == expected_effective
                            for e in panel.get("temporal_evidence", []))
                )
                entry["elapsed_ms"] = elapsed
            samples.append(entry)
    temporal = {
        "cases": len(samples),
        "effective_dates": sum(row["effective_correct"] for row in samples),
        "recorded_only_baseline": sum(row["recorded_only_correct"] for row in samples),
        "date_accuracy": {
            "dated_exhibits": sum(value is not None for value in expected.values()),
            "effective_correct": sum(row["effective"] == row["expected"] is not None for row in dates.values()),
            "signing_correct": sum(row["signed"] == row["expected"] is not None for row in dates.values()),
            "unknown_correctly_retained": dates["13"]["effective"] is None and dates["13"]["signed"] is None,
            "recorded_timestamps": recorded_checks,
        },
        "date_evidence": dates,
        "details": samples,
    }
    if client:
        times = sorted(row["elapsed_ms"] for row in samples)
        before, _ = http_ask(client, f"What did we know on 2020-07-31 about {gold['clauses'][0]} in {_doc_id('00')}?")
        after, _ = http_ask(client, f"What was on file on 2020-08-04 about {gold['clauses'][0]} in {_doc_id('00')}?")
        temporal["http"] = {
            "correct": sum(row["http_correct"] for row in samples),
            "verbatim_quotes": quote_correct,
            "quotes": quote_total,
            "p95_ms": times[(95 * len(times) + 99) // 100 - 1],
            "before_filing_abstained": before["abstained"],
            "after_filing_versions": len(after.get("span_citations") or []),
        }
    if azure:
        fixture = AgreementDocument("azure", "public-test", "Example", "The amendment takes effect at midnight, 27 June 2025.",
                                    datetime(2025, 7, 1, tzinfo=timezone.utc))
        sample = extract_dates(fixture, fallback=azure_date_fallback)
        temporal["azure_quote_probe"] = {
            "expected": "2025-06-27",
            "observed": sample.effective.day.isoformat() if sample.effective else None,
            "basis": sample.effective.basis if sample.effective else None,
        }
    return temporal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", choices=["e2", "e3"])
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--utopia", type=Path, required=True, help="Utopia checkout used for the SEC exhibits")
    parser.add_argument("--fetch", action="store_true", help="Fetch any missing public exhibit text")
    parser.add_argument("--http", action="store_true", help="Replay through the local Ask API on port 8031")
    parser.add_argument("--azure-fallback", action="store_true", help="Enable the configured Azure date model")
    parser.add_argument("--azure-env", type=Path, help="Read only Azure model credentials from this .env")
    args = parser.parse_args()
    if args.azure_env:
        from dotenv import dotenv_values

        config = dotenv_values(args.azure_env)
        for key in ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT", "AZURE_AI_PROJECT_ENDPOINT"):
            if config.get(key):
                os.environ.setdefault(key, config[key])
    with psycopg.connect(args.dsn, row_factory=dict_row) as conn, conn.transaction():
        if not args.http:
            conn.execute("SET TRANSACTION READ ONLY")
        if conn.execute("SELECT current_database() AS name").fetchone()["name"] != "legal_memory_p45_codex":
            parser.error("Use legal_memory_p45_codex")
        docs = public_documents(args.utopia, args.fetch)
        if args.http:
            seed_public(conn, docs)
        if args.experiment == "e2":
            result = run_links(conn, docs)
    if args.http:
        with httpx.Client(base_url="http://127.0.0.1:8031", headers={"X-Member-Id": "MEM-00011"}, timeout=25) as client:
            if args.experiment == "e2":
                answer, _ = http_ask(client, f"Show the amendment timeline for {_doc_id('00')}")
                result["http_lease_family_sources"] = len({r["document_id"] for r in answer.get("span_citations", [])})
            else:
                result = run_dates(docs, client, azure=args.azure_fallback)
    elif args.experiment == "e3":
        result = run_dates(docs, azure=args.azure_fallback)
    output = json.dumps(result, indent=2) + "\n"
    if args.azure_fallback and "azure_quote_probe" in result:
        (OUT / "e3_azure_probe.json").write_text(json.dumps(result.pop("azure_quote_probe"), indent=2) + "\n")
    (OUT / f"{args.experiment}_results.json").write_text(json.dumps(result, indent=2) + "\n")
    print(output, end="")


if __name__ == "__main__":
    main()
