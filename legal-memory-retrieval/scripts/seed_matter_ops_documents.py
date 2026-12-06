#!/usr/bin/env python3
"""Upload a few real Word files to the demo matters (through the running API), so the Word editor, the document viewer
and the Assistant have something to open. The cloned demo documents have no stored original file.

    python scripts/seed_matter_ops_documents.py --api http://127.0.0.1:8078
"""
from __future__ import annotations

import argparse
import io
import time

import docx
import httpx

FILES = [  # (member, matter, file name, title, paragraphs)
    ("MEM-00007", "MTR-2026-10020", "Bluefin - Written statement (draft).docx", "Written statement on behalf of the Respondent", [
        "1. The Respondent submits this written statement in answer to the claim filed before the Labour Court.",
        "2. The Respondent denies that the Claimants were workmen within the meaning of section 2(s) of the Industrial Disputes Act, 1947.",
        "3. The Claimants were engaged on fixed-term contracts, each of which expired by efflux of time. No retrenchment took place.",
        "4. In the alternative, any entitlement is limited to notice pay and gratuity, which the Respondent has tendered.",
        "5. The Respondent reserves the right to file additional documents and to amend this statement with leave of the Court."]),
    ("MEM-00007", "MTR-2026-10023", "Summit - Scheme petition outline.docx", "Scheme of arrangement: petition outline", [
        "Parties: the Applicant Company and its secured and unsecured creditors.",
        "Relief sought: sanction of the scheme under sections 230 to 232 of the Companies Act, 2013.",
        "Steps: first motion application; meeting of creditors as directed; second motion petition; sanction hearing.",
        "Open points: valuation report, auditor's certificate on accounting treatment, and the regional director's no-objection."]),
    ("MEM-00007", "MTR-2026-10001", "Summit Peak - Investor side letter.docx", "Investor side letter (Category II fund)", [
        "This side letter is made between the Fund, the Investment Manager and the Investor named in the schedule.",
        "1. Most favoured nation. The Investor may elect any more favourable term granted to an investor with an equal or smaller commitment.",
        "2. Reporting. The Manager shall deliver quarterly reports within 45 days of each quarter end.",
        "3. Excuse. The Investor may be excused from an investment that would breach law applicable to it."]),
    ("MEM-00016", "MTR-2026-10008", "Keystone - Findings memo (draft).docx", "Whistleblower complaint: internal findings memo", [
        "Purpose: to record what the review found and what the board should decide.",
        "Finding 1: the complaint's first allegation is supported by two contemporaneous emails.",
        "Finding 2: the second allegation is not supported; the figures cited reconcile to the audited accounts.",
        "Recommendation: independent review of procurement approvals for the last two financial years."]),
]


def make(title: str, paragraphs: list[str]) -> bytes:
    d = docx.Document()
    d.add_heading(title, level=1)
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8078")
    args = ap.parse_args()
    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    with httpx.Client(base_url=args.api, timeout=120) as c:
        for member, matter, name, title, paras in FILES:
            h = {"X-Member-Id": member}
            r = c.post("/api/uploads/batches", headers=h, data={"matter_id": matter}, files={"files": (name, make(title, paras), mime)})
            r.raise_for_status()
            batch = r.json()["batch_id"]
            c.post(f"/api/uploads/batches/{batch}/run", headers=h)
            for _ in range(90):
                f = c.get(f"/api/uploads/batches/{batch}", headers=h).json()["batch"]["files"][0]
                if f["status"] in ("indexed", "failed", "error"):
                    break
                time.sleep(1)
            print(name, f["status"], f.get("document_id"))


if __name__ == "__main__":
    main()
