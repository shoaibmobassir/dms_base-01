"""Review the Ask context against freshly generated Aster Rowe source documents."""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from docx import Document

from app.db.chunking import chunk_text
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.km import answer
from app.km.evidence import passage_block
from app.retrieval.engine_v2 import _get_embedder
from aster_rowe_content import ARCHETYPES, MATTERS, gold_tasks
from aster_rowe_docs import FACT_DOCUMENTS, L, _fact_class, _fact_doc

FIRM = "FIRM-REVIEW-ASTER"
UNRELATED_FIRM = "FIRM-00001"
SPECS = {matter.title: matter for matter in MATTERS}


def cases():
    rows = {(case["question"], case["as_member"]): case for case in gold_tasks(MATTERS)}
    matter_titles = sorted({case["matter_title"] for case in rows.values() if case["matter_title"]})
    matter_ids = {title: f"MTR-2093-{n:05}" for n, title in enumerate(matter_titles, 1)}
    caller_emails = sorted({case["as_member"] for case in rows.values() if case["kind"] != "cross_firm"})
    members = {email: f"MEM-94{n:03}" for n, email in enumerate(caller_emails, 1)}
    return list(rows.values()), matter_ids, members


def extract(blob: bytes) -> str:
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(blob))
    lines = []
    for item in doc.iter_inner_content():
        if isinstance(item, Paragraph):
            lines.append(item.text)
        elif isinstance(item, Table):
            lines.extend(" | ".join(cell.text for cell in row.cells) for row in item.rows)
    return "\n".join(lines)


def label(case: dict):
    if case["gold_answer"] is None:
        return None
    spec = SPECS[case["matter_title"]]
    # Remove the quoted matter title so a term in the title can't look like the field asked about.
    question = re.sub(r"'[^']+'", "", case["question"])
    matches = [key for key in ARCHETYPES[spec.archetype]["fact_keys"]
               if key.replace("_", " ") in question and str(spec.params[key]) == case["gold_answer"]]
    assert len(matches) == 1, (case["question"], matches)
    return matches[0]


def source_id(mid: str, key: str, draft: bool) -> str:
    return f"DOC-ASTER-{mid.rsplit('-', 1)[-1]}-{key.upper()}-{'DRAFT' if draft else 'FINAL'}"


def configure_permissions(conn, rows, matter_ids, members) -> None:
    allowed = defaultdict(set)
    screened = set()
    for case in rows:
        title = case["matter_title"]
        if case["kind"] in {"permission", "wall"}:
            screened.add(title)
        if case.get("gold_answer") is not None:
            allowed[title].add(members[case["as_member"]])
    for title, mid in matter_ids.items():
        conn.execute(
            """
            INSERT INTO permissions(matter_id,restricted,allowed_members) VALUES (%s,%s,%s)
            ON CONFLICT (matter_id) DO UPDATE
            SET restricted=EXCLUDED.restricted, allowed_members=EXCLUDED.allowed_members
            """, (mid, title in screened, sorted(allowed[title])),
        )


def check_permissions(rows, matter_ids, members) -> None:
    with use_firm(FIRM), connect() as conn:
        ready = {p["matter_id"]: p for p in conn.execute(
            "SELECT matter_id, restricted, allowed_members FROM permissions WHERE matter_id = ANY(%s)",
            (list(matter_ids.values()),),
        )}
    for row in rows:
        if row["kind"] in {"permission", "wall"}:
            p = ready[matter_ids[row["matter_title"]]]
            assert p["restricted"] and members[row["as_member"]] not in p["allowed_members"], (
                "Seed the ethical wall before the audit.", row["matter_title"],
            )


def seed(rows, matter_ids, members) -> None:
    pending = []
    with use_firm(FIRM), connect("system") as conn:
        if not conn.info.dbname.startswith("ask_bench"):
            raise SystemExit("Aster replay requires a disposable database named ask_bench*")
        conn.execute("INSERT INTO firms(firm_id,slug,name) VALUES (%s,'ask-aster-review','Aster Rowe Review') "
                     "ON CONFLICT DO NOTHING", (FIRM,))
        for email, member in members.items():
            conn.execute("INSERT INTO members(member_id,name,role) VALUES (%s,%s,'Associate') ON CONFLICT DO NOTHING",
                         (member, email.split("@")[0]))
        for n, (title, mid) in enumerate(matter_ids.items(), 1):
            spec = SPECS[title]
            client = f"CLI-ASTER-REVIEW-{n:04}"
            conn.execute("INSERT INTO clients(client_id,name) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                         (client, spec.client))
            conn.execute(
                """
                INSERT INTO matters(matter_id,matter_code,title,client_id,practice_area,matter_type,status,opposing_party)
                VALUES (%s,%s,%s,%s,%s,'Advisory',%s,%s) ON CONFLICT DO NOTHING
                """, (mid, mid, title, client, spec.practice, spec.stage, spec.opposing),
            )
            context = L.Ctx(firm="Aster Rowe Legal LLP", firm_city="Mumbai", client=spec.client, matter_title=title,
                            matter_ref=mid, lead=spec.lead, team=list(spec.team), when=date(2026, 10, 1),
                            short=title.split("—")[-1].strip(), opposing=spec.opposing,
                            issues=list(spec.issues or []), facts=list(spec.facts or []))
            for key in ARCHETYPES[spec.archetype]["fact_keys"]:
                doc = FACT_DOCUMENTS.get(spec.archetype, {}).get(key, key)
                expected = str(spec.params[key])
                old = str((spec.draft_params or {}).get(key, expected))
                for draft, value in ((False, expected), (True, old)):
                    if draft and old == expected:
                        continue
                    did = source_id(mid, key, draft)
                    body = extract(_fact_doc(context, doc, key, value, draft=draft))
                    assert value in body, did
                    status = "Superseded" if draft else "Executed"
                    conn.execute(
                        """
                        INSERT INTO documents(document_id,matter_id,matter_code,title,document_type,status,body)
                        VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
                        """, (did, mid, mid, f"{doc} — {context.short} ({status.lower()})", _fact_class(doc), status, body),
                    )
                    pending.extend((did, mid, part, text) for part, text in enumerate(chunk_text(body)))
            if n % 25 == 0:
                print(f"generated source documents for {n}/{len(matter_ids)} matters", flush=True)
        configure_permissions(conn, rows, matter_ids, members)
        # Gold and distractor documents share the same encoding and storage.
        for i in range(0, len(pending), 128):
            batch = pending[i:i + 128]
            vectors = _get_embedder().encode([text for _, _, _, text in batch])
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO chunks(chunk_id,document_id,matter_id,chunk_index,text,tsv,embedding)
                    VALUES (%s,%s,%s,%s,%s,to_tsvector('english',%s),%s::vector) ON CONFLICT DO NOTHING
                    """,
                    [(f"{did}-C{part}", did, mid, part, text, text, "[" + ",".join(map(str, vec)) + "]")
                     for (did, mid, part, text), vec in zip(batch, vectors, strict=True)],
                )
        conn.execute("ANALYZE chunks")


def grade(case, matter_ids, members):
    cross = case["kind"] == "cross_firm"
    member = "MEM-92001" if cross else members[case["as_member"]]
    mid = matter_ids.get(case["matter_title"])
    scope = {"type": "matter", "value": mid} if mid else None
    with use_firm(UNRELATED_FIRM if cross else FIRM), connect() as conn:
        result = answer.gather_evidence(conn, case["question"], member, scope)
        context, _, _ = result.context()
    if case["expected_access"] == "DENIED":
        leaked = any(hit["matter_id"] == mid for hit in result.passages) or mid in context
        return {"passed": not leaked and result.base.get("reason") == "scope_not_found", "leaked": leaked}
    key = label(case)
    if not key:
        # This layer measures evidence, so unrelated context is visible for later writer grading.
        return {"passed": None, "unrelated_context": bool(context)}
    expected = source_id(mid, key, False)
    value = case["gold_answer"]
    ranked = [hit for hit in result.passages if hit["document_id"] == expected and value in hit["text"]]
    in_context = any(passage_block(hit) in context for hit in ranked)
    return {"passed": in_context, "source": expected, "value": value, "source_found": bool(ranked),
            "top": [hit["document_id"] for hit in result.passages[:3]]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows, matters, members = cases()
    if args.seed:
        seed(rows, matters, members)
    check_permissions(rows, matters, members)
    for row in rows:
        label(row)
    results = []
    by_kind = defaultdict(list)
    for i, case in enumerate(rows, 1):
        outcome = grade(case, matters, members)
        by_kind[case["kind"]].append(outcome)
        results.append({"question": case["question"], "kind": case["kind"], **outcome})
        if i % 25 == 0:
            print(f"{i}/{len(rows)} reviewed", flush=True)
    summary = {kind: {"cases": len(items), "pass": sum(row["passed"] is True for row in items),
                      "fail": sum(row["passed"] is False for row in items),
                      "leaks": sum(bool(row.get("leaked")) for row in items)}
               for kind, items in by_kind.items()}
    args.out.write_text(json.dumps({"unique_requests": len(rows), "matters": len(matters),
                                    "summary": summary, "rows": results}, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
