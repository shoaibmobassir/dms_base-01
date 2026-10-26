#!/usr/bin/env python3
"""Check the Calderwood & Harkness lab firm is fit to demo (plan 29 W9). Exit 1 on any failure.

    DATABASE_URL=…/legal_memory_lab DEFAULT_FIRM_ID=FIRM-00002 python scripts/lab_firm_check.py

No empty matters; no document under 1,000 characters of text; no two documents with one name in one folder; every
person has a role and every matter a lead; nothing failed to file; every gold question's matters are here.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402

CHECKS = [
    ("matters with no documents",
     """SELECT m.matter_code || ' ' || m.title FROM matters m WHERE m.firm_id = %(f)s AND NOT EXISTS
        (SELECT 1 FROM documents d WHERE d.matter_id = m.matter_id AND d.archived_at IS NULL)"""),
    ("documents under 1,000 characters",
     """SELECT d.document_id || ' ' || d.title || ' (' || length(coalesce(d.body, '')) || ')' FROM documents d
        WHERE d.firm_id = %(f)s AND d.archived_at IS NULL AND length(coalesce(d.body, '')) < 1000"""),
    ("same name twice in one folder",
     """SELECT d.matter_id || ' ' || coalesce(d.folder_path, '') || ' ' || lower(d.title) FROM documents d
        WHERE d.firm_id = %(f)s AND d.archived_at IS NULL GROUP BY d.matter_id, d.folder_path, lower(d.title) HAVING count(*) > 1"""),
    ("people without a role",
     """SELECT p.name FROM members p WHERE p.firm_id = %(f)s AND NOT coalesce(p.is_service, false)
        AND NOT EXISTS (SELECT 1 FROM member_roles r WHERE r.member_id = p.member_id)"""),
    ("matters without a lead",
     """SELECT m.matter_code || ' ' || m.title FROM matters m WHERE m.firm_id = %(f)s AND NOT EXISTS
        (SELECT 1 FROM matter_members t WHERE t.matter_id = m.matter_id AND t.role_on_matter ILIKE 'lead%%' AND t.ended_at IS NULL)"""),
    ("files that failed to file",
     """SELECT f.relative_path || ': ' || coalesce(f.error, '') FROM upload_batch_files f JOIN upload_batches b USING (batch_id)
        WHERE b.firm_id = %(f)s AND f.status = 'failed'"""),
]


def main() -> None:
    firm = settings.default_firm_id
    failed = False
    with use_firm(firm), connect("system", fallback_firm=firm) as conn:
        counts = conn.execute(
            """SELECT (SELECT count(*) FROM clients WHERE firm_id = %(f)s) AS clients,
                      (SELECT count(*) FROM matters WHERE firm_id = %(f)s) AS matters,
                      (SELECT count(*) FROM documents WHERE firm_id = %(f)s AND archived_at IS NULL) AS documents,
                      (SELECT count(*) FROM members WHERE firm_id = %(f)s) AS people""", {"f": firm}).fetchone()
        print("  ".join(f"{k} {v}" for k, v in counts.items()))
        for label, sql in CHECKS:
            rows = [next(iter(r.values())) for r in conn.execute(sql, {"f": firm}).fetchall()]
            print(f"{'ok  ' if not rows else 'FAIL'} {label}: {len(rows)}")
            for r in rows[:10]:
                print(f"       {r}")
            failed |= bool(rows)
        codes = {r["matter_code"] for r in conn.execute("SELECT matter_code FROM matters WHERE firm_id = %s", (firm,))}
    gold = ROOT / "evals" / "lab_firm_gold.jsonl"
    if gold.exists():
        qs = [json.loads(line) for line in gold.read_text().splitlines() if line.strip()]
        missing = sorted({m["number"] for q in qs for m in q["matters"] if m["number"] not in codes})
        print(f"{'ok  ' if not missing else 'FAIL'} gold questions answerable: {len(qs) - sum(1 for q in qs if any(m['number'] in missing for m in q['matters']))} of {len(qs)}")
        failed |= bool(missing)
    else:
        print("FAIL gold questions: evals/lab_firm_gold.jsonl not written (run scripts/lab_firm_gold.py)")
        failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
