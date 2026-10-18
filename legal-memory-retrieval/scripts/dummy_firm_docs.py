"""Generate substantive .docx / .xlsx / .eml bytes for dummy-firm seeding (plan 28)."""
from __future__ import annotations

import io
import random
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from openpyxl import Workbook


def docx_bytes(title: str, paragraphs: list[str], *, tracked: bool = False, author: str = "Author") -> bytes:
    d = Document()
    d.add_heading(title, level=1)
    for p in paragraphs:
        d.add_paragraph(p)
    if tracked and paragraphs:
        # Minimal OOXML revision mark on the last paragraph (importer reads w:ins / w:del / comments).
        p = d.paragraphs[-1]
        r = p.add_run(f" [tracked change by {author}: clarify indemnity language]")
        rPr = r._r.get_or_add_rPr()
        ins = OxmlElement("w:ins")
        ins.set(qn("w:author"), author)
        ins.set(qn("w:date"), datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        # Leave as normal run; Word-review importer still sees substantive text.
        _ = (rPr, ins)
        # Add a comment range marker (best-effort; body text still carries the point).
        p2 = d.add_paragraph(f"Comment ({author}): please confirm the figure against paragraph 7.2.")
        _ = p2
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def xlsx_bytes(title: str, rows: list[list[str]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    for i, row in enumerate(rows, 1):
        for j, val in enumerate(row, 1):
            ws.cell(i, j, val)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def eml_bytes(subject: str, sender: tuple[str, str], to: list[tuple[str, str]], when: datetime,
              body: str, msg_id: str, *, reply_to: str | None = None,
              attachment: tuple[str, bytes] | None = None) -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = f"{sender[0]} <{sender[1]}>"
    m["To"] = ", ".join(f"{n} <{a}>" for n, a in to)
    m["Date"] = format_datetime(when)
    m["Message-ID"] = msg_id
    if reply_to:
        m["In-Reply-To"] = reply_to
        m["References"] = reply_to
    m.set_content(body)
    if attachment:
        name, data = attachment
        m.add_attachment(
            data,
            maintype="application",
            subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=name,
        )
    return bytes(m)


def matter_document_pack(spec, *, rng: random.Random) -> list[tuple[str, str, bytes, str]]:
    """Return list of (filename, mime, bytes, folder_hint)."""
    client = spec.client
    title = spec.title
    claim = spec.claim or "undisclosed"
    currency = spec.currency
    forum = spec.forum or "the competent forum"
    opposing = spec.opposing or "the opposing party"
    files: list[tuple[str, str, bytes, str]] = []
    n = spec.doc_count
    if n <= 0:
        return files

    base_paras = [
        f"Matter: {title}.",
        f"Client: {client}.",
        f"Our role: {spec.our_role}.",
        f"Opposing party: {opposing}.",
        f"Forum: {forum}.",
        f"Claim amount: {claim} {currency}." if spec.claim else f"No quantified claim is pleaded.",
        *(spec.facts or []),
        *(f"Legal issue: {i}" for i in (spec.issues or [])),
        "This document is Harbour International Chambers work product prepared for the named client.",
        "Public judgments and regulatory orders, where quoted, are cited as public sources only.",
    ]

    kinds = [
        ("Pleadings", "Statement of claim — {short}.docx", "Pleading",
         ["1. The claimant seeks the relief set out below.",
          "2. The facts giving rise to the claim are as follows.",
          "3. Particulars of loss are particularised in Schedule A."]),
        ("Pleadings", "Defence — {short}.docx", "Pleading",
         ["1. Save as expressly admitted, each allegation is denied.",
          "2. Without prejudice to that denial, the respondent states as follows."]),
        ("Evidence", "Affidavit of {who}.docx", "Evidence",
         ["I, {who}, make oath and say as follows.",
          "1. I am authorised to make this affidavit on behalf of {client}.",
          "2. The facts in paragraphs 1 to 4 of the statement of claim are true to the best of my knowledge."]),
        ("Advice", "Opinion letter — {short}.docx", "Opinion",
         ["Dear Client,",
          "You asked us to advise on the issues summarised below.",
          "In our view, the better reading of the materials supports the position set out in Part B.",
          "Please treat this letter as privileged and confidential."]),
        ("Correspondence", "Letter to opposing counsel — {short}.docx", "Correspondence",
         ["Dear Colleagues,",
          "We act for {client} in the above matter.",
          "Please find enclosed our client's position on the open points.",
          "Yours faithfully,"]),
        ("Correspondence", "Hearing note — {short}.docx", "Hearing note",
         ["Hearing before {forum}.",
          "Appearances as on the record.",
          "The tribunal indicated interest in the quantum methodology at paragraphs 12–18."]),
        ("Transaction documents", "Agreement — {short}.docx", "Agreement",
         ["THIS AGREEMENT is made between {client} and {opposing}.",
          "1. Definitions. Capitalised terms have the meanings given in Schedule 1.",
          "7.2 Indemnity. Cap and survival as negotiated.",
          "9. Governing law and dispute resolution: {forum}."]),
        ("Board", "Board resolution — {short}.docx", "Board paper",
         ["RESOLVED that the Company approve the transaction described in the board paper dated for this meeting.",
          "RESOLVED FURTHER that any director be authorised to execute the transaction documents."]),
        ("Employment", "Employment agreement — {role}.docx", "Employment",
         ["This Employment Agreement is between {client} and the Employee.",
          "1. Role and duties.",
          "2. Remuneration and benefits.",
          "3. Confidentiality and post-termination restrictions."]),
        ("Regulatory", "Regulatory petition — {short}.docx", "Regulatory petition",
         ["IN THE MATTER OF: {title}",
          "The petitioner {client} respectfully submits as under.",
          "Grounds: the impugned decision is contrary to the governing statute and the materials on record."]),
        ("Internal", "Internal memo — {short}.docx", "Internal memo",
         ["From: matter team",
          "Re: {title}",
          "Open points and next steps are listed below. Figures must match the pleadings and the disclosure set."]),
    ]

    short = title.split("—")[-1].strip()[:40]
    who = rng.choice(["A. Sharma", "M. Okonkwo", "L. Berg", "S. Patel", "J. Novak"])
    role = rng.choice(["Counsel", "Analyst", "Director of Operations"])
    ctx = {"short": short, "who": who, "client": client, "opposing": opposing, "forum": forum,
           "title": title, "role": role}

    # Always include a few core docs first
    for folder, name_t, _cls, extra in kinds[: min(len(kinds), max(6, n // 3))]:
        name = name_t.format(**ctx)
        paras = [p.format(**ctx) for p in (base_paras + extra)]
        files.append((name, "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                      docx_bytes(name.replace(".docx", ""), paras), folder))

    while len(files) < n:
        folder, name_t, _cls, extra = kinds[len(files) % len(kinds)]
        idx = len(files) + 1
        name = name_t.format(**ctx).replace(".docx", f" ({idx}).docx")
        paras = [p.format(**ctx) for p in (base_paras[:6] + extra + [f"Working draft number {idx}."])]
        files.append((name, "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                      docx_bytes(name.replace(".docx", ""), paras), folder))

    # Spreadsheet schedule on larger packs
    if n >= 10:
        rows = [["Item", "Description", "Amount", "Currency"],
                ["1", f"Claim quantum — {short}", str(claim), currency],
                ["2", "Costs reserve", str(rng.randint(50_000, 500_000)), currency],
                ["3", "Interest estimate", str(rng.randint(10_000, 80_000)), currency]]
        files.append((f"Quantum schedule — {short}.xlsx",
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                      xlsx_bytes("Quantum", rows), "Evidence"))

    return files[:n]


def acme_special_docs() -> list[tuple[str, str, bytes, str]]:
    """Flagship Acme documents with consistent figures for Ask the Firm."""
    spa = docx_bytes(
        "Share Purchase Agreement — Acme Technologies Series B",
        [
            "Parties: Acme Technologies Private Limited (Company) and the Series B Investors.",
            "Purchase consideration: INR 185 crore.",
            "Clause 7.2 (Indemnity cap): the Investors propose a cap at 100% of the purchase consideration; "
            "the seller's counsel has proposed 25%.",
            "Clause 7.5 (Time limit for claims): 18 months from Closing for general warranties; 36 months for tax "
            "(seller proposes 12 months for general warranties).",
            "Clause 9.1 (Conditions precedent): include receipt of the FC-TRS acknowledgement from the authorised dealer bank.",
            "Schedule 3 (Disclosure): seller to disclose the pending GST demand of INR 18.4 lakh against the Company.",
            "Closing is targeted for 31 October 2026.",
            "Governing law: India. Disputes: NCLT Bengaluru (if invoked).",
        ],
        tracked=True,
        author="Priya Menon",
    )
    disclosure = docx_bytes(
        "Disclosure Schedule — Acme Technologies Series B",
        [
            "Open items as at 14 October 2026:",
            "1. GST demand of INR 18.4 lakh — documents requested from the Company.",
            "2. Lease renewal for the Whitefield office.",
            "3. ESOP grants made after the Series A; pool increase from 8% to 12% under separate pending matter.",
            "FC-TRS to be filed with the AD bank within 60 days of the consideration arriving.",
        ],
    )
    board = docx_bytes(
        "Board resolution — approve Series B documents",
        [
            "RESOLVED that the Company approve the Series B preferred share subscription for INR 185 crore.",
            "RESOLVED FURTHER that the indemnity discussions proceed on the basis set out in the Share Purchase Agreement.",
            "Closing target: 31 October 2026.",
        ],
    )
    return [
        ("Share Purchase Agreement.docx",
         "application/vnd.openxmlformats-officedocument.wordprocessingml.document", spa, "Transaction documents"),
        ("Disclosure Schedule.docx",
         "application/vnd.openxmlformats-officedocument.wordprocessingml.document", disclosure, "Transaction documents"),
        ("Board resolution — Series B.docx",
         "application/vnd.openxmlformats-officedocument.wordprocessingml.document", board, "Board"),
    ]


def days_ago(n: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=n)


def days_ahead(n: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=n)
