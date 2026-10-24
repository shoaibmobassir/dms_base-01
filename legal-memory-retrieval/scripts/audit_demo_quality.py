#!/usr/bin/env python3
"""Read-only quality gate for the two seeded lawyer-demo firms."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from app.db.connection import connect  # noqa: E402

FIRMS = ("FIRM-00002", "FIRM-00003")


def original_available(uri: str | None) -> bool:
    if not uri:
        return False
    parsed = urlparse(uri)
    return Path(unquote(parsed.path)).is_file() if parsed.scheme == "file" else True


def audit() -> list[dict]:
    reports = []
    with connect("system") as conn:
        for firm_id in FIRMS:
            firm = conn.execute("SELECT name FROM firms WHERE firm_id = %s", (firm_id,)).fetchone()
            if not firm:
                reports.append({"firm_id": firm_id, "error": "missing firm"})
                continue
            matters = conn.execute(
                """SELECT m.matter_id, m.title, m.status, count(d.document_id) AS document_count
                     FROM matters m LEFT JOIN documents d ON d.matter_id = m.matter_id
                    WHERE m.firm_id = %s GROUP BY m.matter_id ORDER BY m.matter_id""",
                (firm_id,),
            ).fetchall()
            documents = conn.execute(
                """SELECT document_id, title, status, mime_type, source_uri
                     FROM documents WHERE firm_id = %s AND archived_at IS NULL""",
                (firm_id,),
            ).fetchall()
            empty = [
                {"matter_id": row["matter_id"], "title": row["title"], "status": row["status"]}
                for row in matters if row["document_count"] == 0
            ]
            statuses = Counter(row["status"] for row in documents)
            file_types = Counter((row["title"].rsplit(".", 1)[-1].lower()
                                  if "." in row["title"] else "no extension") for row in documents)
            gaps = []
            if len(statuses) < 4:
                gaps.append(f"only {len(statuses)} document statuses in use (want Draft/Final/Executed/Filed/Superseded)")
            if "pdf" not in file_types:
                gaps.append("no PDF exemplar for rendition and filing checks")
            if not {"csv", "xlsx"} & set(file_types):
                gaps.append("no spreadsheet or CSV register exemplar")
            duplicates = conn.execute(
                """SELECT matter_id, title, count(*) AS n FROM documents
                    WHERE firm_id = %s AND archived_at IS NULL AND matter_id IS NOT NULL
                    GROUP BY matter_id, title HAVING count(*) > 1""", (firm_id,)).fetchall()
            unclassified = conn.execute(
                "SELECT count(*) AS n FROM documents WHERE firm_id = %s AND archived_at IS NULL AND document_type IS NULL",
                (firm_id,)).fetchone()["n"]
            if unclassified:
                gaps.append(f"{unclassified} documents have no class")
            odd_emails = [r["email"] for r in conn.execute(
                "SELECT email FROM members WHERE firm_id = %s AND email !~ '^[A-Za-z0-9._%%+-]+@[A-Za-z0-9.-]+$'",
                (firm_id,))]
            reports.append({
                "firm_id": firm_id,
                "firm": firm["name"],
                "clients": conn.execute("SELECT count(*) AS count FROM clients WHERE firm_id = %s", (firm_id,)).fetchone()["count"],
                "matters": len(matters),
                "documents": len(documents),
                "matter_statuses": dict(Counter(row["status"] for row in matters)),
                "document_statuses": dict(statuses),
                "file_types": dict(file_types),
                "quality_gaps": gaps,
                "empty_matters": empty,
                "duplicate_titles": [f"{r['matter_id']}: {r['title']} x{r['n']}" for r in duplicates],
                "undeliverable_emails": odd_emails,
                "missing_originals": [row["document_id"] for row in documents if not original_available(row["source_uri"])],
                "test_named_matters": [row["matter_id"] for row in matters if row["title"].startswith("E2E-TMP")],
            })
    return reports


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="exit nonzero on empty matters, missing originals or document-variety gaps")
    args = parser.parse_args()
    reports = audit()
    print(json.dumps(reports, indent=2, default=str))
    if args.strict and any(r.get("error") or r.get("empty_matters") or r.get("quality_gaps") or r.get("missing_originals")
                           or r.get("test_named_matters") or r.get("duplicate_titles") or r.get("undeliverable_emails")
                           for r in reports):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
